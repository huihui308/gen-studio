"""Read the dsh-web systemd user unit: status, launch token, control, entry URL.

The launch token is minted per dsh process and printed once to the unit
journal; this module only reads it.  No DSH state is written here.

Since 2026-11-25 the unit boots dsh with ``--tls-cert/--tls-key`` bound to the
LAN address, so the console entry is ``https://192.168.171.198:3080/``.  The
scheme is probed from the live port rather than hard-coded: flipping the unit
back to plain http needs a restart, not a code change.
"""

from __future__ import annotations

import re
import socket
import ssl
import subprocess

UNIT = "dsh-web.service"
PORT = 3080
DEFAULT_SCHEME = "https"
TOKEN_RE = re.compile(r"token=([A-Za-z0-9_-]{16,})")
ACTIONS = {"start", "stop", "restart"}

# systemd SubState values that mean "a transition is in flight" rather than a
# steady state; both deserve an amber chip, not a green one.
STARTING = {"activating", "start-pre", "start", "start-post", "reload", "auto-restart"}
STOPPING = {"deactivating", "stop-pre", "stop", "stop-post"}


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


def _port_open(host: str | None = None) -> bool:
    """True when something accepts TCP on the unit's bind address.

    dsh binds one concrete interface (192.168.171.198), never 127.0.0.1, so a
    loopback probe would report a healthy service as deaf.
    """
    try:
        with socket.create_connection((host or "127.0.0.1", PORT), timeout=0.6):
            return True
    except OSError:
        return False


def _scheme(port_open: bool, host: str | None = None) -> str:
    """Ask the listening port whether it speaks TLS.

    ``dsh web --tls-cert`` wraps the listener in TLS, a plain dsh does not; a
    handshake is the only truth available without reading the unit's wrapper
    script.  When the port is closed nothing can be probed, so the current
    launch mode is assumed.
    """
    if not port_open:
        return DEFAULT_SCHEME
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host or "127.0.0.1", PORT), timeout=0.8) as raw:
            with context.wrap_socket(raw, server_hostname="dsh-web"):
                return "https"
    except (OSError, ssl.SSLError, ValueError):
        return "http"


def health(active: bool, sub: str, port_open: bool, restarts: str) -> dict:
    """One status chip's worth of truth: green ok, amber degraded, red failed.

    A unit can be ``active/running`` and still be useless (port closed), or
    healthy after a crash loop (systemd already restarted it).  Both are amber,
    ``failed`` is red, and an intentionally stopped unit stays neutral.
    """
    try:
        restarts_n = int(restarts or 0)
    except (TypeError, ValueError):
        restarts_n = 0

    if active:
        if sub == "running":
            if not port_open:
                return {
                    "tone": "warn",
                    "label": "运行中",
                    "note": f"进程在跑，但 {PORT} 端口未监听，入口打不开",
                    "restarts": restarts_n,
                }
            if restarts_n:
                return {
                    "tone": "warn",
                    "label": "运行中",
                    "note": f"被 systemd 自动重启过 {restarts_n} 次，建议先看日志再操作",
                    "restarts": restarts_n,
                }
            return {
                "tone": "ok",
                "label": "运行中",
                "note": f"{PORT} 端口监听中，入口可用",
                "restarts": restarts_n,
            }
        if sub in STARTING:
            return {"tone": "warn", "label": "启动中", "note": "进程正在拉起，稍后刷新本页", "restarts": restarts_n}
        if sub in STOPPING:
            return {"tone": "warn", "label": "停止中", "note": "进程正在退出，等它变成未运行", "restarts": restarts_n}
        return {
            "tone": "warn",
            "label": sub or "未知状态",
            "note": "systemd 状态不在预期集合内，看 journalctl 确认",
            "restarts": restarts_n,
        }

    if sub == "failed":
        return {
            "tone": "error",
            "label": "启动失败",
            "note": "systemctl --user status dsh-web.service 看失败原因",
            "restarts": restarts_n,
        }
    return {"tone": "idle", "label": "未运行", "note": "点右侧「启动」拉起服务", "restarts": restarts_n}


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
    active = state.get("ActiveState") == "active"
    sub = state.get("SubState") or "—"
    port_open = _port_open(lan_ip)
    scheme = _scheme(port_open, lan_ip)
    urls = []
    if token:
        if lan_ip:
            urls.append({
                "label": f"局域网 · {lan_ip}",
                "url": f"{scheme}://{lan_ip}:{PORT}/?token={token}",
            })
        urls.append({
            "label": "本机 · 127.0.0.1",
            "url": f"{scheme}://127.0.0.1:{PORT}/?token={token}",
        })
    return {
        "installed": bool(state.get("FragmentPath")),
        "enabled": state.get("UnitFileState") == "enabled",
        "active": active,
        "sub": sub,
        "pid": pid if pid and pid != "0" else None,
        "restarts": state.get("NRestarts") or "0",
        "memory": _memory(state.get("MemoryCurrent", "")),
        "since": state.get("ActiveEnterTimestamp") or None,
        "port_open": port_open,
        "scheme": scheme,
        "health": health(active, sub, port_open, state.get("NRestarts") or "0"),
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
