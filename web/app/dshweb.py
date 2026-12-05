"""Read the dsh-web systemd user unit: status, launch token, control, entry URL.

The launch token is minted per dsh process and printed once to the unit
journal; this module only reads it.  No DSH state is written here.

Since 2026-11-25 the unit boots dsh with ``--tls-cert/--tls-key`` bound to the
LAN address, so the console entry is ``https://192.168.171.198:3080/``.  The
scheme is probed from the live port rather than hard-coded: flipping the unit
back to plain http needs a restart, not a code change.

A Tailscale entry is listed next to the LAN one when ``tailscale serve``
forwards raw TCP 3080 onto that same bind address: dsh listens on one concrete
interface, so ``100.x:3080`` exists only through that forward.  A forward that
points elsewhere (stale LAN address, another service) is skipped rather than
rendered as an entry that fails on click.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import ssl
import subprocess

UNIT = "dsh-web.service"
PORT = 3080
# Tailscale hands out addresses from the CGNAT block; no other local interface
# uses it, so membership is a dependable "this is the tailnet" test.
TAILNET_V4 = ipaddress.IPv4Network("100.64.0.0/10")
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


def parse_global_ipv4(output: str) -> list[str]:
    """IPv4 literals from ``ip -4 -o addr show scope global``, in order."""
    found: list[str] = []
    for line in output.splitlines():
        fields = line.split()
        if "inet" not in fields:
            continue
        try:
            address = fields[fields.index("inet") + 1].split("/")[0]
        except IndexError:
            continue
        if address not in found:
            found.append(address)
    return found


def _local_ipv4s() -> list[str]:
    proc = _run(["ip", "-4", "-o", "addr", "show", "scope", "global"])
    if proc is None or proc.returncode != 0:
        return []
    return parse_global_ipv4(proc.stdout or "")


def _tailnet_ips() -> list[str]:
    """Local Tailscale addresses (100.64.0.0/10); empty when tailscaled is off."""
    tailnet: list[str] = []
    for address in _local_ipv4s():
        try:
            if ipaddress.IPv4Address(address) in TAILNET_V4:
                tailnet.append(address)
        except ValueError:
            continue
    return tailnet


def _serve_forward() -> str | None:
    """``host:port`` that ``tailscale serve`` forwards raw TCP on PORT to."""
    proc = _run(["tailscale", "serve", "status", "--json"], timeout=6.0)
    if proc is None or proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError:
        return None
    entry = (data.get("TCP") or {}).get(str(PORT)) or {}
    target = entry.get("TCPForward")
    return target if isinstance(target, str) and target else None


def tailnet_forward_ok(lan_ip: str | None) -> bool:
    """True when ``tailscale serve`` forwards PORT onto dsh's bind address.

    dsh listens on one concrete interface, so the tailnet address only exists
    through that forward; a forward aimed at a stale address would render an
    entry that dies on click, hence the target comparison.
    """
    forward = _serve_forward()
    return bool(forward and lan_ip and forward == f"{lan_ip}:{PORT}")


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
    """One page's worth of facts; never raises on a missing unit.

    Every entry in ``urls`` carries a ``kind`` (``lan`` / ``tailnet:<ip>`` /
    ``loopback``) so the page can rewrite the right link after a restart
    without trusting the row order.
    """
    state = _show()
    token = _token()
    pid = state.get("MainPID")
    active = state.get("ActiveState") == "active"
    sub = state.get("SubState") or "—"
    port_open = _port_open(lan_ip)
    scheme = _scheme(port_open, lan_ip)
    urls = []
    tailnet: list[str] = []
    if token:
        if lan_ip:
            urls.append({
                "kind": "lan",
                "label": f"局域网 · {lan_ip}",
                "url": f"{scheme}://{lan_ip}:{PORT}/?token={token}",
            })
        if tailnet_forward_ok(lan_ip):
            tailnet = _tailnet_ips()
        for ip in tailnet:
            urls.append({
                "kind": f"tailnet:{ip}",
                "label": f"Tailscale · {ip}",
                "url": f"{scheme}://{ip}:{PORT}/?token={token}",
            })
        urls.append({
            "kind": "loopback",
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
        "tailnet": tailnet,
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
