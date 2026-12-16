"""Use a laptop microphone (e.g. a Bluetooth headset) as the ESP32's microphone.

The laptop records, and streams the sound live over USB to the ESP32 ("Laptop USB"
mode). All the processing happens on the ESP32: it computes the features, runs the
model, counts the coughs and blinks its LED for each one. The laptop only passes the
sound on (like a wire).

Usage (ESP32 plugged in with the CoughSense firmware, serial monitor closed):
    venv\\Scripts\\python scripts\\esp32_laptop_mic.py              # picks a headset mic if there is one
    venv\\Scripts\\python scripts\\esp32_laptop_mic.py --list       # show the microphones
    venv\\Scripts\\python scripts\\esp32_laptop_mic.py --device 2   # choose one by number (or part of its name)
Stop with Ctrl+C: the ESP32 then goes back to its saved microphone setting
(e.g. the external INMP441 mic once it is wired).
"""

from __future__ import annotations

import argparse
import queue
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from esp32_feed import Device, find_port  # noqa: E402  (same USB protocol as the file feed)

try:
    import sounddevice as sd
except ImportError:
    sys.exit("sounddevice is missing:  venv\\Scripts\\pip install sounddevice")

SR = 16_000
FRAME = 1600                 # send 100 ms of audio at a time


def list_inputs() -> list[tuple[int, str, str]]:
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            out.append((i, sd.query_hostapis(d["hostapi"])["name"], d["name"]))
    return out


def pick_device(choice: str | None) -> int | None:
    inputs = [d for d in list_inputs() if d[1] == "MME"]   # MME converts any device to 16 kHz for us
    if choice is not None:
        if choice.isdigit():
            return int(choice)
        for i, _, name in list_inputs():
            if choice.lower() in name.lower():
                return i
        sys.exit(f"No microphone matching '{choice}' (see --list)")
    for i, _, name in inputs:                              # prefer a headset if one is connected
        if "headset" in name.lower() or "hands-free" in name.lower():
            return i
    return None                                            # Windows default microphone


def main() -> None:
    ap = argparse.ArgumentParser(description="Laptop microphone -> ESP32 over USB.")
    ap.add_argument("--list", action="store_true", help="list microphones and exit")
    ap.add_argument("--device", help="microphone number or part of its name")
    ap.add_argument("--port", help="ESP32 serial port (default: auto)")
    ap.add_argument("--seconds", type=float, help="stop by itself after this long")
    args = ap.parse_args()

    if args.list:
        for i, api, name in list_inputs():
            print(f"  {i:3d}  [{api}]  {name}")
        return

    dev_index = pick_device(args.device)
    dev_name = sd.query_devices(dev_index if dev_index is not None else sd.default.device[0])["name"]
    blocks: queue.Queue[np.ndarray] = queue.Queue()

    def on_audio(indata, frames, t, status):   # runs in the audio thread
        blocks.put(indata[:, 0].copy())

    stream = sd.InputStream(device=dev_index, samplerate=SR, channels=1, dtype="float32",
                            blocksize=800, callback=on_audio)

    esp = Device(args.port or find_port(), is_url=False)
    print("Waiting for the ESP32 ...")
    for _ in range(12):
        esp.send_text("feed begin")
        if esp.ready.wait(2.0):
            break
    else:
        esp.close()
        sys.exit("No answer from the ESP32 (firmware uploaded? serial monitor closed?)")

    print(f"Listening on: {dev_name}")
    print("Cough near the microphone - the ESP32 LED blinks for each counted cough. Ctrl+C to stop.\n")
    pending = np.zeros(0, dtype=np.float32)
    t_start = time.time()
    level, silent_since, last_print = 0.0, time.time(), 0.0
    try:
        with stream:
            while True:
                try:
                    x = blocks.get(timeout=1.0)
                except queue.Empty:
                    continue
                level = max(level * 0.9, float(np.abs(x).max()))
                if np.abs(x).max() > 1e-4:
                    silent_since = time.time()
                pending = np.concatenate([pending, x])
                while len(pending) >= FRAME:
                    chunk, pending = pending[:FRAME], pending[FRAME:]
                    esp.send_audio(np.clip(np.round(chunk * 32767), -32768, 32767).astype(np.int16))
                now = time.time()
                if args.seconds and now - t_start > args.seconds:
                    break
                if now - last_print > 0.5:
                    last_print = now
                    bars = int(min(1.0, level ** 0.5) * 30)
                    msg = f"\r  level |{'#' * bars:<30}|  coughs on ESP32: {len(esp.coughs):3d}   "
                    if now - silent_since > 3:
                        msg += "(no sound from this microphone - try --list / --device)"
                    print(msg, end="", flush=True)
    except KeyboardInterrupt:
        pass
    print("\n\nStopping ...")
    esp.send_text("feed end")
    for _ in range(50):
        if esp.done:
            break
        time.sleep(0.1)
    esp.close()
    if esp.done:
        info = dict(kv.split("=") for kv in esp.done.split()[2:])
        print(f"ESP32 counted {info['count']} coughs in {float(info['seconds']):.0f} s of audio "
              f"({float(info['feature_ms']) + float(info['model_ms']):.0f} ms per window on the ESP32).")


if __name__ == "__main__":
    main()
