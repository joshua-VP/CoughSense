// PC test harness for the portable firmware code (frontend.cpp, counter.cpp).
// Built and driven by scripts/firmware_pc_check.py - it compares against Python.
//
//   pc_check golden                       compare C++ features with the golden vectors
//   pc_check stream <in.s16> <out.q8>     stream 16 kHz int16 audio like the device does:
//                                         running-peak normaliser -> log-mel -> int8 model input
//   pc_check count <scores.f64> <thr> <refractory_s>
//                                         run the C++ cough counter on model scores
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "../src/counter.h"
#include "../src/frontend.h"
#include "../src/generated/golden_data.h"

using namespace cs;

static std::vector<char> readFile(const char* path) {
  std::vector<char> data;
  FILE* f = std::fopen(path, "rb");
  if (!f) { std::fprintf(stderr, "cannot open %s\n", path); std::exit(2); }
  char buf[65536];
  size_t n;
  while ((n = std::fread(buf, 1, sizeof buf, f)) > 0) data.insert(data.end(), buf, buf + n);
  std::fclose(f);
  return data;
}

static int golden() {
  LogMelFrontend fe;
  static float feats[kNumFrames * kNumMels];
  double worst = 0.0;
  int worst_q = 0;
  for (int c = 0; c < kNumGolden; ++c) {
    const GoldenCase& g = kGolden[c];
    float peak = windowMaxAbs(g.samples, kClipSamples, 0, kClipSamples);
    if (peak < kPeakFloor) peak = kPeakFloor;
    fe.compute(g.samples, kClipSamples, 0, peak, feats);
    double max_diff = 0.0, sum_diff = 0.0;
    int q_diff = 0, q_mismatch = 0;
    for (int i = 0; i < kNumFrames * kNumMels; ++i) {
      const double d = std::fabs(static_cast<double>(feats[i]) - g.features[i]);
      max_diff = d > max_diff ? d : max_diff;
      sum_diff += d;
      const int dq = std::abs(quantizeInput(feats[i]) - quantizeInput(g.features[i]));
      q_diff = dq > q_diff ? dq : q_diff;
      q_mismatch += dq != 0;
    }
    std::printf("golden %-10s  peak %.4f  feature diff: max %.2e mean %.2e  "
                "int8 input: %d of %d differ (max %d step)\n",
                g.name, peak, max_diff, sum_diff / (kNumFrames * kNumMels), q_mismatch,
                kNumFrames * kNumMels, q_diff);
    worst = max_diff > worst ? max_diff : worst;
    worst_q = q_diff > worst_q ? q_diff : worst_q;
  }
  const bool ok = worst < 1e-2 && worst_q <= 1;
  std::printf("GOLDEN %s (worst feature diff %.2e, worst int8 step %d)\n", ok ? "PASS" : "FAIL",
              worst, worst_q);
  return ok ? 0 : 1;
}

static int stream(const char* in_path, const char* out_path) {
  std::vector<char> raw = readFile(in_path);
  const uint32_t n = static_cast<uint32_t>(raw.size() / 2);
  std::vector<int16_t> audio(n);
  std::memcpy(audio.data(), raw.data(), n * 2);
  LogMelFrontend fe;
  PeakNormaliser norm;
  static float feats[kNumFrames * kNumMels];
  static int8_t q[kNumFrames * kNumMels];
  FILE* out = std::fopen(out_path, "wb");
  uint32_t windows = 0;
  for (uint32_t start = 0; start + kClipSamples <= n; start += kHopSamples) {
    const double peak = norm.update(windowMaxAbs(audio.data(), n, start, kClipSamples));
    fe.compute(audio.data(), n, start, static_cast<float>(peak), feats);
    for (int i = 0; i < kNumFrames * kNumMels; ++i) q[i] = quantizeInput(feats[i]);
    std::fwrite(q, 1, sizeof q, out);
    ++windows;
  }
  std::fclose(out);
  std::printf("stream: %u windows\n", windows);
  return 0;
}

static int count(const char* scores_path, double thr, double refr) {
  std::vector<char> raw = readFile(scores_path);
  const size_t n = raw.size() / sizeof(double);
  const double* scores = reinterpret_cast<const double*>(raw.data());
  CoughCounter counter;
  counter.setThreshold(thr);
  counter.setRefractory(refr);
  for (size_t i = 0; i < n; ++i) {
    const double t = (static_cast<double>(i) * kHopSamples + kClipSamples / 2.0) / kSampleRate;
    if (counter.addScore(t, scores[i])) std::printf("cough %d at %.2f s\n", counter.count(), t);
  }
  std::printf("COUNT %d\n", counter.count());
  return 0;
}

int main(int argc, char** argv) {
  if (argc >= 2 && !std::strcmp(argv[1], "golden")) return golden();
  if (argc >= 4 && !std::strcmp(argv[1], "stream")) return stream(argv[2], argv[3]);
  if (argc >= 5 && !std::strcmp(argv[1], "count"))
    return count(argv[2], std::atof(argv[3]), std::atof(argv[4]));
  std::fprintf(stderr, "usage: pc_check golden | stream in.s16 out.q8 | count scores thr refr\n");
  return 2;
}
