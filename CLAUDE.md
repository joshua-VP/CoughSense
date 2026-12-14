# CoughSense – Project Context

## What this project is
**CoughSense** is a TinyML college project (Semester 5, TinyML course) by Joshua.
It is a small, low-cost device for **rural clinics** that listens through a microphone, **detects coughs on-device**, **counts them**, and **flags patients for a check-up** if they cough a lot during a short screening session.

- Runs fully **offline** on a microcontroller – no internet, no phone, no cloud.
- **Privacy:** audio is processed on-device and never stored or transmitted; only a count is kept.
- It is a **screening aid, not a diagnostic tool**. It does not detect TB, COVID or any disease – it only says "this person coughs a lot, a clinician should look".

Datasets used (as specified in the project brief): **COUGHVID, Coswara** (public datasets), plus **ESC-50** for background/non-cough sounds.

## How the system works (target design)
```
Microphone (16 kHz) → 1 s sliding window (hop 250 ms) → log-mel / MFCC features
→ tiny int8 CNN → cough probability → smoothing + debounce counter → flag rule → OLED/LED
```
- **ML part:** binary classifier on 1-second windows: `cough` vs `not_cough`.
- **Non-ML part:** average the last 3–4 window scores; count a cough when the smoothed score crosses a threshold (e.g. 0.8); ignore new detections for ~0.4 s afterwards so one cough is counted once.
- **Flag rule:** after a 5–10 minute session, if cough count > N → "Refer for check-up" (N to be tuned).

## Target hardware (not finalised yet)
- **Option A (preferred for simplicity):** Arduino Nano 33 BLE Sense Rev2 – built-in PDM mic, 256 KB RAM, 1 MB flash.
- **Option B:** ESP32-S3 DevKit (with PSRAM) + INMP441 I2S MEMS mic.
- Extras: 0.96" SSD1306 I2C OLED, LEDs + 220 Ω resistors, push button (start/reset session), power bank or LiPo + TP4056.
- **Model budget:** aim for < ~100 KB model (int8) and < ~100 KB tensor arena, so it fits the Nano 33 BLE Sense.

## Environment
- **OS:** Windows. **IDE before this:** Google Antigravity (agent did the data prep). Now using Claude Code.
- **Project path:** `C:\Users\joshu\Documents\christunidocs\sem 5\tiny ml\coughsense`
  - ⚠️ The path contains **spaces** (`sem 5`, `tiny ml`) – always quote paths in shell commands.
- **Python:** virtual environment in `venv/`. Activate with `venv\Scripts\activate`.
- Installed so far: numpy, pandas, librosa, soundfile, tqdm, requests (see `requirements.txt`). **TensorFlow is not installed yet** – install it when training starts (use a Python version TensorFlow supports).
- **ffmpeg** is installed (used for COUGHVID .webm/.ogg conversion).
- **Disk:** only ~**20 GB free**. Be careful with anything large. `raw/` is for temporary downloads only and should be emptied after use.

## Folder structure
```
coughsense/
├── raw/                  # temporary downloads – currently EMPTY
├── processed/
│   ├── cough/            # 1 s cough clips (16 kHz mono 16-bit wav)
│   └── not_cough/        # 1 s non-cough clips
├── scripts/
│   ├── audio_utils.py        # shared helpers: load → 16 kHz mono, normalise, cut 1 s clips, silence/energy check, save wav
│   ├── prepare_esc50.py      # done
│   ├── prepare_coughvid.py   # done
│   ├── prepare_coswara.py    # done
│   ├── coughvid_errors.txt   # 0 errors logged
│   └── coswara_done.txt      # 43 date folders processed
├── models/               # empty – trained models go here
├── PROMPTS.md            # the step-by-step prompts used during data prep
├── requirements.txt
└── .gitignore            # ignores venv/, raw/, processed/
```
Read `scripts/audio_utils.py` for the exact preprocessing (normalisation method, energy threshold). **Any on-device feature extraction must match the training preprocessing.**

