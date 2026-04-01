#!/usr/bin/env python3
"""
Train sklearn SVM on flattened 64x64 grayscale images.
Expects: dataset/<class_name>/*.png|jpg
Writes: gesture_model.pkl (joblib bundle with kind + clf + class_names)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Tuple

import numpy as np

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:
    import joblib
except ImportError as e:
    raise SystemExit("pip install joblib scikit-learn") from e

import cv2
from sklearn.svm import SVC
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline


def load_dataset(root: Path) -> Tuple[np.ndarray, np.ndarray, List[str]]:
    xs: List[np.ndarray] = []
    ys: List[int] = []
    class_names: List[str] = []

    if not root.is_dir():
        raise SystemExit(f"Dataset root not found: {root}")

    for sub in sorted(root.iterdir()):
        if not sub.is_dir():
            continue
        name = sub.name
        if name.startswith("."):
            continue
        if name not in class_names:
            class_names.append(name)
        cid = class_names.index(name)

        for pat in ("*.png", "*.jpg", "*.jpeg"):
            for img_path in sub.glob(pat):
                img = cv2.imread(str(img_path), cv2.IMREAD_GRAYSCALE)
                if img is None:
                    continue
                img = cv2.resize(img, (64, 64))
                feat = img.reshape(-1).astype(np.float32) / 255.0
                xs.append(feat)
                ys.append(cid)

    if not xs:
        raise SystemExit(f"No images under {root} (use subfolders per class).")
    X = np.stack(xs)
    y = np.asarray(ys, dtype=np.int64)
    return X, y, class_names


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=str, default="dataset")
    ap.add_argument("--out", type=str, default="ai/gesture_model.pkl")
    args = ap.parse_args()

    root = Path(args.data)
    X, y, class_names = load_dataset(root)

    clf = Pipeline(
        [
            ("scaler", StandardScaler()),
            (
                "svc",
                SVC(kernel="rbf", C=1.0, gamma="scale", probability=True, random_state=42),
            ),
        ]
    )
    clf.fit(X, y)

    bundle = {
        "kind": "svm_image_64",
        "model": clf,
        "class_names": class_names,
        "shape": (64, 64),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, out_path)
    print(f"Saved {out_path}  classes={class_names}")


if __name__ == "__main__":
    main()
