#include "engine.h"

#include <esp_timer.h>

#include "audio_ring.h"
#include "frontend.h"
#include "generated/golden_data.h"
#include "led.h"
#include "model_runner.h"
#include "serial_link.h"
#include "settings.h"

Engine g_engine;

namespace {
cs::LogMelFrontend* frontend = nullptr;
cs::PeakNormaliser normaliser;
cs::CoughCounter counter;
float* feats = nullptr;   // 49 x 40
constexpr int kFeat = cs::kNumFrames * cs::kNumMels;
// Keep at least 0.1 s of the ring free between the window being read and new audio.
constexpr uint32_t kMaxBehind = CS_RING_SAMPLES - 1600;
}  // namespace

bool Engine::begin() {
  frontend = new cs::LogMelFrontend();
  feats = static_cast<float*>(malloc(kFeat * sizeof(float)));
  lock_ = xSemaphoreCreateMutex();
  selftest_done_ = xSemaphoreCreateBinary();
  if (!frontend || !feats || !lock_ || !selftest_done_) return false;
  doReset();
  // Core 1, priority 1 = same as Arduino's loop(): they share the core fairly.
  return xTaskCreatePinnedToCore(taskFn, "engine", 8192, this, 1, nullptr, 1) == pdPASS;
}

void Engine::requestReset() { reset_req_ = true; }

void Engine::resetAndWait() {
  reset_req_ = true;
  for (int i = 0; i < 500 && reset_req_; ++i) delay(1);
}

bool Engine::idle() const {
  return !reset_req_ && g_ring.written() < next_start_ + cs::kClipSamples;
}

void Engine::doReset() {
  g_ring.reset();
  normaliser.reset();
  xSemaphoreTake(lock_, portMAX_DELAY);
  counter.reset();
  next_start_ = 0;
  windows_ = 0;
  overruns_ = 0;
  level_ = 0.0f;
  feat_ms_sum_ = model_ms_sum_ = 0.0;
  xSemaphoreGive(lock_);
}

void Engine::taskFn(void* arg) { static_cast<Engine*>(arg)->run(); }

void Engine::run() {
  for (;;) {
    if (reset_req_) {
      reset_req_ = false;
      doReset();
    }
    if (selftest_req_) {
      doSelfTest();
      selftest_req_ = false;
      xSemaphoreGive(selftest_done_);
    }
    const uint32_t written = g_ring.written();
    if (written < next_start_ + cs::kClipSamples) {
      vTaskDelay(pdMS_TO_TICKS(5));
      continue;
    }
    if (written - next_start_ > kMaxBehind) {
      // Processing fell behind and the oldest audio was overwritten: skip ahead,
      // staying on the 250 ms grid so window times stay correct.
      const uint32_t target = written - cs::kClipSamples;
      const uint32_t skip = ((target - next_start_) / cs::kHopSamples) * cs::kHopSamples;
      next_start_ += skip ? skip : cs::kHopSamples;
      ++overruns_;
      continue;
    }
    processWindow(next_start_);
    next_start_ += cs::kHopSamples;
    vTaskDelay(1);   // let lower-priority tasks (and the idle task / watchdog) run
  }
}

void Engine::processWindow(uint32_t start) {
  const int16_t* ring = g_ring.data();
  const uint32_t idx = start % CS_RING_SAMPLES;
  const float wmax = cs::windowMaxAbs(ring, CS_RING_SAMPLES, idx, cs::kClipSamples);
  const float level = cs::windowMaxAbs(ring, CS_RING_SAMPLES,
                                       (start + cs::kClipSamples - cs::kHopSamples) % CS_RING_SAMPLES,
                                       cs::kHopSamples);
  const double peak = normaliser.update(wmax);

  const int64_t t0 = esp_timer_get_time();
  frontend->compute(ring, CS_RING_SAMPLES, idx, static_cast<float>(peak), feats);
  const int64_t t1 = esp_timer_get_time();
  int8_t* in = g_model.input();
  int8_t q = -128;
  if (in) {
    for (int i = 0; i < kFeat; ++i) in[i] = cs::quantizeInput(feats[i]);
    g_model.invoke(&q);
  }
  const int64_t t2 = esp_timer_get_time();

  const double prob = cs::dequantizeOutput(q);
  const double t = (start + cs::kClipSamples / 2.0) / cs::kSampleRate;
  xSemaphoreTake(lock_, portMAX_DELAY);
  counter.setThreshold(g_settings.threshold);
  counter.setRefractory(g_settings.debounce_s);
  const bool counted = counter.addScore(t, prob);
  hist_[windows_ % CS_HISTORY] = static_cast<uint8_t>(q + 128);
  ++windows_;
  level_ = level;
  feat_ms_sum_ += (t1 - t0) / 1000.0;
  model_ms_sum_ += (t2 - t1) / 1000.0;
  const int n = counter.count();
  const double sm = counter.smoothed();
  xSemaphoreGive(lock_);

  if (counted) {
    g_led.cough();
    linkPrintf("COUGH %d %.2f %.3f\n", n, t, sm);
  }
  if (verbose_) {
    linkPrintf("WIN %u %.2f %.4f %.4f %.1f %.1f\n", static_cast<unsigned>(windows_ - 1), t, prob, sm,
               (t1 - t0) / 1000.0, (t2 - t1) / 1000.0);
  }
}

