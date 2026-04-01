"""Backward-compatible re-export of ``services.vbox_manager``."""
from services.vbox_manager import (  # noqa: F401
    VBoxVM,
    get_vm_ip,
    get_vm_status,
    list_vms,
    start_vm,
    stop_vm,
    vm_logs,
)
