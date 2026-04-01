"""
VirtualBox management: list, status, IP (guestproperty + ARP fallback), start/stop.
"""
from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

GA_WARNING = (
    "Install Guest Additions inside the VM to enable automatic IP detection via "
    "VBoxManage guestproperty."
)
BRIDGED_HINT = (
    "VM appears to use bridged networking — if guestproperty has no IP, check your "
    "router DHCP leases or run `ip a` inside the guest."
)


@dataclass
class VBoxVM:
    name: str
    uuid: str
    state: str
    ip: Optional[str] = None
    ip_error: Optional[str] = None
    network_hint: Optional[str] = None


def _run(args: List[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
    logger.debug("VBox command: %s", " ".join(args))
    cp = subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    out = (cp.stdout or "") + (cp.stderr or "")
    if out.strip():
        logger.debug("VBox output (rc=%s): %s", cp.returncode, out[:2000])
    return cp


def _normalize_mac(mac: str) -> str:
    return re.sub(r"[^0-9a-fA-F]", "", mac).lower()


def _machinereadable(vm_name: str) -> str:
    cp = _run(["VBoxManage", "showvminfo", vm_name, "--machinereadable"])
    if cp.returncode != 0:
        logger.warning("showvminfo failed for %s: %s", vm_name, cp.stderr)
        return ""
    return cp.stdout or ""


def get_vm_status(vm_name: str) -> str:
    """Parse VMState from showvminfo --machinereadable."""
    cp = _run(["VBoxManage", "showvminfo", vm_name, "--machinereadable"])
    if cp.returncode != 0:
        logger.warning("showvminfo failed for %s: %s", vm_name, cp.stderr)
        return "unknown"
    text = cp.stdout or ""
    for line in text.splitlines():
        if line.startswith("VMState="):
            raw = line.split("=", 1)[1].strip().strip('"')
            if raw == "running":
                return "running"
            if raw in ("poweroff", "saved", "aborted"):
                return "stopped"
            logger.info("VM %s VMState=%s", vm_name, raw)
            return raw
    return "unknown"


def _first_mac_from_vm(vm_name: str) -> Optional[str]:
    text = _machinereadable(vm_name)
    for line in text.splitlines():
        m = re.match(r"^macaddress(\d+)=(.+)$", line.strip())
        if not m:
            continue
        val = m.group(2).strip().strip('"')
        if val and val.lower() != "null":
            logger.info("VM %s MAC from config: %s", vm_name, val)
            return val
    return None


def _is_bridged_networking(vm_name: str) -> bool:
    text = _machinereadable(vm_name)
    for line in text.splitlines():
        line_l = line.lower()
        if "bridgeadapter" in line_l and "=" in line:
            val = line.split("=", 1)[1].strip().strip('"')
            if val and val not in ('""', "none", "null"):
                logger.debug("Bridged adapter line: %s", line[:120])
                return True
        if "bridged" in line_l and "nic" in line_l:
            return True
    return False


def _ip_from_guestproperty(vm_name: str) -> Tuple[Optional[str], str]:
    cp = _run(
        [
            "VBoxManage",
            "guestproperty",
            "get",
            vm_name,
            "/VirtualBox/GuestInfo/Net/0/V4/IP",
        ],
        timeout=30,
    )
    output = (cp.stdout or "") + (cp.stderr or "")
    logger.info("guestproperty get Net/0/V4/IP for %s: %s", vm_name, output.strip()[:500])

    if "No value set" in output or "no value" in output.lower():
        return None, "guestproperty_empty"
    if not output.strip():
        return None, "guestproperty_empty"

    for line in output.splitlines():
        if "Value:" in line:
            rest = line.split("Value:", 1)[1].strip().split()
            if rest:
                maybe = rest[0].strip()
                if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", maybe):
                    logger.info("IP from guestproperty for %s: %s", vm_name, maybe)
                    return maybe, "guestproperty"

    parts = output.split()
    if not parts:
        return None, "guestproperty_empty"

    candidate = parts[-1].strip()
    if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", candidate):
        logger.info("IP from guestproperty for %s: %s", vm_name, candidate)
        return candidate, "guestproperty"

    return None, "guestproperty_parse"


def _ip_from_arp(mac: str) -> Optional[str]:
    mac_n = _normalize_mac(mac)
    if len(mac_n) < 12:
        return None

    cp = _run(["arp", "-a"], timeout=15)
    for line in (cp.stdout or "").splitlines():
        m = re.search(
            r"\((\d{1,3}(?:\.\d{1,3}){3})\)\s+at\s+([0-9a-f:]+)",
            line,
            re.I,
        )
        if m and _normalize_mac(m.group(2)) == mac_n[:12]:
            logger.info("ARP (arp -a): %s -> %s", mac[:14], m.group(1))
            return m.group(1)

    cp2 = _run(["ip", "neigh"], timeout=15)
    for line in (cp2.stdout or "").splitlines():
        m = re.match(
            r"^(\d{1,3}(?:\.\d{1,3}){3})\s+\S+\s+lladdr\s+([0-9a-f:]+)",
            line.strip(),
            re.I,
        )
        if m and _normalize_mac(m.group(2)) == mac_n[:12]:
            logger.info("ARP (ip neigh): %s -> %s", mac[:14], m.group(1))
            return m.group(1)
    return None


def get_vm_ip(vm_name: str) -> Dict[str, Any]:
    """
    Resolve guest IP: guestproperty first, then ARP by VM MAC.
    Returns API-friendly dict with ip, error, hint.
    """
    state = get_vm_status(vm_name)
    if state != "running":
        return {
            "ip": None,
            "error": None,
            "hint": None,
            "method": None,
            "message": "VM is not running (no guest IP to query).",
        }

    ip, method = _ip_from_guestproperty(vm_name)
    if ip:
        hint = BRIDGED_HINT if _is_bridged_networking(vm_name) else None
        return {
            "ip": ip,
            "error": None,
            "hint": hint,
            "method": method,
            "message": None,
        }

    mac = _first_mac_from_vm(vm_name)
    if mac:
        arp_ip = _ip_from_arp(mac)
        if arp_ip:
            return {
                "ip": arp_ip,
                "error": None,
                "hint": BRIDGED_HINT if _is_bridged_networking(vm_name) else None,
                "method": "arp",
                "message": None,
            }

    err_msg = GA_WARNING
    if method == "guestproperty_empty":
        err_msg = "Guest Additions not installed or guest IP not reported yet." + " " + GA_WARNING

    hint = None
    if _is_bridged_networking(vm_name):
        hint = BRIDGED_HINT

    logger.warning("IP detection failed for %s: %s", vm_name, err_msg)

    return {
        "ip": None,
        "error": err_msg,
        "hint": hint,
        "method": None,
        "message": err_msg,
    }


def list_vms() -> List[VBoxVM]:
    cp = _run(["VBoxManage", "list", "vms"])
    if cp.returncode != 0:
        logger.error("VBoxManage list vms failed: %s", cp.stderr)
        return []

    vms: List[VBoxVM] = []
    for line in cp.stdout.strip().splitlines():
        m = re.match(r'^"([^"]+)"\s+\{([^}]+)\}', line.strip())
        if not m:
            continue
        name, uid = m.group(1), m.group(2)
        st = get_vm_status(name)
        ip = None
        ip_error = None
        network_hint = None

        if st == "running":
            info = get_vm_ip(name)
            ip = info.get("ip")
            if ip is None:
                ip_error = info.get("error") or info.get("message")
                network_hint = info.get("hint")
            else:
                network_hint = info.get("hint")

        vms.append(
            VBoxVM(
                name=name,
                uuid=uid,
                state=st,
                ip=ip,
                ip_error=ip_error,
                network_hint=network_hint,
            )
        )
    return vms


def start_vm(name: str) -> Tuple[bool, str]:
    cp = _run(["VBoxManage", "startvm", name, "--type", "headless"])
    ok = cp.returncode == 0
    msg = (cp.stdout or cp.stderr or "").strip() or ("started" if ok else "failed")
    logger.info("startvm %s -> %s", name, msg[:200])
    return ok, msg


def stop_vm(name: str) -> Tuple[bool, str]:
    cp = _run(["VBoxManage", "controlvm", name, "poweroff"])
    if cp.returncode != 0:
        cp = _run(["VBoxManage", "controlvm", name, "acpipowerbutton"])
    ok = cp.returncode == 0
    msg = (cp.stdout or cp.stderr or "").strip() or ("stopped" if ok else "failed")
    logger.info("stopvm %s -> %s", name, msg[:200])
    return ok, msg


def vm_logs(name: str) -> str:
    cp = _run(["VBoxManage", "showvminfo", name])
    if cp.returncode == 0 and cp.stdout.strip():
        return cp.stdout[:12000] + ("\n..." if len(cp.stdout) > 12000 else "")
    return (cp.stderr or cp.stdout or "No VirtualBox info available.").strip()
