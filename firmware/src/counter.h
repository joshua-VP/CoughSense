// Cough counting logic: C++ port of LiveCounter in scripts/inference.py.
// Portable C++ (no Arduino code) so it is tested on the PC against Python.
#pragma once

#include <cstdint>

#include "generated/frontend_tables.h"

namespace cs {

// Divides each window by a running peak: the loudest level heard so far, halving every
// 30 s, never below 0.01 (= at most 40 dB of amplification for near-silence).
class PeakNormaliser {
 public:
  void reset() { peak_ = kPeakFloor; }
  // window_max_abs: largest |sample| of the new 1 s window (full scale = 1.0).
  double update(double window_max_abs);
  double peak() const { return peak_; }

 private:
  double peak_ = kPeakFloor;
};

// Smooths window scores (mean of the last 3) and counts a cough on each upward crossing
// of the threshold, ignoring crossings within the refractory time of the last count.
class CoughCounter {
 public:
  static constexpr int kMaxLog = 64;   // keep the last 64 cough times for the log

  void reset();
  void setThreshold(double t) { threshold_ = t; }
  void setRefractory(double s) { refractory_s_ = s; }
  double threshold() const { return threshold_; }
  double refractory() const { return refractory_s_; }

  // t = window centre time (s), raw = model score 0..1. Returns true if a cough was counted.
  bool addScore(double t, double raw);

  int count() const { return count_; }
  double smoothed() const { return prev_smoothed_; }
  double lastRaw() const { return n_ ? last_[(n_ - 1) % kSmoothN] : 0.0; }
  uint32_t windows() const { return n_; }
  // i = 0 is the most recent cough; up to min(count, kMaxLog) entries.
  int logSize() const { return count_ < kMaxLog ? count_ : kMaxLog; }
  double logTime(int i) const { return log_t_[(count_ - 1 - i) % kMaxLog]; }
  double logScore(int i) const { return log_s_[(count_ - 1 - i) % kMaxLog]; }

 private:
  double threshold_ = kDefaultThreshold;
  double refractory_s_ = kDefaultRefractoryS;
  double last_[kSmoothN] = {};
  uint32_t n_ = 0;
  double prev_smoothed_ = 0.0;
  double last_count_t_ = -1e9;
  int count_ = 0;
  double log_t_[kMaxLog] = {};
  double log_s_[kMaxLog] = {};
};

// int8 model output -> probability, and float feature -> int8 model input.
inline double dequantizeOutput(int8_t q) {
  return static_cast<double>((static_cast<float>(q) - kOutputZeroPoint) * kOutputScale);
}
int8_t quantizeInput(float x);

}  // namespace cs
