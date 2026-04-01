"""
OpenCV realtime loop: MediaPipe (every frame) + YOLO (every N frames) → rule engine → HTTP actions.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from typing import List, Optional

import cv2

from hybrid_vm_control import __version__
from hybrid_vm_control.actions import HybridActions
from hybrid_vm_control.hand_gesture import HandGestureDetector
from hybrid_vm_control.rule_engine import FrameSignals, StableActionEmitter, decide_raw
from hybrid_vm_control.yolo_detector import Detection, YoloDetector

LOG = logging.getLogger(__name__)


def _draw_detections(frame, dets: List[Detection]) -> None:
    for d in dets:
        x1, y1, x2, y2 = map(int, d.xyxy)
        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 200, 255), 2)
        cv2.putText(
            frame,
            f"{d.class_name} {d.confidence:.2f}",
            (x1, max(0, y1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (0, 200, 255),
            1,
            cv2.LINE_AA,
        )


def _draw_hud(
    frame,
    *,
    gesture: Optional[str],
    yolo_summary: str,
    raw_action: Optional[str],
    fired: Optional[str],
    cooldown_left: float,
) -> None:
    y = 24
    lines = [
        f"hybrid_vm_control v{__version__}",
        f"hand: {gesture or '-'}",
        f"yolo: {yolo_summary}",
        f"raw: {raw_action or '-'} | fired: {fired or '-'}",
        f"cd: {cooldown_left:.1f}s",
    ]
    for line in lines:
        cv2.putText(
            frame,
            line,
            (10, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (40, 255, 40),
            2,
            cv2.LINE_AA,
        )
        y += 22


def run(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    backend = args.backend.rstrip("/")
    actions = HybridActions(backend, timeout_s=args.timeout)
    hands = HandGestureDetector()
    yolo = YoloDetector(
        model_path=args.yolo_model,
        target_classes=args.yolo_targets.split(","),
        conf_threshold=args.yolo_conf,
        imgsz=args.yolo_imgsz,
        device=args.device or None,
    )
    emitter = StableActionEmitter(
        stable_frames=args.stable_frames,
        cooldown_s=args.cooldown,
    )

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        LOG.error("Cannot open camera %s", args.camera)
        return 1

    last_yolo: List[Detection] = []
    frame_i = 0
    last_fired: Optional[str] = None
    display = not args.no_display and (
        os.getenv("DISPLAY") or sys.platform == "darwin" or os.name == "nt"
    )

    LOG.info(
        "Backend=%s | YOLO every %s frame(s) | stable=%s cooldown=%ss",
        backend,
        args.yolo_every,
        args.stable_frames,
        args.cooldown,
    )

    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            frame_i += 1

            if frame_i % args.yolo_every == 0:
                last_yolo = yolo.detect(frame)

            gesture = hands.classify(frame)
            signals = FrameSignals(
                hand_gesture=gesture,
                yolo_detections=last_yolo,
                yolo_conf_threshold=args.yolo_action_conf,
            )
            raw = decide_raw(signals, enable_fist_delete=not args.disable_fist_delete)
            fired = emitter.update(raw)

            yolo_summary = (
                f"{last_yolo[0].class_name} {last_yolo[0].confidence:.2f}"
                if last_yolo
                else "-"
            )

            if fired:
                last_fired = fired
                LOG.info("Action fired: %s", fired)
                msg = actions.run(
                    fired,
                    open_browser_terminal=args.open_browser,
                    open_local_xterm=args.local_xterm,
                )
                LOG.info("Result: %s", msg)

            _draw_detections(frame, last_yolo)
            _draw_hud(
                frame,
                gesture=gesture,
                yolo_summary=yolo_summary,
                raw_action=raw,
                fired=last_fired,
                cooldown_left=emitter.cooldown_remaining(),
            )

            if display:
                try:
                    cv2.imshow("Hybrid VM Lab (q=quit)", frame)
                    key = cv2.waitKey(1) & 0xFF
                    if key == ord("q"):
                        break
                except cv2.error as ex:
                    LOG.warning("Display unavailable (%s); use --no-display", ex)
                    display = False
            else:
                time.sleep(0.01)

    finally:
        cap.release()
        hands.close()
        try:
            cv2.destroyAllWindows()
        except cv2.error:
            pass

    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="YOLOv8 + MediaPipe → FastAPI VM control")
    p.add_argument("--backend", default=os.getenv("BACKEND_URL", "http://127.0.0.1:8000"))
    p.add_argument("--camera", type=int, default=0)
    p.add_argument("--yolo-model", default=os.getenv("YOLO_MODEL", "yolov8n.pt"))
    p.add_argument(
        "--yolo-targets",
        default=os.getenv("YOLO_TARGET_CLASSES", "pen"),
        help="Comma-separated class names (must match model). COCO has no 'pen' — train custom.",
    )
    p.add_argument("--yolo-conf", type=float, default=0.45)
    p.add_argument("--yolo-action-conf", type=float, default=0.5, help="Min conf to map pen→create")
    p.add_argument("--yolo-imgsz", type=int, default=416)
    p.add_argument("--yolo-every", type=int, default=2, help="Run YOLO every N frames")
    p.add_argument("--device", default=os.getenv("YOLO_DEVICE", ""), help="e.g. cuda:0 or cpu")
    p.add_argument("--stable-frames", type=int, default=5)
    p.add_argument("--cooldown", type=float, default=5.0)
    p.add_argument("--timeout", type=float, default=120.0)
    p.add_argument("--no-display", action="store_true")
    p.add_argument("--open-browser", action="store_true", default=True)
    p.add_argument("--no-browser", action="store_true", help="Do not open terminal.html")
    p.add_argument("--local-xterm", action="store_true", help="Also try local xterm ssh (needs env on server)")
    p.add_argument("--disable-fist-delete", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    if args.no_browser:
        args.open_browser = False
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
