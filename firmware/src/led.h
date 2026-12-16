// Built-in LED feedback - works with nothing else connected.
//   cough counted     3 quick blinks (100 ms on / 100 ms off) (RGB: green)
//   listening         short flash every 2 s (RGB: dim blue)
//   waiting for audio double flash every 2 s (RGB: dim amber)
//   refer for check   rapid blinking for 1 s every 3 s (RGB: red), coughs still blink
#pragma once

#include <Arduino.h>

enum class LedMode : uint8_t { Waiting, Listening, Refer };

class StatusLed {
 public:
  void setMode(LedMode m) { mode_ = m; }
  void begin();                                      // also blinks 3 times (power-on check)
  void cough() {
    cough_start_ = millis();
    cough_until_ = cough_start_ + 600;   // 3 quick blinks
  }
  void acknowledge() { ack_until_ = millis() + 600; } // quick blinking, e.g. settings reset

 private:
  static void taskFn(void* arg);
  void tick();
  void write(bool on, uint8_t r, uint8_t g, uint8_t b);

  volatile LedMode mode_ = LedMode::Waiting;
  volatile uint32_t cough_until_ = 0;
  volatile uint32_t cough_start_ = 0;
  volatile uint32_t ack_until_ = 0;
  bool on_ = false;
  uint32_t rgb_ = 0;
};

extern StatusLed g_led;
