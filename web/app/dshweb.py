"""Read the dsh-web systemd user unit: status, launch token, control.

The launch token is minted per dsh process and printed once to the unit
journal; this module only reads it. No DSH state is written here.
"""

from __future__ import annotations

import re
import socket
import subprocess

UNIT = "dsh-web.service"
PORT = 3080
TOKEN_RE = re.compile(r"token=([A-Za-z0-9_-]{16,})")
ACTIONS = {"start", "stop", "restart"}


def _run(args: list[str], timeout: float = 5.0):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _show() -> dict[str, str]:
    proc = _run([
        "systemctl", "--user", "show", UNIT,
        "-p", "LoadState", "-p", "ActiveState", "-p", "SubState",
        "-p", "MainPID", "-p", "NRestarts", "-p", "MemoryCurrent",
        "-p", "ActiveEnterTimestamp", "-p", "FragmentPath", "-p", "UnitFileState",
    ])
    if proc is None:
        return {}
    data: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            data[key] = value
    return data


def _token() -> str | None:
    proc = _run([
        "journalctl", "--user", "-u", UNIT, "-o", "cat", "--no-pager", "-n", "500",
    ], timeout=8.0)
    if proc is None:
        return None
    found = TOKEN_RE.findall(proc.stdout)
    return found[-1] if found else None


def _port_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.6):
            return True
    except OSError:
        return False


def _memory(raw: str) -> str | None:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0 or value >= 2**63:
        return None
    return f"{value / 1024**3:.1f} GB"


def collect(lan_ip: str | None) -> dict:
    """One page's worth of facts; never raises on a missing unit."""
    state = _show()
    token = _token()
    pid = state.get("MainPID")
    urls = []
    if token:
        if lan_ip:
            urls.append({
                "label": f"局域网 · {lan_ip}",
                "url": f"http://{lan_ip}:{PORT}/?token={token}",
            })
        urls.append({
            "label": "本机 · 127.0.0.1",
            "url": f"http://127.0.0.1:{PORT}/?token={token}",
        })
    return {
        "installed": bool(state.get("FragmentPath")),
        "enabled": state.get("UnitFileState") == "enabled",
        "active": state.get("ActiveState") == "active",
        "sub": state.get("SubState") or "—",
        "pid": pid if pid and pid != "0" else None,
        "restarts": state.get("NRestarts") or "0",
        "memory": _memory(state.get("MemoryCurrent", "")),
        "since": state.get("ActiveEnterTimestamp") or None,
        "port_open": _port_open(),
        "token": token,
        "urls": urls,
        "lan_ip": lan_ip,
        "port": PORT,
    }


def control(action: str) -> None:
    """Run one whitelisted systemctl action; raise RuntimeError on failure."""
    if action not in ACTIONS:
        raise ValueError("未知操作")
    proc = _run(["systemctl", "--user", action, UNIT], timeout=20.0)
    if proc is None:
        raise RuntimeError("systemctl 调用失败或超时")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(detail or f"systemctl {action} 返回 {proc.returncode}")
