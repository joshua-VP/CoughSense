// User settings, saved in the ESP32's flash (NVS) so they survive a restart.
// Changed from the web page, the serial monitor, or reset with a 3 s BOOT-button press.
#pragma once

#include <Arduino.h>

enum class MicChoice : uint8_t { Auto = 0, External = 1, Phone = 2, Usb = 3 };
enum class OledChoice : uint8_t { Auto = 0, On = 1, Off = 2 };

struct Settings {
  MicChoice mic = MicChoice::Auto;     // Auto: external mic if it gives a signal, else phone
  OledChoice oled = OledChoice::Auto;  // Auto: use the OLED if one is found on I2C
  float threshold = 0.80f;             // count when the smoothed score crosses this
  float debounce_s = 0.40f;            // ignore new crossings for this long after a count
  int refer_n = 6;                     // "Refer for check-up" when coughs >= this

  void load();
  void save() const;
  void resetToDefaults();
  bool set(const String& key, const String& value, String* error);   // "mic", "phone" ...
};

const char* micChoiceName(MicChoice m);
const char* oledChoiceName(OledChoice o);

extern Settings g_settings;
