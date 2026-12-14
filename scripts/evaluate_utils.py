"""Shared evaluation: accuracy, F1, AUC, confusion matrix, per-source results."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, roc_auc_score


def evaluate_and_report(y_true, probs, sources, title: str, cm_path: Path | None = None,
                        threshold: float = 0.5) -> dict:
    y_true = np.asarray(y_true).astype(int)
    y_pred = (np.asarray(probs) >= threshold).astype(int)
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    res = {
        "threshold": threshold,
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "f1": float(f1_score(y_true, y_pred)),
        "auc": float(roc_auc_score(y_true, probs)),
        "confusion_matrix": cm.tolist(),   # rows = true [not_cough, cough]
        "per_source": {},
    }
    print(f"\n=== {title} ===")
    print(f"accuracy {res['accuracy']:.4f} | F1 {res['f1']:.4f} | ROC AUC {res['auc']:.4f}")
    print("confusion matrix (rows=true, cols=pred) [not_cough, cough]:")
    print(f"   not_cough  {cm[0, 0]:6d} {cm[0, 1]:6d}")
    print(f"   cough      {cm[1, 0]:6d} {cm[1, 1]:6d}")
    print("per source:")
    for src in sorted(set(sources)):
        m = np.asarray(sources) == src
        yt, yp = y_true[m], y_pred[m]
        entry = {"n": int(m.sum()), "accuracy": float((yt == yp).mean())}
        if (yt == 1).any():
            entry["cough_recall"] = float((yp[yt == 1] == 1).mean())
        if (yt == 0).any():
            entry["not_cough_specificity"] = float((yp[yt == 0] == 0).mean())
        res["per_source"][src] = entry
        extras = ", ".join(f"{k} {v:.3f}" for k, v in entry.items() if k not in ("n", "accuracy"))
        print(f"   {src:9s} n={entry['n']:5d}  acc {entry['accuracy']:.3f}  {extras}")

    if cm_path is not None:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(4.2, 3.8))
        ax.imshow(cm, cmap="Blues")
        for i in range(2):
            for j in range(2):
                ax.text(j, i, f"{cm[i, j]}", ha="center", va="center",
                        color="white" if cm[i, j] > cm.max() / 2 else "black", fontsize=12)
        ax.set_xticks([0, 1], ["not_cough", "cough"])
        ax.set_yticks([0, 1], ["not_cough", "cough"])
        ax.set_xlabel("Predicted")
        ax.set_ylabel("True")
        ax.set_title(f"{title}\nacc {res['accuracy']:.3f}, F1 {res['f1']:.3f}", fontsize=10)
        fig.tight_layout()
        fig.savefig(cm_path, dpi=120)
        plt.close(fig)
        print(f"confusion matrix image -> {cm_path}")
    return res
