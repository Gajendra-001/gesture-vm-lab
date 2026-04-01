#!/usr/bin/env bash
# Wrapper so `bash /home/gajendra/gesture-vm-lab/vm.sh` runs the real provisioning script.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$DIR/scripts/vm.sh" "$@"
