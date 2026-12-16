#include "model_runner.h"

#include <Arduino.h>
#include <esp_heap_caps.h>

#include <new>

#include "generated/model_data.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/micro/schema/schema_generated.h"
#include "tensorflow/lite/micro/system_setup.h"

ModelRunner g_model;

namespace {
// The 11 operator types in models/coughsense_int8.tflite
using Resolver = tflite::MicroMutableOpResolver<11>;
alignas(Resolver) uint8_t resolver_buf[sizeof(Resolver)];
alignas(tflite::MicroInterpreter) uint8_t interp_buf[sizeof(tflite::MicroInterpreter)];
Resolver* resolver = nullptr;
tflite::MicroInterpreter* interp = nullptr;
const tflite::Model* model = nullptr;
constexpr uint32_t kArenaCaps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
}  // namespace

void ModelRunner::destroy() {
  if (interp) {
    interp->~MicroInterpreter();
    interp = nullptr;
  }
  if (arena_) {
    heap_caps_free(arena_);
    arena_ = nullptr;
  }
  arena_size_ = 0;
}

bool ModelRunner::build(size_t arena_size) {
  destroy();
  ok_ = false;
  arena_ = static_cast<uint8_t*>(heap_caps_aligned_alloc(16, arena_size, kArenaCaps));
  if (!arena_) {
    error_ = "not enough RAM for the tensor arena";
    return false;
  }
  arena_size_ = arena_size;
  interp = new (interp_buf) tflite::MicroInterpreter(model, *resolver, arena_, arena_size);
  if (interp->AllocateTensors() != kTfLiteOk) {
    error_ = "AllocateTensors failed (arena too small?)";
    return false;
  }
  arena_used_ = interp->arena_used_bytes();
  const TfLiteTensor* in = interp->input(0);
  const TfLiteTensor* out = interp->output(0);
  if (in->type != kTfLiteInt8 || in->bytes != 49 * 40 || out->type != kTfLiteInt8) {
    error_ = "unexpected model input/output (expected int8 1x49x40 -> int8)";
    return false;
  }
  ok_ = true;
  return true;
}

bool ModelRunner::begin() {
  tflite::InitializeTarget();
  model = tflite::GetModel(g_model_data);
  if (model->version() != TFLITE_SCHEMA_VERSION) {
    error_ = "model schema version mismatch";
    return false;
  }
  resolver = new (resolver_buf) Resolver();
  resolver->AddSub();
  resolver->AddMul();
  resolver->AddShape();
  resolver->AddStridedSlice();
  resolver->AddPack();
  resolver->AddReshape();
  resolver->AddConv2D();
  resolver->AddDepthwiseConv2D();
  resolver->AddMean();
  resolver->AddFullyConnected();
  resolver->AddLogistic();

  // Pass 1: as much as we can spare (max 192 KB), to measure what the model needs.
  largest_block_ = heap_caps_get_largest_free_block(kArenaCaps);
  size_t probe = largest_block_ > 8192 ? largest_block_ - 2048 : largest_block_;
  if (probe > 192 * 1024) probe = 192 * 1024;
  if (!build(probe)) return false;
  // Pass 2: exactly what is needed (+ alignment margin), so the rest stays free.
  const size_t need = ((arena_used_ + 16 + 1024) + 15) & ~size_t(15);
  if (need < probe && !build(need)) {
    if (!build(probe)) return false;   // fall back to the big arena
  }
  error_ = "";
  return true;
}

// Both return nothing / false if the model could not be loaded, so the rest of the
// firmware (LED, serial, web page) keeps working and reports the error.
int8_t* ModelRunner::input() { return ok_ ? interp->input(0)->data.int8 : nullptr; }

bool ModelRunner::invoke(int8_t* out_q) {
  if (!ok_ || interp->Invoke() != kTfLiteOk) {
    error_ = "Invoke failed";
    return false;
  }
  *out_q = interp->output(0)->data.int8[0];
  return true;
}
