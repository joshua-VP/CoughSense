"""Device-style inference shared by quantize.py and app.py.

TFLiteCoughModel   runs the int8 .tflite model on (N, 49, 40) log-mel features.
run_session        simulates the device: 1 s window every 250 ms -> score ->
                   smoothing over last 3 scores -> threshold crossing -> 0.4 s refractory.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from features import CLIP_SAMPLES, SAMPLE_RATE, log_mel_batch

HOP_SAMPLES = SAMPLE_RATE // 4      # 250 ms
SMOOTH_N = 3
DETECT_THRESHOLD = 0.8
REFRACTORY_S = 0.4


def _interpreter_class():
    try:
        from ai_edge_litert.interpreter import Interpreter  # newer, lighter runtime
        return Interpreter
    except ImportError:
        import tensorflow as tf
        return tf.lite.Interpreter


class TFLiteCoughModel:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.size_kb = self.path.stat().st_size / 1024
        self.interp = _interpreter_class()(model_path=str(self.path))
        self.interp.allocate_tensors()
        self.inp = self.interp.get_input_details()[0]
        self.out = self.interp.get_output_details()[0]
        self.in_scale, self.in_zero = self.inp["quantization"]
        self.out_scale, self.out_zero = self.out["quantization"]

    def predict(self, feats: np.ndarray) -> tuple[np.ndarray, float]:
        """feats (N, 49, 40) float -> (probs (N,), mean ms per window)."""
        probs = np.empty(len(feats), dtype=np.float32)
        t0 = time.perf_counter()
        for i, f in enumerate(feats):
            x = f[None].astype(np.float32)
            if self.inp["dtype"] == np.int8:
                x = np.clip(np.round(x / self.in_scale + self.in_zero), -128, 127).astype(np.int8)
            self.interp.set_tensor(self.inp["index"], x)
            self.interp.invoke()
            y = self.interp.get_tensor(self.out["index"]).astype(np.float32)
            if self.out["dtype"] == np.int8:
                y = (y - self.out_zero) * self.out_scale
            probs[i] = float(y.ravel()[0])
        ms = (time.perf_counter() - t0) * 1000 / max(len(feats), 1)
        return probs, ms


@dataclass
class SessionResult:
    times: np.ndarray                    # window centre times (s)
    raw: np.ndarray                      # raw score per window
    smoothed: np.ndarray                 # mean of last SMOOTH_N scores
    cough_times: list[float] = field(default_factory=list)
    model_ms_per_window: float = 0.0     # TFLite invoke time only
    feature_ms_per_window: float = 0.0   # log-mel time

    @property
    def count(self) -> int:
        return len(self.cough_times)


def sliding_windows(audio: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """audio (16 kHz mono) -> windows (N, 16000) and their centre times."""
    if len(audio) < CLIP_SAMPLES:
        audio = np.pad(audio, (0, CLIP_SAMPLES - len(audio)))
    starts = np.arange(0, len(audio) - CLIP_SAMPLES + 1, HOP_SAMPLES)
    windows = np.stack([audio[s:s + CLIP_SAMPLES] for s in starts])
    return windows, (starts + CLIP_SAMPLES / 2) / SAMPLE_RATE


def count_coughs(times, smoothed, threshold=DETECT_THRESHOLD, refractory_s=REFRACTORY_S):
    """Count upward crossings of the threshold, ignoring any within refractory_s of the last count."""
    events, last, prev = [], -1e9, 0.0
    for t, s in zip(times, smoothed):
        if s >= threshold and prev < threshold and (t - last) >= refractory_s:
            events.append(float(t))
            last = t
        prev = s
    return events


class LiveCounter:
    """Streaming version of run_session for live microphone audio.

    Feed 16 kHz mono float chunks of any size with push(); every 250 ms of new audio
    one 1 s window is scored, smoothed and counted exactly like run_session.
    Normalisation: training clips were peak-normalised per recording, which is
    impossible live, so each window is divided by a running peak (the loudest level
    heard so far, decaying with a 30 s half-life, never below PEAK_FLOOR).
    """

    PEAK_FLOOR = 0.01          # don't amplify near-silence more than 40 dB
    PEAK_HALF_LIFE_S = 30.0
    HISTORY_S = 60.0           # keep this much score history for the live chart

    def __init__(self, model: TFLiteCoughModel, threshold: float = DETECT_THRESHOLD,
                 refractory_s: float = REFRACTORY_S):
        import threading
        self.model, self.threshold, self.refractory_s = model, threshold, refractory_s
        self.lock = threading.Lock()
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_start = 0               # absolute sample index of buf[0]
        self.next_window = 0             # absolute start sample of the next window
        self.total_samples = 0
        self.peak = self.PEAK_FLOOR
        self.times: list[float] = []
        self.raw: list[float] = []
        self.smoothed: list[float] = []
        self.cough_times: list[float] = []
        self.cough_scores: list[float] = []   # smoothed score at the moment each cough was counted
        self.input_level = 0.0           # peak of the latest 250 ms before normalisation
        self._prev_smoothed = 0.0
        self._last_count_t = -1e9
        self._ms_total, self._n_windows = 0.0, 0

    def push(self, samples: np.ndarray) -> None:
        samples = np.asarray(samples, dtype=np.float32).ravel()
        with self.lock:
            self.buf = np.concatenate([self.buf, samples])
            self.total_samples += len(samples)
            while self.next_window + CLIP_SAMPLES <= self.buf_start + len(self.buf):
                s = self.next_window - self.buf_start
                self._score_window(self.buf[s:s + CLIP_SAMPLES], self.next_window)
                self.next_window += HOP_SAMPLES
            drop = self.next_window - self.buf_start          # samples no window needs any more
            if drop > 0:
                self.buf = self.buf[drop:]
                self.buf_start += drop

    def _score_window(self, window: np.ndarray, start: int) -> None:
        newest = window[-HOP_SAMPLES:]
        self.input_level = float(np.abs(newest).max())
        decay = 0.5 ** ((HOP_SAMPLES / SAMPLE_RATE) / self.PEAK_HALF_LIFE_S)
        self.peak = max(self.PEAK_FLOOR, self.peak * decay, float(np.abs(window).max()))
        feats = log_mel_batch(window / self.peak)
        t0 = time.perf_counter()                      # time the model only (same as run_session)
        prob, _ = self.model.predict(feats)
        self._ms_total += (time.perf_counter() - t0) * 1000
        self._n_windows += 1
        t = (start + CLIP_SAMPLES / 2) / SAMPLE_RATE
        self.times.append(t)
        self.raw.append(float(prob[0]))
        sm = float(np.mean(self.raw[-SMOOTH_N:]))
        self.smoothed.append(sm)
        if sm >= self.threshold and self._prev_smoothed < self.threshold \
                and (t - self._last_count_t) >= self.refractory_s:
            self.cough_times.append(t)
            self.cough_scores.append(sm)
            self._last_count_t = t
        self._prev_smoothed = sm
        keep = int(self.HISTORY_S * SAMPLE_RATE / HOP_SAMPLES)
        if len(self.times) > keep:            # trim chart history (count is unaffected)
            del self.times[:-keep], self.raw[:-keep], self.smoothed[:-keep]

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "duration_s": self.total_samples / SAMPLE_RATE,
                "count": len(self.cough_times),
                "cough_times": list(self.cough_times),
                "times": np.array(self.times), "raw": np.array(self.raw),
                "smoothed": np.array(self.smoothed),
                "input_level": self.input_level,
                "ms_per_window": self._ms_total / max(self._n_windows, 1),
                "latest_score": self.smoothed[-1] if self.smoothed else 0.0,
                "cough_scores": list(self.cough_scores),
                "n_windows": self._n_windows,
            }


def run_session(model: TFLiteCoughModel, audio: np.ndarray,
                threshold: float = DETECT_THRESHOLD,
                refractory_s: float = REFRACTORY_S) -> SessionResult:
    windows, times = sliding_windows(audio)
    t0 = time.perf_counter()
    feats = log_mel_batch(windows)
    feat_ms = (time.perf_counter() - t0) * 1000 / len(windows)
    raw, model_ms = model.predict(feats)
    smoothed = np.array([raw[max(0, i - SMOOTH_N + 1):i + 1].mean() for i in range(len(raw))])
    return SessionResult(times, raw, smoothed, count_coughs(times, smoothed, threshold, refractory_s),
                         model_ms, feat_ms)
