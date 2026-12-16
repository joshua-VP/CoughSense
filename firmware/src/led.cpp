#include "led.h"

#include "config.h"

StatusLed g_led;

void StatusLed::begin() {
#if !CS_LED_IS_RGB
  pinMode(CS_LED_PIN, OUTPUT);
#endif
  write(false, 0, 0, 0);
  for (int i = 0; i < 3; ++i) {   // power-on: 3 quick blinks so you can see the LED works
    write(true, 0, 40, 40);
    delay(120);
    write(false, 0, 0, 0);
    delay(120);
  }
  xTaskCreatePinnedToCore(taskFn, "led", 3072, this, 2, nullptr, 0);
}

void StatusLed::write(bool on, uint8_t r, uint8_t g, uint8_t b) {
#if CS_LED_IS_RGB
  const uint32_t rgb = on ? (uint32_t(r) << 16 | uint32_t(g) << 8 | b) : 0;
  if (rgb == rgb_ && on == on_) return;   // RMT write only on change
  rgbLedWrite(CS_LED_PIN, on ? r : 0, on ? g : 0, on ? b : 0);
  rgb_ = rgb;
#else
  (void)r; (void)g; (void)b;
  if (on == on_) return;
  digitalWrite(CS_LED_PIN, (on ^ (CS_LED_ACTIVE_LOW != 0)) ? HIGH : LOW);
#endif
  on_ = on;
}

void StatusLed::tick() {
  const uint32_t now = millis();
  if (static_cast<int32_t>(ack_until_ - now) > 0) {        // acknowledge a button action
    write((now / 100) % 2 == 0, 0, 40, 40);
    return;
  }
  if (static_cast<int32_t>(cough_until_ - now) > 0) {      // a cough was just counted
    write((now - cough_start_) % 200 < 100, 0, 90, 0);    // 3 quick blinks
    return;
  }
  switch (mode_) {
    case LedMode::Listening: {
      const uint32_t p = now % 2000;
      write(p < 40, 0, 0, 25);
      break;
    }
    case LedMode::Waiting: {
      const uint32_t p = now % 2000;
      write(p < 40 || (p >= 160 && p < 200), 25, 12, 0);
      break;
    }
    case LedMode::Refer: {
      const uint32_t p = now % 3000;
      write(p < 1000 && (p % 200) < 100, 90, 0, 0);
      break;
    }
  }
}

void StatusLed::taskFn(void* arg) {
  auto* self = static_cast<StatusLed*>(arg);
  for (;;) {
    self->tick();
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}
