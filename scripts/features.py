"""Log-mel feature extraction shared by training, evaluation and the Streamlit app.

1 s of 16 kHz audio -> 49 frames x 40 mel bins (30 ms Hann window, 20 ms hop),
similar to the TFLM micro_speech frontend. Pure numpy (plus a mel filterbank
built once with librosa) so it is easy to re-implement on a microcontroller.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np

SAMPLE_RATE = 16_000
CLIP_SAMPLES = SAMPLE_RATE          # 1 s
WIN_LENGTH = 480                    # 30 ms
HOP_LENGTH = 320                    # 20 ms
N_FFT = 512
N_MELS = 40
FMIN, FMAX = 20.0, 8000.0
LOG_EPS = 1e-6
N_FRAMES = 1 + (CLIP_SAMPLES - WIN_LENGTH) // HOP_LENGTH   # 49
FEATURE_SHAPE = (N_FRAMES, N_MELS)                          # (49, 40)


@lru_cache(maxsize=1)
def _window() -> np.ndarray:
    return np.hanning(WIN_LENGTH + 1)[:-1].astype(np.float32)  # periodic Hann


@lru_cache(maxsize=1)
def _mel_filterbank() -> np.ndarray:
    import librosa
    fb = librosa.filters.mel(sr=SAMPLE_RATE, n_fft=N_FFT, n_mels=N_MELS, fmin=FMIN, fmax=FMAX)
    return fb.T.astype(np.float32)   # (257, 40)


def log_mel_batch(clips: np.ndarray) -> np.ndarray:
    """clips: (N, 16000) float in [-1, 1] -> (N, 49, 40) float32 log-mel."""
    clips = np.asarray(clips, dtype=np.float32)
    if clips.ndim == 1:
        clips = clips[None, :]
    if clips.shape[1] != CLIP_SAMPLES:
        raise ValueError(f"expected {CLIP_SAMPLES} samples per clip, got {clips.shape[1]}")
    idx = np.arange(WIN_LENGTH)[None, :] + HOP_LENGTH * np.arange(N_FRAMES)[:, None]  # (49, 480)
    frames = clips[:, idx] * _window()                                  # (N, 49, 480)
    power = np.abs(np.fft.rfft(frames, n=N_FFT, axis=-1)) ** 2          # (N, 49, 257)
    mel = power.astype(np.float32) @ _mel_filterbank()                  # (N, 49, 40)
    return np.log(mel + LOG_EPS).astype(np.float32)


def log_mel(clip: np.ndarray) -> np.ndarray:
    """One 1 s clip -> (49, 40)."""
    return log_mel_batch(clip)[0]
