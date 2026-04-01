#!/usr/bin/env python3
"""
Collect gesture images with OpenCV webcam.
Keys: s = save frame, q = quit
Saves into: dataset/<label_name>/
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import cv2


def main() -> None:
    p = argparse.ArgumentParser(description="Save webcam frames into dataset/<label>/")
    p.add_argument(
        "--label",
        type=str,
        default="create_vm",
        help="Subfolder under dataset/ (e.g. create_vm, stop_vm, delete_vm)",
    )
    p.add_argument("--camera", type=int, default=0)
    p.add_argument(
        "--dataset-root",
        type=str,
        default="dataset",
        help="Root folder (default: dataset/)",
    )
    args = p.parse_args()

    root = Path(args.dataset_root) / args.label
    root.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        raise SystemExit(f"Cannot open camera {args.camera}")

    idx = len(list(root.glob("*.png"))) + len(list(root.glob("*.jpg")))
    print(f"Saving to {root.resolve()}")
    print("Press 's' to save, 'q' to quit.")

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        preview = frame.copy()
        cv2.putText(
            preview,
            f"{args.label} | s=save q=quit | n={idx}",
            (10, 28),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 255, 0),
            2,
        )
        cv2.imshow("Gesture VM Lab — dataset collector", preview)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == ord("s"):
            fn = root / f"frame_{int(time.time() * 1000)}_{idx}.png"
            cv2.imwrite(str(fn), frame)
            idx += 1
            print("saved", fn)

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
