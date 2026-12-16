// Runs the int8 CoughSense model with TensorFlow Lite Micro (+ esp-nn optimised kernels).
#pragma once

#include <cstddef>
#include <cstdint>

class ModelRunner {
 public:
  // Loads the model and sizes the tensor arena (memory for the model's intermediate
  // results) in two passes: measure what it needs, then allocate just that.
  bool begin();
  int8_t* input();               // 49 x 40 int8 features
  bool invoke(int8_t* out_q);    // runs the model, writes the raw int8 output
  size_t arenaUsed() const { return arena_used_; }
  size_t arenaSize() const { return arena_size_; }
  const char* error() const { return error_; }
  bool ok() const { return ok_; }
  size_t largestBlockAtStart() const { return largest_block_; }

 private:
  bool build(size_t arena_size);
  void destroy();

  uint8_t* arena_ = nullptr;
  size_t arena_size_ = 0;
  size_t arena_used_ = 0;
  const char* error_ = "";
  bool ok_ = false;
  size_t largest_block_ = 0;
};

extern ModelRunner g_model;
