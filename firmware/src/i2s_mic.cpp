#include "i2s_mic.h"

#include <ESP_I2S.h>
#include <driver/gpio.h>

#include "audio_ring.h"
#include "config.h"

I2sMic g_i2s_mic;

namespace {
I2SClass i2s;
constexpr size_t kFrames = 256;          // 16 ms per block
int32_t raw[kFrames * 2];                // stereo 32-bit slots
}  // namespace

const char* extMicStatusName(ExtMicStatus s) {
  switch (s) {
    case ExtMicStatus::Ok: return "ok";
    case ExtMicStatus::NoSignal: return "no signal";
    default: return "not checked";
  }
}

// Reads one block, keeps the left slot (INMP441 with L/R tied to GND) and converts
// to int16. `signal` = the block looks like a real microphone: most samples are
// non-zero and they are not all identical (a missing mic reads as all zeros thanks
// to the pull-down on SD; a stuck line reads as one repeated value).
bool I2sMic::readBlock(int16_t* out, size_t* n, bool* signal) {
  const size_t bytes = i2s.readBytes(reinterpret_cast<char*>(raw), sizeof raw);
  const size_t frames = bytes / (2 * sizeof(int32_t));
  int nonzero = 0, changes = 0;
  int32_t prev = raw[0];
  for (size_t i = 0; i < frames; ++i) {
    const int32_t s = raw[2 * i];
    nonzero += s != 0;
    changes += s != prev;
    prev = s;
    int32_t v = s >> CS_I2S_SHIFT;
    out[i] = static_cast<int16_t>(v > 32767 ? 32767 : v < -32768 ? -32768 : v);
  }
  *n = frames;
  *signal = frames > 0 && nonzero > static_cast<int>(frames / 2) && changes > static_cast<int>(frames / 4);
  return frames > 0;
}

bool I2sMic::beginAndDetect() {
  if (running_) return status_ == ExtMicStatus::Ok;
  i2s.setPins(CS_I2S_SCK, CS_I2S_WS, -1, CS_I2S_SD);
  if (!i2s.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO)) {
    status_ = ExtMicStatus::NoSignal;
    return false;
  }
  gpio_pulldown_en(static_cast<gpio_num_t>(CS_I2S_SD));   // no mic -> reads 0, not noise

  int16_t block[kFrames];
  size_t n;
  bool sig;
  int good = 0, total = 0;
  const uint32_t t0 = millis();
  while (millis() - t0 < 450) {              // the INMP441 needs ~85 ms to wake up
    if (!readBlock(block, &n, &sig)) break;
    if (millis() - t0 < 150) continue;
    ++total;
    good += sig;
  }
  const bool ok = total > 0 && good * 2 > total;
  status_ = ok ? ExtMicStatus::Ok : ExtMicStatus::NoSignal;
  if (!ok) {
    i2s.end();
    return false;
  }
  last_signal_ms_ = millis();
  stop_ = false;
  running_ = true;
  xTaskCreatePinnedToCore(taskFn, "i2s_mic", 4096, this, 5, &task_, 0);
  return true;
}

void I2sMic::end() {
  if (!running_) return;
  stop_ = true;
  while (running_) delay(5);
  i2s.end();
}

void I2sMic::taskFn(void* arg) {
  auto* self = static_cast<I2sMic*>(arg);
  int16_t block[kFrames];
  size_t n;
  bool sig;
  while (!self->stop_) {
    if (!self->readBlock(block, &n, &sig)) {
      vTaskDelay(1);
      continue;
    }
    if (sig) self->last_signal_ms_ = millis();
    g_ring.push(AudioSource::External, block, n);
  }
  self->running_ = false;
  self->task_ = nullptr;
  vTaskDelete(nullptr);
}
