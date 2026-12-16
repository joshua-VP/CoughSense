#include "settings.h"

#include <Preferences.h>

Settings g_settings;

namespace {
constexpr const char* kNamespace = "coughsense";
}

const char* micChoiceName(MicChoice m) {
  switch (m) {
    case MicChoice::External: return "external";
    case MicChoice::Phone: return "phone";
    case MicChoice::Usb: return "usb";
    default: return "auto";
  }
}

const char* oledChoiceName(OledChoice o) {
  switch (o) {
    case OledChoice::On: return "on";
    case OledChoice::Off: return "off";
    default: return "auto";
  }
}

void Settings::load() {
  Preferences p;
  if (!p.begin(kNamespace, false)) return;   // read-write: creates the (empty) store on first boot
  mic = static_cast<MicChoice>(p.getUChar("mic", 0) & 3);
  oled = static_cast<OledChoice>(p.getUChar("oled", 0) % 3);
  if (p.isKey("thr")) threshold = constrain(p.getFloat("thr", 0.80f), 0.05f, 0.99f);
  if (p.isKey("deb")) debounce_s = constrain(p.getFloat("deb", 0.40f), 0.0f, 2.0f);
  refer_n = constrain(p.getInt("refer", 6), 1, 999);
  p.end();
}

void Settings::save() const {
  Preferences p;
  if (!p.begin(kNamespace, false)) return;
  p.putUChar("mic", static_cast<uint8_t>(mic));
  p.putUChar("oled", static_cast<uint8_t>(oled));
  p.putFloat("thr", threshold);
  p.putFloat("deb", debounce_s);
  p.putInt("refer", refer_n);
  p.end();
}

void Settings::resetToDefaults() {
  *this = Settings();
  Preferences p;
  if (p.begin(kNamespace, false)) {
    p.clear();
    p.end();
  }
}

bool Settings::set(const String& key, const String& value, String* error) {
  String v = value;
  v.trim();
  v.toLowerCase();
  if (key == "mic") {
    if (v == "auto") mic = MicChoice::Auto;
    else if (v == "external" || v == "ext" || v == "i2s") mic = MicChoice::External;
    else if (v == "phone") mic = MicChoice::Phone;
    else if (v == "usb" || v == "laptop") mic = MicChoice::Usb;
    else { *error = "mic must be auto, external, phone or usb"; return false; }
  } else if (key == "oled") {
    if (v == "auto") oled = OledChoice::Auto;
    else if (v == "on") oled = OledChoice::On;
    else if (v == "off") oled = OledChoice::Off;
    else { *error = "oled must be auto, on or off"; return false; }
  } else if (key == "threshold" || key == "thr") {
    const float f = v.toFloat();
    if (f < 0.05f || f > 0.99f) { *error = "threshold must be 0.05 - 0.99"; return false; }
    threshold = f;
  } else if (key == "debounce" || key == "deb") {
    const float f = v.toFloat();
    if (f < 0.0f || f > 2.0f || (f == 0.0f && v[0] != '0')) {
      *error = "debounce must be 0 - 2 seconds";
      return false;
    }
    debounce_s = f;
  } else if (key == "refer") {
    const int n = v.toInt();
    if (n < 1 || n > 999) { *error = "refer must be 1 - 999"; return false; }
    refer_n = n;
  } else {
    *error = "unknown setting '" + key + "'";
    return false;
  }
  return true;
}
