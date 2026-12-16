// CoughSense firmware - on-device cough counter for rural-clinic screening.
//
// Works with just the ESP32 board: the built-in LED blinks once per counted cough.
// Optional extras, chosen on the device's web page (or the serial monitor):
//   - external I2S microphone (INMP441), or this phone's microphone over Wi-Fi,
//     or a WAV file from the laptop over USB (scripts/esp32_feed.py)
//   - 0.96" SSD1306 OLED screen
// Same processing as the Streamlit simulator (scripts/inference.py).
#include <Arduino.h>
#include <WiFi.h>
#include <esp_heap_caps.h>

#include "audio_ring.h"
#include "config.h"
#include "display.h"
#include "engine.h"
#include "generated/model_data.h"
#include "i2s_mic.h"
#include "led.h"
#include "model_runner.h"
#include "serial_link.h"
#include "settings.h"
#include "web.h"

AudioRing g_ring;

namespace {

char ssid[32] = "CoughSense";
bool wifi_ok = false;
bool model_ok = false;
volatile bool mic_changed = false;    // set from the web task, handled in loop()
volatile bool oled_changed = false;
bool usb_override = false;            // 'feed begin': temporarily listen to USB audio
AudioSource active = AudioSource::None;
const char* volatile mic_warning = "";    // fixed texts: swapping a pointer is atomic
const char* volatile oled_warning = "";
uint32_t last_oled_ms = 0, last_probe_ms = 0;

const char* boardName() {
#if CONFIG_IDF_TARGET_ESP32S3
  return "ESP32-S3";
#else
  return "ESP32";
#endif
}

bool receiving(const EngineSnapshot& s) {
  return s.last_audio_ms != 0 && millis() - s.last_audio_ms < 1500;
}

// Decide which audio source to listen to, from the setting and what is connected.
void resolveMic() {
  const MicChoice choice = usb_override ? MicChoice::Usb : g_settings.mic;
  AudioSource want = AudioSource::Phone;
  mic_warning = "";
  switch (choice) {
    case MicChoice::Auto:
      want = (g_i2s_mic.running() || g_i2s_mic.beginAndDetect()) ? AudioSource::External : AudioSource::Phone;
      break;
    case MicChoice::External:
      if (g_i2s_mic.running() || g_i2s_mic.beginAndDetect()) {
        want = AudioSource::External;
      } else {
        want = AudioSource::Phone;
        mic_warning = "External microphone chosen, but there is no signal on its pins - using the phone "
                      "microphone instead. Check the INMP441 wiring (SCK, WS, SD, L/R to GND, 3V3).";
      }
      break;
    case MicChoice::Phone: want = AudioSource::Phone; break;
    case MicChoice::Usb: want = AudioSource::Usb; break;
  }
  if (want == AudioSource::Phone && !wifi_ok) {   // no Wi-Fi page on this board -> no phone mic
    want = AudioSource::None;
    mic_warning = choice == MicChoice::Phone
                      ? "Phone mic chosen, but the Wi-Fi page is off on this board (not enough RAM)."
                      : "No microphone: the external mic gives no signal and the phone page is off on this "
                        "board. Connect an INMP441, or stream a file with scripts/esp32_feed.py.";
    linkPrintf("# %s\n", mic_warning);
  }
  if (want != AudioSource::External) g_i2s_mic.end();
  if (want != active) {
    active = want;
    g_ring.setSource(want);
    g_engine.resetAndWait();
    linkPrintf("# audio source: %s (mic setting: %s, external mic: %s)\n", sourceName(want),
               micChoiceName(choice), extMicStatusName(g_i2s_mic.status()));
  }
}

void resolveOled() {
  oled_warning = "";
  switch (g_settings.oled) {
    case OledChoice::Off: g_display.end(); break;
    case OledChoice::Auto: g_display.begin(); break;
    case OledChoice::On:
      if (!g_display.begin())
        oled_warning = "OLED chosen, but none was found on I2C - check SDA/SCL/3V3/GND.";
      break;
  }
  last_probe_ms = millis();
}

void newSession() {
  g_engine.resetAndWait();
  linkWrite("# new session\n");
}

void printStatus() {
  EngineSnapshot s;
  g_engine.snapshot(&s);
  linkPrintf("STATUS count=%d time=%.1fs rate=%.1f/min refer=%s (limit %d) source=%s receiving=%s\n",
             s.count, s.duration_s, s.rate_per_min, s.count >= g_settings.refer_n ? "YES" : "no",
             g_settings.refer_n, sourceName(active), receiving(s) ? "yes" : "no");
  linkPrintf("  settings: mic=%s oled=%s threshold=%.2f debounce=%.2fs refer=%d\n",
             micChoiceName(g_settings.mic), oledChoiceName(g_settings.oled), g_settings.threshold,
             g_settings.debounce_s, g_settings.refer_n);
  linkPrintf("  hardware: external mic=%s, oled=%s, wifi=%s (%s, %d client(s)), page=%s://192.168.4.1\n",
             extMicStatusName(g_i2s_mic.status()), g_display.active() ? "in use" : g_display.found() ? "found, off" : "not found",
             wifi_ok ? "on" : "off", ssid, wifi_ok ? webClients() : 0, webHttps() ? "https" : "http");
  linkPrintf("  model: %u bytes, arena %u of %u bytes, %.1f ms features + %.1f ms model per window, "
             "%u windows, %u skipped, free RAM %u bytes\n",
             static_cast<unsigned>(g_model_data_len), static_cast<unsigned>(g_model.arenaUsed()),
             static_cast<unsigned>(g_model.arenaSize()), s.feature_ms, s.model_ms,
             static_cast<unsigned>(s.windows), static_cast<unsigned>(s.overruns),
             static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)));
  for (int i = s.log_n - 1; i >= 0; --i) linkPrintf("  cough at %.2f s (score %.2f)\n", s.log_t[i], s.log_s[i]);
}

