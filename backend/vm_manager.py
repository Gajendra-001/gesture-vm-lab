"""Libvirt / virsh VM operations."""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class LibvirtVM:
    name: str
    state: str  # running | stopped | etc.
    ip: Optional[str]


def _run(args: List[str], timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def list_vms() -> List[LibvirtVM]:
    """Parse `virsh list --all` output."""
    cp = _run(["virsh", "list", "--all"])
    if cp.returncode != 0:
        return []
    lines = cp.stdout.strip().splitlines()
    vms: List[LibvirtVM] = []
    for line in lines[2:]:
        line = line.strip()
        if not line:
            continue
        # Id    Name    State
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        _id, name, state = parts[0], parts[1], parts[2]
        if name in ("Name", "-"):
            continue
        norm = state.lower()
        if "running" in norm:
            st = "running"
        elif "shut off" in norm or "shutoff" in norm.replace(" ", ""):
            st = "stopped"
        else:
            st = norm.replace(" ", "_")
        vms.append(LibvirtVM(name=name, state=st, ip=_dom_ip(name)))
    return vms


def _dom_ip(name: str) -> Optional[str]:
    cp = _run(["virsh", "domifaddr", name])
    if cp.returncode != 0:
        return None
    #  Name       MAC address          Protocol     Address
    # vnet0      52:54:00:...           ipv4         192.168.122.42/24
    m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", cp.stdout)
    return m.group(1) if m else None


def start_vm(name: str) -> tuple[bool, str]:
    cp = _run(["virsh", "start", name])
    ok = cp.returncode == 0
    msg = cp.stdout.strip() or cp.stderr.strip() or ("started" if ok else "failed")
    return ok, msg


def stop_vm(name: str) -> tuple[bool, str]:
    cp = _run(["virsh", "destroy", name])
    if cp.returncode != 0:
        cp = _run(["virsh", "shutdown", name])
    ok = cp.returncode == 0
    msg = cp.stdout.strip() or cp.stderr.strip() or ("stopped" if ok else "failed")
    return ok, msg


def delete_vm(name: str) -> tuple[bool, str]:
    _run(["virsh", "destroy", name])
    cp = _run(["virsh", "undefine", name, "--remove-all-storage"])
    if cp.returncode != 0:
        cp = _run(["virsh", "undefine", name])
    ok = cp.returncode == 0
    msg = (cp.stderr or cp.stdout or "").strip()
    return ok, msg or ("removed" if ok else "failed")


def vm_dominfo(name: str) -> str:
    """Primary dashboard log view: virsh dominfo."""
    import subprocess as sp

    out = sp.getoutput(f"virsh dominfo {name}")
    if out.strip():
        return out
    return "virsh dominfo returned empty (check VM name / libvirt permissions)."


def vm_logs(name: str, lines: int = 200) -> str:
    """Prefer dominfo; add journal tail when useful."""
    primary = vm_dominfo(name)
    cp = _run(["journalctl", "-u", "libvirtd", "-n", str(min(lines, 80)), "--no-pager"])
    extra = ""
    if cp.returncode == 0 and cp.stdout.strip():
        extra = "\n\n--- libvirtd journal (tail) ---\n" + cp.stdout[-4000:]
    return primary + extra