void Engine::snapshot(EngineSnapshot* s) {
  const uint32_t written = g_ring.written();
  xSemaphoreTake(lock_, portMAX_DELAY);
  s->duration_s = written / static_cast<double>(cs::kSampleRate);
  s->count = counter.count();
  s->rate_per_min = s->duration_s >= 10.0 ? s->count / (s->duration_s / 60.0) : 0.0;
  s->last_raw = counter.lastRaw();
  s->smoothed = counter.smoothed();
  s->level = level_;
  s->peak = normaliser.peak();
  s->feature_ms = windows_ ? static_cast<float>(feat_ms_sum_ / windows_) : 0.0f;
  s->model_ms = windows_ ? static_cast<float>(model_ms_sum_ / windows_) : 0.0f;
  s->windows = windows_;
  s->overruns = overruns_;
  s->log_n = counter.logSize();
  for (int i = 0; i < s->log_n; ++i) {
    s->log_t[i] = static_cast<float>(counter.logTime(i));
    s->log_s[i] = static_cast<float>(counter.logScore(i));
  }
  xSemaphoreGive(lock_);
  s->last_audio_ms = g_ring.lastPushMs();
}

int Engine::history(uint32_t since, uint32_t* first, uint8_t* out, int max) {
  xSemaphoreTake(lock_, portMAX_DELAY);
  const uint32_t oldest = windows_ > CS_HISTORY ? windows_ - CS_HISTORY : 0;
  uint32_t from = since < oldest ? oldest : since;
  if (from > windows_) from = windows_;
  if (windows_ - from > static_cast<uint32_t>(max)) from = windows_ - max;
  int n = 0;
  for (uint32_t w = from; w < windows_; ++w) out[n++] = hist_[w % CS_HISTORY];
  xSemaphoreGive(lock_);
  *first = from;
  return n;
}

bool Engine::selfTest(String* report) {
  xSemaphoreTake(selftest_done_, 0);   // clear a stale signal
  selftest_req_ = true;
  if (xSemaphoreTake(selftest_done_, pdMS_TO_TICKS(10000)) != pdTRUE) {
    *report = "self-test timed out";
    return false;
  }
  *report = selftest_report_;
  return selftest_ok_;
}

void Engine::doSelfTest() {
  selftest_ok_ = true;
  selftest_report_ = "";
  char line[160];
  for (int c = 0; c < cs::kNumGolden; ++c) {
    const cs::GoldenCase& g = cs::kGolden[c];
    float peak = cs::windowMaxAbs(g.samples, cs::kClipSamples, 0, cs::kClipSamples);
    if (peak < cs::kPeakFloor) peak = cs::kPeakFloor;
    const int64_t t0 = esp_timer_get_time();
    frontend->compute(g.samples, cs::kClipSamples, 0, peak, feats);
    const int64_t t1 = esp_timer_get_time();
    double max_diff = 0.0;
    int qdiff = 0;
    int8_t* in = g_model.input();
    for (int i = 0; i < kFeat; ++i) {
      const double d = fabs(static_cast<double>(feats[i]) - g.features[i]);
      if (d > max_diff) max_diff = d;
      const int8_t qi = cs::quantizeInput(feats[i]);
      const int dq = abs(qi - cs::quantizeInput(g.features[i]));
      if (dq > qdiff) qdiff = dq;
      if (in) in[i] = qi;
    }
    int8_t q = -128;
    const bool inv = in && g_model.invoke(&q);
    const int64_t t2 = esp_timer_get_time();
    const bool ok = inv && max_diff < 1e-2 && qdiff <= 1 && abs(q - g.expected_q) <= 3;
    selftest_ok_ &= ok;
    snprintf(line, sizeof line,
             "  %-10s features max diff %.1e (int8 step %d)  score %.3f (Python %.3f)  "
             "%.1f + %.1f ms  %s\n",
             g.name, max_diff, qdiff, cs::dequantizeOutput(q), g.expected_prob, (t1 - t0) / 1000.0,
             (t2 - t1) / 1000.0, ok ? "OK" : "FAIL");
    selftest_report_ += line;
  }
}
