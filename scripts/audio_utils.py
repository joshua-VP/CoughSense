"""Shared audio preprocessing helpers for CoughSense dataset scripts."""

from pathlib import Path
from typing import Iterator

import librosa
import numpy as np
import soundfile as sf


SAMPLE_RATE = 16_000
CLIP_SECONDS = 1.0


def load_audio(path: str | Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Load audio as mono float32 at ``sample_rate`` and peak-normalise it."""
    audio, _ = librosa.load(str(path), sr=sample_rate, mono=True)
    audio = np.asarray(audio, dtype=np.float32)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 0.0:
        audio = audio / peak
    return audio


def cut_into_clips(
    audio: np.ndarray,
    sample_rate: int = SAMPLE_RATE,
    clip_seconds: float = CLIP_SECONDS,
) -> Iterator[np.ndarray]:
    """Yield consecutive, full-length clips; discard any incomplete tail."""
    samples_per_clip = int(round(sample_rate * clip_seconds))
    if samples_per_clip <= 0:
        raise ValueError("clip_seconds must produce at least one sample")
    for start in range(0, len(audio) - samples_per_clip + 1, samples_per_clip):
        yield audio[start : start + samples_per_clip]


def is_silent(clip: np.ndarray, energy_threshold: float = 1e-4) -> bool:
    """Return True when a clip's RMS energy is below the configurable threshold."""
    if clip.size == 0:
        return True
    rms = float(np.sqrt(np.mean(np.square(clip, dtype=np.float64))))
    return rms < energy_threshold


def save_clip(path: str | Path, clip: np.ndarray, sample_rate: int = SAMPLE_RATE) -> None:
    """Save a mono clip as 16-bit PCM WAV, creating parent directories as needed."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(destination), np.asarray(clip, dtype=np.float32), sample_rate, subtype="PCM_16")
