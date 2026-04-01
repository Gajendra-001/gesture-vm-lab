"""
Map gesture class names to host commands (vm.sh + terminal).
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable, Dict, Optional

logger = logging.getLogger(__name__)

# Gesture labels from training folders → shell actions
ACTION_LABELS = frozenset({"create_vm", "delete_vm", "stop_vm", "terminal"})


def default_project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _vm_sh_path(root: Path) -> Path:
    p = root / "vm.sh"
    if p.is_file():
        return p
    return (root / "scripts" / "vm.sh").resolve()


def run_vm_subcommand(subcommand: str, project_root: Path, timeout: Optional[float] = 600.0) -> bool:
    """
    Run `./vm.sh <subcommand>` from project root (root vm.sh delegates to scripts/vm.sh).
    subcommand: create | stop | delete
    """
    vm_sh = _vm_sh_path(project_root)
    if not vm_sh.is_file():
        logger.error("vm.sh not found under %s", project_root)
        return False

    cmd = ["bash", str(vm_sh), subcommand]
    logger.info("Executing: cwd=%s %s", project_root, " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ},
        )
        if proc.stdout:
            logger.debug("stdout:\n%s", proc.stdout[-4000:])
        if proc.stderr:
            logger.debug("stderr:\n%s", proc.stderr[-4000:])
        if proc.returncode != 0:
            logger.warning("Command exited %s", proc.returncode)
            return False
        return True
    except subprocess.TimeoutExpired:
        logger.error("Command timed out after %s s", timeout)
        return False
    except Exception as ex:
        logger.exception("run_vm_subcommand failed: %s", ex)
        return False


def open_system_terminal(project_root: Path) -> bool:
    """Prefer gnome-terminal, then x-terminal-emulator, then xterm."""
    cwd = str(project_root.resolve())
    candidates = (
        ["gnome-terminal", f"--working-directory={cwd}"],
        ["x-terminal-emulator"],
        ["xterm"],
    )
    for argv in candidates:
        exe = argv[0]
        if not shutil.which(exe):
            continue
        try:
            logger.info("Opening terminal: %s", argv)
            subprocess.Popen(
                argv,
                cwd=cwd,
                start_new_session=True,
            )
            return True
        except Exception as ex:
            logger.warning("Failed to start %s: %s", exe, ex)
    logger.error("No supported terminal emulator found (gnome-terminal, x-terminal-emulator, xterm)")
    return False


def build_action_handlers(
    project_root: Path,
) -> Dict[str, Callable[[], bool]]:
    root = project_root.resolve()

    def create() -> bool:
        return run_vm_subcommand("create", root)

    def delete() -> bool:
        return run_vm_subcommand("delete", root)

    def stop() -> bool:
        return run_vm_subcommand("stop", root)

    def terminal() -> bool:
        return open_system_terminal(root)

    return {
        "create_vm": create,
        "delete_vm": delete,
        "stop_vm": stop,
        "terminal": terminal,
    }


class ActionCooldown:
    """Enforce minimum seconds between executed actions."""

    def __init__(self, cooldown_s: float = 5.0) -> None:
        if cooldown_s < 0:
            raise ValueError("cooldown_s must be non-negative")
        self.cooldown_s = cooldown_s
        self._last: Optional[float] = None

    def try_acquire(self) -> bool:
        now = time.monotonic()
        if self._last is not None and (now - self._last) < self.cooldown_s:
            return False
        self._last = now
        return True

    def remaining(self) -> float:
        last = self._last
        if last is None:
            return 0.0
        now = time.monotonic()
        left = self.cooldown_s - (now - last)
        return max(0.0, left)
