#!/usr/bin/env bash
# Cloud-init Ubuntu VM via libvirt/virt-install (invoked by FastAPI with env vars).
# Required env: VM_NAME, VM_CREATE_USERNAME, VM_CREATE_PASSWORD, VM_CREATE_CPU, VM_CREATE_RAM_MB
# Host: GESTURE_UBUNTU_CLOUD_IMAGE = absolute path to Ubuntu cloud .img/.qcow2 (same as cloud base).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

log() {
  printf '%s\n' "[vm_create] $*"
}

if ! command -v virsh >/dev/null 2>&1; then
  log "ERROR: virsh not found. Install libvirt client tools."
  exit 1
fi

: "${VM_NAME:?VM_NAME is required}"
: "${VM_CREATE_USERNAME:?VM_CREATE_USERNAME is required}"
: "${VM_CREATE_PASSWORD:?VM_CREATE_PASSWORD is required}"
: "${VM_CREATE_CPU:?VM_CREATE_CPU is required}"
: "${VM_CREATE_RAM_MB:?VM_CREATE_RAM_MB is required}"

BASE="${GESTURE_UBUNTU_CLOUD_IMAGE:-${GESTURE_CLOUD_IMAGE:-}}"
if [[ ! -f "$BASE" ]]; then
  log "ERROR: Set GESTURE_UBUNTU_CLOUD_IMAGE in .env to the absolute path of an Ubuntu cloud image (.img/.qcow2)."
  log "Example: /var/lib/libvirt/images/jammy-server-cloudimg-amd64.img"
  exit 1
fi

if ! command -v qemu-img >/dev/null 2>&1; then
  log "ERROR: qemu-img not found (install qemu-utils)."
  exit 1
fi

if ! command -v virt-install >/dev/null 2>&1; then
  log "ERROR: virt-install not found (install virtinst)."
  exit 1
fi

WORKDIR=$(mktemp -d "/tmp/gesture-vm-create.XXXXXX")
cleanup() {
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

CI_DIR="${WORKDIR}/ci"
mkdir -p "$CI_DIR"

log "Generating cloud-init (meta-data, user-data)…"
if ! VM_NAME="$VM_NAME" VM_CREATE_USERNAME="$VM_CREATE_USERNAME" VM_CREATE_PASSWORD="$VM_CREATE_PASSWORD" \
  python3 "${SCRIPT_DIR}/gen_cloud_init.py" "$CI_DIR"; then
  log "ERROR: gen_cloud_init.py failed"
  exit 1
fi

LIBDIR="${GESTURE_LIBVIRT_IMAGES:-/var/lib/libvirt/images}"
mkdir -p "$LIBDIR"
DISK="${LIBDIR}/${VM_NAME}.qcow2"

if [[ -f "$DISK" ]]; then
  log "ERROR: Disk already exists: ${DISK} — pick another VM name or remove the disk."
  exit 1
fi

DISK_GB="${GESTURE_DISK_SIZE_GB:-20}"
log "Creating qcow2 disk ${DISK} (${DISK_GB}G) backed by cloud image…"
qemu-img create -f qcow2 -F qcow2 -b "$BASE" "$DISK" "${DISK_GB}G"

SEED=""
SEED_IS_ISO=0
if command -v cloud-localds >/dev/null 2>&1; then
  SEED="${WORKDIR}/seed.img"
  cloud-localds "$SEED" "${CI_DIR}/user-data" "${CI_DIR}/meta-data"
  log "cloud-localds seed: ${SEED}"
else
  SEED="${WORKDIR}/seed.iso"
  SEED_IS_ISO=1
  if command -v genisoimage >/dev/null 2>&1; then
    genisoimage -output "$SEED" -volid cidata -joliet -rock "$CI_DIR"
  elif command -v mkisofs >/dev/null 2>&1; then
    mkisofs -output "$SEED" -volid cidata -joliet -rock "$CI_DIR"
  else
    log "ERROR: Install cloud-image-utils (cloud-localds) or genisoimage/mkisofs."
    exit 1
  fi
  log "cidata ISO: ${SEED}"
fi

NETWORK="${GESTURE_LIBVIRT_NETWORK:-default}"
OS_VARIANT="${GESTURE_OS_VARIANT:-ubuntu22.04}"

log "Starting virt-install (name=${VM_NAME} vcpus=${VM_CREATE_CPU} memory=${VM_CREATE_RAM_MB}M network=${NETWORK})…"

if [[ "$SEED_IS_ISO" -eq 1 ]]; then
  virt-install \
    --name "$VM_NAME" \
    --memory "$VM_CREATE_RAM_MB" \
    --vcpus "$VM_CREATE_CPU" \
    --disk "path=${DISK},format=qcow2,bus=virtio" \
    --disk "path=${SEED},device=cdrom" \
    --network "network=${NETWORK}" \
    --import \
    --os-variant "$OS_VARIANT" \
    --noautoconsole \
    --noreboot
else
  virt-install \
    --name "$VM_NAME" \
    --memory "$VM_CREATE_RAM_MB" \
    --vcpus "$VM_CREATE_CPU" \
    --disk "path=${DISK},format=qcow2,bus=virtio" \
    --disk "path=${SEED},device=disk,bus=virtio" \
    --network "network=${NETWORK}" \
    --import \
    --os-variant "$OS_VARIANT" \
    --noautoconsole \
    --noreboot
fi

log "virt-install finished; domain defined. Starting domain…"
virsh start "$VM_NAME" || {
  log "WARNING: virsh start failed (domain may already be running)."
}

log "Waiting for guest IP and SSH (port 22) — this can take several minutes after first boot…"
MAX_ATTEMPTS=120
SLEEP_SEC=5
for ((attempt = 1; attempt <= MAX_ATTEMPTS; attempt++)); do
  IP=""
  IP=$(virsh domifaddr "$VM_NAME" 2>/dev/null | grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}' | head -1 || true)

  if [[ -n "${IP}" ]]; then
    if command -v nc >/dev/null 2>&1; then
      if nc -z -w 3 "$IP" 22 2>/dev/null; then
        log "SSH ready at ${IP}:22 — login as ${VM_CREATE_USERNAME}"
        exit 0
      fi
    else
      log "Guest address ${IP} detected (install netcat-openbsd for port-22 checks). Assuming SSH after cloud-init."
      exit 0
    fi
  fi

  if ((attempt % 6 == 0)); then
    log "Still waiting for network/SSH… attempt ${attempt}/${MAX_ATTEMPTS}"
  fi
  sleep "$SLEEP_SEC"
done

log "Timeout: SSH was not confirmed open. Check: virsh console ${VM_NAME} — cloud-init may still be running."
exit 0
