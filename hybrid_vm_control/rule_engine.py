"""
Combine YOLO + hand signals. Hand gestures win over object detection.
Emit actions only after stable_frames consecutive identical decisions + cooldown.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List, Optional

from hybrid_vm_control.hand_gesture import FIST, INDEX_UP, OPEN_PALM
from hybrid_vm_control.yolo_detector import Detection

ACTION_CREATE = "create"
ACTION_STOP = "stop"
ACTION_DELETE = "delete"
ACTION_TERMINAL = "terminal"


@dataclass
class FrameSignals:
    hand_gesture: Optional[str] = None
    yolo_detections: List[Detection] = field(default_factory=list)
    yolo_conf_threshold: float = 0.5


def decide_raw(signals: FrameSignals, *, enable_fist_delete: bool = True) -> Optional[str]:
    """
    Priority: destructive / explicit hand gestures override YOLO.
    - fist → delete (optional)
    - open_palm → stop
    - index_up → terminal
    - else best YOLO target above conf → create
    """
    g = signals.hand_gesture
    if enable_fist_delete and g == FIST:
        return ACTION_DELETE
    if g == OPEN_PALM:
        return ACTION_STOP
    if g == INDEX_UP:
        return ACTION_TERMINAL

    best: Optional[Detection] = None
    for d in signals.yolo_detections:
        if d.confidence >= signals.yolo_conf_threshold:
            best = d
            break
    if best is not None:
        return ACTION_CREATE

    return None


class StableActionEmitter:
    """
    Require the same raw action for ``stable_frames`` consecutive updates,
    then fire once; enforce ``cooldown_s`` between fires.
    """

    def __init__(self, stable_frames: int = 5, cooldown_s: float = 5.0) -> None:
        if stable_frames < 1:
            raise ValueError("stable_frames must be >= 1")
        self.stable_frames = stable_frames
        self.cooldown_s = cooldown_s
        self._streak_action: Optional[str] = None
        self._streak_count = 0
        self._last_fire = 0.0

    def update(self, raw_action: Optional[str]) -> Optional[str]:
        now = time.monotonic()
        if now - self._last_fire < self.cooldown_s:
            return None

        if raw_action is None:
            self._streak_action = None
            self._streak_count = 0
            return None

        if raw_action == self._streak_action:
            self._streak_count += 1
        else:
            self._streak_action = raw_action
            self._streak_count = 1

        if self._streak_count >= self.stable_frames:
            self._streak_action = None
            self._streak_count = 0
            self._last_fire = now
            return raw_action

        return None

    def cooldown_remaining(self) -> float:
        left = self.cooldown_s - (time.monotonic() - self._last_fire)
        return max(0.0, left)
