#include "counter.h"

#include <cmath>

namespace cs {

double PeakNormaliser::update(double window_max_abs) {
  // Same as LiveCounter._score_window: decay per 250 ms hop, then take the max.
  static const double decay =
      std::pow(0.5, (static_cast<double>(kHopSamples) / kSampleRate) / kPeakHalfLifeS);
  double p = peak_ * decay;
  if (window_max_abs > p) p = window_max_abs;
  if (p < kPeakFloor) p = kPeakFloor;
  peak_ = p;
  return peak_;
}

void CoughCounter::reset() {
  n_ = 0;
  prev_smoothed_ = 0.0;
  last_count_t_ = -1e9;
  count_ = 0;
  for (double& v : last_) v = 0.0;
}

bool CoughCounter::addScore(double t, double raw) {
  last_[n_ % kSmoothN] = raw;
  ++n_;
  const uint32_t k = n_ < static_cast<uint32_t>(kSmoothN) ? n_ : kSmoothN;
  double sum = 0.0;
  for (uint32_t i = 0; i < k; ++i) sum += last_[(n_ - 1 - i) % kSmoothN];
  const double sm = sum / k;
  bool counted = false;
  if (sm >= threshold_ && prev_smoothed_ < threshold_ && (t - last_count_t_) >= refractory_s_) {
    log_t_[count_ % kMaxLog] = t;
    log_s_[count_ % kMaxLog] = sm;
    ++count_;
    last_count_t_ = t;
    counted = true;
  }
  prev_smoothed_ = sm;
  return counted;
}

int8_t quantizeInput(float x) {
  // Python: np.clip(np.round(x / scale + zero_point), -128, 127). np.round rounds halves
  // to even, which is what nearbyint does in the default rounding mode.
  const float q = std::nearbyint(x / kInputScale + static_cast<float>(kInputZeroPoint));
  if (q < -128.0f) return -128;
  if (q > 127.0f) return 127;
  return static_cast<int8_t>(q);
}

}  // namespace cs
