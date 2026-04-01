"""
HTTP calls to FastAPI hybrid VM endpoints (+ optional local browser / terminal).
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import webbrowser
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger(__name__)


class HybridActions:
    def __init__(self, backend_base: str, timeout_s: float = 120.0) -> None:
        self.base = backend_base.rstrip("/")
        self.timeout_s = timeout_s

    def _post(self, path: str, json_body: Optional[Dict[str, Any]] = None) -> requests.Response:
        url = f"{self.base}{path}"
        return requests.post(
            url,
            json=json_body or {},
            timeout=self.timeout_s,
            headers={"Content-Type": "application/json"},
        )

    def create(self) -> requests.Response:
        return self._post("/api/vm/create")

    def stop(self, vm_name: Optional[str] = None) -> requests.Response:
        body: Dict[str, Any] = {}
        if vm_name:
            body["vm_name"] = vm_name
        return self._post("/api/vm/stop", body)

    def delete(self, vm_name: Optional[str] = None) -> requests.Response:
        body: Dict[str, Any] = {}
        if vm_name:
            body["vm_name"] = vm_name
        return self._post("/api/vm/delete", body)

    def terminal(self) -> requests.Response:
        return self._post("/api/vm/terminal", {})

    def run(
        self,
        action: str,
        *,
        open_browser_terminal: bool = True,
        open_local_xterm: bool = False,
    ) -> str:
        """Execute action; return human-readable result."""
        try:
            if action == "create":
                r = self.create()
            elif action == "stop":
                r = self.stop()
            elif action == "delete":
                r = self.delete()
            elif action == "terminal":
                r = self.terminal()
            else:
                return f"unknown action: {action}"

            if not r.ok:
                try:
                    detail = r.json().get("detail", r.text)
                except Exception:
                    detail = r.text
                return f"HTTP {r.status_code}: {detail}"

            data = r.json() if r.content else {}
            msg = data.get("message", data.get("ok", "ok"))

            if action == "terminal" and open_browser_terminal:
                url = data.get("terminal_url")
                if url:
                    logger.info("Opening browser: %s", url)
                    webbrowser.open(url)

            if action == "terminal" and open_local_xterm:
                _maybe_open_local_ssh_terminal(data)

            return str(msg)
        except requests.RequestException as ex:
            logger.exception("request failed")
            return f"request error: {ex}"


def _maybe_open_local_ssh_terminal(data: Dict[str, Any]) -> None:
    ip = data.get("ip")
    user = data.get("username") or "ubuntu"
    if not ip:
        return
    if os.getenv("HYBRID_OPEN_LOCAL_XTERM", "").lower() not in ("1", "true", "yes"):
        return
    for exe in ("x-terminal-emulator", "gnome-terminal", "xterm"):
        path = shutil.which(exe)
        if not path:
            continue
        try:
            if exe == "gnome-terminal":
                subprocess.Popen(
                    [path, "--", "ssh", f"{user}@{ip}"],
                    start_new_session=True,
                )
            else:
                subprocess.Popen(
                    [path, "-e", f"ssh {user}@{ip}"],
                    start_new_session=True,
                )
            return
        except Exception as ex:
            logger.warning("local terminal spawn failed: %s", ex)
