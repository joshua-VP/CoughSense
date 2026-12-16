// CoughSense firmware - pins and settings in one place.
// Change a pin here if your wiring differs (or pass -D... in platformio.ini build_flags).
#pragma once

#include <Arduino.h>

#define CS_FIRMWARE_VERSION "1.0.0"

// ---------------------------------------------------------------- built-in LED
// The LED is always used: it blinks once for every counted cough.
// ESP32-S3 DevKitC: RGB LED (WS2812) on GPIO 48 (GPIO 38 on board revision 1.1).
// Classic ESP32 DevKit: blue LED on GPIO 2 (some boards have no user LED - then wire
// an LED + 220 ohm resistor from GPIO 2 to GND).
#ifndef CS_LED_PIN
#if defined(RGB_BUILTIN)
#define CS_LED_PIN RGB_BUILTIN
#define CS_LED_IS_RGB 1
#elif defined(LED_BUILTIN)
#define CS_LED_PIN LED_BUILTIN
#else
#define CS_LED_PIN 2
#endif
#endif
#ifndef CS_LED_IS_RGB
#define CS_LED_IS_RGB 0
#endif
#ifndef CS_LED_ACTIVE_LOW      // set to 1 if your plain LED lights when the pin is LOW
#define CS_LED_ACTIVE_LOW 0
#endif

// ---------------------------------------------------------------- BOOT button
// Short press: start a new session (count back to 0). Hold 3 s: reset settings to Auto.
#ifndef CS_BUTTON_PIN
#define CS_BUTTON_PIN 0
#endif

// ---------------------------------------------------------------- optional OLED
// 0.96" SSD1306 128x64 on I2C (address 0x3C or 0x3D). VCC -> 3V3, GND -> GND.
#ifndef CS_OLED_SDA
#if CONFIG_IDF_TARGET_ESP32S3
#define CS_OLED_SDA 8
#define CS_OLED_SCL 9
#else
#define CS_OLED_SDA 21
#define CS_OLED_SCL 22
#endif
#endif

// ---------------------------------------------------------------- optional I2S mic
// INMP441: VDD -> 3V3, GND -> GND, L/R -> GND (left channel), SCK/WS/SD as below.
#ifndef CS_I2S_SCK
#if CONFIG_IDF_TARGET_ESP32S3
#define CS_I2S_SCK 4
#define CS_I2S_WS 5
#define CS_I2S_SD 6
#else
#define CS_I2S_SCK 26
#define CS_I2S_WS 25
#define CS_I2S_SD 33
#endif
#endif
// INMP441 sends 24-bit samples in 32-bit slots. Shifting right by 14 keeps the top
// 18 bits = 4x (12 dB) more level than a plain 16-bit conversion. The running-peak
// normaliser makes the exact gain unimportant, except near silence.
#ifndef CS_I2S_SHIFT
#define CS_I2S_SHIFT 14
#endif

// ---------------------------------------------------------------- Wi-Fi hotspot
// The ESP32 makes its own Wi-Fi network (no router, no internet needed).
// Name: CoughSense-XXXX (last 4 hex digits of the chip ID). Page: https://192.168.4.1
#ifndef CS_AP_PASSWORD
#define CS_AP_PASSWORD "coughsense"   // at least 8 characters (WPA2)
#endif
#ifndef CS_WIFI_ENABLED
#define CS_WIFI_ENABLED 1
#endif

// ---------------------------------------------------------------- USB serial
#ifndef CS_SERIAL_BAUD
#define CS_SERIAL_BAUD 921600
#endif

// ---------------------------------------------------------------- audio + model
#define CS_RING_SAMPLES 20000          // 1.25 s of 16 kHz audio (1 s window + 0.25 s slack)
// The phone page (Wi-Fi + https) needs about this much free RAM; on a classic ESP32
// without PSRAM the model + audio buffer leave less, so the page stays off there.
#define CS_WIFI_MIN_FREE 110000
#define CS_HISTORY 240                 // last 60 s of window scores for the web chart
