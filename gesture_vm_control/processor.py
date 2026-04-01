"""
Frame preprocessing (match training) + temporal smoothing with collections.deque.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, Optional

import cv2
import numpy as np

FEATURE_DIM = 64 * 64


def preprocess_bgr(frame_bgr: np.ndarray) -> np.ndarray:
    """
    Training pipeline (ai/train_model.py):
    - grayscale
    - resize 64×64
    - flatten, float32, divide by 255
    """
    if frame_bgr is None or frame_bgr.size == 0:
        raise ValueError("empty frame")

    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)
    feat = gray.reshape(-1).astype(np.float32) / 255.0
    return feat


class PredictionSmoother:
    """
    Keeps last `maxlen` predicted class labels.
    `update(label)` returns `label` only when the deque is full and every
    entry equals that label (stable for maxlen frames).
    """

    def __init__(self, maxlen: int = 7) -> None:
        if maxlen < 1:
            raise ValueError("maxlen must be >= 1")
        self._maxlen = maxlen
        self._dq: Deque[str] = deque(maxlen=maxlen)

    @property
    def maxlen(self) -> int:
        return self._maxlen

    def clear(self) -> None:
        self._dq.clear()

    def update(self, label: str) -> Optional[str]:
        self._dq.append(label)
        if len(self._dq) < self._maxlen:
            return None
        first = self._dq[0]
        if all(x == first for x in self._dq):
            return first
        return None
