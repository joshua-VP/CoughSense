// The processing pipeline, running in its own FreeRTOS task:
//   audio ring -> every 250 ms take the last 1 s -> running-peak normaliser -> log-mel
//   -> int8 model -> smoothing + debounce counter -> LED / OLED / web page / serial.
// Same steps and numbers as LiveCounter in scripts/inference.py.
#pragma once

#include <Arduino.h>

#include "config.h"
#include "counter.h"

struct EngineSnapshot {
  double duration_s;      // audio received in this session
  int count;
  double rate_per_min;    // valid when duration_s >= 10
  double last_raw;        // latest window score
  double smoothed;        // mean of the last 3 scores
  float level;            // peak of the newest 250 ms (0..1, before normalisation)
  double peak;            // running peak used for normalisation
  float feature_ms;       // average log-mel time per window
  float model_ms;         // average model time per window
  uint32_t windows;
  uint32_t overruns;      // windows skipped because processing fell behind
  uint32_t last_audio_ms; // millis() of the last received audio
  int log_n;              // most recent first
  float log_t[cs::CoughCounter::kMaxLog];
  float log_s[cs::CoughCounter::kMaxLog];
};

class Engine {
 public:
  bool begin();
  void requestReset();                 // new session: count, time and history back to 0
  void resetAndWait();                 // same, but returns once the reset is done
  // True when every complete 1 s window received so far has been processed.
  bool idle() const;
  void snapshot(EngineSnapshot* s);
  // Raw window scores (int8 output + 128) for windows >= since; returns how many were
  // copied (at most `max`), *first = index of the first one.
  int history(uint32_t since, uint32_t* first, uint8_t* out, int max);
  // Runs the golden test vectors through the front end + model (in the engine task).
  bool selfTest(String* report);
  void setVerbose(bool v) { verbose_ = v; }   // print every window on the serial port
  bool verbose() const { return verbose_; }

 private:
  static void taskFn(void* arg);
  void run();
  void processWindow(uint32_t start);
  void doReset();
  void doSelfTest();

  volatile bool reset_req_ = false;
  volatile bool selftest_req_ = false;
  volatile bool verbose_ = false;
  SemaphoreHandle_t lock_ = nullptr;
  SemaphoreHandle_t selftest_done_ = nullptr;
  String selftest_report_;
  bool selftest_ok_ = false;
  uint32_t next_start_ = 0;
  uint32_t windows_ = 0;
  uint32_t overruns_ = 0;
  float level_ = 0.0f;
  double feat_ms_sum_ = 0.0, model_ms_sum_ = 0.0;
  uint8_t hist_[CS_HISTORY] = {};
};

extern Engine g_engine;
