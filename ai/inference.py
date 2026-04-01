"""
Gesture inference:
- Browser: predict(landmarks) uses heuristic or legacy landmark model if present.
- SVM image bundle (train_model.py): use predict_image() / run_webcam_inference().
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np

_ROOT = Path(__file__).resolve().parent.parent
GESTURE_MODEL_PATH = Path(
    os.getenv("GESTURE_MODEL_PATH", str(_ROOT / "ai" / "gesture_model.pkl"))
).resolve()

try:
    import joblib
except ImportError:
    joblib = None  # type: ignore

_LABELS = ("custom_sign_1", "custom_sign_2", "custom_sign_3")


def _flatten(landmarks: Union[List[float], List[List[float]]]) -> np.ndarray:
    if not landmarks:
        return np.zeros(63, dtype=np.float32)
    if isinstance(landmarks[0], (int, float)):
        arr = np.asarray(landmarks, dtype=np.float32)
    else:
        arr = np.asarray(landmarks, dtype=np.float32).reshape(-1)
    if arr.size < 63:
        arr = np.pad(arr, (0, 63 - arr.size))
    return arr[:63]


def _heuristic_class(flat: np.ndarray) -> int:
    pts = flat.reshape(21, 3)
    tips = [4, 8, 12, 16, 20]
    pips = [3, 6, 10, 14, 18]
    extended = 0
    for t, p in zip(tips, pips):
        if pts[t][1] < pts[p][1]:
            extended += 1
    if extended <= 1:
        return 0
    if extended == 2:
        return 1
    return 2


def _load_bundle() -> Optional[Dict[str, Any]]:
    if joblib is None or not GESTURE_MODEL_PATH.is_file():
        return None
    try:
        raw = joblib.load(GESTURE_MODEL_PATH)
        if isinstance(raw, dict):
            return raw
        return {"kind": "legacy_pipeline", "model": raw}
    except Exception:
        return None


def predict_image_bgr(img_bgr: np.ndarray) -> Dict[str, Any]:
    """Run SVM trained on 64x64 grayscale (train_model.py)."""
    import cv2

    bundle = _load_bundle()
    if not bundle or bundle.get("kind") != "svm_image_64":
        return {"label": "unknown", "confidence": None, "mode": "no_image_model"}

    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, (64, 64))
    feat = gray.reshape(-1).astype(np.float32) / 255.0
    clf = bundle["model"]
    names: List[str] = bundle["class_names"]
    cid = int(clf.predict(feat.reshape(1, -1))[0])
    proba = None
    if hasattr(clf, "predict_proba"):
        proba = clf.predict_proba(feat.reshape(1, -1))[0].tolist()
    label = names[cid] if 0 <= cid < len(names) else f"class_{cid}"
    return {
        "class_id": cid,
        "label": label,
        "confidence": max(proba) if proba else None,
        "mode": "svm_image",
    }


def predict(landmarks: List[Any]) -> Dict[str, Any]:
    """API for browser MediaPipe landmarks: heuristic if SVM is image-only."""
    flat = _flatten(landmarks)
    bundle = _load_bundle()
    model_path = Path(GESTURE_MODEL_PATH)

    if bundle and bundle.get("kind") == "svm_image_64":
        cls_id = _heuristic_class(flat)
        label = _LABELS[cls_id] if 0 <= cls_id < len(_LABELS) else f"class_{cls_id}"
        return {
            "class_id": cls_id,
            "label": label,
            "confidence": None,
            "mode": "heuristic_svm_image_model_present",
        }

    if bundle and bundle.get("kind") in ("legacy_pipeline", "sklearn_landmarks"):
        clf = bundle.get("model")
        if clf is not None:
            try:
                cls_id = int(clf.predict(flat.reshape(1, -1))[0])
                proba = None
                if hasattr(clf, "predict_proba"):
                    proba = clf.predict_proba(flat.reshape(1, -1))[0].tolist()
                label = _LABELS[cls_id] if 0 <= cls_id < len(_LABELS) else f"class_{cls_id}"
                return {
                    "class_id": cls_id,
                    "label": label,
                    "confidence": max(proba) if proba else None,
                    "mode": "model",
                }
            except Exception:
                pass

    cls_id = _heuristic_class(flat)
    label = _LABELS[cls_id] if 0 <= cls_id < len(_LABELS) else f"class_{cls_id}"
    return {
        "class_id": cls_id,
        "label": label,
        "confidence": None,
        "mode": "heuristic" if not model_path.is_file() else "heuristic_fallback",
    }


def _map_label_to_action(label: str) -> Optional[str]:
    low = label.lower().strip()
    if low == "create_vm":
        return "create_vm"
    if low == "stop_vm":
        return "stop_vm"
    if low == "delete_vm":
        return "delete_vm"
    return None


def run_webcam_and_trigger(
    backend: str = "http://127.0.0.1:8000",
    camera: int = 0,
    stop_vm_name: str = "",
) -> None:
    """
    OpenCV webcam + SVM prediction; POST to FastAPI /create, /stop/{vm}, etc.
    Requires trained svm_image_64 model.
    """
    import time

    try:
        import cv2
        import requests
    except ImportError as e:
        raise SystemExit("pip install opencv-python-headless requests") from e

    bundle = _load_bundle()
    if not bundle or bundle.get("kind") != "svm_image_64":
        raise SystemExit("Train first: python ai/train_model.py --data dataset")

    cap = cv2.VideoCapture(camera)
    if not cap.isOpened():
        raise SystemExit(f"Cannot open camera {camera}")

    print("Webcam inference — press q to quit")
    last_fire = 0.0
    cooldown_s = 3.0

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        pred = predict_image_bgr(frame)
        label = str(pred.get("label", "unknown"))
        action = _map_label_to_action(label)
        conf = pred.get("confidence")
        conf_f = float(conf) if conf is not None else 0.0

        cv2.putText(
            frame,
            f"{label} {conf_f:.2f}",
            (10, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 255, 0),
            2,
        )
        cv2.imshow("Gesture VM Lab — inference", frame)

        now = time.time()
        if action and conf_f > 0.65 and (now - last_fire) >= cooldown_s:
            if action == "create_vm":
                try:
                    requests.post(f"{backend.rstrip('/')}/create", timeout=30)
                    print("POST /create")
                    last_fire = now
                except Exception as ex:
                    print("create error:", ex)
            elif action == "stop_vm":
                target = stop_vm_name
                if not target:
                    try:
                        r = requests.get(f"{backend.rstrip('/')}/vms", timeout=10)
                        for row in r.json():
                            if row.get("status") == "running":
                                target = row["name"]
                                break
                    except Exception:
                        target = ""
                if target:
                    try:
                        requests.post(f"{backend.rstrip('/')}/stop/{target}", timeout=30)
                        print(f"POST /stop/{target}")
                        last_fire = now
                    except Exception as ex:
                        print("stop error:", ex)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", default=os.getenv("BACKEND_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--stop-vm", default="", help="VM name for stop_vm gesture")
    args = parser.parse_args()
    run_webcam_and_trigger(backend=args.backend, camera=args.camera, stop_vm_name=args.stop_vm)