void runSelfTest() {
  String report;
  const bool ok = g_engine.selfTest(&report);
  linkPrintf("SELFTEST %s - golden test vectors (C++ features + model vs Python):\n", ok ? "PASS" : "FAIL");
  linkWrite(report.c_str());
}

void printHelp() {
  linkWrite(
      "CoughSense commands:\n"
      "  status                 count, settings, hardware, timing\n"
      "  reset                  start a new session\n"
      "  set mic auto|external|phone|usb\n"
      "  set oled auto|on|off\n"
      "  set threshold 0.80     set debounce 0.4     set refer 6\n"
      "  factory                all settings back to Auto / defaults\n"
      "  selftest               check features + model against Python's golden vectors\n"
      "  verbose on|off         print every window's score\n"
      "  feed begin|end         used by scripts/esp32_feed.py (laptop audio over USB)\n");
}

void buttonPoll() {
  static bool was_down = false;
  static uint32_t down_since = 0;
  static bool long_done = false;
  const bool down = digitalRead(CS_BUTTON_PIN) == LOW;
  const uint32_t now = millis();
  if (down && !was_down) {
    down_since = now;
    long_done = false;
  }
  if (down && !long_done && now - down_since > 3000) {
    long_done = true;
    g_settings.resetToDefaults();
    linkWrite("# BOOT held 3 s: settings reset to Auto / defaults\n");
    g_led.acknowledge();
    mic_changed = true;
    oled_changed = true;
  }
  if (!down && was_down && !long_done && now - down_since > 40) newSession();
  was_down = down;
}

}  // namespace

// ------------------------------------------------------------ called by other modules
void handleUsbAudio(const int16_t* samples, size_t n) { g_ring.push(AudioSource::Usb, samples, n); }

void devicePhoneAudio(const int16_t* samples, size_t n) { g_ring.push(AudioSource::Phone, samples, n); }

void deviceNewSession() { g_engine.requestReset(); }

bool deviceSet(const String& key, const String& value, String* error) {
  if (!g_settings.set(key, value, error)) return false;
  g_settings.save();
  if (key == "mic") mic_changed = true;
  if (key == "oled") oled_changed = true;
  return true;
}

