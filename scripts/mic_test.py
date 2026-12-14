"""Microphone test that bypasses the browser.

Records from a microphone with a live level meter, saves the recording to
debug_recordings/mic_test.wav, then runs the CoughSense int8 model on it.

  python scripts/mic_test.py                 # default mic, 8 s
  python scripts/mic_test.py --list          # list input devices
  python scripts/mic_test.py --device 9 --seconds 10
"""

from __future__ import annotations

import argparse
import os
import sys
import warnings
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "debug_recordings" / "mic_test.wav"
SR = 16_000


def db(x: float) -> float:
    return 20 * np.log10(max(x, 1e-9))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--device", type=int, default=None, help="input device index (see --list)")
    p.add_argument("--seconds", type=float, default=8.0)
    p.add_argument("--list", action="store_true")
    args = p.parse_args()

    if args.list:
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                print(f"{i:3d}  {d['name']}  ({sd.query_hostapis(d['hostapi'])['name']})")
        return

    dev = args.device if args.device is not None else sd.default.device[0]
    print(f"Recording {args.seconds:.0f} s from device {dev}: {sd.query_devices(dev)['name']}")
    print("Talk, clap and COUGH a few times (with 2 s gaps)...\n")

    chunks = []

    def callback(indata, frames, time_info, status):
        mono = indata.mean(axis=1).copy()
        chunks.append(mono)
        level = db(float(np.abs(mono).max()))
        bar = "#" * int(max(0, level + 60) / 1.5)        # -60 dBFS .. 0 dBFS -> 0..40 chars
        print(f"\r  level {level:6.1f} dBFS |{bar:<40}|", end="", flush=True)

    with sd.InputStream(device=dev, channels=1, samplerate=SR, blocksize=SR // 10, callback=callback):
        sd.sleep(int(args.seconds * 1000))
    print()

    audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    OUT.parent.mkdir(exist_ok=True)
    sf.write(OUT, audio, SR, subtype="PCM_16")
    peak, rms = float(np.abs(audio).max()), float(np.sqrt(np.mean(audio ** 2)))
    print(f"\nSaved {OUT.relative_to(ROOT)}  ({len(audio) / SR:.1f} s)")
    print(f"Peak {db(peak):.1f} dBFS, RMS {db(rms):.1f} dBFS")
    if peak < 1e-4:
        print("=> SILENT: the mic delivers no sound (muted, mic-mute key, privacy setting, or wrong device).")
        return
    if peak < 0.05:
        print("=> VERY QUIET: raise the input volume in Windows Sound settings.")
    else:
        print("=> The microphone works.")

    # run the same pipeline as the app
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
    warnings.filterwarnings("ignore")
    sys.path.insert(0, str(ROOT / "scripts"))
    from audio_utils import load_audio
    from inference import TFLiteCoughModel, run_session
    res = run_session(TFLiteCoughModel(ROOT / "models" / "coughsense_int8.tflite"), load_audio(OUT))
    print(f"\nCoughSense: {res.count} cough(s) counted at {[round(t, 1) for t in res.cough_times]} s")
    print(f"Highest raw score {res.raw.max():.2f}, highest smoothed score {res.smoothed.max():.2f} "
          f"(counted when smoothed >= 0.80)")


if __name__ == "__main__":
    main()
