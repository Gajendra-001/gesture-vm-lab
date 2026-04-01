"""
Browser SSH bridge: WebSocket ↔ Paramiko interactive shell.

Register on FastAPI app with:
    @app.websocket("/ws/ssh")
    async def _(...): await ssh_terminal_session(websocket)

First client message: JSON {"ip", "username", "password", "port"?}
Response: {"ok": true} or {"error": "..."}
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional

import paramiko
from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)


def _connect_ssh(
    host: str,
    username: str,
    password: str,
    port: int = 22,
) -> tuple[paramiko.SSHClient, paramiko.Channel]:
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(
        hostname=host,
        port=port,
        username=username,
        password=password,
        timeout=20,
        banner_timeout=20,
        auth_timeout=20,
    )
    channel = ssh.invoke_shell(term="xterm-256color", width=120, height=32)
    channel.setblocking(True)
    return ssh, channel


async def _read_auth_json(websocket: WebSocket) -> Optional[Dict[str, Any]]:
    """First message must be JSON text (matches ws.send(JSON.stringify(...)))."""
    try:
        text = await websocket.receive_text()
    except WebSocketDisconnect:
        return None
    if not text:
        return None
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


async def ssh_terminal_session(websocket: WebSocket) -> None:
    """
    Full SSH terminal session. Call from FastAPI:
        @app.websocket("/ws/ssh")
        async def ssh_ws(...): await ssh_terminal_session(...)
    """
    await websocket.accept()

    data = await _read_auth_json(websocket)
    if not data:
        await websocket.send_text(json.dumps({"error": "Invalid credentials"}))
        await websocket.close(code=4000)
        return

    ip = (data.get("ip") or "").strip()
    username = (data.get("username") or "").strip()
    password = data.get("password")
    if password is None:
        password = ""
    try:
        port = int(data.get("port") or 22)
    except (TypeError, ValueError):
        port = 22

    if not ip or not username or not password:
        logger.warning("SSH ws: missing ip, username, or password")
        await websocket.send_text(json.dumps({"error": "Invalid credentials"}))
        await websocket.close(code=4001)
        return

    print(f"[ssh_terminal] Connecting to: {ip} username={username!r}", flush=True)
    logger.info("SSH WebSocket connecting to %s as %s", ip, username)

    ssh: Optional[paramiko.SSHClient] = None
    channel: Optional[paramiko.Channel] = None

    try:
        ssh, channel = await asyncio.to_thread(_connect_ssh, ip, username, password, port)
    except Exception as e:
        logger.warning("SSH connect failed for %s: %s", ip, e)
        print(f"[ssh_terminal] Connect failed: {e}", flush=True)
        try:
            await websocket.send_text(json.dumps({"error": "Invalid credentials"}))
        except Exception:
            pass
        await websocket.close(code=4002)
        return

    await websocket.send_text(json.dumps({"ok": True}))
    assert channel is not None

    async def pump_ssh_to_browser() -> None:
        try:
            while True:
                chunk = await asyncio.to_thread(channel.recv, 65536)
                if not chunk:
                    break
                await websocket.send_text(chunk.decode("utf-8", errors="replace"))
        except Exception as e:
            logger.debug("ssh->browser ended: %s", e)

    async def pump_browser_to_ssh() -> None:
        try:
            while True:
                try:
                    message = await websocket.receive()
                except WebSocketDisconnect:
                    break
                mtype = message.get("type")
                if mtype == "websocket.disconnect":
                    break
                if mtype == "websocket.receive":
                    if "text" in message and message["text"] is not None:
                        await asyncio.to_thread(channel.send, message["text"])
                    elif "bytes" in message and message["bytes"] is not None:
                        await asyncio.to_thread(channel.send, message["bytes"])
        except WebSocketDisconnect:
            pass
        except Exception as e:
            logger.debug("browser->ssh ended: %s", e)

    t_ssh = asyncio.create_task(pump_ssh_to_browser())
    t_ws = asyncio.create_task(pump_browser_to_ssh())
    try:
        done, pending = await asyncio.wait(
            [t_ssh, t_ws],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for t in pending:
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass
    finally:
        try:
            channel.close()
        except Exception:
            pass
        try:
            if ssh is not None:
                ssh.close()
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass
