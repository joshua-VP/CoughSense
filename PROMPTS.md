# CoughSense – Agent prompts

Run ONE step at a time. After each step: check the summary, play a few clips, then start the next.
In the chat, type: `Do Step N from @PROMPTS.md`

---

## Step 1: Project setup + ESC-50

I'm building **CoughSense**, a TinyML cough detector that will run on a microcontroller. Right now I only want to set up the project and prepare the first dataset. Do not train any model yet.

**1. Project setup**
- Create this folder structure: `raw/`, `processed/cough/`, `processed/not_cough/`, `scripts/`, `models/`
- Create a Python virtual environment called `venv` and install: numpy, pandas, librosa, soundfile, tqdm, requests
- Create a `requirements.txt` and a `.gitignore` that ignores `venv/`, `raw/` and `processed/`
- Create `scripts/audio_utils.py` with shared helper functions that ALL later dataset scripts must reuse:
  - load any audio file, convert to 16 kHz mono, normalise volume
  - cut audio into 1-second clips
  - an energy check to skip silent clips
  - save a clip as 16-bit wav

**2. Write `scripts/prepare_esc50.py`** that:
- Downloads the ESC-50 zip from https://github.com/karolpiczak/ESC-50/archive/master.zip into `raw/`. If the zip already exists in `raw/`, skip the download.
- Extracts it and reads `meta/esc50.csv`
- For every clip: use the helpers from `audio_utils.py` to resample to 16 kHz mono, normalise, cut the 5-second clip into 1-second clips, and skip silent ones
- Saves clips from the **"coughing"** category into `processed/cough/` and all other categories into `processed/not_cough/`
- Names files like `esc50_<originalname>_<index>.wav`
- Shows a progress bar, skips clips already processed (safe to re-run), and prints a summary: number of cough clips and not-cough clips
- After it finishes successfully, deletes the zip and the extracted folder, **only inside `raw/`**

**3.** Run the script and show me the summary.

Explain each step briefly as you go, because I'm learning.

---

## Step 2: COUGHVID

Now add the COUGHVID dataset. Reuse the helpers in `scripts/audio_utils.py`. Do not train any model yet.

Write `scripts/prepare_coughvid.py` that:
- Downloads `public_dataset_v3.zip` (about 2.3 GB) from Zenodo record 7024894 (https://zenodo.org/records/7024894) into `raw/`. If the zip already exists in `raw/`, skip the download. Show download progress and support resuming if possible.
- Extracts it and reads the metadata CSV (find the file containing `uuid` and `cough_detected` columns)
- Keeps only recordings with `cough_detected >= 0.8`
- Converts each `.webm` / `.ogg` file to audio using ffmpeg (check ffmpeg is installed first and tell me clearly if it is not)
- Cuts each recording into 1-second clips, **centred on the loud parts (cough bursts)**, and skips quiet clips. A cough recording's silent or background parts must NOT be saved as cough.
- Saves cough clips into `processed/cough/` named `coughvid_<uuid>_<index>.wav`
- Limits to at most 4 clips per recording so one person doesn't dominate the data
- Shows progress bars, skips files already processed (safe to stop and re-run), and handles corrupted files by skipping them and logging them to `scripts/coughvid_errors.txt`
- Prints a summary: recordings used, recordings skipped, cough clips created
- After it finishes successfully, deletes the zip and extracted files, **only inside `raw/`**

Run it and show me the summary. Explain briefly what you are doing.

---

## Step 3: Coswara

Now add the Coswara dataset from https://github.com/iiscleap/Coswara-Data. Reuse the helpers in `scripts/audio_utils.py`. Do not train any model yet.

My disk space is limited (about 20 GB free), so **do NOT clone or download the whole repository at once**. Process it one date folder at a time.

Write `scripts/prepare_coswara.py` that:
- Gets the list of date folders in the repo (e.g. `20200413/`). Use a sparse/partial git checkout or download one folder at a time, so only one folder is on disk at once.
- For each date folder: rebuild and extract its compressed archive (the repo's `extract_data.py` shows how the split archive parts are joined)
- For each participant inside, use only these files:
  - `cough-heavy`, `cough-shallow` → **cough** (cut into 1-second clips centred on the loud cough bursts, skip quiet parts)
  - `breathing-deep`, `breathing-shallow`, `counting-normal`, `counting-fast`, `vowel-a` → **not_cough** (cut into 1-second clips, skip silent ones)
- Ignores all other files
- Names clips `coswara_<participantID>_<recordingtype>_<index>.wav` so I can split train/test by person later
- After each date folder is processed, deletes that folder's raw files before moving to the next, **only inside `raw/`**
- Keeps a progress file (`scripts/coswara_done.txt`) of finished date folders, so if it stops I can re-run it and it continues where it left off
- Shows progress and prints a final summary: participants processed, cough clips, not-cough clips

Run it and show me the summary. This will take a few hours, so tell me before starting long downloads.

---

## Step 4: Check the full dataset

Write and run `scripts/dataset_summary.py` that:
- Counts clips in `processed/cough/` and `processed/not_cough/`, broken down by dataset (esc50 / coughvid / coswara)
- Counts the number of unique participants per dataset
- Checks every file is 16 kHz, mono, exactly 1 second, and lists any that are not
- Reports total disk space used by `processed/`
- Copies 10 random cough and 10 random not-cough clips into `processed/samples_to_listen/` so I can listen and check quality

Show me the results and tell me if the dataset looks balanced or if I need more cough or not-cough data.
