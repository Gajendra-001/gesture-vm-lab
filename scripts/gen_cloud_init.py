#!/usr/bin/env python3
"""
Write meta-data + user-data for Ubuntu cloud-init (no PyYAML dependency).
Reads: VM_NAME, VM_CREATE_USERNAME, VM_CREATE_PASSWORD from environment.
Usage: gen_cloud_init.py <output_directory>
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_VM_NAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9-]{1,61}$")
_USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


def _escape_double_quoted(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: gen_cloud_init.py <outdir>", file=sys.stderr)
        return 2

    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)

    vm = os.environ.get("VM_NAME", "").strip()
    user = os.environ.get("VM_CREATE_USERNAME", "").strip().lower()
    pw = os.environ.get("VM_CREATE_PASSWORD", "")

    if not _VM_NAME_RE.match(vm) or not _USER_RE.match(user) or len(pw) < 8:
        print("invalid VM_NAME / VM_CREATE_USERNAME / password", file=sys.stderr)
        return 1

    meta = out / "meta-data"
    meta.write_text(f"instance-id: iid-{vm}\nlocal-hostname: {vm}\n", encoding="utf-8")

    pw_esc = _escape_double_quoted(pw)

    user_data = f"""#cloud-config
hostname: {vm}
manage_etc_hosts: true
ssh_pwauth: true

users:
  - name: {user}
    groups: [adm, sudo, docker]
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    plain_text_passwd: "{pw_esc}"

packages:
  - openssh-server
  - docker.io

package_update: true
package_upgrade: false

runcmd:
  - apt-get update -y || true
  - systemctl enable ssh || true
  - systemctl start ssh || true
  - ufw allow OpenSSH || true
  - ufw allow ssh || true
  - systemctl enable docker || true
  - systemctl start docker || true
  - usermod -aG docker {user} || true
"""
    (out / "user-data").write_text(user_data, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