## Data preparation – COMPLETED
All clips: **16 kHz, mono, 16-bit WAV, 1 second.**

| Source | Cough clips | Not-cough clips | Notes |
|---|---|---|---|
| ESC-50 | 133 | 9,037 | "coughing" class → cough; all 49 other classes → not_cough. Silent windows dropped. |
| COUGHVID v3 | 44,267 | 0 | Kept only `cough_detected >= 0.8` (16,739 recordings used, 17,695 skipped). Clips centred on loud cough bursts, max 4 clips per recording. 0 corrupted. |
| Coswara | 15,842 | 38,605 | 43 date folders, ~2,750 participants. cough-heavy/cough-shallow → cough (centred on bursts). breathing-deep/shallow, counting-normal/fast, vowel-a → not_cough, **max 3 clips per recording**, spread across the recording. |
| **Total** | **≈ 60,242** | **≈ 47,642** | ≈ 108k clips, ≈ 3.5 GB |

### File naming (important for splitting)
- ESC-50: `esc50_<originalname>_<index>.wav` – original ESC-50 names look like `{fold}-{sourceID}-{take}-{class}`; clips from the same `sourceID` must stay in the same split.
- COUGHVID: `coughvid_<uuid>_<index>.wav` – group by `uuid` (one recording; COUGHVID has no reliable person ID).
- Coswara: `coswara_<participantID>_<recordingtype>_<index>.wav` – group by `participantID`.

## Next steps (in order)
1. **Dataset check** (`scripts/dataset_summary.py`): counts per dataset/class, unique groups, verify every file is 16 kHz / mono / exactly 1 s, total size, copy 10 random clips of each class to `processed/samples_to_listen/`.
2. **Train/val/test split by group** (participant / uuid / ESC-50 source ID) – **never** split by clip, to avoid leakage. Suggested 70/15/15. Save as a CSV manifest (`processed/splits.csv`) rather than copying files (disk space).
3. **Feature extraction:** log-mel spectrogram (start with ~40 mel bins, 30 ms window, 20 ms hop → ~49×40 per 1 s clip, similar to TFLM micro_speech). Prefer computing on the fly or storing one compact `.npy`, not image files. Must be reproducible on the microcontroller (TFLM audio frontend or matching implementation).
4. **Baselines:** simple MFCC + logistic regression, then a small **DS-CNN** (~20–50k params).
   - Augmentation: background-noise mixing at various SNRs (use not_cough clips / ESC-50 as noise), gain, time shift, SpecAugment.
   - Handle class imbalance with class weights or balanced sampling.
5. **Evaluation:** confusion matrix, F1, ROC with chosen threshold, results per dataset source (ESC-50 / COUGHVID / Coswara) to check generalisation; inspect errors (sneezes, laughter, throat-clearing).
6. **Quantise:** full int8 TFLite with a representative dataset; report accuracy before/after, model size, RAM.
7. **Deploy:** TFLite Micro on the chosen board; sliding window inference, smoothing, debounce counter, flag logic, OLED/LED output.
8. **Field test + report:** count error vs manual count, false alarms per hour in noisy rooms, latency, power.

## Known caveats
- Coughs are over-represented by COUGHVID (crowdsourced phone recordings). Watch that the model doesn't learn "COUGHVID microphone = cough" – check per-source metrics and mix in noise augmentation.
- Hard negatives (sneeze, laugh, throat clearing, crying baby) are limited – ESC-50 has some; consider recording extra real clinic/background audio later.
- ESC-50 is CC BY-NC (fine for a non-commercial college project). Coswara is CC BY 4.0. Cite all datasets in the report.

## How to work with me
- I'm **learning** – explain each step briefly in plain language as you go.
- Work **one step at a time**; show results and wait for my confirmation before moving on.
- **Ask before** long downloads, long training runs, or anything using lots of disk.
- **Never delete anything in `processed/`** unless I explicitly ask. Deleting is only OK inside `raw/`.
- Keep scripts in `scripts/`, reuse `audio_utils.py`, make scripts safe to re-run, and print a short summary at the end.
