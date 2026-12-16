"""PlatformIO pre-build step: make sure TensorFlow Lite Micro is available.

The Arduino-ESP32 core does not include TensorFlow Lite Micro, so on the first build
this downloads Espressif's port (esp-tflite-micro) and its optimised kernels
(esp-nn, uses the ESP32-S3 vector instructions / the ESP32 MAC16 unit) at pinned
versions, keeps only the files the firmware needs and turns them into two local
PlatformIO libraries in firmware/lib/. Later builds reuse them (nothing downloaded).
The folders are gitignored; delete them to download again.
"""

import io
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

try:
    Import("env")  # noqa: F821  (provided by PlatformIO)
    PROJECT = Path(env.subst("$PROJECT_DIR"))  # noqa: F821
except NameError:  # run by hand: python tools/fetch_tflm.py
    PROJECT = Path(__file__).resolve().parents[1]

TFLM_TAG, ESPNN_TAG = "1.4.4", "1.6.0"
TFLM_URL = f"https://github.com/espressif/esp-tflite-micro/archive/refs/tags/v{TFLM_TAG}.zip"
ESPNN_URL = f"https://github.com/espressif/esp-nn/archive/refs/tags/v{ESPNN_TAG}.zip"
LIB = PROJECT / "lib"

# Kernels that esp-nn replaces (same list as esp-tflite-micro's CMakeLists.txt)
ESP_NN_KERNELS = ["add", "batch_matmul", "conv", "depthwise_conv", "fully_connected",
                  "hard_swish", "logistic", "quantize", "mul", "pad", "pooling", "reduce",
                  "softmax", "transpose"]
MICRO_SRCS = ["debug_log", "flatbuffer_conversions", "flatbuffer_utils", "memory_helpers",
              "micro_allocation_info", "micro_allocator", "micro_common", "micro_context",
              "micro_interpreter_context", "micro_interpreter_graph", "micro_interpreter",
              "micro_log", "micro_op_resolver", "micro_profiler", "micro_resource_variable",
              "micro_utils", "recording_micro_allocator", "system_setup"]

ESPNN_SELECT = r'''
# Picks the esp-nn sources for the board's chip (mirrors esp-nn's CMakeLists.txt).
import os
Import("env")
mcu = env.BoardConfig().get("build.mcu", "")
env.Append(CPPPATH=[os.path.join(env.subst("$PROJECT_DIR"), "lib", "esp-nn", "src", "common")])
common = %(common)r
s3 = %(s3)r
esp32 = %(esp32)r
files = common + (s3 if mcu == "esp32s3" else esp32 if mcu == "esp32" else [])
env.Replace(SRC_FILTER=["-<*>"] + ["+<%%s>" %% f for f in files])
env.Append(CCFLAGS=["-O2", "-Wno-unused-function"] + (["-mlongcalls", "-fno-unroll-loops"] if mcu == "esp32s3" else []))
'''


def download(url: str) -> zipfile.ZipFile:
    print(f"[fetch_tflm] downloading {url}")
    with urllib.request.urlopen(url, timeout=120) as r:
        return zipfile.ZipFile(io.BytesIO(r.read()))


def extract(zf: zipfile.ZipFile, prefix: str, dest: Path, keep) -> int:
    n = 0
    for name in zf.namelist():
        if not name.startswith(prefix) or name.endswith("/"):
            continue
        rel = name[len(prefix):]
        target = keep(rel)
        if target is None:
            continue
        out = dest / target
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(zf.read(name))
        n += 1
    return n


