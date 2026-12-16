"""Check the firmware's C++ code on the PC against the Python reference.

1. Compiles firmware/test/pc_check.cpp together with the firmware's portable files
   (frontend.cpp = log-mel features, counter.cpp = smoothing + debounce counter).
2. Golden test: C++ features of 3 demo windows vs the features Python computed.
3. Stream test: each demo file is processed exactly like the device does
   (C++ running-peak normaliser + log-mel + int8 input) -> the int8 TFLite model ->
   C++ counter, and compared with Python's LiveCounter on the same audio.

Needs a C++ compiler for the PC. Easiest: `pip install ziglang` (any venv) and either
run this script with that Python, or set ZIG=path\\to\\zig.exe.

Usage:  venv\\Scripts\\python scripts\\firmware_pc_check.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inference import DETECT_THRESHOLD, REFRACTORY_S, LiveCounter, TFLiteCoughModel  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FW = ROOT / "firmware"
BUILD = FW / ".pio" / "pc_check"
EXE = BUILD / "pc_check.exe"
SOURCES = ["test/pc_check.cpp", "src/frontend.cpp", "src/counter.cpp", "src/generated/golden_data.cpp"]
DEMOS = [ROOT / "demo_audio" / "demo_8_coughs.wav", ROOT / "demo_audio" / "demo_no_coughs.wav"]


def zig_command() -> list[str]:
    if os.environ.get("ZIG"):
        return [os.environ["ZIG"]]
    if shutil.which("zig"):
        return ["zig"]
    try:
        import ziglang  # noqa: F401
        return [sys.executable, "-m", "ziglang"]
    except ImportError:
        sys.exit("No PC C++ compiler found: pip install ziglang, or set ZIG=path\\to\\zig.exe")


def build() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    cmd = zig_command() + ["c++", "-O2", "-std=c++17", "-o", str(EXE)] + [str(FW / s) for s in SOURCES]
    subprocess.run(cmd, check=True, cwd=BUILD)


def run(*args: str) -> str:
    res = subprocess.run([str(EXE), *args], capture_output=True, text=True)
    if res.returncode not in (0, 1):
        sys.exit(f"pc_check {args[0]} failed:\n{res.stdout}{res.stderr}")
    return res.stdout


def scores_from_int8(model: TFLiteCoughModel, q: np.ndarray) -> np.ndarray:
    out = np.empty(len(q), dtype=np.float64)
    for i, x in enumerate(q):
        model.interp.set_tensor(model.inp["index"], x[None])
        model.interp.invoke()
        y = model.interp.get_tensor(model.out["index"]).astype(np.float32)
        out[i] = float(((y - model.out_zero) * model.out_scale).ravel()[0])
    return out


def main() -> None:
    print("Building C++ test harness ...")
    build()
    print("\n[1] Golden test vectors (C++ features vs Python features)")
    golden_out = run("golden")
    print(golden_out.rstrip())
    golden_ok = "GOLDEN PASS" in golden_out

    print("\n[2] Streaming test (device pipeline in C++ vs Python LiveCounter)")
    model = TFLiteCoughModel(ROOT / "models" / "coughsense_int8.tflite")
    stream_ok = True
    for wav in DEMOS:
        audio16, sr = sf.read(wav, dtype="int16")
        s16, q8, f64 = BUILD / "in.s16", BUILD / "feats.q8", BUILD / "scores.f64"
        audio16.astype("<i2").tofile(s16)
        run("stream", str(s16), str(q8))
        q = np.fromfile(q8, dtype=np.int8).reshape(-1, 49, 40)
        scores = scores_from_int8(model, q)
        scores.astype("<f8").tofile(f64)
        cpp_out = run("count", str(f64), str(DETECT_THRESHOLD), str(REFRACTORY_S))
        cpp_times = [float(line.split(" at ")[1].split()[0]) for line in cpp_out.splitlines()
                     if line.startswith("cough")]
        live = LiveCounter(model)                       # Python reference, fed in 0.1 s chunks
        audio = audio16.astype(np.float32) / 32768.0
        for i in range(0, len(audio), 1600):
            live.push(audio[i:i + 1600])
        py = live.snapshot()
        py_raw = np.array(live.raw)
        n = min(len(py_raw), len(scores))
        score_diff = float(np.abs(py_raw[:n] - scores[:n]).max()) if n else 0.0
        same = len(cpp_times) == py["count"] and np.allclose(cpp_times, py["cough_times"])
        stream_ok &= same
        print(f"  {wav.name:22s} windows {len(scores):4d}   C++ count {len(cpp_times):2d}   "
              f"Python count {py['count']:2d}   max score diff {score_diff:.4f}   "
              f"{'MATCH' if same else 'DIFFERENT'}")
        if cpp_times:
            print(f"    C++ cough times (s): {', '.join(f'{t:.2f}' for t in cpp_times)}")

    print("\nSummary")
    print(f"  golden vectors: {'PASS' if golden_ok else 'FAIL'}")
    print(f"  streaming counts: {'PASS - C++ and Python agree' if stream_ok else 'FAIL'}")
    sys.exit(0 if golden_ok and stream_ok else 1)


if __name__ == "__main__":
    main()