void handleCommand(const String& raw) {
  String line = raw;
  line.trim();
  String cmd = line, arg;
  const int sp = line.indexOf(' ');
  if (sp > 0) {
    cmd = line.substring(0, sp);
    arg = line.substring(sp + 1);
    arg.trim();
  }
  cmd.toLowerCase();
  if (cmd == "help" || cmd == "?") {
    printHelp();
  } else if (cmd == "status") {
    printStatus();
  } else if (cmd == "reset") {
    newSession();
  } else if (cmd == "selftest") {
    runSelfTest();
  } else if (cmd == "mem") {   // RAM map: every free block, per memory region
    heap_caps_print_heap_info(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
  } else if (cmd == "factory") {
    g_settings.resetToDefaults();
    mic_changed = true;
    oled_changed = true;
    linkWrite("OK settings reset\n");
  } else if (cmd == "verbose") {
    g_engine.setVerbose(arg == "on" || arg == "1");
    linkPrintf("OK verbose %s\n", g_engine.verbose() ? "on" : "off");
  } else if (cmd == "set") {
    const int sp2 = arg.indexOf(' ');
    String error;
    if (sp2 < 0) {
      linkWrite("ERR usage: set <mic|oled|threshold|debounce|refer> <value>\n");
    } else if (deviceSet(arg.substring(0, sp2), arg.substring(sp2 + 1), &error)) {
      linkPrintf("OK %s\n", arg.c_str());
    } else {
      linkPrintf("ERR %s\n", error.c_str());
    }
  } else if (cmd == "feed") {
    if (arg == "begin") {
      usb_override = true;
      resolveMic();
      g_engine.resetAndWait();
      g_engine.setVerbose(true);
      linkWrite("FEED READY\n");
    } else if (arg == "end") {
      for (int i = 0; i < 3000 && !g_engine.idle(); ++i) delay(1);   // finish queued windows
      EngineSnapshot s;
      g_engine.snapshot(&s);
      g_engine.setVerbose(false);
      linkPrintf("FEED DONE count=%d windows=%u seconds=%.2f feature_ms=%.2f model_ms=%.2f skipped=%u\n",
                 s.count, static_cast<unsigned>(s.windows), s.duration_s, s.feature_ms, s.model_ms,
                 static_cast<unsigned>(s.overruns));
      usb_override = false;
      mic_changed = true;
    }
  } else {
    linkPrintf("ERR unknown command '%s' - type help\n", cmd.c_str());
  }
}

size_t deviceStatusJson(char* buf, size_t cap, uint32_t since) {
  static EngineSnapshot s;   // only the web task calls this
  static uint8_t hist[CS_HISTORY];
  g_engine.snapshot(&s);
  uint32_t first = 0;
  const int nh = g_engine.history(since, &first, hist, CS_HISTORY);
  const char* warn = mic_warning[0] ? mic_warning : oled_warning;
  size_t n = snprintf(
      buf, cap,
      "{\"v\":\"%s\",\"board\":\"%s\",\"t\":%.2f,\"n\":%d,\"rate\":%.2f,\"refer\":%s,\"referN\":%d,"
      "\"thr\":%.2f,\"deb\":%.2f,\"mic\":\"%s\",\"src\":\"%s\",\"ext\":\"%s\",\"rx\":%s,\"lvl\":%.3f,"
      "\"oled\":\"%s\",\"oledFound\":%s,\"oledOn\":%s,\"https\":%s,\"fms\":%.2f,\"mms\":%.2f,"
      "\"arena\":%u,\"heap\":%u,\"model\":%.1f,\"win\":%u,\"over\":%u,\"clients\":%d,\"warn\":\"%s\","
      "\"w0\":%u,\"w\":[",
      CS_FIRMWARE_VERSION, boardName(), s.duration_s, s.count, s.rate_per_min,
      s.count >= g_settings.refer_n ? "true" : "false", g_settings.refer_n, g_settings.threshold,
      g_settings.debounce_s, micChoiceName(usb_override ? MicChoice::Usb : g_settings.mic),
      sourceName(active), extMicStatusName(g_i2s_mic.status()), receiving(s) ? "true" : "false", s.level,
      oledChoiceName(g_settings.oled), g_display.found() ? "true" : "false",
      g_display.active() ? "true" : "false", webHttps() ? "true" : "false", s.feature_ms, s.model_ms,
      static_cast<unsigned>(g_model.arenaUsed()), static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)),
      g_model_data_len / 1024.0, static_cast<unsigned>(s.windows), static_cast<unsigned>(s.overruns),
      webClients(), warn, static_cast<unsigned>(first));
  for (int i = 0; i < nh && n + 8 < cap; ++i) n += snprintf(buf + n, cap - n, i ? ",%u" : "%u", hist[i]);
  if (n + 8 < cap) n += snprintf(buf + n, cap - n, "],\"c\":[");
  for (int i = 0; i < s.log_n && n + 24 < cap; ++i)
    n += snprintf(buf + n, cap - n, i ? ",[%.2f,%.3f]" : "[%.2f,%.3f]", s.log_t[i], s.log_s[i]);
  if (n + 3 < cap) n += snprintf(buf + n, cap - n, "]}");
  return n < cap ? n : cap - 1;
}

