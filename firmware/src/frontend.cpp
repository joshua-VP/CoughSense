// See frontend.h. Steps per frame (same as scripts/features.py):
//   480 samples -> x periodic Hann -> zero-pad to 512 -> real FFT -> |X|^2 (257 bins)
//   -> 40 mel filters -> log(mel + 1e-6)
#include "frontend.h"

#include <cmath>

namespace cs {

namespace {
constexpr int kHalf = kFftSize / 2;   // 256-point complex FFT computes the 512-point real FFT
constexpr double kPi = 3.14159265358979323846;
}  // namespace

LogMelFrontend::LogMelFrontend() {
  for (int k = 0; k < kHalf; ++k) {
    cos_[k] = static_cast<float>(std::cos(2.0 * kPi * k / kFftSize));
    sin_[k] = static_cast<float>(std::sin(2.0 * kPi * k / kFftSize));
  }
  int bits = 0;
  while ((1 << bits) < kHalf) ++bits;
  for (int i = 0; i < kHalf; ++i) {
    int r = 0;
    for (int b = 0; b < bits; ++b) r |= ((i >> b) & 1) << (bits - 1 - b);
    bitrev_[i] = static_cast<uint16_t>(r);
  }
}

void LogMelFrontend::realFft512() {
  // Pack even samples as real part, odd samples as imaginary part (bit-reversed order).
  for (int n = 0; n < kHalf; ++n) {
    const int r = bitrev_[n];
    re_[r] = frame_[2 * n];
    im_[r] = frame_[2 * n + 1];
  }
  // Iterative radix-2 FFT of size 256.
  for (int len = 2; len <= kHalf; len <<= 1) {
    const int half = len >> 1;
    const int tw_step = (kHalf / len) * 2;   // twiddle index in 512-point units
    for (int i = 0; i < kHalf; i += len) {
      for (int j = 0; j < half; ++j) {
        const float wr = cos_[j * tw_step];
        const float wi = -sin_[j * tw_step];
        const int a = i + j, b = a + half;
        const float vr = re_[b] * wr - im_[b] * wi;
        const float vi = re_[b] * wi + im_[b] * wr;
        re_[b] = re_[a] - vr;
        im_[b] = im_[a] - vi;
        re_[a] += vr;
        im_[a] += vi;
      }
    }
  }
  // Split into the spectrum of the 512 real samples.
  power_[0] = (re_[0] + im_[0]) * (re_[0] + im_[0]);
  power_[kHalf] = (re_[0] - im_[0]) * (re_[0] - im_[0]);
  for (int k = 1; k < kHalf; ++k) {
    const float zr = re_[k], zi = im_[k];
    const float cr = re_[kHalf - k], ci = -im_[kHalf - k];   // conj(Z[N/2 - k])
    const float er = 0.5f * (zr + cr), ei = 0.5f * (zi + ci); // even-sample spectrum
    const float or_ = 0.5f * (zi - ci), oi = -0.5f * (zr - cr); // odd-sample spectrum
    const float wr = cos_[k], wi = -sin_[k];
    const float xr = er + wr * or_ - wi * oi;
    const float xi = ei + wr * oi + wi * or_;
    power_[k] = xr * xr + xi * xi;
  }
}

void LogMelFrontend::compute(const int16_t* ring, uint32_t ring_size, uint32_t start,
                             float peak, float* out) {
  const float inv32768 = 1.0f / 32768.0f;
  for (int f = 0; f < kNumFrames; ++f) {
    uint32_t idx = (start + static_cast<uint32_t>(f * kFrameHop)) % ring_size;
    for (int j = 0; j < kWinLength; ++j) {
      const float x = (static_cast<float>(ring[idx]) * inv32768) / peak;
      frame_[j] = x * kHannWindow[j];
      if (++idx == ring_size) idx = 0;
    }
    for (int j = kWinLength; j < kFftSize; ++j) frame_[j] = 0.0f;
    realFft512();
    float* row = out + f * kNumMels;
    for (int m = 0; m < kNumMels; ++m) {
      const float* w = kMelWeights + kMelOffset[m];
      const float* p = power_ + kMelStart[m];
      float acc = 0.0f;
      for (int k = 0; k < kMelLength[m]; ++k) acc += p[k] * w[k];
      row[m] = std::log(acc + kLogEps);
    }
  }
}

float windowMaxAbs(const int16_t* ring, uint32_t ring_size, uint32_t start, uint32_t len) {
  int32_t mx = 0;
  uint32_t idx = start % ring_size;
  for (uint32_t i = 0; i < len; ++i) {
    int32_t v = ring[idx];
    if (v < 0) v = -v;
    if (v > mx) mx = v;
    if (++idx == ring_size) idx = 0;
  }
  return static_cast<float>(mx) / 32768.0f;
}

}  // namespace cs
