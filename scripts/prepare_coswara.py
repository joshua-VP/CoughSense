"""Prepare Coswara one compressed date folder at a time."""

import argparse
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import StringIO
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
from typing import Any

import numpy as np
import requests
from tqdm import tqdm

from audio_utils import (
    SAMPLE_RATE,
    cut_into_clips,
    is_silent,
    load_audio,
    save_clip,
)


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "raw"
WORK_ROOT = RAW_DIR / "coswara_work"
DONE_FILE = Path(__file__).resolve().with_name("coswara_done.txt")
API_ROOT = "https://api.github.com/repos/iiscleap/Coswara-Data/contents"
BRANCH = "master"

COUGH_TYPES = {"cough-heavy", "cough-shallow"}
NOT_COUGH_TYPES = {
    "breathing-deep",
    "breathing-shallow",
    "counting-normal",
    "counting-fast",
    "vowel-a",
}
RECORDING_TYPES = COUGH_TYPES | NOT_COUGH_TYPES
CLIP_SAMPLES = SAMPLE_RATE
WINDOW_HOP_SAMPLES = SAMPLE_RATE // 5
FRAME_SAMPLES = SAMPLE_RATE // 10
FRAME_HOP_SAMPLES = SAMPLE_RATE // 20
COUGH_MIN_RMS = 0.02
COUGH_RELATIVE_RMS = 0.12


def github_json(url: str) -> Any:
    response = requests.get(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "CoughSense-dataset-prep"},
        timeout=(30, 60),
    )
    response.raise_for_status()
    return response.json()


def list_date_folders() -> list[str]:
    entries = github_json(f"{API_ROOT}?ref={BRANCH}")
    return sorted(
        entry["name"]
        for entry in entries
        if entry.get("type") == "dir" and re.fullmatch(r"\d{8}", entry.get("name", ""))
    )


def date_archive_parts(date: str) -> list[dict[str, Any]]:
    entries = github_json(f"{API_ROOT}/{date}?ref={BRANCH}")
    parts = [
        entry
        for entry in entries
        if entry.get("type") == "file"
        and re.fullmatch(rf"{re.escape(date)}\.tar\.gz\.[a-z]+", entry.get("name", ""))
        and entry.get("download_url")
    ]
    parts.sort(key=lambda entry: entry["name"])
    if not parts:
        raise FileNotFoundError(f"No split {date}.tar.gz parts found in the repository")
    return parts


def _safe_raw_child(path: Path) -> Path:
    resolved = path.resolve()
    raw_root = RAW_DIR.resolve()
    if resolved.parent != raw_root and raw_root not in resolved.parents:
        raise RuntimeError(f"Refusing to use a path outside raw/: {resolved}")
    return resolved


def _append_complete_part(part_path: Path, archive_path: Path) -> None:
    with part_path.open("rb") as source, archive_path.open("ab") as destination:
        shutil.copyfileobj(source, destination, length=1024 * 1024)
    part_path.unlink()


