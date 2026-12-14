"""Prepare one-second cough and non-cough clips from the ESC-50 dataset."""

from pathlib import Path
import shutil
import zipfile

import pandas as pd
import requests
from tqdm import tqdm

from audio_utils import cut_into_clips, is_silent, load_audio, save_clip


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "raw"
ZIP_PATH = RAW_DIR / "esc50.zip"
EXTRACTED_DIR = RAW_DIR / "ESC-50-master"
DOWNLOAD_URL = "https://github.com/karolpiczak/ESC-50/archive/master.zip"


def download_dataset() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.exists():
        print(f"Using existing archive: {ZIP_PATH}")
        return

    print("Downloading ESC-50...")
    temporary_path = ZIP_PATH.with_suffix(".zip.part")
    existing_bytes = temporary_path.stat().st_size if temporary_path.exists() else 0
    headers = {"Range": f"bytes={existing_bytes}-"} if existing_bytes else {}
    response = requests.get(DOWNLOAD_URL, headers=headers, stream=True, timeout=60)
    response.raise_for_status()
    # Some servers ignore Range. In that case start over instead of corrupting the archive.
    append = existing_bytes > 0 and response.status_code == 206
    with temporary_path.open("ab" if append else "wb") as archive:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                archive.write(chunk)
    temporary_path.replace(ZIP_PATH)


def extract_dataset() -> Path:
    if EXTRACTED_DIR.exists():
        shutil.rmtree(EXTRACTED_DIR)
    with zipfile.ZipFile(ZIP_PATH) as archive:
        archive.extractall(RAW_DIR)
    if not (EXTRACTED_DIR / "meta" / "esc50.csv").is_file():
        raise FileNotFoundError(f"ESC-50 metadata not found under {EXTRACTED_DIR}")
    return EXTRACTED_DIR


def prepare_dataset(dataset_dir: Path) -> tuple[int, int]:
    metadata = pd.read_csv(dataset_dir / "meta" / "esc50.csv")
    audio_dir = dataset_dir / "audio"
    output_dirs = {
        True: ROOT / "processed" / "cough",
        False: ROOT / "processed" / "not_cough",
    }
    for output_dir in output_dirs.values():
        output_dir.mkdir(parents=True, exist_ok=True)

    for _, row in tqdm(metadata.iterrows(), total=len(metadata), desc="Preparing ESC-50"):
        source_name = str(row["filename"])
        destination_dir = output_dirs[str(row["category"]).lower() == "coughing"]
        audio = load_audio(audio_dir / source_name)
        for index, clip in enumerate(cut_into_clips(audio)):
            if is_silent(clip):
                continue
            destination = destination_dir / f"esc50_{Path(source_name).stem}_{index}.wav"
            if destination.exists():
                continue
            save_clip(destination, clip)

    cough_count = len(list(output_dirs[True].glob("esc50_*.wav")))
    not_cough_count = len(list(output_dirs[False].glob("esc50_*.wav")))
    return cough_count, not_cough_count


def main() -> None:
    download_dataset()
    dataset_dir = extract_dataset()
    cough_count, not_cough_count = prepare_dataset(dataset_dir)
    print(f"Cough clips: {cough_count}")
    print(f"Not-cough clips: {not_cough_count}")

    # Cleanup is restricted to paths under raw/ and runs only after successful preparation.
    if ZIP_PATH.parent == RAW_DIR and ZIP_PATH.exists():
        ZIP_PATH.unlink()
    if EXTRACTED_DIR.parent == RAW_DIR and EXTRACTED_DIR.exists():
        shutil.rmtree(EXTRACTED_DIR)


if __name__ == "__main__":
    main()
