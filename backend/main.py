"""Gesture VM Lab — FastAPI backend with CORS, VM APIs, gesture inference, WebSocket logs."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

# Allow importing `ai` package from project root
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import logging
import os

from backend import config
from backend import hybrid_cooldown
from backend import vm_provision
from backend.ssh_terminal import ssh_terminal_session
from backend import vm_manager
from services import vbox_manager
from backend.websocket_logs import log_broadcaster

try:
    from ai import inference as gesture_inference
except ImportError:
    gesture_inference = None  # type: ignore


def _combined_vm_rows() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for v in vm_manager.list_vms():
        rows.append(
            {
                "name": v.name,
                "status": v.state,
                "ip": v.ip if v.ip else None,
                "ip_error": None,
                "network_hint": None,
                "provider": "libvirt",
            }
        )
    for v in vbox_manager.list_vms():
        rows.append(
            {
                "name": v.name,
                "status": v.state,
                "ip": v.ip,
                "ip_error": v.ip_error,
                "network_hint": v.network_hint,
                "uuid": v.uuid,
                "provider": "virtualbox",
            }
        )
    return rows


def _provider_for_vm(vm: str) -> str:
    for x in vm_manager.list_vms():
        if x.name == vm:
            return "libvirt"
    for x in vbox_manager.list_vms():
        if x.name == vm:
            return "virtualbox"
    raise HTTPException(status_code=404, detail=f"VM not found: {vm}")


def _first_running_vm_row() -> Optional[Dict[str, Any]]:
    for row in _combined_vm_rows():
        if row.get("status") == "running":
            return row
    return None


def _first_stopped_libvirt_name() -> Optional[str]:
    for v in vm_manager.list_vms():
        if v.state == "stopped":
            return v.name
    return None


app = FastAPI(title="Gesture VM Lab", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(SessionMiddleware, secret_key=config.SESSION_SECRET)

# SSH terminal WebSocket must be registered on the app (not only APIRouter) so
# /ws/ssh resolves reliably (avoids HTTP 404 {"detail":"Not Found"} on upgrade).


@app.on_event("startup")
async def _startup_logging() -> None:
    level = (
        logging.DEBUG
        if os.getenv("VBOX_DEBUG", "").lower() in ("1", "true", "yes")
        else logging.INFO
    )
    logging.basicConfig(
        level=level,
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("services.vbox_manager").setLevel(level)


@app.get("/api/health")
async def health() -> Dict[str, str]:
    return {
        "status": "ok",
        "vm_script": str(config.VM_SCRIPT_PATH),
        "vm_create_script": str(config.VM_CREATE_SCRIPT_PATH),
        "ubuntu_cloud_image_configured": bool(config.GESTURE_UBUNTU_CLOUD_IMAGE),
    }


@app.get("/vms")
async def list_vms() -> JSONResponse:
    """All libvirt + VirtualBox VMs (VBox IP via guestproperty when running)."""
    return JSONResponse(content=_combined_vm_rows())


@app.post("/start/{vm}")
async def unified_start(vm: str) -> JSONResponse:
    prov = _provider_for_vm(vm)
    if prov == "libvirt":
        ok, msg = vm_manager.start_vm(vm)
    else:
        ok, msg = vbox_manager.start_vm(vm)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse({"ok": True, "message": msg, "provider": prov})


@app.post("/stop/{vm}")
async def unified_stop(vm: str) -> JSONResponse:
    prov = _provider_for_vm(vm)
    if prov == "libvirt":
        ok, msg = vm_manager.stop_vm(vm)
    else:
        ok, msg = vbox_manager.stop_vm(vm)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse({"ok": True, "message": msg, "provider": prov})


@app.get("/logs/{vm}")
async def unified_logs(vm: str) -> JSONResponse:
    prov = _provider_for_vm(vm)
    if prov == "libvirt":
        text = vm_manager.vm_logs(vm)
    else:
        text = vbox_manager.vm_logs(vm)
    return JSONResponse({"logs": text})


@app.post("/create")
async def create_vm_from_script() -> JSONResponse:
    """Provision cloud-init Ubuntu VM (requires saved /api/vm/config + GESTURE_UBUNTU_CLOUD_IMAGE)."""
    return await _start_cloud_vm_create()


@app.post("/api/vm/config")
async def save_vm_config(body: Dict[str, Any]) -> JSONResponse:
    """Store VM parameters for the next create gesture or POST /create."""
    cfg = vm_provision.build_vm_config(body)
    ok, msg = vm_provision.validate_vm_config(cfg)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    vm_provision.commit_vm_config(cfg)
    return JSONResponse({"ok": True, "message": "VM configuration saved"})


@app.get("/api/vm/config")
async def read_vm_config() -> JSONResponse:
    """Return saved config without exposing the password."""
    return JSONResponse(vm_provision.get_vm_config_public())


# --- Hybrid YOLO + MediaPipe client API ---
@app.post("/api/vm/create")
async def api_hybrid_vm_create() -> JSONResponse:
    """Cloud-init create (same as POST /create; uses saved /api/vm/config)."""
    return await _start_cloud_vm_create()


@app.post("/api/vm/stop")
async def api_hybrid_vm_stop(body: Dict[str, Any]) -> JSONResponse:
    allowed, wait_s = await hybrid_cooldown.try_acquire()
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Hybrid action cooldown — retry in {wait_s:.1f}s",
        )
    name = body.get("vm_name")
    if not name:
        row = _first_running_vm_row()
        if not row:
            raise HTTPException(status_code=400, detail="No running VM to stop")
        name = str(row["name"])
        prov = str(row["provider"])
    else:
        prov = _provider_for_vm(name)

    if prov == "libvirt":
        ok, msg = vm_manager.stop_vm(name)
    else:
        ok, msg = vbox_manager.stop_vm(name)
    await log_broadcaster.broadcast(f"[hybrid] stop {name}: {msg}")
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse({"ok": True, "message": msg, "vm_name": name})


@app.post("/api/vm/delete")
async def api_hybrid_vm_delete(body: Dict[str, Any]) -> JSONResponse:
    allowed, wait_s = await hybrid_cooldown.try_acquire()
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Hybrid action cooldown — retry in {wait_s:.1f}s",
        )
    name = body.get("vm_name")
    if not name:
        name = _first_stopped_libvirt_name()
        if not name:
            raise HTTPException(
                status_code=400,
                detail="No stopped libvirt VM to delete (pass vm_name)",
            )
    ok, msg = vm_manager.delete_vm(name)
    await log_broadcaster.broadcast(f"[hybrid] delete {name}: {msg}")
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse({"ok": True, "message": msg, "vm_name": name})


@app.post("/api/vm/terminal")
async def api_hybrid_vm_terminal(request: Request, body: Dict[str, Any]) -> JSONResponse:
    allowed, wait_s = await hybrid_cooldown.try_acquire()
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Hybrid action cooldown — retry in {wait_s:.1f}s",
        )

    ip = (body.get("ip") or "").strip()
    username = (body.get("username") or "").strip()
    vm_name: Optional[str] = body.get("vm_name")

    if not ip:
        row = _first_running_vm_row()
        if not row or not row.get("ip"):
            raise HTTPException(
                status_code=400,
                detail="No running VM with known IP — pass ip in JSON body or start a guest with networking",
            )
        vm_name = str(row["name"])
        ip = str(row["ip"])

    if not username:
        cfg = vm_provision.get_vm_config()
        username = (cfg or {}).get("username") or "ubuntu"

    base = str(request.base_url).rstrip("/")
    terminal_url = f"{base}/terminal.html?ip={ip}"
    await log_broadcaster.broadcast(
        f"[hybrid] terminal hint: {terminal_url} (user={username})"
    )

    if os.getenv("HYBRID_OPEN_LOCAL_XTERM", "").lower() in ("1", "true", "yes"):
        import shutil
        import subprocess

        for exe in ("x-terminal-emulator", "gnome-terminal", "xterm"):
            path = shutil.which(exe)
            if not path:
                continue
            try:
                if exe == "gnome-terminal":
                    subprocess.Popen(
                        [path, "--", "ssh", f"{username}@{ip}"],
                        start_new_session=True,
                    )
                else:
                    subprocess.Popen(
                        [path, "-e", f"ssh {username}@{ip}"],
                        start_new_session=True,
                    )
                break
            except Exception:
                pass

    return JSONResponse(
        {
            "ok": True,
            "message": "Open terminal_url in browser or use SSH client",
            "terminal_url": terminal_url,
            "ip": ip,
            "username": username,
            "vm_name": vm_name,
        }
    )


async def _start_cloud_vm_create() -> JSONResponse:
    cfg = vm_provision.get_vm_config()
    if not cfg:
        raise HTTPException(
            status_code=400,
            detail="Save VM configuration first (home page form → Save, or POST /api/vm/config).",
        )
    ok, msg = vm_provision.validate_vm_config(cfg)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    if not config.VM_CREATE_SCRIPT_PATH.is_file():
        raise HTTPException(
            status_code=500,
            detail=f"vm_create.sh missing: {config.VM_CREATE_SCRIPT_PATH}",
        )
    if not config.GESTURE_UBUNTU_CLOUD_IMAGE:
        raise HTTPException(
            status_code=500,
            detail="Set GESTURE_UBUNTU_CLOUD_IMAGE in .env to an Ubuntu cloud image path on the host.",
        )
    allowed, wait_s = await vm_provision.try_begin_create()
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Create cooldown active — retry in {wait_s:.1f}s",
        )
    asyncio.create_task(_stream_vm_create())
    return JSONResponse(
        {
            "ok": True,
            "message": "Cloud-init VM provisioning started — watch WebSocket logs",
            "script": str(config.VM_CREATE_SCRIPT_PATH),
            "vm_name": cfg["vm_name"],
        }
    )


async def _stream_vm_script() -> None:
    """Run bash on vm.sh (default: scripts/vm.sh); stream stdout over WebSocket."""
    script = config.VM_SCRIPT_PATH
    await log_broadcaster.broadcast(
        f"[backend] Popen-style stream: bash {script}"
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(script),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(script.parent.parent),
            env={**dict(__import__("os").environ)},
        )
    except FileNotFoundError as e:
        await log_broadcaster.broadcast(f"[backend] ERROR: {e}")
        return

    assert proc.stdout is not None
    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        text = line.decode(errors="replace").rstrip()
        await log_broadcaster.broadcast(text)

    code = await proc.wait()
    await log_broadcaster.broadcast(
        f"[backend] vm.sh exited with code {code}"
    )


async def _stream_vm_create() -> None:
    """Run scripts/vm_create.sh with config from vm_session; stream logs (no secrets)."""
    cfg = vm_provision.get_vm_config()
    if not cfg:
        await log_broadcaster.broadcast("[backend] vm_create: no configuration in session")
        return

    script = config.VM_CREATE_SCRIPT_PATH
    root = script.parent.parent
    env = {**os.environ}
    env["VM_NAME"] = str(cfg["vm_name"])
    env["VM_CREATE_USERNAME"] = str(cfg["username"])
    env["VM_CREATE_PASSWORD"] = str(cfg["password"])
    env["VM_CREATE_CPU"] = str(int(cfg["cpu"]))
    env["VM_CREATE_RAM_MB"] = str(int(cfg["ram"]))
    if config.GESTURE_UBUNTU_CLOUD_IMAGE:
        env["GESTURE_UBUNTU_CLOUD_IMAGE"] = config.GESTURE_UBUNTU_CLOUD_IMAGE

    await log_broadcaster.broadcast(
        f"[backend] vm_create: starting {script.name} for VM {cfg['vm_name']!r}"
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            "bash",
            str(script),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(root),
            env=env,
        )
    except FileNotFoundError as e:
        await log_broadcaster.broadcast(f"[backend] vm_create ERROR: {e}")
        return

    assert proc.stdout is not None
    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        text = line.decode(errors="replace").rstrip()
        await log_broadcaster.broadcast(text)

    code = await proc.wait()
    await log_broadcaster.broadcast(f"[backend] vm_create.sh exited with code {code}")


@app.get("/vbox/vms")
async def list_vbox() -> JSONResponse:
    vms = vbox_manager.list_vms()
    return JSONResponse(
        content=[
            {
                "name": v.name,
                "uuid": v.uuid,
                "status": v.state,
                "ip": v.ip,
                "ip_error": v.ip_error,
                "network_hint": v.network_hint,
                "provider": "virtualbox",
            }
            for v in vms
        ]
    )


@app.get("/vbox/status/{vm}")
async def vbox_status(vm: str) -> JSONResponse:
    st = vbox_manager.get_vm_status(vm)
    if st == "unknown":
        raise HTTPException(status_code=404, detail="VM not found")
    return JSONResponse({"name": vm, "status": st})


@app.get("/vbox/ip/{vm}")
async def vbox_ip(vm: str) -> JSONResponse:
    try:
        st = vbox_manager.get_vm_status(vm)
    except Exception:
        st = "unknown"
    if st == "unknown":
        raise HTTPException(status_code=404, detail="VM not found")
    data = vbox_manager.get_vm_ip(vm)
    return JSONResponse(data)


@app.post("/vbox/start/{vm}")
async def vbox_start(vm: str) -> JSONResponse:
    ok, msg = vbox_manager.start_vm(vm)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse({"ok": True, "message": msg})


@app.post("/vbox/stop/{vm}")
async def vbox_stop(vm: str) -> JSONResponse:
    ok, msg = vbox_manager.stop_vm(vm)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return JSONResponse({"ok": True, "message": msg})


@app.get("/api/vms/all")
async def all_vms() -> JSONResponse:
    """Dashboard: same data as GET /vms, split by provider."""
    rows = _combined_vm_rows()
    lib = [r for r in rows if r["provider"] == "libvirt"]
    vb = [r for r in rows if r["provider"] == "virtualbox"]
    return JSONResponse({"libvirt": lib, "virtualbox": vb})


@app.post("/api/gesture/predict")
async def predict_gesture(body: Dict[str, Any]) -> JSONResponse:
    """Accept flattened landmarks or raw list; return class id and label."""
    landmarks = body.get("landmarks")
    if not isinstance(landmarks, list):
        raise HTTPException(status_code=400, detail="landmarks array required")
    if gesture_inference is None:
        raise HTTPException(status_code=503, detail="ai.inference not available")
    result = gesture_inference.predict(landmarks)
    return JSONResponse(result)


@app.post("/api/gesture/trigger")
async def gesture_trigger(body: Dict[str, Any]) -> JSONResponse:
    """
    Map gesture class to VM action (after frontend or model decides).
    action: create | stop | delete — optional vm_name for stop/delete.
    """
    action = body.get("action")
    vm_name = body.get("vm_name")
    if action == "create":
        return await _start_cloud_vm_create()
    if action == "stop":
        if not vm_name:
            raise HTTPException(status_code=400, detail="vm_name required")
        prov = _provider_for_vm(vm_name)
        if prov == "libvirt":
            ok, msg = vm_manager.stop_vm(vm_name)
        else:
            ok, msg = vbox_manager.stop_vm(vm_name)
        await log_broadcaster.broadcast(f"[gesture] stop {vm_name}: {msg}")
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return JSONResponse({"ok": True, "message": msg})
    if action == "delete":
        if not vm_name:
            raise HTTPException(status_code=400, detail="vm_name required")
        ok, msg = vm_manager.delete_vm(vm_name)
        await log_broadcaster.broadcast(f"[gesture] delete {vm_name}: {msg}")
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return JSONResponse({"ok": True, "message": msg})
    raise HTTPException(status_code=400, detail="invalid action")


@app.websocket("/ws/ssh")
async def ssh_terminal_endpoint(websocket: WebSocket) -> None:
    await ssh_terminal_session(websocket)


@app.websocket("/ws/logs")
async def websocket_logs(websocket: WebSocket) -> None:
    await log_broadcaster.connect(websocket)
    try:
        await websocket.send_text("[ws] Connected to Gesture VM Lab log stream")
        while True:
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=120.0)
            except asyncio.TimeoutError:
                continue
    except WebSocketDisconnect:
        pass
    finally:
        await log_broadcaster.disconnect(websocket)


# --- Optional dashboard auth ---
@app.post("/api/auth/login")
async def login(request: Request, body: Dict[str, Any]) -> JSONResponse:
    u = body.get("username")
    p = body.get("password")
    if u == config.AUTH_USERNAME and p == config.AUTH_PASSWORD:
        request.session["authenticated"] = True
        return JSONResponse({"ok": True})
    raise HTTPException(status_code=401, detail="Invalid credentials")


@app.post("/api/auth/logout")
async def logout(request: Request) -> JSONResponse:
    request.session.clear()
    return JSONResponse({"ok": True})


@app.get("/api/auth/me")
async def auth_me(request: Request) -> JSONResponse:
    return JSONResponse({"authenticated": bool(request.session.get("authenticated"))})


@app.get("/")
async def spa_home() -> FileResponse:
    return FileResponse(config.FRONTEND_DIR / "index.html")


@app.get("/dashboard.html", response_model=None)
async def spa_dashboard(request: Request):
    if not request.session.get("authenticated"):
        return RedirectResponse(url="/login.html", status_code=302)
    return FileResponse(config.FRONTEND_DIR / "dashboard.html")


@app.get("/login.html")
async def spa_login() -> FileResponse:
    return FileResponse(config.FRONTEND_DIR / "login.html")


@app.get("/terminal.html")
async def web_terminal() -> FileResponse:
    """Browser SSH (xterm.js) — query: ip, username, password."""
    fp = config.WEBAPP_DIR / "terminal.html"
    if not fp.is_file():
        raise HTTPException(status_code=404, detail="terminal.html not found")
    return FileResponse(fp)


# Serve JS/CSS under /js /css if referenced as /js/...
@app.get("/js/{path:path}")
async def serve_js(path: str) -> FileResponse:
    fp = config.FRONTEND_DIR / "js" / path
    if not fp.is_file():
        raise HTTPException(404)
    return FileResponse(fp)


@app.get("/css/{path:path}")
async def serve_css(path: str) -> FileResponse:
    fp = config.FRONTEND_DIR / "css" / path
    if not fp.is_file():
        raise HTTPException(404)
    return FileResponse(fp)


def main() -> None:
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
    )


if __name__ == "__main__":
    main()
