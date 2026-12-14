"""Build demo recordings for the simulator from TEST-split clips (never seen in training).

demo_audio/demo_8_coughs.wav   ~30 s: background sounds with 8 cough clips mixed in
demo_audio/demo_no_coughs.wav  ~30 s: only non-cough sounds (breathing, speech, ESC-50 noise)
Safe to re-run (fixed seed, overwrites the two files).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo_audio"
SR = 16_000


def read(rel: str, gain: float = 1.0) -> np.ndarray:
    audio, _ = sf.read(str(ROOT / rel), dtype="float32")
    return audio * gain


def main() -> None:
    OUT.mkdir(exist_ok=True)
    df = pd.read_csv(ROOT / "processed" / "splits.csv")
    test = df[df["split"] == "test"]
    rng = np.random.default_rng(7)
    coughs = test[test["label"] == "cough"].sample(8, random_state=7)["path"].tolist()
    bg = test[test["label"] == "not_cough"].sample(60, random_state=7)["path"].tolist()

    # 30 s with 8 coughs: background clips at lower level, coughs at random 1 s slots
    n_slots = 30
    # >= 2 s of background between coughs (back-to-back coughs merge into one detection)
    cough_slots = sorted(rng.choice(np.arange(1, n_slots - 1, 3), size=8, replace=False))
    parts, bg_i, c_i = [], 0, 0
    for slot in range(n_slots):
        if c_i < len(cough_slots) and slot == cough_slots[c_i]:
            parts.append(read(coughs[c_i]))
            c_i += 1
        else:
            parts.append(read(bg[bg_i], gain=0.3))
            bg_i += 1
    sf.write(OUT / "demo_8_coughs.wav", np.concatenate(parts), SR, subtype="PCM_16")

    quiet = np.concatenate([read(p, gain=0.5) for p in bg[30:60]])
    sf.write(OUT / "demo_no_coughs.wav", quiet, SR, subtype="PCM_16")
    print(f"cough slots (s): {[int(s) for s in cough_slots]}")
    print(f"Wrote {OUT.relative_to(ROOT)}/demo_8_coughs.wav and demo_no_coughs.wav")


if __name__ == "__main__":
    main()