def rebuild_date_archive(date: str, parts: list[dict[str, Any]], work_dir: Path) -> Path:
    """Download split parts one at a time, resume partial parts, and concatenate them."""
    work_dir.mkdir(parents=True, exist_ok=True)
    archive_partial = work_dir / f"{date}.tar.gz.partial"
    archive_path = work_dir / f"{date}.tar.gz"
    total_size = sum(int(part.get("size", 0)) for part in parts)
    if not total_size:
        raise ValueError(f"GitHub did not provide the sizes for {date} archive parts")

    # If a stop occurred during concatenation, retain only the last complete split part.
    archive_size = archive_partial.stat().st_size if archive_partial.exists() else 0
    complete_prefix = 0
    complete_count = 0
    for part in parts:
        part_size = int(part["size"])
        if complete_prefix + part_size > archive_size:
            break
        complete_prefix += part_size
        complete_count += 1
    if archive_size != complete_prefix:
        with archive_partial.open("ab") as archive:
            archive.truncate(complete_prefix)

    pending_parts = parts[complete_count:]
    part_paths = {
        part["name"]: work_dir / f"{part['name']}.download.part" for part in pending_parts
    }
    for part in pending_parts:
        part_path = part_paths[part["name"]]
        if part_path.exists() and part_path.stat().st_size > int(part["size"]):
            part_path.unlink()
    partial_download_size = sum(
        path.stat().st_size for path in part_paths.values() if path.exists()
    )

    def download_part(part: dict[str, Any], progress: tqdm) -> None:
        expected_size = int(part["size"])
        part_path = part_paths[part["name"]]
        existing = part_path.stat().st_size if part_path.exists() else 0
        if existing == expected_size:
            return
        headers = {"Accept-Encoding": "identity"}
        if existing:
            headers["Range"] = f"bytes={existing}-"
        with requests.get(
            part["download_url"],
            headers=headers,
            stream=True,
            timeout=(30, 120),
        ) as response:
            response.raise_for_status()
            append = existing > 0 and response.status_code == 206
            if append:
                match = re.match(
                    r"bytes\s+(\d+)-\d+/\d+", response.headers.get("Content-Range", "")
                )
                if not match or int(match.group(1)) != existing:
                    append = False
            if not append and existing:
                progress.update(-existing)
            with part_path.open("ab" if append else "wb") as output:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        output.write(chunk)
                        progress.update(len(chunk))
        actual_size = part_path.stat().st_size
        if actual_size != expected_size:
            raise IOError(
                f"Incomplete {part['name']}: expected {expected_size} bytes, got {actual_size}; "
                "partial data is kept so the download can resume"
            )

    with tqdm(
        total=total_size,
        initial=complete_prefix + partial_download_size,
        desc=f"Download {date}",
        unit="B",
        unit_scale=True,
        unit_divisor=1024,
    ) as progress:
        with ThreadPoolExecutor(max_workers=min(4, len(pending_parts) or 1)) as executor:
            futures = [executor.submit(download_part, part, progress) for part in pending_parts]
            for future in as_completed(futures):
                future.result()
        for part in pending_parts:
            _append_complete_part(part_paths[part["name"]], archive_partial)

    archive_partial.replace(archive_path)
    return archive_path


def recording_identity(member_name: str) -> tuple[str, str] | None:
    path = PurePosixPath(member_name)
    if not path.name.lower().endswith(".wav"):
        return None
    stem = path.stem
    for recording_type in sorted(RECORDING_TYPES, key=len, reverse=True):
        if stem == recording_type and len(path.parts) > 1:
            participant_id = path.parts[-2]
            if participant_id:
                return participant_id, recording_type
        suffix = f"_{recording_type}"
        if stem.endswith(suffix):
            participant_id = stem[: -len(suffix)]
            if participant_id:
                return participant_id, recording_type
    return None


