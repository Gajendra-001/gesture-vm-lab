"""
In-memory VM provisioning config + validation + create cooldown (gesture / API).
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Any, Dict, Optional, Tuple

# Session storage (single global config for lab UI — replace with DB/Redis in production).
vm_session: Dict[str, Any] = {}

CREATE_COOLDOWN_S = float(os.getenv("VM_CREATE_COOLDOWN_S", "8"))

_last_create_monotonic: float = 0.0
_create_lock = asyncio.Lock()

# Libvirt-friendly name: letter start, alphanumeric + hyphen
_VM_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9-]{1,61}$")

# Safe username (Linux + YAML line safety)
_USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")

# Password: avoid characters that break cloud-init / YAML line
_PW_UNSAFE = re.compile(r"[\n\r\t\x00\"\\:#]")


def get_vm_config() -> Optional[Dict[str, Any]]:
    """Full stored config including password (internal use only)."""
    c = vm_session.get("config")
    return dict(c) if isinstance(c, dict) else None


def build_vm_config(body: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize API body (merge empty password with previous if any)."""
    prev = vm_session.get("config") if isinstance(vm_session.get("config"), dict) else {}
    pw_in = body.get("password", "")
    pw = str(pw_in) if pw_in is not None else ""
    if prev.get("password") and pw == "":
        pw = str(prev["password"])
    return {
        "vm_name": str(body.get("vm_name", "")).strip(),
        "username": str(body.get("username", "")).strip().lower(),
        "password": pw,
        "cpu": body.get("cpu"),
        "ram": body.get("ram"),
    }


def commit_vm_config(cfg: Dict[str, Any]) -> None:
    vm_session["config"] = dict(cfg)
    vm_session["updated_at"] = time.time()


def get_vm_config_public() -> Dict[str, Any]:
    """Safe for GET /api/vm/config (no password)."""
    c = get_vm_config()
    if not c:
        return {"configured": False}
    return {
        "configured": True,
        "vm_name": c.get("vm_name", ""),
        "username": c.get("username", ""),
        "cpu": c.get("cpu"),
        "ram": c.get("ram"),
        "has_password": bool(c.get("password")),
    }


def validate_vm_config(cfg: Optional[Dict[str, Any]]) -> Tuple[bool, str]:
    if not cfg:
        return False, "No VM configuration saved. Use the form and Save, then try again."

    name = cfg.get("vm_name", "")
    user = cfg.get("username", "")
    pw = cfg.get("password", "")
    cpu, ram = cfg.get("cpu"), cfg.get("ram")

    if not name or not user or not pw:
        return False, "vm_name, username, and password are required."

    if not _VM_NAME_RE.match(name):
        return (
            False,
            "vm_name must start with a letter and contain only letters, digits, hyphens (2–62 chars).",
        )

    if not _USER_RE.match(user):
        return False, "username must be lowercase Linux name (a-z, 0-9, _, -)."

    if len(pw) < 8:
        return False, "password must be at least 8 characters."

    if _PW_UNSAFE.search(pw):
        return False, 'password cannot contain newlines, tabs, quotes, backslash, or ":"'

    try:
        cpu_i = int(cpu)
        ram_i = int(ram)
    except (TypeError, ValueError):
        return False, "cpu and ram must be integers."

    if cpu_i < 1 or cpu_i > 64:
        return False, "cpu must be between 1 and 64."

    if ram_i < 512 or ram_i > 512 * 1024:
        return False, "ram must be between 512 (MB) and 524288 (MB)."

    return True, ""


async def try_begin_create() -> Tuple[bool, float]:
    """
    Enforce cooldown between create attempts.
    Returns (allowed, seconds_remaining_if_blocked).
    """
    global _last_create_monotonic
    async with _create_lock:
        now = time.monotonic()
        if _last_create_monotonic > 0.0:
            left = CREATE_COOLDOWN_S - (now - _last_create_monotonic)
            if left > 0:
                return False, left
        _last_create_monotonic = now
        return True, 0.0
