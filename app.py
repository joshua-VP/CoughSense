"""CoughSense device simulator (Streamlit).

Run:  streamlit run app.py      (theme + HTTPS settings come from .streamlit/config.toml)
Simulates what the microcontroller does: 1 s window every 250 ms -> log-mel ->
int8 TFLite model -> smoothing -> debounce counter -> referral flag.

Audio sources:
  Upload file - upload an audio file or pick a demo recording, then "Run simulation"
  Live mic    - continuous counting from a (phone) microphone via WebRTC
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import os
import queue
import sys
import tempfile
import time
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import soundfile as sf
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

from audio_utils import load_audio  # noqa: E402  (same loader as training: 16 kHz mono, peak-normalised)
from features import FEATURE_SHAPE  # noqa: E402
from inference import (DETECT_THRESHOLD, REFRACTORY_S, SMOOTH_N, LiveCounter,  # noqa: E402
                       TFLiteCoughModel, run_session)

MODEL_PATH = Path(os.environ.get("COUGHSENSE_MODEL", ROOT / "models" / "coughsense_int8.tflite"))
INFO_PATH = ROOT / "models" / "model_info.json"
UPLOAD, LIVE = "📁 Upload file", "🎙️ Live mic"
LIVE_CHART_SECONDS = 30
DEFAULT_REFER_N = 6

# design colours (sky-blue scheme)
ACCENT, ORANGE, GRID, INK, MUTED = "#0B6FC4", "#C2410C", "#C9DFF0", "#0B2540", "#4A6380"
RAW_BLUE, THR_GREY = "#9CC7EA", "#4A6380"
MMSS_EXPR = ("floor(datum.value / 60) + ':' + (floor(datum.value % 60) < 10 ? '0' : '') "
             "+ floor(datum.value % 60)")

st.set_page_config(page_title="CoughSense simulator", page_icon="🫁", layout="wide",
                   initial_sidebar_state="collapsed")

# Fonts come from the theme (config.toml); this CSS never sets font-family on *, span or div,
# so Streamlit's Material icon font is left alone.
CSS = """
<style>
.stApp { background: #DCEFFC; }
header[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stStatusWidget"], #MainMenu, footer { display: none !important; }
[data-testid="stMainBlockContainer"], .block-container {
  max-width: 1320px !important; padding: 2rem 1.5rem 2rem !important; margin: 0 auto; }

/* icons: if the icon font ever fails to load, keep the fallback word inside one icon-sized box */
[data-testid="stIconMaterial"] { display: inline-block; max-width: 1.3em; overflow: hidden;
  white-space: nowrap; vertical-align: middle; }
/* upload button: draw the arrow ourselves so it never depends on the icon font */
[data-testid="stFileUploaderDropzone"] button [data-testid="stIconMaterial"] { display: none; }
[data-testid="stFileUploaderDropzone"] button::before { content: ""; width: 16px; height: 16px; margin-right: 6px;
  background: url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%230B2540' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'><path d='M12 16V4M6 10l6-6 6 6M4 20h16'/></svg>") no-repeat center / contain; }

/* cards: st.container(key="card_...") and HTML .cs-card */
[class*="st-key-card_"], .cs-card { background: #FFFFFF; border: 1px solid #C9DFF0; border-radius: 16px;
  padding: 20px; box-sizing: border-box; box-shadow: 0 2px 8px rgba(11,37,64,.06); }
.cs-card-title { font-size: 16px; font-weight: 600; color: #0B2540; margin: 0; }
.cs-muted { color: #4A6380; font-size: 13px; margin: 0; }
.cs-mono { font-family: 'IBM Plex Mono', monospace; }

/* header (on the page background) */
.cs-header { display: flex; justify-content: space-between; align-items: center; gap: 16px;
  flex-wrap: wrap; margin-bottom: 6px; }
.cs-brand { display: flex; align-items: center; gap: 14px; }
.cs-logo { width: 52px; height: 52px; border-radius: 14px; background: #0B6FC4; flex: none;
  display: flex; align-items: center; justify-content: center; }
.stApp .cs-title { color: #0B2540; font-size: 30px; font-weight: 600; line-height: 1.15; margin: 0; }
.stApp .cs-subtitle { color: #0B2540; font-size: 15px; margin: 3px 0 0; }
.cs-pills { display: flex; gap: 8px; flex-wrap: wrap; }
.cs-pill { background: #FFFFFF; color: #0B2540; border: 1px solid #C9DFF0; border-radius: 999px;
  padding: 6px 14px; font-size: 13px; font-weight: 500; white-space: nowrap; }
.cs-pill::before { content: ""; display: inline-block; width: 7px; height: 7px; border-radius: 50%;
  background: #0B6FC4; margin-right: 8px; vertical-align: middle; }

/* result row + bottom row: CSS grids -> equal heights, 16px gaps, reflow by available width */
/* Streamlit gives markdown blocks margin-bottom:-16px, which would glue the next card to these rows */
.cs-wrap { container-type: inline-size; padding-bottom: 16px; }
.cs-results { display: grid; grid-template-columns: 1fr 1fr 2fr; gap: 16px; }
.cs-bottom { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
@container (max-width: 760px) {
  .cs-results { grid-template-columns: 1fr 1fr; }
  .cs-results .cs-flag { grid-column: 1 / -1; }
}
@container (max-width: 640px) { .cs-bottom { grid-template-columns: 1fr; } }
@container (max-width: 420px) {
  .cs-results { grid-template-columns: 1fr; }
  .cs-big { font-size: 42px; }
}
.cs-stat, .cs-flag { border-radius: 16px; padding: 20px; box-sizing: border-box; min-width: 0; }
.cs-stat { background: #FFFFFF; border: 1px solid #C9DFF0; box-shadow: 0 2px 8px rgba(11,37,64,.06); }
.cs-label { color: #4A6380; font-size: 14px; font-weight: 500; }
.cs-big { font-family: 'IBM Plex Mono', monospace; font-size: 52px; font-weight: 500; color: #0B2540;
  line-height: 1.15; margin: 8px 0 4px; white-space: nowrap; }
.cs-sub { color: #4A6380; font-size: 13px; }
.cs-flag { display: flex; gap: 16px; align-items: center; border: 1px solid;
  box-shadow: 0 2px 8px rgba(11,37,64,.06); }
.cs-flag-icon { width: 46px; height: 46px; border-radius: 50%; flex: none; display: flex;
  align-items: center; justify-content: center; color: #FFFFFF; font-weight: 700; font-size: 22px; }
.cs-flag-title { font-size: 22px; font-weight: 600; line-height: 1.2; }
.cs-flag-text { font-size: 14px; margin-top: 6px; line-height: 1.45; }
.cs-flag--refer { background: #FFF2EA; border-color: #C2410C; color: #7C2D12; }
.cs-flag--refer .cs-flag-icon { background: #C2410C; }
.cs-flag--clear { background: #E3F0FB; border-color: #0B6FC4; color: #0B2540; }
.cs-flag--clear .cs-flag-icon { background: #0B6FC4; }
.cs-flag--idle { background: #FFFFFF; border-color: #C9DFF0; color: #4A6380; }
.cs-flag--idle .cs-flag-icon { background: #EEF6FD; color: #4A6380; }

/* chart card */
.cs-chart-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
.cs-legend { display: flex; gap: 14px; flex-wrap: wrap; font-size: 12px; color: #4A6380; }
.cs-legend span { display: inline-flex; align-items: center; gap: 6px; }
.cs-sw { display: inline-block; width: 18px; height: 0; border-top: 3px solid #0B6FC4; }
.cs-sw--raw { border-top: 1.5px solid #9CC7EA; }
.cs-sw--thr { border-top: 2px dashed #4A6380; }
.cs-sw--dot { width: 10px; height: 10px; border: none; border-radius: 50%; background: #C2410C; }
.cs-empty { height: 280px; display: flex; align-items: center; justify-content: center; text-align: center;
  background: #EEF6FD; border-radius: 12px; color: #4A6380; font-size: 14px; padding: 0 24px; }

/* inset boxes */
.cs-inset { background: #EEF6FD; border-radius: 12px; padding: 12px 14px; font-size: 14px; color: #0B2540; }
.cs-inset .cs-file { font-weight: 600; word-break: break-all; }
.cs-inset .cs-row { display: flex; justify-content: space-between; gap: 8px; margin-top: 4px; }

/* detection log */
.cs-log { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px;
  max-height: 236px; overflow-y: auto; margin-top: 10px; }
.cs-log-row { background: #EEF6FD; border-radius: 10px; padding: 8px 12px; display: flex;
  justify-content: space-between; gap: 8px; font-family: 'IBM Plex Mono', monospace; font-size: 13px; color: #0B2540; }
.cs-log-row b { color: #C2410C; font-weight: 600; }

/* "On the device" key/value list */
.cs-kv { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 10px 0 0; font-size: 14px; }
.cs-kv dt { color: #4A6380; }
.cs-kv dd { margin: 0; text-align: right; color: #0B2540; font-weight: 500; white-space: nowrap; }

/* slider rows: label left, value right on one line; Streamlit's floating value + ticks hidden */
.cs-slabel { display: flex; justify-content: space-between; align-items: baseline; gap: 8px;
  font-size: 14px; color: #0B2540; }
.cs-slabel .cs-mono { color: #0B6FC4; font-weight: 600; }
[data-testid="stSliderThumbValue"], [data-testid="stSliderTickBar"] { display: none !important; }

.stApp p.cs-footer { color: #0B2540; font-size: 14px; text-align: center; margin: 24px auto 0 !important;
  max-width: 820px; }

/* widgets inside cards */
[data-testid="stFileUploaderDropzone"] { background: #EEF6FD; border: 1px dashed #9CC7EA; border-radius: 12px; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color: #4A6380; }
.st-key-source_mode button[role="radio"] { background: #EEF6FD; color: #0B2540; }
.st-key-source_mode button[aria-checked="true"] { background: #0B6FC4 !important; color: #FFFFFF !important;
  border-color: #0B6FC4 !important; font-weight: 600; }
[data-testid="stExpander"] details { background: #FFFFFF; border: 1px solid #C9DFF0; border-radius: 16px; }

/* below 1100px the 1/4 settings column gets too narrow: stack the two main columns */
@media (max-width: 1100px) {
  .st-key-main_cols [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; row-gap: 16px !important; }
  .st-key-main_cols [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
    width: 100% !important; min-width: 100% !important; flex: 1 1 100% !important; }
}
@media (max-width: 640px) {
  .stApp .cs-title { font-size: 24px; }
  .cs-kv { font-size: 13px; gap: 8px 10px; }
}
</style>
"""

LOGO_SVG = ('<svg width="30" height="30" viewBox="0 0 30 30" fill="none" stroke="white" '
            'stroke-width="2.8" stroke-linecap="round"><path d="M3 15v0M8.5 11v8M14 5v20M19.5 9v12M25 13v4"/></svg>')


@st.cache_resource
def get_model() -> TFLiteCoughModel:
    return TFLiteCoughModel(MODEL_PATH)


@st.cache_data
def decode(data: bytes, suffix: str) -> np.ndarray:
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(data)
        tmp = f.name
    try:
        return load_audio(tmp)
    finally:
        Path(tmp).unlink(missing_ok=True)


# ---------------- small HTML builders ----------------
def esc(s) -> str:
    return html.escape(str(s))


def mmss(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 60}:{t % 60:02d}"


def fmt_duration(seconds: float) -> str:
    return mmss(seconds) + " min" if seconds >= 60 else f"{seconds:.1f} s"


def card_title(text: str) -> None:
    st.markdown(f'<p class="cs-card-title">{esc(text)}</p>', unsafe_allow_html=True)


def stat_html(label: str, value: str, sub: str, cls: str) -> str:
    return (f'<div class="cs-stat"><div class="cs-label">{esc(label)}</div>'
            f'<div class="cs-big cs-{cls}">{esc(value)}</div><div class="cs-sub">{esc(sub)}</div></div>')


def flag_html(count: int | None, refer_n: int, live: bool = False) -> str:
    if count is None:
        kind, icon, title = "idle", "…", "Waiting for audio"
        text = "Run a simulation or start a live session to screen a patient."
    elif count >= refer_n:
        kind, icon, title = "refer", "!", "Refer for check-up"
        text = (f"{count} coughs counted – at or above the referral limit of {refer_n}. "
                "A health worker should take a closer look.")
    else:
        kind, icon, title = "clear", "✓", "Clear" + (" so far" if live else "")
        text = f"{count} cough{'s' if count != 1 else ''} counted – below the referral limit of {refer_n}."
    return (f'<div class="cs-flag cs-flag--{kind}"><div class="cs-flag-icon">{icon}</div><div>'
            f'<div class="cs-flag-title">{esc(title)}</div><div class="cs-flag-text">{esc(text)}</div></div></div>')


def results_html(count_val: str, count_sub: str, rate_val: str, rate_sub: str, flag: str) -> str:
    return ('<div class="cs-wrap"><div class="cs-results">'
            + stat_html("Coughs counted", count_val, count_sub, "count")
            + stat_html("Cough rate", rate_val, rate_sub, "rate") + flag + '</div></div>')


def bottom_html(log: str, device: str) -> str:
    return ('<div class="cs-wrap"><div class="cs-bottom">'
            f'<div class="cs-card cs-card--log"><p class="cs-card-title">Detection log</p>{log}</div>'
            f'<div class="cs-card cs-card--device"><p class="cs-card-title">On the device</p>{device}</div>'
            '</div></div>')


def empty_chart_html(msg: str) -> str:
    return f'<div class="cs-empty">{esc(msg)}</div>'


def log_html(times, scores) -> str:
    if not len(times):
        return '<div class="cs-log"><div class="cs-muted">No coughs counted yet.</div></div>'
    rows = "".join(f'<div class="cs-log-row"><span><b>#{i + 1}</b> · {mmss(t)}</span><span>{s:.2f}</span></div>'
                   for i, (t, s) in enumerate(zip(times, scores)))
    return f'<div class="cs-log">{rows}</div>'


def score_chart(times, raw, smoothed, cough_times, cough_scores, thr, x_domain):
    df = pd.DataFrame({"t": times, "raw": raw, "score": smoothed})
    x = alt.X("t:Q", title=None, scale=alt.Scale(domain=x_domain, nice=False),
              axis=alt.Axis(labelExpr=MMSS_EXPR, tickMinStep=1))
    y_scale = alt.Scale(domain=[0, 1.04], nice=False)
    y_axis = alt.Axis(values=[0, 0.2, 0.4, 0.6, 0.8, 1.0], format=".1f", title=None)
    base = alt.Chart(df)
    tip = [alt.Tooltip("t:Q", title="time (s)", format=".2f"),
           alt.Tooltip("score:Q", title="model score", format=".2f"),
           alt.Tooltip("raw:Q", title="raw window score", format=".2f")]
    layers = [
        base.mark_area(color=ACCENT, opacity=0.10, clip=True).encode(
            x=x, y=alt.Y("score:Q", scale=y_scale, axis=y_axis)),
        base.mark_line(color=RAW_BLUE, strokeWidth=1.2, clip=True).encode(
            x=x, y=alt.Y("raw:Q", scale=y_scale)),
        base.mark_line(color=ACCENT, strokeWidth=2.5, clip=True).encode(
            x=x, y=alt.Y("score:Q", scale=y_scale), tooltip=tip),
        alt.Chart(pd.DataFrame({"y": [thr]})).mark_rule(
            color=THR_GREY, strokeDash=[6, 4], strokeWidth=1.5).encode(y=alt.Y("y:Q", scale=y_scale)),
    ]
    if len(cough_times):
        ev = pd.DataFrame({"t": cough_times, "s": cough_scores,
                           "cough": [f"#{i + 1}" for i in range(len(cough_times))],
                           "time": [mmss(t) for t in cough_times]})
        layers.append(alt.Chart(ev).mark_circle(
            color=ORANGE, size=120, opacity=1, stroke="white", strokeWidth=1.5, clip=True).encode(
            x=x, y=alt.Y("s:Q", scale=y_scale),
            tooltip=["cough", "time", alt.Tooltip("s:Q", title="score", format=".2f")]))
    return (alt.layer(*layers)
            .properties(height=280, background="white")
            .configure_view(stroke=None)
            .configure_axis(gridColor=GRID, domainColor=GRID, tickColor=GRID, labelColor=MUTED,
                            labelFont="IBM Plex Mono", labelFontSize=11))


def slider_row(label: str, key: str, fmt, help_text: str = "", **kwargs):
    """Slider with its label and current value on one line (value right-aligned)."""
    value = st.session_state.get(key, kwargs.get("value"))
    with st.container(gap=None, key=f"sl_{key}"):
        st.markdown(f'<div class="cs-slabel" title="{esc(help_text)}"><span>{esc(label)}</span>'
                    f'<span class="cs-mono">{esc(fmt(value))}</span></div>', unsafe_allow_html=True)
        return st.slider(label, key=key, label_visibility="collapsed", **kwargs)


# ---------------- page ----------------
st.markdown(CSS, unsafe_allow_html=True)

if not MODEL_PATH.exists():
    st.error("models/coughsense_int8.tflite not found – run scripts/train.py and scripts/quantize.py first.")
    st.stop()
model = get_model()
info = json.loads(INFO_PATH.read_text()) if INFO_PATH.exists() else {}


def device_html(ms_model: float | None, n_windows: int | None) -> str:
    rows = [("Model", "Tiny CNN (DS-CNN) · int8", False),
            ("Parameters", f"{info['params']:,}" if info else "–", True),
            ("Input", f"{FEATURE_SHAPE[0]} × {FEATURE_SHAPE[1]} log-mel", True),
            ("Model size", f"{model.size_kb:.1f} KB", True),
            ("Inference / window", f"{ms_model:.2f} ms" if ms_model is not None else "–", True),
            ("Windows processed", f"{n_windows:,}" if n_windows is not None else "–", True),
            ("Test accuracy (int8)",
             f"{info['int8_test_accuracy']:.1%} · F1 {info['int8_test_f1']:.3f}" if info else "–", True),
            ("Internet needed", "None", False)]
    items = "".join(f'<dt>{esc(k)}</dt><dd class="{"cs-mono" if mono else ""}">{esc(v)}</dd>'
                    for k, v, mono in rows)
    return f'<dl class="cs-kv">{items}</dl>'


st.markdown(
    '<div class="cs-header"><div class="cs-brand">'
    f'<div class="cs-logo">{LOGO_SVG}</div><div><p class="cs-title">CoughSense</p>'
    '<p class="cs-subtitle">Device simulator · cough counter for rural clinic screening</p></div></div>'
    '<div class="cs-pills"><span class="cs-pill">Offline · on-device</span>'
    '<span class="cs-pill">int8 TFLite model</span><span class="cs-pill">Audio never stored</span></div></div>',
    unsafe_allow_html=True)

with st.container(key="main_cols"):
    left, right = st.columns([1, 3], gap="medium")

# ======================= LEFT: inputs + settings =======================
audio = source_bytes = label = None
ctx = live_info_ph = None
with left:
    with st.container(key="card_audio"):
        card_title("1 · Patient audio")
        mode = st.segmented_control("Audio source", [UPLOAD, LIVE], default=UPLOAD, required=True,
                                    key="source_mode", label_visibility="collapsed", width="stretch")

        if mode == UPLOAD:
            def _use(source: str) -> None:
                """Remember which input the user touched last, so that one is analysed."""
                st.session_state["active_source"] = source

            upload = st.file_uploader("Upload a recording (WAV, MP3, M4A, OGG, FLAC)",
                                      type=["wav", "mp3", "m4a", "ogg", "flac", "webm"],
                                      on_change=_use, args=("upload",), label_visibility="collapsed")
            demo_dir = ROOT / "demo_audio"
            demos = sorted(p.name for p in demo_dir.glob("*.wav")) if demo_dir.exists() else []
            demo = (st.selectbox("…or a demo recording", ["(none)"] + demos, on_change=_use, args=("demo",))
                    if demos else "(none)")
            available = {}
            if upload is not None:
                available["upload"] = (upload.getvalue(), Path(upload.name).suffix.lower() or ".wav", upload.name)
            if demo != "(none)":
                available["demo"] = ((demo_dir / demo).read_bytes(), ".wav", demo)
            active = st.session_state.get("active_source")
            if active not in available:  # last-touched input was cleared: fall back to the other
                active = next(iter(available), None)

            if active is None:
                st.markdown('<div class="cs-inset"><span class="cs-muted">No recording selected – upload a file '
                            'or pick a demo recording.</span></div>', unsafe_allow_html=True)
            else:
                source_bytes, suffix, label = available[active]
                try:
                    audio = decode(source_bytes, suffix)
                    if audio.size == 0 or float(np.abs(audio).max()) == 0.0:
                        print(f"[CoughSense] {label!r}: decoded audio is empty or silent", flush=True)
                        st.warning(f"**{label}** contains no sound (empty or completely silent).")
                        audio = None
                except Exception as exc:
                    print(f"[CoughSense] could not decode {label!r} ({len(source_bytes)} bytes): {exc!r}",
                          flush=True)
                    st.error(f"Could not read **{label}** as audio: {exc}")
                    audio = None
                if audio is not None:
                    try:
                        i = sf.info(io.BytesIO(source_bytes))
                        orig = f"original: {i.samplerate / 1000:g} kHz · {'mono' if i.channels == 1 else 'stereo'}"
                    except Exception:
                        orig = "original format: compressed audio"
                    using = " (most recently used)" if len(available) > 1 else ""
                    st.markdown(
                        f'<div class="cs-inset"><div class="cs-file">{esc(label)}</div>'
                        f'<div class="cs-row"><span class="cs-mono">{fmt_duration(len(audio) / 16_000)}</span>'
                        f'<span class="cs-mono">16 kHz · mono</span></div>'
                        f'<div class="cs-muted">{esc(orig)}{using}</div></div>', unsafe_allow_html=True)
                    st.audio(source_bytes)
        else:
            from streamlit_webrtc import WebRtcMode, webrtc_streamer
            st.markdown('<p class="cs-muted">Press <b>START</b> and allow the microphone. Coughs are counted '
                        'continuously; audio is processed in memory and discarded – nothing is recorded.</p>',
                        unsafe_allow_html=True)
            ctx = webrtc_streamer(
                key="coughsense-live",
                mode=WebRtcMode.SENDONLY,
                audio_receiver_size=512,
                media_stream_constraints={
                    "video": False,
                    # browser "voice call" processing suppresses coughs – turn it off
                    "audio": {"echoCancellation": False, "noiseSuppression": False, "autoGainControl": False},
                },
                rtc_configuration={"iceServers": [{"urls": ["stun:stun.l.google.com:19302"]}]},
            )
            live_info_ph = st.empty()

    with st.container(key="card_settings"):
        card_title("2 · Device settings")
        det_thr = slider_row("Detection threshold", "det_thr", lambda v: f"{v:.2f}",
                             "A cough is counted when the smoothed model score crosses this value.",
                             min_value=0.50, max_value=0.95, value=DETECT_THRESHOLD, step=0.05)
        refer_n = slider_row("Refer if coughs ≥", "refer_n", lambda v: f"{v}",
                             "Number of counted coughs at which the patient is flagged for a check-up.",
                             min_value=1, max_value=30, value=DEFAULT_REFER_N)
        debounce = slider_row("Debounce", "debounce", lambda v: f"{v:.1f} s",
                              "After a count, new detections are ignored for this long.",
                              min_value=0.0, max_value=1.0, value=REFRACTORY_S, step=0.1)
        st.caption(f"Smoothing: mean of last {SMOOTH_N} windows · 1 s window, hop 250 ms")
        run_clicked = False
        if mode == UPLOAD:
            run_clicked = st.button("Run simulation", type="primary", width="stretch", disabled=audio is None)
        else:
            st.caption("Live mode runs continuously – press START in card 1.")

# ======================= RIGHT: results =======================
with right:
    results_ph = st.empty()
    with st.container(key="card_chart"):
        st.markdown('<div class="cs-chart-head"><p class="cs-card-title">Cough probability over time</p>'
                    '<div class="cs-legend"><span><i class="cs-sw"></i>Model score</span>'
                    '<span><i class="cs-sw cs-sw--raw"></i>Raw window score</span>'
                    '<span><i class="cs-sw cs-sw--thr"></i>Threshold</span>'
                    '<span><i class="cs-sw cs-sw--dot"></i>Counted cough</span></div></div>',
                    unsafe_allow_html=True)
        chart_ph = st.empty()
        chart_note_ph = st.empty()
    bottom_ph = st.empty()
    extras = st.container()


def render(d: dict | None, *, live: bool = False, running: bool = False, idle_msg: str = "") -> None:
    """Fill every result card from a session dict (None = no session yet)."""
    if d is None:
        results_ph.markdown(results_html("–", "no session yet", "–", "coughs per minute",
                                         flag_html(None, refer_n)), unsafe_allow_html=True)
        chart_ph.markdown(empty_chart_html(idle_msg), unsafe_allow_html=True)
        chart_note_ph.caption("1 s window, moved every 250 ms.")
        bottom_ph.markdown(bottom_html(log_html([], []), device_html(None, None)), unsafe_allow_html=True)
        return
    dur, count = d["duration_s"], d["count"]
    m, s = divmod(int(round(dur)), 60)
    if live and dur < 10:
        rate_val, rate_sub = "–", "coughs per minute (after 10 s)"
    else:
        rate_val, rate_sub = f"{count / max(dur, 1e-9) * 60:.1f}", "coughs per minute"
    results_ph.markdown(results_html(str(count), f"in {m} min {s} s session", rate_val, rate_sub,
                                     flag_html(count, refer_n, live=live and running)), unsafe_allow_html=True)
    t = np.asarray(d["times"])
    ct, cs = list(d["cough_times"]), list(d["cough_scores"])
    if len(t):
        if live:
            lo = max(0.0, dur - LIVE_CHART_SECONDS)
            keep = t >= lo
            vis = [(a, b) for a, b in zip(ct, cs) if a >= lo]
            chart = score_chart(t[keep], np.asarray(d["raw"])[keep], np.asarray(d["smoothed"])[keep],
                                [a for a, _ in vis], [b for _, b in vis], det_thr,
                                [lo, max(dur, LIVE_CHART_SECONDS)])
        else:
            chart = score_chart(t, d["raw"], d["smoothed"], ct, cs, det_thr, [0, max(dur, 1.0)])
        chart_ph.altair_chart(chart, width="stretch", theme=None)
    else:
        chart_ph.markdown(empty_chart_html("Listening… the first score appears after 1 s of audio."),
                          unsafe_allow_html=True)
    note = "1 s window, moved every 250 ms."
    if live:
        note += f" Showing the last {LIVE_CHART_SECONDS} s."
    chart_note_ph.caption(note + " Coughs need ~2 s between them to be counted separately.")
    bottom_ph.markdown(bottom_html(log_html(ct, cs), device_html(d["ms_per_window"], d["n_windows"])),
                       unsafe_allow_html=True)


def live_info(snap: dict | None, status: str, running: bool) -> None:
    if live_info_ph is None:
        return
    level = "–"
    if snap is not None and running:
        level = f"{20 * np.log10(max(snap['input_level'], 1e-9)):.0f} dBFS"
    live_info_ph.markdown(
        f'<div class="cs-inset"><div class="cs-file">{esc(status)}</div>'
        f'<div class="cs-row"><span>Mic level</span><span class="cs-mono">{level}</span></div>'
        '<div class="cs-muted">≈ −60 dBFS quiet room · below −85 dBFS = mic delivers silence</div></div>',
        unsafe_allow_html=True)


# ======================= fill results =======================
if mode == UPLOAD:
    file_key = hashlib.md5(source_bytes).hexdigest() if (audio is not None and source_bytes) else None
    if run_clicked and file_key:
        st.session_state["ran_key"] = file_key
    if file_key and st.session_state.get("ran_key") == file_key:
        res = run_session(model, audio, threshold=det_thr, refractory_s=debounce)
        duration = len(audio) / 16_000
        scores = [float(res.smoothed[int(np.argmin(np.abs(res.times - c)))]) for c in res.cough_times]
        print(f"[CoughSense] {label!r}: {duration:.1f} s, {res.count} cough(s) at "
              f"{[round(c, 1) for c in res.cough_times]}, max raw {res.raw.max():.2f}, "
              f"max smoothed {res.smoothed.max():.2f}, threshold {det_thr:.2f}, debounce {debounce:.1f}", flush=True)
        render({"duration_s": duration, "count": res.count, "times": res.times, "raw": res.raw,
                "smoothed": res.smoothed, "cough_times": res.cough_times, "cough_scores": scores,
                "ms_per_window": res.model_ms_per_window, "n_windows": len(res.times)})

        with extras.expander("Diagnostics (input level + model scores)", expanded=False):
            try:
                orig, orig_sr = sf.read(io.BytesIO(source_bytes), dtype="float32", always_2d=True)
                orig = orig.mean(axis=1)
                peak = float(np.abs(orig).max()) if orig.size else 0.0
                rms = float(np.sqrt(np.mean(orig ** 2))) if orig.size else 0.0
                d1, d2, d3 = st.columns(3)
                d1.metric("Input sample rate", f"{orig_sr} Hz")
                d2.metric("Input peak", f"{20 * np.log10(max(peak, 1e-9)):.1f} dBFS")
                d3.metric("Input RMS", f"{20 * np.log10(max(rms, 1e-9)):.1f} dBFS")
                if peak < 0.05:
                    st.warning("Very quiet input – the recording level may be too low.")
            except Exception as exc:  # compressed formats etc.
                st.caption(f"(could not read original input level: {exc})")
            i_max = int(np.argmax(res.raw))
            e1, e2, e3 = st.columns(3)
            e1.metric("Highest raw cough score", f"{res.raw[i_max]:.2f}", help=f"at {res.times[i_max]:.1f} s")
            e2.metric("Highest smoothed score", f"{res.smoothed.max():.2f}",
                      help=f"A cough is counted when this crosses {det_thr:.2f}")
            e3.metric("Feature extraction / window", f"{res.feature_ms_per_window:.2f} ms")
            hop = 160  # 10 ms envelope of the normalised audio the model hears
            n = len(audio) // hop
            env = np.abs(audio[: n * hop]).reshape(n, hop).max(axis=1)
            wave = pd.DataFrame({"t": np.arange(n) * hop / 16_000, "level": env})
            st.altair_chart(alt.Chart(wave).mark_area(color=ACCENT, opacity=0.5).encode(
                x=alt.X("t:Q", title=None, axis=alt.Axis(labelExpr=MMSS_EXPR, tickMinStep=1)),
                y=alt.Y("level:Q", scale=alt.Scale(domain=[0, 1]), title=None)
            ).properties(height=140, title="Waveform envelope (what the model hears)"), width="stretch")
    elif audio is not None:
        render(None, idle_msg="Press “Run simulation” to screen this recording.")
    else:
        render(None, idle_msg="Choose a recording in card 1, then press “Run simulation”.")

else:  # LIVE
    # one LiveCounter per session: new one on each START, kept across reruns while playing
    live = st.session_state.get("live")
    if ctx.state.playing and (live is None or not live["running"]):
        import av
        live = {"counter": LiveCounter(model, det_thr, debounce), "running": True,
                "resampler": av.AudioResampler(format="flt", layout="mono", rate=16_000)}
        st.session_state["live"] = live
        print("[CoughSense live] session started", flush=True)
    elif not ctx.state.playing and live is not None and live["running"]:
        live["running"] = False
        snap = live["counter"].snapshot()
        print(f"[CoughSense live] session ended: {snap['count']} cough(s) in {snap['duration_s']:.1f} s",
              flush=True)
    if live is not None:
        live["counter"].threshold, live["counter"].refractory_s = det_thr, debounce
        snap = live["counter"].snapshot()
        render(snap, live=True, running=live["running"])
        live_info(snap, "🎙️ Listening…" if live["running"] else "Session ended – press START for a new one.",
                  live["running"])
    else:
        render(None, idle_msg="Press START in card 1 to begin a live screening session.")
        live_info(None, "Not listening yet", False)

with extras.expander("About CoughSense", expanded=False):
    st.markdown(
        """
- **On-device:** a tiny int8 neural network (DS-CNN) small enough for a microcontroller
  listens in 1-second windows and counts coughs.
- **Offline:** no internet, phone or cloud needed – designed for rural clinics.
- **Private:** audio is processed on the device and never stored or sent anywhere; only a count is kept.
  (In this simulator, live audio is streamed to the computer running the app, processed in memory and discarded.)
- **Screening aid, not a diagnosis:** CoughSense does **not** detect TB, COVID or any disease.
  It only says *"this person coughed a lot – a clinician should take a look."*
- Trained on COUGHVID, Coswara and ESC-50 (cited in the project report).
"""
    )

st.markdown('<p class="cs-footer">CoughSense is a screening aid, not a diagnosis. It flags frequent coughing '
            'so a health worker can decide who needs a closer check-up.</p>', unsafe_allow_html=True)

# ---------------- live processing loop (must be last: it runs until STOP) ----------------
if mode == LIVE and ctx is not None and ctx.state.playing and st.session_state.get("live"):
    live = st.session_state["live"]
    counter, resampler = live["counter"], live["resampler"]
    last_ui, last_count = 0.0, counter.snapshot()["count"]
    while ctx.state.playing:
        if ctx.audio_receiver is None:
            time.sleep(0.1)
            continue
        try:
            frames = ctx.audio_receiver.get_frames(timeout=1)
        except queue.Empty:
            live_info(counter.snapshot(), "Connected, but no audio is arriving yet…", True)
            continue
        for frame in frames:
            for out in resampler.resample(frame):
                counter.push(out.to_ndarray().ravel())
        if time.time() - last_ui >= 0.5:
            snap = counter.snapshot()
            if snap["count"] != last_count:
                print(f"[CoughSense live] cough #{snap['count']} at {snap['cough_times'][-1]:.1f} s", flush=True)
                last_count = snap["count"]
            render(snap, live=True, running=True)
            live_info(snap, "🎙️ Listening…", True)
            last_ui = time.time()
