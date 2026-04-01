#!/usr/bin/env python3
"""
Capture webcam frames into dataset/<gesture>/ for training.

Keys (each press saves 224x224 + horizontal flip = 2 images):
  c → create_vm
  s → start_vm
  d → delete_vm
  t → terminal

  q → quit

Target: at least 200 images per gesture (100 key presses × 2 with flip augmentation).
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

import cv2

KEY_MAP: Dict[int, Tuple[str, str]] = {
    ord("c"): ("create_vm", "create_vm"),
    ord("s"): ("start_vm", "start_vm"),
    ord("d"): ("delete_vm", "delete_vm"),
    ord("t"): ("terminal", "terminal"),
}

MIN_IMAGES_PER_GESTURE = 200
TARGET_KEYPRESSES = (MIN_IMAGES_PER_GESTURE + 1) // 2  # 2 images per press (flip)


def ensure_dirs(root: Path) -> Dict[str, Path]:
    out: Dict[str, Path] = {}
    for _key, (folder, _label) in KEY_MAP.items():
        p = root / folder
        p.mkdir(parents=True, exist_ok=True)
        out[folder] = p
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Gesture VM Lab — dataset capture")
    ap.add_argument(
        "--dataset-root",
        type=str,
        default="dataset",
        help="Root folder (default: dataset/)",
    )
    ap.add_argument("--camera", type=int, default=0)
    args = ap.parse_args()

    root = Path(args.dataset_root).resolve()
    dirs = ensure_dirs(root)

    counts: Dict[str, int] = {name: len(list(d.glob("*.png"))) for name, d in dirs.items()}
    last_gesture: Optional[str] = None

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        raise SystemExit(f"Cannot open camera index {args.camera}")

    print("Keys: c=create_vm  s=start_vm  d=delete_vm  t=terminal  |  q=quit")
    print(f"Saving under {root} (224×224 + flip aug). Aim for ≥{MIN_IMAGES_PER_GESTURE} images per class.")

    while True:
        ok, frame = cap.read()
        if not ok:
            break

        display = frame.copy()
        h, w = display.shape[:2]
        key_hint = "c/s/d/t save | q quit"
        cv2.putText(
            display,
            key_hint,
            (10, h - 16),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (200, 200, 200),
            1,
            cv2.LINE_AA,
        )

        if last_gesture:
            line = f"Collecting: {last_gesture} (count: {counts[last_gesture]})"
        else:
            line = "Press c / s / d / t to save a sample"
        cv2.putText(
            display,
            line,
            (10, 32),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.75,
            (0, 255, 128),
            2,
            cv2.LINE_AA,
        )

        y = 64
        for name in ("create_vm", "start_vm", "delete_vm", "terminal"):
            cv2.putText(
                display,
                f"  {name}: {counts[name]} / {MIN_IMAGES_PER_GESTURE}",
                (10, y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (180, 220, 255),
                1,
                cv2.LINE_AA,
            )
            y += 22

        cv2.imshow("Gesture VM Lab — dataset creator", display)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break

        if key in KEY_MAP:
            folder, _label = KEY_MAP[key]
            last_gesture = folder
            small = cv2.resize(frame, (224, 224), interpolation=cv2.INTER_AREA)
            ts = int(time.time() * 1000)
            base = dirs[folder] / f"{folder}_{ts}"
            cv2.imwrite(str(base) + ".png", small)
            flipped = cv2.flip(small, 1)
            cv2.imwrite(str(base) + "_flip.png", flipped)
            counts[folder] = counts.get(folder, 0) + 2
            print(f"saved + aug: {folder} -> {counts[folder]} total images")

    cap.release()
    cv2.destroyAllWindows()

    print("\n--- Summary ---")
    bad = []
    for name in ("create_vm", "start_vm", "delete_vm", "terminal"):
        n = counts.get(name, 0)
        ok = n >= MIN_IMAGES_PER_GESTURE
        status = "OK" if ok else f"need {MIN_IMAGES_PER_GESTURE - n} more"
        print(f"  {name}: {n} images  [{status}]")
        if not ok:
            bad.append(name)
    if bad:
        print(
            f"\nTip: need ≥{MIN_IMAGES_PER_GESTURE} images per gesture "
            f"(~{TARGET_KEYPRESSES} key presses each, 2 imgs/press)."
        )


if __name__ == "__main__":
    main()
