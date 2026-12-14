"""Step 1 – dataset check for CoughSense.

What it does (read-only on existing clips):
  * finds every .wav in processed/cough and processed/not_cough
  * works out its source dataset and its "group" (who/what recording it came from)
  * reads each WAV header and checks: 16 kHz, mono, 16-bit PCM, exactly 1 s
  * prints counts per source/class, unique groups, groups that appear in both
    classes, any bad files, and total size
  * writes processed/dataset_index.csv (one row per clip) for the split step
  * copies 10 random clips per class into processed/samples_to_listen/

Optional: --check-audio also reads the samples of every clip and reports
near-silent clips and clips that are mostly clipped (slower: reads ~3.5 GB).

Safe to re-run: it never deletes or modifies clips; sample copies use a fixed
seed and existing copies are left alone.
"""

from __future__ import annotations

import argparse
import random
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import soundfile as sf
from tqdm import tqdm

from audio_utils import SAMPLE_RATE, is_silent


ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "processed"
CLASSES = ("cough", "not_cough")
EXPECTED_FRAMES = SAMPLE_RATE  # 1 s at 16 kHz
SAMPLES_DIR = PROCESSED / "samples_to_listen"
INDEX_CSV = PROCESSED / "dataset_index.csv"
SAMPLES_PER_CLASS = 10
SEED = 42

# esc50_<fold>-<sourceID>-<take>-<classID>_<index>.wav
ESC50_RE = re.compile(r"^esc50_(\d+)-(\w+)-([A-Z])-(\d+)_(\d+)$")
# coughvid_<uuid>_<index>.wav
COUGHVID_RE = re.compile(r"^coughvid_([0-9a-fA-F-]+)_(\d+)$")
# coswara_<participantID>_<recordingtype>_<index>.wav  (type contains '-', not '_')
COSWARA_RE = re.compile(r"^coswara_(.+)_([a-z]+-[a-z]+)_(\d+)$")

ESC50_CLASS_NAMES = {  # only the ones interesting as cough look-alikes
    19: "thunderstorm", 20: "crying_baby", 21: "sneezing", 22: "clapping",
    23: "breathing", 24: "coughing", 25: "footsteps", 26: "laughing",
    27: "brushing_teeth", 28: "snoring", 29: "drinking_sipping",
}


def parse_name(stem: str) -> dict | None:
    """Return source, group id and extra info parsed from a clip's file name."""
    if m := ESC50_RE.match(stem):
        fold, source_id, _take, class_id, _idx = m.groups()
        return {"source": "esc50", "group": f"esc50_{source_id}",
                "subtype": f"class{int(class_id)}", "esc50_fold": int(fold)}
    if m := COUGHVID_RE.match(stem):
        uuid, _idx = m.groups()
        return {"source": "coughvid", "group": f"coughvid_{uuid}", "subtype": "cough"}
    if m := COSWARA_RE.match(stem):
        participant, rec_type, _idx = m.groups()
        return {"source": "coswara", "group": f"coswara_{participant}", "subtype": rec_type}
    return None


def check_header(path: Path) -> tuple[dict, list[str]]:
    info = sf.info(str(path))
    problems = []
    if info.samplerate != SAMPLE_RATE:
        problems.append(f"samplerate={info.samplerate}")
    if info.channels != 1:
        problems.append(f"channels={info.channels}")
    if info.frames != EXPECTED_FRAMES:
        problems.append(f"frames={info.frames}")
    if info.subtype != "PCM_16":
        problems.append(f"subtype={info.subtype}")
    return {"samplerate": info.samplerate, "channels": info.channels,
            "frames": info.frames, "subtype": info.subtype}, problems


def check_content(path: Path) -> list[str]:
    audio, _ = sf.read(str(path), dtype="float32")
    problems = []
    if is_silent(audio):
        problems.append("silent")
    if np.mean(np.abs(audio) >= 0.999) > 0.05:  # >5 % of samples at full scale
        problems.append("clipped")
    return problems


