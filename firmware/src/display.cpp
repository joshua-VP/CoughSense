#include "display.h"

#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <Wire.h>

#include "config.h"

OledDisplay g_display;

namespace {
Adafruit_SSD1306 oled(128, 64, &Wire, -1);

void mmss(char* out, size_t n, float s) {
  const int t = static_cast<int>(s);
  snprintf(out, n, "%d:%02d", t / 60, t % 60);
}
}  // namespace

bool OledDisplay::probe() {
  if (!wire_started_) {
    Wire.begin(CS_OLED_SDA, CS_OLED_SCL);
    Wire.setClock(400000);
    Wire.setTimeOut(20);
    wire_started_ = true;
  }
  for (uint8_t a : {0x3C, 0x3D}) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      addr_ = a;
      found_ = true;
      return true;
    }
  }
  found_ = false;
  return false;
}

bool OledDisplay::begin() {
  if (active_) return true;
  if (!probe()) return false;
  if (!oled.begin(SSD1306_SWITCHCAPVCC, addr_)) {
    found_ = false;
    return false;
  }
  active_ = true;
  oled.clearDisplay();
  oled.setTextColor(SSD1306_WHITE);
  oled.setTextSize(1);
  oled.setCursor(0, 0);
  oled.println("CoughSense");
  oled.println("starting...");
  oled.display();
  return true;
}

void OledDisplay::end() {
  if (!active_) return;
  oled.clearDisplay();
  oled.display();
  oled.ssd1306_command(SSD1306_DISPLAYOFF);
  active_ = false;
}

void OledDisplay::show(const DisplayInfo& d) {
  if (!active_) return;
  char buf[32];
  oled.clearDisplay();
  oled.setTextSize(1);
  oled.setCursor(0, 0);
  oled.print("CoughSense");
  mmss(buf, sizeof buf, d.duration_s);
  oled.setCursor(128 - 6 * strlen(buf), 0);
  oled.print(buf);

  // big cough count
  oled.setTextSize(3);
  oled.setCursor(0, 12);
  oled.print(d.count);
  oled.setTextSize(1);
  oled.setCursor(64, 14);
  oled.print(d.count == 1 ? "cough" : "coughs");
  oled.setCursor(64, 26);
  if (d.duration_s >= 10.0f) {
    snprintf(buf, sizeof buf, "%.1f/min", d.rate_per_min);
    oled.print(buf);
  } else {
    oled.print("-- /min");
  }

  // source + input level bar
  oled.setCursor(0, 40);
  oled.print("mic:");
  oled.print(d.source);
  if (!d.receiving_audio) oled.print(" (wait)");
  const int bar = static_cast<int>(constrain(d.level, 0.0f, 1.0f) * 40);
  oled.drawRect(86, 40, 42, 7, SSD1306_WHITE);
  oled.fillRect(87, 41, bar, 5, SSD1306_WHITE);

  // referral flag
  if (d.refer) {
    oled.fillRect(0, 52, 128, 12, SSD1306_WHITE);
    oled.setTextColor(SSD1306_BLACK);
    oled.setCursor(4, 54);
    oled.print("REFER FOR CHECK-UP");
    oled.setTextColor(SSD1306_WHITE);
  } else {
    oled.setCursor(0, 54);
    oled.print("clear ");            // 21 characters fit on a line
    oled.print(d.ssid);
  }
  oled.display();
}
