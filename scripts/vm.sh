#!/usr/bin/env bash
# Real VM provisioning script — streamed line-by-line to the WebSocket log hub.
set -u

log() { printf '%s\n' "$*"; }

log "[vm.sh] Gesture VM Lab — provisioning started (PID $$)"
log "[vm.sh] Script path: $0"
log "[vm.sh] Working directory: $(pwd)"
log "[vm.sh] User: $(whoami)"

VM_NAME="${GESTURE_VM_NAME:-gesture-lab-$(date +%s)}"
NETWORK="${GESTURE_LIBVIRT_NETWORK:-default}"

if ! command -v virsh >/dev/null 2>&1; then
  log "[vm.sh] ERROR: virsh not found. Install libvirt-clients / libvirt."
  exit 1
fi

# Subcommands for gesture_vm_control / CLI: create | stop | delete (optional explicit ./vm.sh create)
if [[ "${1:-}" == "stop" ]]; then
  VM_NAME="${GESTURE_VM_NAME:-}"
  if [[ -z "$VM_NAME" ]]; then
    VM_NAME=$(virsh list --name --state-running 2>/dev/null | head -1 | tr -d '\r' | tr -d '[:space:]')
  fi
  if [[ -z "$VM_NAME" ]]; then
    log "[vm.sh] stop: no running domain (set GESTURE_VM_NAME or start a VM)"
    exit 1
  fi
  log "[vm.sh] stop: ${VM_NAME}"
  virsh destroy "${VM_NAME}" 2>&1 | while read -r line; do log "[virsh] $line"; done
  RC=${PIPESTATUS[0]}
  if [[ $RC -ne 0 ]]; then
    virsh shutdown "${VM_NAME}" 2>&1 | while read -r line; do log "[virsh] $line"; done || true
  else
    log "[vm.sh] destroyed ${VM_NAME}"
  fi
  log "[vm.sh] stop finished"
  exit 0
fi

if [[ "${1:-}" == "delete" ]]; then
  VM_NAME="${GESTURE_VM_NAME:-}"
  if [[ -z "$VM_NAME" ]]; then
    VM_NAME=$(virsh list --all --name 2>/dev/null | grep -v '^$' | head -1 | tr -d '\r' | tr -d '[:space:]')
    log "[vm.sh] delete: GESTURE_VM_NAME unset — using first listed domain: ${VM_NAME:-<none>}"
  fi
  if [[ -z "$VM_NAME" ]]; then
    log "[vm.sh] delete: no domain found"
    exit 1
  fi
  log "[vm.sh] delete: ${VM_NAME}"
  virsh destroy "${VM_NAME}" 2>/dev/null || true
  virsh undefine "${VM_NAME}" --remove-all-storage 2>&1 | while read -r line; do log "[virsh] $line"; done
  RC=${PIPESTATUS[0]}
  if [[ $RC -ne 0 ]]; then
    virsh undefine "${VM_NAME}" 2>&1 | while read -r line; do log "[virsh] $line"; done || true
  fi
  log "[vm.sh] delete finished for ${VM_NAME}"
  exit 0
fi

if [[ "${1:-}" == "create" ]]; then
  shift
fi

if command -v virt-install >/dev/null 2>&1; then
  log "[vm.sh] Using virt-install for domain: ${VM_NAME}"
  # Cloud image path can be overridden
  DISK_PATH="${GESTURE_VM_DISK:-/var/lib/libvirt/images/${VM_NAME}.qcow2}"
  if [[ ! -f "${GESTURE_CLOUD_IMAGE:-}" ]]; then
    log "[vm.sh] GESTURE_CLOUD_IMAGE not set or missing — creating empty qcow2 and minimal install hint."
    log "[vm.sh] Set GESTURE_CLOUD_IMAGE to a cloud image .qcow2 for full automation."
    if command -v qemu-img >/dev/null 2>&1; then
      qemu-img create -f qcow2 "${DISK_PATH}" 8G 2>&1 | while read -r line; do log "[qemu-img] $line"; done
    else
      log "[vm.sh] qemu-img not found; skipping disk creation."
    fi
    log "[vm.sh] Provisioning step complete (disk prepared). Define VM manually or set GESTURE_CLOUD_IMAGE."
    log "[vm.sh] VM name: ${VM_NAME}"
    log "[vm.sh] Done."
    exit 0
  fi
  virt-install \
    --name "${VM_NAME}" \
    --memory 2048 \
    --vcpus 2 \
    --disk path="${GESTURE_CLOUD_IMAGE}",device=disk,bus=virtio \
    --import \
    --network network="${NETWORK}" \
    --noautoconsole \
    --os-variant detect=on 2>&1 | while read -r line; do log "[virt-install] $line"; done
  RC=${PIPESTATUS[0]}
  if [[ $RC -ne 0 ]]; then
    log "[vm.sh] virt-install failed with code $RC"
    exit "$RC"
  fi
else
  log "[vm.sh] virt-install not found — creating transient domain via qemu-img + virsh (if possible)."
  IMG="/var/lib/libvirt/images/${VM_NAME}.qcow2"
  if command -v qemu-img >/dev/null 2>&1; then
    qemu-img create -f qcow2 "${IMG}" 4G 2>&1 | while read -r line; do log "[qemu-img] $line"; done
  fi
  log "[vm.sh] Install virt-install and set GESTURE_CLOUD_IMAGE for automated cloud imports."
fi

# Report address when domain exists
sleep 2
if virsh dominfo "${VM_NAME}" >/dev/null 2>&1; then
  ADDR=$(virsh domifaddr "${VM_NAME}" 2>/dev/null | grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}' | head -1 || true)
  if [[ -n "${ADDR}" ]]; then
    log "[vm.sh] VM ready at IP ${ADDR}"
  else
    log "[vm.sh] VM ${VM_NAME} created; IP not yet assigned (guest agent / DHCP)."
  fi
else
  log "[vm.sh] No libvirt domain '${VM_NAME}' — script finished setup steps only."
fi

log "[vm.sh] Pipeline finished successfully."
exit 0
