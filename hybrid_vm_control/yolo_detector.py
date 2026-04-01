"""
Ultralytics YOLOv8 object detection — filter by target class names (e.g. "pen").
COCO pretrained models do not include "pen"; use a custom-trained .pt for pen detection.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class Detection:
    class_id: int
    class_name: str
    confidence: float
    xyxy: Tuple[float, float, float, float]  # x1,y1,x2,y2 pixel coords


class YoloDetector:
    """
    Runs YOLO on BGR frames. Only returns detections whose normalized class name
    is in ``target_classes`` (default {"pen"}).
    """

    def __init__(
        self,
        model_path: str = "yolov8n.pt",
        target_classes: Optional[Sequence[str]] = None,
        conf_threshold: float = 0.45,
        iou: float = 0.45,
        imgsz: int = 416,
        device: Optional[str] = None,
    ) -> None:
        self.conf_threshold = conf_threshold
        self.iou = iou
        self.imgsz = imgsz
        self.device = device
        self.target_classes = {c.strip().lower() for c in (target_classes or ("pen",))}
        try:
            from ultralytics import YOLO
        except ImportError as e:
            raise RuntimeError("Install ultralytics: pip install ultralytics") from e

        self._model = YOLO(model_path)
        self._model_path = model_path
        logger.info("YOLO loaded: %s targets=%s", model_path, self.target_classes)

    def detect(self, frame_bgr: np.ndarray) -> List[Detection]:
        if frame_bgr is None or frame_bgr.size == 0:
            return []

        kwargs = {
            "conf": self.conf_threshold,
            "iou": self.iou,
            "imgsz": self.imgsz,
            "verbose": False,
        }
        if self.device:
            kwargs["device"] = self.device

        results = self._model(frame_bgr, **kwargs)
        out: List[Detection] = []
        names = results[0].names if results and hasattr(results[0], "names") else {}

        if not results or results[0].boxes is None or len(results[0].boxes) == 0:
            return out

        boxes = results[0].boxes
        for i in range(len(boxes)):
            cid = int(boxes.cls[i].item())
            conf = float(boxes.conf[i].item())
            raw_name = str(names.get(cid, f"class_{cid}"))
            name_l = raw_name.lower().strip()
            if name_l not in self.target_classes:
                continue
            xyxy = boxes.xyxy[i].cpu().numpy().tolist()
            x1, y1, x2, y2 = float(xyxy[0]), float(xyxy[1]), float(xyxy[2]), float(xyxy[3])
            out.append(
                Detection(
                    class_id=cid,
                    class_name=raw_name,
                    confidence=conf,
                    xyxy=(x1, y1, x2, y2),
                )
            )

        out.sort(key=lambda d: d.confidence, reverse=True)
        return out

    def best_pen_like(self, frame_bgr: np.ndarray) -> Optional[Detection]:
        dets = self.detect(frame_bgr)
        return dets[0] if dets else None
