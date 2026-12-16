"""Stream an audio file from the laptop into the ESP32 over USB ("Laptop USB" mode).

Tests the whole on-device pipeline (features + model + counter + LED) without any
microphone: the ESP32 counts the coughs in the file and blinks its LED for each one.
Expected for the demo file: 8 coughs.

Usage (board plugged in, firmware uploaded):
    venv\\Scripts\\python scripts\\esp32_feed.py demo_audio\\demo_8_coughs.wav
Options:
    --port COM5     serial port (default: the first ESP32-looking port)
    --fast          as fast as the ESP32 can process (default: real time, so the LED
                    blinks at the moment of each cough)
    --compare       also count with the Python simulator and compare
    --url socket://localhost:5555   any pyserial URL instead of a port (e.g. QEMU)
"""

from __future__ import annotations

import argparse
import struct
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_utils import load_audio  # noqa: E402

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("pyserial is missing:  venv\\Scripts\\pip install pyserial")

SR = 16_000
CHUNK = 4000                 # 250 ms per frame (= one window hop)
ESP_VIDS = {0x303A: "Espressif USB", 0x10C4: "CP210x", 0x1A86: "CH340/CH343", 0x0403: "FTDI"}


def find_port() -> str:
    ports = [p for p in list_ports.comports() if p.vid in ESP_VIDS]
    if not ports:
        all_ports = ", ".join(p.device for p in list_ports.comports()) or "none"
        sys.exit(f"No ESP32 serial port found (ports: {all_ports}). Use --port COMx.")
    for p in ports:
        print(f"  found {p.device}: {ESP_VIDS[p.vid]} ({p.description})")
    return ports[0].device


class Device:
    def __init__(self, url: str, is_url: bool):
        if is_url:
            self.ser = serial.serial_for_url(url, baudrate=921600, timeout=0.05)
        else:
            self.ser = serial.Serial()
            self.ser.port, self.ser.baudrate, self.ser.timeout = url, 921600, 0.05
            self.ser.dtr = False      # don't reset the board when the port opens
            self.ser.rts = False
            self.ser.open()
        self.lines: list[str] = []
        self.windows = 0
        self.coughs: list[tuple[int, float]] = []
        self.done: str | None = None
        self.ready = threading.Event()
        self._stop = False
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self) -> None:
        buf = b""
        while not self._stop:
            try:
                data = self.ser.read(4096)
            except serial.SerialException:
                break
            if not data:
                continue
            buf += data
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode(errors="replace").strip()
                if not line:
                    continue
                self.lines.append(line)
                if line.startswith("WIN "):
                    self.windows += 1
                elif line.startswith("COUGH "):
                    _, n, t, sm = line.split()[:4]
                    self.coughs.append((int(n), float(t)))
                    print(f"  ESP32: cough #{n} at {float(t):6.2f} s (smoothed score {float(sm):.2f})")
                elif line == "FEED READY":
                    self.ready.set()
                elif line.startswith("FEED DONE"):
                    self.done = line
                elif line.startswith(("#", "SELFTEST", "ERR", "  ")):
                    print(f"  ESP32 says: {line}")

    def send_text(self, text: str) -> None:
        self.ser.write((text + "\n").encode())

    def send_audio(self, samples: np.ndarray) -> None:
        self.ser.write(b"\xA5\x5A" + struct.pack("<H", len(samples)) + samples.astype("<i2").tobytes())

    def close(self) -> None:
        self._stop = True
        time.sleep(0.1)
        self.ser.close()


def python_reference(audio16: np.ndarray) -> list[float]:
    from inference import LiveCounter, TFLiteCoughModel
    model = TFLiteCoughModel(Path(__file__).resolve().parents[1] / "models" / "coughsense_int8.tflite")
    live = LiveCounter(model)
    audio = audio16.astype(np.float32) / 32768.0
    for i in range(0, len(audio), 1600):
        live.push(audio[i:i + 1600])
    return live.snapshot()["cough_times"]


def main() -> None:
    ap = argparse.ArgumentParser(description="Stream a WAV file into the CoughSense ESP32 over USB.")
    ap.add_argument("audio", type=Path)
    ap.add_argument("--port")
    ap.add_argument("--url")
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--compare", action="store_true")
    args = ap.parse_args()

    audio = load_audio(args.audio)                         # 16 kHz mono, peak-normalised
    audio16 = np.clip(np.round(audio * 32767), -32768, 32767).astype(np.int16)
    print(f"{args.audio.name}: {len(audio16) / SR:.1f} s of audio")

    dev = Device(args.url or args.port or find_port(), is_url=bool(args.url))
    print("Waiting for the ESP32 ...")
    for _ in range(12):                                    # board may reset when the port opens
        dev.send_text("feed begin")
        if dev.ready.wait(2.0):
            break
    else:
        dev.close()
        sys.exit("No answer from the ESP32 (is the CoughSense firmware uploaded? right port?)")

    print(f"Streaming {'as fast as possible' if args.fast else 'in real time'} ...")
    t0 = time.perf_counter()
    sent = 0
    for i in range(0, len(audio16), CHUNK):
        chunk = audio16[i:i + CHUNK]
        if args.fast:                                      # stay within the device's 1.25 s audio buffer
            wait_until = time.perf_counter() + 2.0         # (don't hang if a WIN line got lost)
            while sent - (CHUNK * dev.windows) > 14000 and time.perf_counter() < wait_until:
                time.sleep(0.002)
        else:
            delay = t0 + sent / SR - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
        dev.send_audio(chunk)
        sent += len(chunk)
    dev.send_text("feed end")
    for _ in range(100):
        if dev.done:
            break
        time.sleep(0.1)
    elapsed = time.perf_counter() - t0
    dev.close()

    print("\nSummary")
    print(f"  streamed {sent / SR:.1f} s of audio in {elapsed:.1f} s")
    if not dev.done:
        sys.exit("  no FEED DONE from the device")
    info = dict(kv.split("=") for kv in dev.done.split()[2:])
    print(f"  ESP32 count: {info['count']} coughs in {info['windows']} windows "
          f"({float(info['feature_ms']):.1f} ms features + {float(info['model_ms']):.1f} ms model per window, "
          f"{info['skipped']} skipped)")
    if args.compare:
        ref = python_reference(audio16)
        dev_t = [t for _, t in dev.coughs]
        same = len(ref) == len(dev_t) and np.allclose(ref, dev_t)
        print(f"  Python count: {len(ref)} -> {'MATCH' if same else 'DIFFERENT'}")
        print(f"  ESP32 times : {', '.join(f'{t:.2f}' for t in dev_t)}")
        print(f"  Python times: {', '.join(f'{t:.2f}' for t in ref)}")


if __name__ == "__main__":
    main()
