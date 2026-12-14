"""Train a small DS-CNN cough detector on precomputed log-mel features, then evaluate it.

Outputs (models/):
  coughsense_float.keras    trained float model (normalisation baked in)
  metrics_float.json        test accuracy / F1 / AUC / per-source results
  confusion_matrix.png      test confusion matrix
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import tensorflow as tf
from sklearn.utils.class_weight import compute_class_weight

from evaluate_utils import evaluate_and_report

ROOT = Path(__file__).resolve().parents[1]
FEAT_DIR = ROOT / "processed" / "features"
MODEL_DIR = ROOT / "models"
LOG_EPS = 1e-6
EPOCHS = 15
BATCH = 128
SEED = 42


def load(split: str, dtype=np.float32):
    d = np.load(FEAT_DIR / f"{split}.npz", allow_pickle=True)
    return d["X"].astype(dtype), d["y"].astype(np.float32), d["source"], d["path"]


def build_model(mean: float, var: float, width: int = 64, blocks: int = 4) -> tf.keras.Model:
    L = tf.keras.layers
    inp = L.Input(shape=(49, 40), name="log_mel")
    x = L.Normalization(axis=None, mean=mean, variance=var)(inp)
    x = L.Reshape((49, 40, 1))(x)
    x = L.Conv2D(width, (10, 4), strides=(2, 2), padding="same", use_bias=False)(x)
    x = L.BatchNormalization()(x)
    x = L.ReLU()(x)
    for _ in range(blocks):
        x = L.DepthwiseConv2D((3, 3), padding="same", use_bias=False)(x)
        x = L.BatchNormalization()(x)
        x = L.ReLU()(x)
        x = L.Conv2D(width, (1, 1), use_bias=False)(x)
        x = L.BatchNormalization()(x)
        x = L.ReLU()(x)
    x = L.GlobalAveragePooling2D()(x)
    x = L.Dropout(0.3)(x)
    out = L.Dense(1, activation="sigmoid", name="cough_prob")(x)
    return tf.keras.Model(inp, out, name="ds_cnn")


def make_augmenter(noise_bank: np.ndarray):
    """Feature-domain augmentation: random gain and background-noise mixing."""
    noise_power = tf.constant(np.maximum(np.exp(noise_bank) - LOG_EPS, 0.0), dtype=tf.float32)
    n_noise = noise_power.shape[0]

    def augment(x, y):
        x = tf.cast(x, tf.float32)
        power = tf.maximum(tf.exp(x) - LOG_EPS, 0.0)
        # gain: -12 dB .. +3 dB  (power scales with gain^2)
        gain_db = tf.random.uniform([], -12.0, 3.0)
        power = power * tf.pow(10.0, gain_db / 10.0)
        # noise mixing with probability 0.5 at 0..20 dB SNR
        noise = tf.gather(noise_power, tf.random.uniform([], 0, n_noise, dtype=tf.int32))
        snr_db = tf.random.uniform([], 0.0, 20.0)
        scale = tf.reduce_sum(power) / (tf.reduce_sum(noise) + 1e-9) * tf.pow(10.0, -snr_db / 10.0)
        use_noise = tf.cast(tf.random.uniform([]) < 0.5, tf.float32)
        power = power + use_noise * scale * noise
        return tf.math.log(power + LOG_EPS), y

    return augment


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=EPOCHS)
    args = parser.parse_args()
    tf.keras.utils.set_random_seed(SEED)
    MODEL_DIR.mkdir(exist_ok=True)
    Xtr, ytr, _, _ = load("train", np.float16)   # float16 to save RAM; cast per batch
    Xva, yva, _, _ = load("val")
    Xte, yte, src_te, _ = load("test")
    print(f"train {Xtr.shape}, val {Xva.shape}, test {Xte.shape}")

    stat_sample = Xtr[:5000].astype(np.float64)   # subsample: full float64 copy would need ~600 MB
    mean, var = float(stat_sample.mean()), float(stat_sample.var())
    del stat_sample
    model = build_model(mean, var)
    model.summary(print_fn=lambda s: None)
    n_params = model.count_params()
    print(f"DS-CNN parameters: {n_params:,}")

    weights = compute_class_weight("balanced", classes=np.array([0, 1]), y=ytr.astype(int))
    class_weight = {0: float(weights[0]), 1: float(weights[1])}
    print("class weights:", class_weight)

    noise_bank = Xtr[ytr == 0][:3000].astype(np.float32)
    train_ds = (tf.data.Dataset.from_tensor_slices((Xtr, ytr))
                .shuffle(len(Xtr), seed=SEED)
                .map(make_augmenter(noise_bank), num_parallel_calls=tf.data.AUTOTUNE)
                .batch(BATCH).prefetch(tf.data.AUTOTUNE))
    val_ds = tf.data.Dataset.from_tensor_slices((Xva, yva)).batch(512)

    model.compile(optimizer=tf.keras.optimizers.Adam(2e-3),
                  loss="binary_crossentropy",
                  metrics=["accuracy", tf.keras.metrics.AUC(name="auc")])
    callbacks = [
        tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=3, restore_best_weights=True),
        tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=2),
        # save the best model every epoch + a CSV log, so an interrupted run is not lost
        tf.keras.callbacks.ModelCheckpoint(MODEL_DIR / "coughsense_float.keras",
                                           monitor="val_loss", save_best_only=True),
        tf.keras.callbacks.CSVLogger(MODEL_DIR / "train_log.csv"),
    ]
    hist = model.fit(train_ds, validation_data=val_ds, epochs=args.epochs,
                     class_weight=class_weight, callbacks=callbacks, verbose=2)
    model.save(MODEL_DIR / "coughsense_float.keras")

    probs = model.predict(Xte, batch_size=512, verbose=0).ravel()
    metrics = evaluate_and_report(yte, probs, src_te, "Float model (test)",
                                  MODEL_DIR / "confusion_matrix.png")
    metrics["params"] = int(n_params)
    metrics["epochs_run"] = len(hist.history["loss"])
    metrics["history"] = {k: [float(v) for v in vals] for k, vals in hist.history.items()}
    (MODEL_DIR / "metrics_float.json").write_text(json.dumps(metrics, indent=2))
    print(f"Saved model + metrics to {MODEL_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