def copy_samples(df: pd.DataFrame) -> int:
    rng = random.Random(SEED)
    copied = 0
    for label in CLASSES:
        paths = sorted(df.loc[df["label"] == label, "path"])
        out_dir = SAMPLES_DIR / label
        out_dir.mkdir(parents=True, exist_ok=True)
        for rel in rng.sample(paths, min(SAMPLES_PER_CLASS, len(paths))):
            src = ROOT / rel
            dst = out_dir / src.name
            if not dst.exists():
                shutil.copy2(src, dst)
                copied += 1
    return copied


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check-audio", action="store_true",
                        help="also read samples to find silent / clipped clips (slower)")
    args = parser.parse_args()

    rows, bad, unparsed = [], [], []
    total_bytes = 0
    for label in CLASSES:
        files = sorted((PROCESSED / label).glob("*.wav"))
        for path in tqdm(files, desc=f"Checking {label}", unit="clip"):
            total_bytes += path.stat().st_size
            meta = parse_name(path.stem)
            if meta is None:
                unparsed.append(path.name)
                continue
            try:
                header, problems = check_header(path)
                if args.check_audio:
                    problems += check_content(path)
            except Exception as exc:  # corrupt / unreadable file
                header, problems = {}, [f"unreadable: {exc}"]
            if problems:
                bad.append((f"{label}/{path.name}", ", ".join(problems)))
            rows.append({"path": f"processed/{label}/{path.name}", "label": label,
                         **meta, **header, "ok": not problems})

    df = pd.DataFrame(rows)
    df.to_csv(INDEX_CSV, index=False)

    # ---------- summary ----------
    print("\n=== Clips per source and class ===")
    table = df.pivot_table(index="source", columns="label", values="path",
                           aggfunc="count", fill_value=0)
    table["total"] = table.sum(axis=1)
    table.loc["TOTAL"] = table.sum()
    print(table.to_string())

    print("\n=== Unique groups (participant / recording / ESC-50 source) ===")
    for source, sub in df.groupby("source"):
        per_group = sub.groupby("group").size()
        print(f"{source:9s}: {sub['group'].nunique():6d} groups, "
              f"clips per group min/median/max = "
              f"{per_group.min()}/{int(per_group.median())}/{per_group.max()}")

    labels_per_group = df.groupby("group")["label"].nunique()
    mixed = labels_per_group[labels_per_group > 1]
    print(f"Groups with clips in BOTH classes: {len(mixed)} "
          "(normal for Coswara – the split must keep each group together)")

    print("\n=== Coswara clips per recording type ===")
    cos = df[df["source"] == "coswara"]
    print(cos.groupby(["label", "subtype"]).size().to_string())

    print("\n=== ESC-50 cough look-alikes in not_cough ===")
    esc_nc = Counter(df.loc[(df["source"] == "esc50") & (df["label"] == "not_cough"), "subtype"])
    for cid, name in ESC50_CLASS_NAMES.items():
        if cid != 24:
            print(f"  {name:16s} {esc_nc.get(f'class{cid}', 0):4d}")
    esc_cough_wrong = df[(df["source"] == "esc50") & (df["label"] == "cough")
                         & (df["subtype"] != "class24")]
    esc_nc_wrong = df[(df["source"] == "esc50") & (df["label"] == "not_cough")
                      & (df["subtype"] == "class24")]
    print(f"  label sanity: ESC-50 non-coughing in cough/ = {len(esc_cough_wrong)}, "
          f"coughing in not_cough/ = {len(esc_nc_wrong)}")

    print("\n=== Format check (16 kHz, mono, PCM_16, exactly 16000 frames) ===")
    print(f"Files checked : {len(df) + len(unparsed)}")
    print(f"OK            : {int(df['ok'].sum())}")
    print(f"Problems      : {len(bad)}")
    by_problem = defaultdict(int)
    for _, p in bad:
        for item in p.split(", "):
            by_problem[item.split("=")[0].split(":")[0]] += 1
    for k, v in sorted(by_problem.items()):
        print(f"   {k}: {v}")
    for name, p in bad[:10]:
        print(f"   e.g. {name}: {p}")
    if unparsed:
        print(f"Unrecognised file names: {len(unparsed)} (e.g. {unparsed[:3]})")
    if not args.check_audio:
        print("(content not checked – run with --check-audio to look for silent/clipped clips)")

    print(f"\nTotal size: {total_bytes / 1024**3:.2f} GB")

    copied = copy_samples(df)
    print(f"Listening samples: {copied} new copies in {SAMPLES_DIR.relative_to(ROOT)}")
    print(f"Index written   : {INDEX_CSV.relative_to(ROOT)} ({len(df)} rows)")


if __name__ == "__main__":
    main()
