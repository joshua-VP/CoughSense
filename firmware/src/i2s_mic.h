// Optional external I2S MEMS microphone (INMP441). Everything works without it.
#pragma once

#include <Arduino.h>

enum class ExtMicStatus : uint8_t { NotChecked, Ok, NoSignal };

class I2sMic {
 public:
  // Starts the I2S bus and reads for ~0.4 s to see if a microphone answers.
  // Returns true if a real signal was found. The task keeps running if it was.
  bool beginAndDetect();
  void end();
  bool running() const { return running_; }
  ExtMicStatus status() const { return status_; }
  // While running: true if the last second had a real signal.
  bool signalOk() const { return running_ && (millis() - last_signal_ms_) < 2000; }

 private:
  static void taskFn(void* arg);
  bool readBlock(int16_t* out, size_t* n, bool* signal);

  volatile bool running_ = false;
  volatile bool stop_ = false;
  volatile ExtMicStatus status_ = ExtMicStatus::NotChecked;
  volatile uint32_t last_signal_ms_ = 0;
  TaskHandle_t task_ = nullptr;
};

const char* extMicStatusName(ExtMicStatus s);

extern I2sMic g_i2s_mic;
