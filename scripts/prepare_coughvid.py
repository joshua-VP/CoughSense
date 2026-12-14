"""Prepare high-confidence COUGHVID cough clips for CoughSense."""

import csv
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

import numpy as np
import pandas as pd
import requests
from tqdm import tqdm

from audio_utils import SAMPLE_RATE, is_silent, load_audio, save_clip


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "raw"
ZIP_PATH = RAW_DIR / "public_dataset_v3.zip"
PART_PATH = RAW_DIR / "public_dataset_v3.zip.part"
EXTRACTED_DIR = RAW_DIR / "coughvid_extracted"
ERROR_LOG = Path(__file__).resolve().with_name("coughvid_errors.txt")
DOWNLOAD_URL = (
    "https://zenodo.org/records/7024894/files/public_dataset_v3.zip?download=1"
)
COUGH_THRESHOLD = 0.8
MAX_CLIPS_PER_RECORDING = 4
CLIP_SAMPLES = SAMPLE_RATE
WINDOW_HOP_SAMPLES = SAMPLE_RATE // 4
MIN_CLIP_RMS = 0.02
RELATIVE_RMS_THRESHOLD = 0.12


def require_ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit(
            "ERROR: ffmpeg is not installed or is not on PATH. Install ffmpeg and "
            "open a new terminal before preparing COUGHVID. No dataset download was started."
        )
    return ffmpeg


def download_dataset() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.is_file():
        print(f"Using existing archive: {ZIP_PATH}")
        return

    existing_bytes = PART_PATH.stat().st_size if PART_PATH.exists() else 0
    headers = {"Accept-Encoding": "identity"}
    if existing_bytes:
        headers["Range"] = f"bytes={existing_bytes}-"
    print("Downloading COUGHVID from Zenodo...")
    response = requests.get(DOWNLOAD_URL, headers=headers, stream=True, timeout=(30, 120))
    response.raise_for_status()

    # Restart if the server does not honor a Range request.
    append = existing_bytes > 0 and response.status_code == 206
    if append:
        content_range = response.headers.get("Content-Range", "")
        match = re.match(r"bytes\s+(\d+)-\d+/(\d+|\*)", content_range)
        if not match or int(match.group(1)) != existing_bytes:
            append = False

    total_bytes = None
    content_range = response.headers.get("Content-Range", "")
    match = re.match(r"bytes\s+\d+-\d+/(\d+)", content_range)
    if match:
        total_bytes = int(match.group(1))
    elif response.headers.get("Content-Length", "").isdigit():
        total_bytes = int(response.headers["Content-Length"]) + (existing_bytes if append else 0)

    mode = "ab" if append else "wb"
    initial = existing_bytes if append else 0
    with PART_PATH.open(mode) as archive, tqdm(
        total=total_bytes,
        initial=initial,
        unit="B",
        unit_scale=True,
        unit_divisor=1024,
        desc="COUGHVID download",
    ) as progress:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                archive.write(chunk)
                progress.update(len(chunk))

    if not zipfile.is_zipfile(PART_PATH):
        raise zipfile.BadZipFile(
            f"Downloaded file is not a complete ZIP archive; partial data kept at {PART_PATH}"
        )
    PART_PATH.replace(ZIP_PATH)


def extract_dataset() -> Path:
    EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ZIP_PATH) as archive:
        members = archive.infolist()
        for member in tqdm(members, desc="Extracting COUGHVID", unit="file"):
            target = (EXTRACTED_DIR / member.filename).resolve()
            if EXTRACTED_DIR.resolve() not in target.parents and target != EXTRACTED_DIR.resolve():
                raise ValueError(f"Unsafe path in COUGHVID archive: {member.filename}")
            archive.extract(member, EXTRACTED_DIR)
    return EXTRACTED_DIR


def find_metadata(dataset_dir: Path) -> tuple[Path, str, str]:
    for csv_path in dataset_dir.rglob("*.csv"):
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                header = next(csv.reader(handle), [])
        except (OSError, UnicodeError, csv.Error):
            continue
        by_lower = {name.strip().lower(): name for name in header}
        if "uuid" in by_lower and "cough_detected" in by_lower:
            return csv_path, by_lower["uuid"], by_lower["cough_detected"]
    raise FileNotFoundError(
        "Could not find a CSV containing both 'uuid' and 'cough_detected' columns"
    )


def index_audio_files(dataset_dir: Path) -> dict[str, Path]:
    audio_by_uuid: dict[str, Path] = {}
    for audio_path in tqdm(
        list(dataset_dir.rglob("*.webm")) + list(dataset_dir.rglob("*.ogg")),
        desc="Indexing COUGHVID audio",
        unit="file",
    ):
        audio_by_uuid.setdefault(audio_path.stem.lower(), audio_path)
    return audio_by_uuid


