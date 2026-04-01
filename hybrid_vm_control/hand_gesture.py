"""
MediaPipe Hands — classify open_palm, fist, index_up from 21 landmarks.
"""
from __future__ import annotations

import logging
import math
from typing import List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# Gesture labels returned to rule engine
OPEN_PALM = "open_palm"
FIST = "fist"
INDEX_UP = "index_up"


def _dist(
    a: Tuple[float, float],
    b: Tuple[float, float],
) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class HandGestureDetector:
    def __init__(
        self,
        max_num_hands: int = 1,
        min_detection_confidence: float = 0.65,
        min_tracking_confidence: float = 0.5,
    ) -> None:
        try:
            import mediapipe as mp
        except ImportError as e:
            raise RuntimeError("pip install mediapipe") from e

        self._mp = mp
        self.hands = mp.solutions.hands.Hands(
            static_image_mode=False,
            max_num_hands=max_num_hands,
            model_complexity=1,
            min_detection_confidence=min_detection_confidence,
            min_tracking_confidence=min_tracking_confidence,
        )

    def close(self) -> None:
        self.hands.close()

    def _finger_extended(
        self,
        lm: List[Tuple[float, float]],
        tip_idx: int,
        pip_idx: int,
        wrist: Tuple[float, float],
    ) -> bool:
        """Extended if tip is farther from wrist than PIP (scale-invariant-ish)."""
        return _dist(wrist, lm[tip_idx]) > _dist(wrist, lm[pip_idx]) * 1.08

    def _thumb_extended(self, lm: List[Tuple[float, float]], wrist: Tuple[float, float]) -> bool:
        """Thumb extended away from palm using tip vs IP distance from wrist."""
        return _dist(wrist, lm[4]) > _dist(wrist, lm[3]) * 1.05

    def classify(self, frame_bgr: np.ndarray) -> Optional[str]:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        res = self.hands.process(rgb)
        if not res.multi_hand_landmarks:
            return None

        hlm = res.multi_hand_landmarks[0].landmark
        lm = [(p.x, p.y) for p in hlm]
        wrist = lm[0]

        # index, middle, ring, pinky
        tips = (8, 12, 16, 20)
        pips = (6, 10, 14, 18)
        ext = [self._finger_extended(lm, t, p, wrist) for t, p in zip(tips, pips)]
        thumb_ex = self._thumb_extended(lm, wrist)
        n_ext = sum(ext)

        # index only (others folded)
        if ext[0] and not ext[1] and not ext[2] and not ext[3]:
            return INDEX_UP

        if n_ext >= 3 and thumb_ex:
            return OPEN_PALM

        if n_ext == 0 and not thumb_ex:
            return FIST

        return None