def select_loud_cough_clips(audio: np.ndarray) -> list[np.ndarray]:
    """Select loud, non-overlapping one-second windows around cough bursts."""
    if len(audio) < CLIP_SAMPLES:
        return []
    frame_starts = range(0, len(audio) - FRAME_SAMPLES + 1, FRAME_HOP_SAMPLES)
    frame_rms = np.asarray(
        [
            np.sqrt(np.mean(np.square(audio[start : start + FRAME_SAMPLES], dtype=np.float64)))
            for start in frame_starts
        ]
    )
    if frame_rms.size == 0:
        return []
    background_rms = float(np.percentile(frame_rms, 20))
    burst_threshold = max(COUGH_MIN_RMS, background_rms * 2.0)

    starts = list(range(0, len(audio) - CLIP_SAMPLES + 1, WINDOW_HOP_SAMPLES))
    final_start = len(audio) - CLIP_SAMPLES
    if starts[-1] != final_start:
        starts.append(final_start)
    candidates: list[tuple[float, int]] = []
    for start in starts:
        clip = audio[start : start + CLIP_SAMPLES]
        rms = float(np.sqrt(np.mean(np.square(clip, dtype=np.float64))))
        candidates.append((rms, start))

    loudest_rms = max(rms for rms, _ in candidates)
    threshold = max(COUGH_MIN_RMS, loudest_rms * COUGH_RELATIVE_RMS)
    selected: list[tuple[float, int]] = []
    for rms, start in sorted(candidates, reverse=True):
        clip = audio[start : start + CLIP_SAMPLES]
        if rms < threshold or is_silent(clip, COUGH_MIN_RMS):
            continue
        first_frame = start // FRAME_HOP_SAMPLES
        last_frame = min(len(frame_rms), (start + CLIP_SAMPLES) // FRAME_HOP_SAMPLES + 1)
        if float(np.max(frame_rms[first_frame:last_frame])) < burst_threshold:
            continue
        if any(abs(start - prior_start) < CLIP_SAMPLES for _, prior_start in selected):
            continue
        selected.append((rms, start))
    return [audio[start : start + CLIP_SAMPLES] for _, start in sorted(selected, key=lambda item: item[1])]


def select_spread_not_cough_clips(audio: np.ndarray, maximum: int = 3) -> list[tuple[int, np.ndarray]]:
    """Return at most ``maximum`` non-silent clips spread across the recording."""
    candidates = [
        (index, clip)
        for index, clip in enumerate(cut_into_clips(audio))
        if not is_silent(clip)
    ]
    if len(candidates) <= maximum:
        return candidates
    positions = np.rint(np.linspace(0, len(candidates) - 1, num=maximum)).astype(int)
    return [candidates[position] for position in positions]


def parse_coswara_filename(path: Path) -> tuple[str, str, int] | None:
    """Parse participant ID, recording type, and clip index from a Coswara filename."""
    if not path.name.startswith("coswara_") or path.suffix.lower() != ".wav":
        return None
    stem = path.stem[len("coswara_") :]
    for recording_type in sorted(RECORDING_TYPES, key=len, reverse=True):
        marker = f"_{recording_type}_"
        if marker not in stem:
            continue
        participant_id, index_text = stem.rsplit(marker, 1)
        if participant_id and index_text.isdigit():
            return participant_id, recording_type, int(index_text)
    return None


def trim_existing_not_cough(maximum: int = 3) -> int:
    """Keep at most ``maximum`` spread-index clips per person and not-cough type."""
    not_cough_dir = ROOT / "processed" / "not_cough"
    directory = not_cough_dir.resolve()
    groups: dict[tuple[str, str], list[tuple[int, Path]]] = {}
    for path in not_cough_dir.glob("coswara_*.wav"):
        parsed = parse_coswara_filename(path)
        if parsed is None:
            continue
        participant_id, recording_type, clip_index = parsed
        if recording_type in NOT_COUGH_TYPES:
            groups.setdefault((participant_id, recording_type), []).append((clip_index, path))

    deleted = 0
    for clips in groups.values():
        clips.sort(key=lambda item: (item[0], item[1].name))
        if len(clips) <= maximum:
            continue
        kept_positions = set(
            np.rint(np.linspace(0, len(clips) - 1, num=maximum)).astype(int).tolist()
        )
        for position, (_, path) in enumerate(clips):
            if position in kept_positions:
                continue
            if path.resolve().parent != directory or not path.name.startswith("coswara_"):
                raise RuntimeError(f"Refusing to delete a file outside Coswara not-cough output: {path}")
            path.unlink()
            deleted += 1
    return deleted


def date_participant_ids(date: str) -> set[str]:
    entries = github_json(f"{API_ROOT}/{date}?ref={BRANCH}")
    metadata_entry = next(
        (entry for entry in entries if entry.get("name") == f"{date}.csv" and entry.get("download_url")),
        None,
    )
    if metadata_entry is None:
        raise FileNotFoundError(f"Could not find {date}.csv in the Coswara repository")
    response = requests.get(metadata_entry["download_url"], timeout=(30, 60))
    response.raise_for_status()
    reader = csv.DictReader(StringIO(response.text))
    if not reader.fieldnames or "id" not in reader.fieldnames:
        raise ValueError(f"{date}.csv does not contain an id column")
    return {row["id"].strip() for row in reader if row.get("id", "").strip()}


def date_clip_counts(date: str, participant_ids: set[str]) -> tuple[int, int]:
    cough_count = 0
    not_cough_count = 0
    for path in (ROOT / "processed" / "cough").glob("coswara_*.wav"):
        parsed = parse_coswara_filename(path)
        if parsed and parsed[0] in participant_ids and parsed[1] in COUGH_TYPES:
            cough_count += 1
    for path in (ROOT / "processed" / "not_cough").glob("coswara_*.wav"):
        parsed = parse_coswara_filename(path)
        if parsed and parsed[0] in participant_ids and parsed[1] in NOT_COUGH_TYPES:
            not_cough_count += 1
    return cough_count, not_cough_count


def print_trial_folder_counts(dates: list[str]) -> None:
    for date in dates:
        participant_ids = date_participant_ids(date)
        cough_count, not_cough_count = date_clip_counts(date, participant_ids)
        print(
            f"{date}: participants={len(participant_ids)}, cough clips={cough_count}, "
            f"not-cough clips={not_cough_count}"
        )


def process_date(date: str, archive_path: Path) -> tuple[set[str], int, int]:
    cough_dir = ROOT / "processed" / "cough"
    not_cough_dir = ROOT / "processed" / "not_cough"
    cough_dir.mkdir(parents=True, exist_ok=True)
    not_cough_dir.mkdir(parents=True, exist_ok=True)
    participants: set[str] = set()
    cough_count = 0
    not_cough_count = 0
    extraction_path = _safe_raw_child(WORK_ROOT / date / "current_audio.wav")

    with tarfile.open(archive_path, mode="r:gz") as archive:
        wanted_members = [
            member
            for member in archive.getmembers()
            if member.isfile() and recording_identity(member.name) is not None
        ]
        for member in tqdm(wanted_members, desc=f"Processing {date}", unit="recording"):
            identity = recording_identity(member.name)
            if identity is None:
                continue
            participant_id, recording_type = identity
            source = archive.extractfile(member)
            if source is None:
                continue
            with source, extraction_path.open("wb") as extracted:
                shutil.copyfileobj(source, extracted, length=1024 * 1024)
            try:
                audio = load_audio(extraction_path)
                participants.add(participant_id)
                if recording_type in COUGH_TYPES:
                    clips = select_loud_cough_clips(audio)
                    output_dir = cough_dir
                    for index, clip in enumerate(clips):
                        destination = output_dir / (
                            f"coswara_{participant_id}_{recording_type}_{index}.wav"
                        )
                        if destination.exists():
                            continue
                        save_clip(destination, clip)
                        cough_count += 1
                else:
                    output_dir = not_cough_dir
                    for index, clip in select_spread_not_cough_clips(audio):
                        destination = output_dir / (
                            f"coswara_{participant_id}_{recording_type}_{index}.wav"
                        )
                        if destination.exists():
                            continue
                        save_clip(destination, clip)
                        not_cough_count += 1
            except Exception as error:
                tqdm.write(f"Skipping unreadable recording {member.name}: {error}")
            finally:
                extraction_path.unlink(missing_ok=True)

    return participants, cough_count, not_cough_count


def read_done_dates() -> set[str]:
    if not DONE_FILE.exists():
        return set()
    return {line.strip() for line in DONE_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}


def mark_date_done(date: str) -> None:
    DONE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with DONE_FILE.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{date}\n")


def cleanup_date_work(date: str) -> None:
    work_dir = WORK_ROOT / date
    resolved = work_dir.resolve()
    raw_root = RAW_DIR.resolve()
    if raw_root not in resolved.parents or resolved.parent != WORK_ROOT.resolve():
        raise RuntimeError(f"Refusing to delete outside this date's raw work folder: {resolved}")
    if work_dir.exists():
        shutil.rmtree(work_dir)
    if WORK_ROOT.exists() and not any(WORK_ROOT.iterdir()):
        WORK_ROOT.rmdir()


def run(max_dates: int | None = None) -> tuple[int, int, int]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dates = list_date_folders()
    done = read_done_dates()
    pending = [date for date in dates if date not in done]
    if max_dates is not None:
        pending = pending[:max_dates]

    participants: set[str] = set()
    cough_clips = 0
    not_cough_clips = 0
    for date in tqdm(pending, desc="Coswara date folders", unit="date"):
        work_dir = WORK_ROOT / date
        try:
            parts = date_archive_parts(date)
            archive_path = rebuild_date_archive(date, parts, work_dir)
            date_participants, date_cough, date_not_cough = process_date(date, archive_path)
            participants.update(date_participants)
            cough_clips += date_cough
            not_cough_clips += date_not_cough
            cleanup_date_work(date)
            mark_date_done(date)
        except Exception:
            # Leave this date's raw work folder intact so the download can resume.
            raise
    return len(participants), cough_clips, not_cough_clips


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max-dates",
        type=int,
        default=None,
        help="Process at most this many unfinished date folders (use 2 for the requested trial).",
    )
    parser.add_argument(
        "--trim-existing-not-cough",
        action="store_true",
        help="Trim existing Coswara not-cough clips and report the two trial folder counts, then exit.",
    )
    args = parser.parse_args()
    if args.trim_existing_not_cough:
        deleted = trim_existing_not_cough()
        print(f"Deleted extra Coswara not-cough clips: {deleted}")
        print_trial_folder_counts(["20200413", "20200415"])
        return
    participants, cough_clips, not_cough_clips = run(args.max_dates)
    print(f"Participants processed: {participants}")
    print(f"Cough clips created: {cough_clips}")
    print(f"Not-cough clips created: {not_cough_clips}")


if __name__ == "__main__":
    main()