def select_loud_clips(audio: np.ndarray) -> list[np.ndarray]:
    """Select up to four non-overlapping one-second windows around loud bursts."""
    if len(audio) < CLIP_SAMPLES:
        return []

    # Short-time energy contrast rejects steady room noise even when the whole
    # recording has been peak-normalised by load_audio().
    frame_samples = SAMPLE_RATE // 10
    frame_hop = SAMPLE_RATE // 20
    frame_starts = range(0, len(audio) - frame_samples + 1, frame_hop)
    frame_rms = np.asarray(
        [
            np.sqrt(np.mean(np.square(audio[start : start + frame_samples], dtype=np.float64)))
            for start in frame_starts
        ]
    )
    if frame_rms.size == 0:
        return []
    background_rms = float(np.percentile(frame_rms, 20))
    burst_threshold = max(MIN_CLIP_RMS, background_rms * 2.0)

    starts = list(range(0, len(audio) - CLIP_SAMPLES + 1, WINDOW_HOP_SAMPLES))
    final_start = len(audio) - CLIP_SAMPLES
    if starts[-1] != final_start:
        starts.append(final_start)
    candidates: list[tuple[float, int]] = []
    for start in starts:
        window = audio[start : start + CLIP_SAMPLES]
        rms = float(np.sqrt(np.mean(np.square(window, dtype=np.float64))))
        candidates.append((rms, start))

    peak_rms = max(rms for rms, _ in candidates)
    threshold = max(MIN_CLIP_RMS, peak_rms * RELATIVE_RMS_THRESHOLD)
    selected: list[tuple[float, int]] = []
    for rms, start in sorted(candidates, reverse=True):
        if rms < threshold or is_silent(audio[start : start + CLIP_SAMPLES], MIN_CLIP_RMS):
            continue
        first_frame = start // frame_hop
        last_frame = min(len(frame_rms), (start + CLIP_SAMPLES) // frame_hop + 1)
        if float(np.max(frame_rms[first_frame:last_frame])) < burst_threshold:
            continue
        if any(abs(start - prior_start) < CLIP_SAMPLES for _, prior_start in selected):
            continue
        selected.append((rms, start))
        if len(selected) == MAX_CLIPS_PER_RECORDING:
            break

    return [audio[start : start + CLIP_SAMPLES] for _, start in sorted(selected, key=lambda item: item[1])]


def append_error(uuid: str, source: Path | str, error: Exception) -> None:
    with ERROR_LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"{uuid}\t{source}\t{type(error).__name__}: {error}\n")


def convert_to_wav(ffmpeg: str, source: Path, destination: Path) -> None:
    result = subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-i",
            str(source),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(destination),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"ffmpeg exited with {result.returncode}")


def prepare_dataset(dataset_dir: Path, ffmpeg: str) -> tuple[int, int, int]:
    metadata_path, uuid_column, cough_column = find_metadata(dataset_dir)
    metadata = pd.read_csv(metadata_path, usecols=[uuid_column, cough_column])
    metadata["_score"] = pd.to_numeric(metadata[cough_column], errors="coerce")
    audio_by_uuid = index_audio_files(dataset_dir)

    output_dir = ROOT / "processed" / "cough"
    output_dir.mkdir(parents=True, exist_ok=True)
    records_used = 0
    records_skipped = 0
    clips_created = 0
    total_rows = len(metadata)

    with tempfile.TemporaryDirectory(prefix="coughvid_", dir=RAW_DIR) as temp_dir:
        temp_wav_dir = Path(temp_dir)
        for row_number, row in tqdm(
            metadata.iterrows(), total=total_rows, desc="Preparing COUGHVID", unit="record"
        ):
            uuid = str(row[uuid_column]).strip()
            score = row["_score"]
            if not uuid or pd.isna(score) or score < COUGH_THRESHOLD:
                records_skipped += 1
                continue

            source = audio_by_uuid.get(Path(uuid).stem.lower())
            if source is None:
                records_skipped += 1
                continue

            try:
                wav_path = temp_wav_dir / f"recording_{row_number}.wav"
                convert_to_wav(ffmpeg, source, wav_path)
                audio = load_audio(wav_path)
                clips = select_loud_clips(audio)
                if not clips:
                    records_skipped += 1
                    continue

                saved_or_present = 0
                for index, clip in enumerate(clips):
                    destination = output_dir / f"coughvid_{uuid}_{index}.wav"
                    if destination.exists():
                        saved_or_present += 1
                        continue
                    save_clip(destination, clip)
                    clips_created += 1
                    saved_or_present += 1
                if saved_or_present:
                    records_used += 1
                else:
                    records_skipped += 1
            except Exception as error:
                append_error(uuid, source, error)
                records_skipped += 1

    return records_used, records_skipped, clips_created


def cleanup_raw_artifacts() -> None:
    raw_root = RAW_DIR.resolve()
    for path in (ZIP_PATH, PART_PATH, EXTRACTED_DIR):
        resolved = path.resolve()
        if resolved.parent != raw_root:
            raise RuntimeError(f"Refusing cleanup outside raw/: {resolved}")
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()


def main() -> None:
    ffmpeg = require_ffmpeg()
    download_dataset()
    dataset_dir = extract_dataset()
    records_used, records_skipped, clips_created = prepare_dataset(dataset_dir, ffmpeg)
    print(f"Recordings used: {records_used}")
    print(f"Recordings skipped: {records_skipped}")
    print(f"Cough clips created: {clips_created}")
    cleanup_raw_artifacts()


if __name__ == "__main__":
    main()
