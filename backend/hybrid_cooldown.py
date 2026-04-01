"""
Shared cooldown for hybrid YOLO+MediaPipe API actions (stop / delete / terminal).
Create uses vm_provision.try_begin_create separately.
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Optional, Tuple

COOLDOWN_S = float(os.getenv("HYBRID_API_COOLDOWN_S", "5"))

_last_fire: Optional[float] = None
_lock = asyncio.Lock()


async def try_acquire() -> Tuple[bool, float]:
    """Returns (allowed, seconds_remaining)."""
    global _last_fire
    async with _lock:
        now = time.monotonic()
        if _last_fire is not None and (now - _last_fire) < COOLDOWN_S:
            return False, COOLDOWN_S - (now - _last_fire)
        _last_fire = now
        return True, 0.0
