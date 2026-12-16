// Log-mel front end: C++ port of scripts/features.py (and the normaliser of LiveCounter).
// Portable C++ (no Arduino code) so the same file is tested on the PC against Python.
#pragma once

#include <cstdint>

#include "generated/frontend_tables.h"

namespace cs {

class LogMelFrontend {
 public:
  LogMelFrontend();

  // Computes the 49 x 40 log-mel features of one 1 s window.
  // The window is kClipSamples int16 samples read from a ring buffer:
  // ring[(start + i) % ring_size] for i = 0 .. 15999.
  // Each sample is scaled like Python: (s / 32768) / peak.
  void compute(const int16_t* ring, uint32_t ring_size, uint32_t start, float peak,
               float* out /* kNumFrames * kNumMels */);

 private:
  void realFft512();   // in: frame_[512] real samples; out: power_[257] = |X[k]|^2

  float frame_[kFftSize];
  float re_[kFftSize / 2];
  float im_[kFftSize / 2];
  float power_[kNumBins];
  float cos_[kFftSize / 2];   // twiddles e^{-2 pi i k / 512}, k = 0..255
  float sin_[kFftSize / 2];
  uint16_t bitrev_[kFftSize / 2];
};

// Largest |sample| / 32768 of a window in the ring buffer.
float windowMaxAbs(const int16_t* ring, uint32_t ring_size, uint32_t start, uint32_t len);

}  // namespace cs
