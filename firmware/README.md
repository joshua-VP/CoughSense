# CoughSense firmware (ESP32 / ESP32-S3)

The same cough counter as the Streamlit simulator, running **on the microcontroller**:

```
audio (16 kHz) -> 1 s window every 250 ms -> running-peak normaliser -> log-mel 49x40
-> int8 CNN (TensorFlow Lite Micro + esp-nn) -> mean of last 3 scores -> count on crossing 0.80
-> 0.4 s debounce -> LED blink (+ OLED, + web page)
```

It works with **just the ESP32 board**. The built-in LED blinks once for every counted cough.
Everything else is optional and chosen on the device's own web page:

| Part | Needed? | Choice on the page |
|---|---|---|
| ESP32-S3 or classic ESP32 board | yes | – |
| Built-in LED | always used | (not switchable) |
| Microphone | one of: | **Auto** / **External** (INMP441) / **Phone** (over Wi-Fi) / **Laptop USB** (file) |
| 0.96" SSD1306 OLED | optional | **Auto** / **On** / **Off** |

**Auto** checks what is connected at power-on. It uses the external mic if it gives a
signal (otherwise the phone mic), and the OLED if one answers on I2C. If you pick a
part that is not connected, the page shows a warning and the device keeps counting.
Choices are saved in flash and kept after a restart.

## 1. Build and upload

Needs PlatformIO (installed in `%USERPROFILE%\.platformio\penv`). Run from **PowerShell**
(not Git Bash):

```powershell
cd firmware
..\venv\Scripts\python ..\scripts\export_firmware.py      # model + tables + HTTPS certificate -> src/generated/
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -e esp32s3 -t upload    # classic ESP32: -e esp32
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" device monitor -e esp32s3   # type: help
```

- The first build downloads TensorFlow Lite Micro + esp-nn into `lib/` (about 7 MB, once)
  and takes about 10 minutes. Later builds take under a minute.
- Re-run `export_firmware.py` whenever the model changes.
- ESP32-S3 DevKitC has two USB ports; either one works.
- If uploading fails, hold **BOOT**, tap **RESET**, release BOOT, and try again.

At power-on the LED blinks 3 times. The serial monitor then shows the model size and a
**self-test** that compares the ESP32's features and score with Python on 3 stored
windows ("golden test vectors"). It should say `SELFTEST PASS`.

## 2. First test without any microphone (laptop over USB)

```powershell
venv\Scripts\python scripts\esp32_feed.py demo_audio\demo_8_coughs.wav --compare
```

The laptop streams the demo file to the ESP32 in real time. The ESP32 counts and its LED
blinks for each cough. Expected: **8 coughs**, the same times as Python (`--compare`).
Close the serial monitor first: only one program can use the port. `--fast` runs as fast
as the board can (on a classic ESP32 that is about real time: sending the audio over USB
is the slow part).

## 3. Using it with the phone

> **Needs an ESP32-S3.** On a classic ESP32 (no PSRAM) the model + audio buffer leave
> about 50 KB of RAM, and the Wi-Fi hotspot + secure page need about 110 KB. The firmware
> checks at start-up and leaves the page off there, saying so in the serial monitor.
> Everything else works; change settings with serial commands (section 5).

1. On the phone, join Wi-Fi **CoughSense-XXXX** (password `coughsense`). The serial
   monitor shows the exact name. There is no internet; the phone may say so – stay connected.
   If the page doesn't load, switch off mobile data for a moment.
2. Open **https://192.168.4.1**. The certificate is self-signed, so the browser warns once:
   *Advanced → Proceed*. https is required: phones only allow the microphone on secure pages.
3. With Microphone = **Phone** (or Auto with no external mic), press **Start phone
   microphone**. The page shows the live count, session time, coughs per minute, the
   referral flag, a 60 s score chart and the detection log, and lets you change all settings.

## 4. Wiring the optional parts

| | ESP32-S3 DevKitC | classic ESP32 DevKit |
|---|---|---|
| OLED SDA / SCL | GPIO 8 / GPIO 9 | GPIO 21 / GPIO 22 |
| INMP441 SCK / WS / SD | GPIO 4 / GPIO 5 / GPIO 6 | GPIO 26 / GPIO 25 / GPIO 33 |
| Built-in LED | RGB LED, GPIO 48 (38 on v1.1 boards) | GPIO 2 (*) |
| Button | BOOT (GPIO 0) | BOOT (GPIO 0) |

OLED and INMP441: VCC/VDD → 3V3, GND → GND. INMP441 **L/R → GND** (left channel).
Pins can be changed in `src/config.h`.
(*) Some classic boards have only a power LED. Then add an LED + 220 Ω resistor from GPIO 2 to GND.

## 5. LED, button and serial commands

| LED (RGB colour on the S3) | Meaning |
|---|---|
| 3 quick blinks (green) | a cough was counted |
| short flash every 2 s (blue) | listening |
| double flash every 2 s (amber) | waiting for audio (e.g. phone mic not started) |
| rapid blinking for 1 s every 3 s (red) | referral limit reached – "Refer for check-up" |

**BOOT button**: short press = new session (count back to 0); hold 3 s = settings back to Auto.

Serial commands (serial monitor at 921600 baud): `help`, `status`, `reset`,
`set mic auto|external|phone|usb`, `set oled auto|on|off`, `set threshold 0.8`,
`set debounce 0.4`, `set refer 6`, `factory`, `selftest`, `verbose on|off`.

## 6. How we know it matches the Python version

- `scripts/firmware_pc_check.py` compiles the firmware's own C++ (`frontend.cpp`,
  `counter.cpp`) on the PC and compares it with Python. Result: features within
  0.00003 of Python, identical int8 model input, and 8/8 coughs at identical times
  on the demo file (0 on the no-cough file).
  Needs a PC compiler: `pip install ziglang` in any venv, then set `ZIG`.
- On the device: `selftest` (features + TFLite Micro model vs Python) and
  `esp32_feed.py --compare` (the whole pipeline vs Python).
- **Measured on a classic ESP32 DevKit (ESP32-D0WD-V3, CP2102, 4 MB flash):**
  `SELFTEST PASS` (features within 0.00004 of Python, same scores);
  demo file **8/8 coughs at the same times as Python**, no-cough file 0;
  28 ms features + 83 ms model per 1 s window (the budget is 250 ms), 0 windows skipped;
  tensor arena 87.9 KB.

## Files

| File | What it does |
|---|---|
| `src/main.cpp` | start-up, choosing mic/OLED, serial commands, button, status for the page |
| `src/frontend.cpp` | log-mel features (C++ port of `scripts/features.py`) |
| `src/counter.cpp` | peak normaliser, smoothing, threshold + debounce counter (port of `LiveCounter`) |
| `src/engine.cpp` | the processing task: ring buffer → features → model → counter |
| `src/model_runner.cpp` | TensorFlow Lite Micro, tensor arena sized automatically |
| `src/i2s_mic.cpp`, `src/display.cpp`, `src/led.cpp` | INMP441, OLED, LED |
| `src/web.cpp`, `src/web_page.h` | Wi-Fi hotspot, https page, phone audio over a web socket |
| `src/settings.cpp` | settings saved in flash |
| `src/generated/` | written by `scripts/export_firmware.py` (`tls_cert.h` is gitignored) |
| `tools/fetch_tflm.py` | downloads TensorFlow Lite Micro + esp-nn on the first build |
| `test/pc_check.cpp` | PC test harness used by `scripts/firmware_pc_check.py` |