// ------------------------------------------------------------ Arduino entry points
void setup() {
  // The model's tensor arena needs the largest single block of RAM (~95 KB), so it is
  // reserved first, while the RAM is still in one piece (the classic ESP32's RAM is
  // split into several regions). Everything else is allocated after it.
  const uint32_t caps = MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT;
  const size_t free_at_start = heap_caps_get_free_size(caps);
  model_ok = g_model.begin();
  g_ring.begin();                 // second-largest block (40 KB), also before anything else

  linkBegin();
  pinMode(CS_BUTTON_PIN, INPUT_PULLUP);
  g_settings.load();
  g_led.begin();
  delay(300);
  linkPrintf("\n# CoughSense firmware %s on %s\n", CS_FIRMWARE_VERSION, boardName());
  linkPrintf("# RAM at start: %u bytes free, largest block %u bytes\n", static_cast<unsigned>(free_at_start),
             static_cast<unsigned>(g_model.largestBlockAtStart()));
  if (model_ok) {
    linkPrintf("# model loaded: %u bytes, tensor arena %u bytes\n", static_cast<unsigned>(g_model_data_len),
               static_cast<unsigned>(g_model.arenaUsed()));
  } else {
    linkPrintf("# MODEL ERROR: %s (arena tried: %u bytes)\n", g_model.error(),
               static_cast<unsigned>(g_model.arenaSize()));
  }
  if (!g_ring.ok()) {
    linkPrintf("# ERROR: not enough RAM for the audio buffer (%u bytes)\n",
               static_cast<unsigned>(CS_RING_SAMPLES * sizeof(int16_t)));
  }
  if (!g_engine.begin()) linkWrite("# ERROR: could not start the processing task\n");
  linkPrintf("# RAM after model + audio buffer: %u bytes free, largest block %u bytes\n",
             static_cast<unsigned>(heap_caps_get_free_size(caps)),
             static_cast<unsigned>(heap_caps_get_largest_free_block(caps)));
  runSelfTest();

#if CS_WIFI_ENABLED
  // Wi-Fi hotspot + phone page only if there is RAM for it (not on a classic ESP32
  // without PSRAM). Without it: LED, serial, external mic, OLED, laptop USB all work.
  const uint32_t id = static_cast<uint32_t>(ESP.getEfuseMac() >> 24);
  snprintf(ssid, sizeof ssid, "CoughSense-%04X", static_cast<unsigned>(id & 0xFFFF));
  const size_t free_now = heap_caps_get_free_size(caps);
  if (free_now < CS_WIFI_MIN_FREE) {
    linkPrintf("# Wi-Fi page OFF: %u KB RAM free after the model, the phone page needs about %u KB.\n"
               "#   LED, serial, external mic, OLED and laptop USB (esp32_feed.py) all work.\n"
               "#   Phone-mic mode needs a board with more RAM (ESP32-S3).\n",
               static_cast<unsigned>(free_now / 1024), static_cast<unsigned>(CS_WIFI_MIN_FREE / 1024));
  } else {
    wifi_ok = webBegin(ssid, CS_AP_PASSWORD);
    if (wifi_ok) {
      linkPrintf("# Wi-Fi hotspot '%s' (password '%s') -> open %s://192.168.4.1 on the phone\n", ssid,
                 CS_AP_PASSWORD, webHttps() ? "https" : "http");
    } else {
      linkWrite("# Wi-Fi / web page could not start - LED and serial still work\n");
    }
  }
#endif

  resolveMic();
  resolveOled();
  linkPrintf("# free RAM after start-up: %u bytes. Type 'help' for commands.\n",
             static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT)));
}

void loop() {
  linkPoll();
  buttonPoll();
  if (mic_changed) {
    mic_changed = false;
    resolveMic();
  }
  if (oled_changed) {
    oled_changed = false;
    resolveOled();
  }

  EngineSnapshot s;
  static uint32_t last_snap = 0;
  const uint32_t now = millis();
  if (now - last_snap >= 100) {
    last_snap = now;
    g_engine.snapshot(&s);
    const bool rx = receiving(s);
    g_led.setMode(s.count >= g_settings.refer_n ? LedMode::Refer : rx ? LedMode::Listening : LedMode::Waiting);

    // OLED: refresh 4x per second; if wanted but missing, look for it every 5 s (hot-plug).
    if (g_display.active() && now - last_oled_ms >= 250) {
      last_oled_ms = now;
      DisplayInfo d{s.count, static_cast<float>(s.duration_s), static_cast<float>(s.rate_per_min),
                    s.count >= g_settings.refer_n, g_settings.refer_n, sourceName(active), rx, s.level, ssid};
      g_display.show(d);
    } else if (!g_display.active() && g_settings.oled != OledChoice::Off && now - last_probe_ms > 5000) {
      resolveOled();
    }
  }
  delay(1);
}
