"""Full-integer (int8) quantisation of the trained model + before/after comparison.

Outputs: models/coughsense_int8.tflite, models/metrics_int8.json,
         models/model_info.json (summary the Streamlit app displays).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import tensorflow as tf

from evaluate_utils import evaluate_and_report
from inference import TFLiteCoughModel

ROOT = Path(__file__).resolve().parents[1]
FEAT_DIR = ROOT / "processed" / "features"
MODEL_DIR = ROOT / "models"
TFLITE_PATH = MODEL_DIR / "coughsense_int8.tflite"
N_REPRESENTATIVE = 500


def main() -> None:
    model = tf.keras.models.load_model(MODEL_DIR / "coughsense_float.keras")
    tr = np.load(FEAT_DIR / "train.npz", allow_pickle=True)
    te = np.load(FEAT_DIR / "test.npz", allow_pickle=True)
    rng = np.random.default_rng(42)
    rep = tr["X"][rng.choice(len(tr["X"]), N_REPRESENTATIVE, replace=False)].astype(np.float32)

    def representative_dataset():
        for x in rep:
            yield [x[None]]

    converter = tf.lite.TFLiteConverter.from_keras_model(model)
    converter.optimizations = [tf.lite.Optimize.DEFAULT]
    converter.representative_dataset = representative_dataset
    converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
    converter.inference_input_type = tf.int8
    converter.inference_output_type = tf.int8
    TFLITE_PATH.write_bytes(converter.convert())

    Xte, yte, src = te["X"].astype(np.float32), te["y"], te["source"]
    float_probs = model.predict(Xte, batch_size=512, verbose=0).ravel()
    float_m = evaluate_and_report(yte, float_probs, src, "Float model (test)")

    tfl = TFLiteCoughModel(TFLITE_PATH)
    int8_probs, ms = tfl.predict(Xte)
    int8_m = evaluate_and_report(yte, int8_probs, src, "Int8 TFLite (test)",
                                 MODEL_DIR / "confusion_matrix_int8.png")
    int8_m["ms_per_window_pc"] = ms
    (MODEL_DIR / "metrics_int8.json").write_text(json.dumps(int8_m, indent=2))

    float_kb = (MODEL_DIR / "coughsense_float.keras").stat().st_size / 1024
    info = {
        "params": int(model.count_params()),
        "int8_size_kb": round(tfl.size_kb, 1),
        "float_keras_size_kb": round(float_kb, 1),
        "float_test_accuracy": round(float_m["accuracy"], 4),
        "int8_test_accuracy": round(int8_m["accuracy"], 4),
        "float_test_f1": round(float_m["f1"], 4),
        "int8_test_f1": round(int8_m["f1"], 4),
        "agreement_float_vs_int8": round(float(((float_probs >= .5) == (int8_probs >= .5)).mean()), 4),
        "n_test": int(len(yte)),
    }
    (MODEL_DIR / "model_info.json").write_text(json.dumps(info, indent=2))
    print("\n=== Quantisation summary ===")
    print(f"accuracy  float {info['float_test_accuracy']:.4f}  ->  int8 {info['int8_test_accuracy']:.4f}")
    print(f"F1        float {info['float_test_f1']:.4f}  ->  int8 {info['int8_test_f1']:.4f}")
    print(f"float/int8 prediction agreement: {info['agreement_float_vs_int8']:.4f}")
    print(f"int8 model size: {info['int8_size_kb']} KB  (float .keras file: {info['float_keras_size_kb']} KB)")
    print(f"PC inference: {ms:.3f} ms per window")


if __name__ == "__main__":
    main()
