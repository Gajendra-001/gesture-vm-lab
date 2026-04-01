"""
Webcam loop: preprocess → predict → smooth (7 frames) → action + cooldown.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import cv2

from gesture_vm_control import __version__
from gesture_vm_control.actions import (
    ACTION_LABELS,
    ActionCooldown,
    build_action_handlers,
    default_project_root,
)
from gesture_vm_control.model import PredictionResult, default_model_path, load_bundle, predict_feature_vector
from gesture_vm_control.processor import PredictionSmoother, preprocess_bgr

LOG = logging.getLogger(__name__)


def _draw_overlay(
    frame,
    result: PredictionResult,
    stable_hint: Optional[str],
    cooldown_left: float,
) -> None:
    conf = result.confidence
    conf_s = f"{conf:.2f}" if conf is not None else "n/a"
    line1 = f"{result.label}  conf={conf_s}"
    line2 = ""
    if stable_hint:
        line2 = f"stable(7): {stable_hint}"
    if cooldown_left > 0:
        line2 = (line2 + " | " if line2 else "") + f"cd {cooldown_left:.1f}s"

    y0 = 28
    for i, line in enumerate((line1, line2)):
        if not line:
            continue
        cv2.putText(
            frame,
            line,
            (12, y0 + i * 26),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (0, 255, 100),
            2,
            cv2.LINE_AA,
        )


def run_loop(
    *,
    model_path: Path,
    camera_index: int,
    smooth_frames: int,
    cooldown_s: float,
    project_root: Path,
    debug: bool = False,
) -> int:
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    try:
        bundle: Dict[str, Any] = load_bundle(model_path)
    except Exception as ex:
        LOG.error("Failed to load model: %s", ex)
        return 1

    smoother = PredictionSmoother(maxlen=smooth_frames)
    cooldown = ActionCooldown(cooldown_s=cooldown_s)
    handlers = build_action_handlers(project_root)

    cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        LOG.error("Cannot open camera %s", camera_index)
        return 1

    LOG.info(
        "Gesture VM control v%s | smooth=%s cooldown=%ss | q=quit",
        __version__,
        smooth_frames,
        cooldown_s,
    )

    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                LOG.warning("Frame grab failed")
                break

            try:
                feat = preprocess_bgr(frame)
            except Exception as ex:
                LOG.debug("preprocess: %s", ex)
                continue

            result = predict_feature_vector(bundle, feat)
            LOG.debug(
                "predict label=%s id=%s conf=%s",
                result.label,
                result.class_id,
                result.confidence,
            )

            stable: Optional[str] = smoother.update(result.label)
            cd_left = cooldown.remaining()

            _draw_overlay(frame, result, stable, cd_left)

            if stable and stable in ACTION_LABELS and stable in handlers:
                if cooldown.try_acquire():
                    LOG.info("Stable gesture %s — executing action", stable)
                    handlers[stable]()
                    smoother.clear()
                else:
                    LOG.debug(
                        "Cooldown active (%.1fs left), skipping %s",
                        cooldown.remaining(),
                        stable,
                    )

            cv2.imshow("Gesture VM Lab — control", frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                LOG.info("Quit requested")
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()

    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Real-time gesture VM control (SVM 64×64)")
    ap.add_argument("--model", type=Path, default=None, help="Path to gesture_model.pkl")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--smooth", type=int, default=7, help="Consecutive frames for stability")
    ap.add_argument("--cooldown", type=float, default=5.0, help="Seconds between actions")
    ap.add_argument("--project-root", type=Path, default=None, help="Repo root (vm.sh location)")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args(argv)

    root = (args.project_root or default_project_root()).resolve()
    model = (args.model or default_model_path()).resolve()

    return run_loop(
        model_path=model,
        camera_index=args.camera,
        smooth_frames=args.smooth,
        cooldown_s=args.cooldown,
        project_root=root,
        debug=args.debug,
    )


if __name__ == "__main__":
    sys.exit(main())
