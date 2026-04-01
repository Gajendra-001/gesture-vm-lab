"""Application configuration loaded from environment."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT / ".env")

# VM provisioning script (real bash). Default matches subprocess.Popen(["bash", ".../scripts/vm.sh"]).
VM_SCRIPT_PATH = Path(
    os.getenv(
        "VM_SCRIPT_PATH",
        str(_ROOT / "scripts" / "vm.sh"),
    )
).resolve()

# Cloud-init / virt-install path (gesture + POST /create when config is saved)
VM_CREATE_SCRIPT_PATH = Path(
    os.getenv(
        "VM_CREATE_SCRIPT_PATH",
        str(_ROOT / "scripts" / "vm_create.sh"),
    )
).resolve()

# Ubuntu cloud image (.img/.qcow2) — required for vm_create.sh
GESTURE_UBUNTU_CLOUD_IMAGE = os.getenv("GESTURE_UBUNTU_CLOUD_IMAGE", "").strip()

FRONTEND_DIR = Path(os.getenv("FRONTEND_DIR", str(_ROOT / "frontend"))).resolve()

WEBAPP_DIR = Path(os.getenv("WEBAPP_DIR", str(_ROOT / "webapp"))).resolve()

# Dashboard auth (optional)
AUTH_USERNAME = os.getenv("DASHBOARD_USERNAME", "admin")
AUTH_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "changeme")
SESSION_SECRET = os.getenv("SESSION_SECRET", "change-this-session-secret-in-production")

# noVNC / GUI proxy (per-VM or host default)
NOVNC_DEFAULT_PORT = int(os.getenv("NOVNC_DEFAULT_PORT", "6080"))

# Model path for gesture inference
GESTURE_MODEL_PATH = Path(
    os.getenv("GESTURE_MODEL_PATH", str(_ROOT / "ai" / "gesture_model.pkl"))
).resolve()
