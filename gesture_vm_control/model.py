"""
Load joblib SVM bundle and run inference (matches ai/train_model.py output).
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

BUNDLE_KIND = "svm_image_64"


@dataclass(frozen=True)
class PredictionResult:
    label: str
    class_id: int
    confidence: Optional[float]
    probabilities: Optional[List[float]]


def default_model_path() -> Path:
    """Repo root / ai/gesture_model.pkl (GESTURE_MODEL_PATH overrides)."""
    root = Path(__file__).resolve().parent.parent
    env = os.getenv("GESTURE_MODEL_PATH")
    if env:
        return Path(env).expanduser().resolve()
    return (root / "ai" / "gesture_model.pkl").resolve()


def load_bundle(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    Load sklearn pipeline bundle from joblib.
    Raises FileNotFoundError / ValueError if missing or wrong format.
    """
    try:
        import joblib
    except ImportError as e:
        raise RuntimeError("joblib is required: pip install joblib") from e

    p = path or default_model_path()
    if not p.is_file():
        raise FileNotFoundError(f"Model not found: {p}")

    raw = joblib.load(p)
    if not isinstance(raw, dict):
        raise ValueError("Model file must be a dict bundle (train_model.py format)")

    kind = raw.get("kind")
    if kind != BUNDLE_KIND:
        raise ValueError(f"Expected bundle kind {BUNDLE_KIND!r}, got {kind!r}")

    model = raw.get("model")
    names = raw.get("class_names")
    if model is None or not isinstance(names, list) or not names:
        raise ValueError("Bundle missing 'model' or 'class_names'")

    logger.info("Loaded model from %s classes=%s", p, names)
    return raw


def predict_feature_vector(
    bundle: Dict[str, Any],
    features: np.ndarray,
) -> PredictionResult:
    """
    features: shape (4096,) or (1, 4096), float32, normalized [0,1] — same as training.
    """
    clf = bundle["model"]
    class_names: List[str] = list(bundle["class_names"])

    x = np.asarray(features, dtype=np.float32).reshape(1, -1)
    if x.shape[1] != 64 * 64:
        raise ValueError(f"Expected {64 * 64} features, got {x.shape[1]}")

    cid = int(clf.predict(x)[0])
    label = class_names[cid] if 0 <= cid < len(class_names) else f"class_{cid}"

    confidence: Optional[float] = None
    probs: Optional[List[float]] = None
    if hasattr(clf, "predict_proba"):
        try:
            pr = clf.predict_proba(x)[0]
            probs = pr.tolist()
            confidence = float(np.max(pr))
        except Exception as ex:
            logger.debug("predict_proba failed: %s", ex)

    return PredictionResult(
        label=label,
        class_id=cid,
        confidence=confidence,
        probabilities=probs,
    )
