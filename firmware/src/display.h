// Optional 0.96" SSD1306 OLED (128 x 64, I2C). Everything works without it.
#pragma once

#include <Arduino.h>

struct DisplayInfo {
  int count;
  float duration_s;
  float rate_per_min;
  bool refer;
  int refer_n;
  const char* source;      // "phone", "external", "usb", "none"
  bool receiving_audio;
  float level;             // 0..1 input level
  const char* ssid;
};

class OledDisplay {
 public:
  // Looks for an SSD1306 at 0x3C / 0x3D. Returns true if one answered.
  bool probe();
  bool begin();            // probe + initialise; false if no OLED found
  void end();              // blank the screen and stop using it
  bool active() const { return active_; }
  bool found() const { return found_; }
  void show(const DisplayInfo& info);

 private:
  bool active_ = false;
  bool found_ = false;
  bool wire_started_ = false;
  uint8_t addr_ = 0x3C;
};

extern OledDisplay g_display;