def fetch_tflm() -> None:
    dest = LIB / "esp-tflite-micro"
    if (dest / "library.json").exists():
        return
    shutil.rmtree(dest, ignore_errors=True)
    zf = download(TFLM_URL)
    prefix = f"esp-tflite-micro-{TFLM_TAG}/"

    def keep(rel: str):
        if rel.startswith("tensorflow/lite/micro/") and "/testing/" not in rel \
                and not rel.endswith("_test.cc") and "/testdata/" not in rel:
            return "src/" + rel
        if rel.startswith("signal/") and rel.endswith(".h"):   # declared by micro_ops.h (not compiled)
            return "src/" + rel
        if rel.startswith("third_party/flatbuffers/include/flatbuffers/"):
            return "src/" + rel[len("third_party/flatbuffers/include/"):]
        if rel in ("LICENSE",):
            return rel
        return None

    n = extract(zf, prefix, dest, keep)
    m = "tensorflow/lite/micro/"
    k = m + "kernels/"
    src_filter = (["-<*>"] + [f"+<{m}{s}.cc>" for s in MICRO_SRCS] + [f"+<{m}esp/micro_time.cc>"]
                  + [f"+<{k}*.cc>"] + [f"-<{k}{s}.cc>" for s in ESP_NN_KERNELS]
                  + [f"+<{k}esp_nn/*.cc>"]
                  + [f"+<{m}memory_planner/greedy_memory_planner.cc>",
                     f"+<{m}memory_planner/linear_memory_planner.cc>",
                     f"+<{m}arena_allocator/non_persistent_arena_buffer_allocator.cc>",
                     f"+<{m}arena_allocator/persistent_arena_buffer_allocator.cc>",
                     f"+<{m}arena_allocator/recording_single_arena_buffer_allocator.cc>",
                     f"+<{m}arena_allocator/single_arena_buffer_allocator.cc>"]
                  + [f"+<{k}internal/{s}.cc>" for s in
                     ("common", "portable_tensor_utils", "quantization_util", "tensor_ctypes")])
    manifest = {
        "name": "esp-tflite-micro",
        "version": TFLM_TAG,
        "description": "TensorFlow Lite Micro for ESP32 (Espressif port, downloaded by tools/fetch_tflm.py)",
        "license": "Apache-2.0",
        "frameworks": "*",
        "platforms": "espressif32",
        "dependencies": [{"name": "esp-nn"}],
        "build": {
            "srcFilter": src_filter,
            "flags": ["-DESP_NN", "-O2", "-Wno-unused-parameter", "-Wno-maybe-uninitialized",
                      "-Wno-missing-field-initializers", "-Wno-type-limits", "-Wno-nonnull",
                      "-Wno-strict-aliasing", "-Wno-return-type"],
        },
    }
    (dest / "library.json").write_text(json.dumps(manifest, indent=2))
    print(f"[fetch_tflm] esp-tflite-micro {TFLM_TAG}: {n} files -> {dest}")


def fetch_espnn() -> None:
    dest = LIB / "esp-nn"
    if (dest / "library.json").exists():
        return
    shutil.rmtree(dest, ignore_errors=True)
    zf = download(ESPNN_URL)
    prefix = f"esp-nn-{ESPNN_TAG}/"
    n = extract(zf, prefix, dest, lambda rel: rel if rel.startswith(("include/", "src/")) or rel == "LICENSE" else None)

    # Read the per-chip source lists from esp-nn's own CMakeLists.txt
    cmake = zf.read(prefix + "CMakeLists.txt").decode()

    def files_in(var: str) -> list[str]:
        start = cmake.index(f"set({var}")
        body = cmake[start:cmake.index(")", start)]
        return [line.strip().strip('"')[len("src/"):] for line in body.splitlines()[1:]
                if line.strip().startswith('"src/')]

    lists = {"common": files_in("c_srcs"), "s3": files_in("s3_srcs"), "esp32": files_in("esp32_srcs")}
    (dest / "select_sources.py").write_text(ESPNN_SELECT % lists)
    manifest = {
        "name": "esp-nn",
        "version": ESPNN_TAG,
        "description": "Espressif optimised NN kernels (downloaded by tools/fetch_tflm.py)",
        "license": "Apache-2.0",
        "frameworks": "*",
        "platforms": "espressif32",
        "build": {"includeDir": "include", "extraScript": "select_sources.py"},
    }
    (dest / "library.json").write_text(json.dumps(manifest, indent=2))
    print(f"[fetch_tflm] esp-nn {ESPNN_TAG}: {n} files, {len(lists['common'])} common + "
          f"{len(lists['s3'])} S3 + {len(lists['esp32'])} ESP32 sources -> {dest}")


fetch_espnn()
fetch_tflm()
