"""MCP server catalog and systemd-backed runtime observation."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import proc

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parents[1]
STARTING = {"activating", "start", "start-pre", "start-post", "reload"}
STOPPING = {"deactivating", "stop", "stop-pre", "stop-post"}
CACHE_TTL = 3.0
API_COMMANDS = {"fugu-api", "sakana-api", "sakaa-api"}
ENV_PREFIXES = ("M2M_", "FUGU_", "SAKANA_", "SAKAA_")


@dataclass(frozen=True)
class McpServerSpec:
    server_id: str
    name: str
    description: str
    unit: str
    workdir: Path
    binary: Path
    host: str
    port: int
    markers: tuple[str, ...]
    env_file: Path
    required_env: tuple[str, ...]
    unit_dir: Path


@dataclass(frozen=True)
class UnitSnapshot:
    unit_kind: str
    persistent_installed: bool
    load_state: str
    active_state: str
    sub_state: str
    main_pid: str | None
    restarts: int
    memory_current: str
    since: str
    environment: dict[str, str]


CATALOG = {
    "math-to-manim": McpServerSpec(
        server_id="math-to-manim",
        name="Math-To-Manim",
        description="Mythos pipeline",
        unit="math-to-manim-mcp.service",
        workdir=Path("/mnt/sdb1/agent/mcp-server/Math-To-Manim"),
        binary=Path(
            "/mnt/sdb1/soft/miniconda3/envs/math-to-manim-mcp/"
            "bin/math-to-manim-mythos"
        ),
        host="192.168.171.198",
        port=8643,
        markers=(
            "math-to-manim-mythos",
            "serve-mcp",
            "--transport streamable-http",
            "--port 8643",
        ),
        env_file=REPO_ROOT / "web/data/math-to-manim-mcp.env",
        required_env=(
            "M2M_COMMAND",
            "M2M_MODEL",
            "M2M_TIMEOUT",
            "M2M_RUNS_DIR",
            "M2M_MCP_HOST",
        ),
        unit_dir=Path.home() / ".config/systemd/user",
    ),
}
MCP_ORDER = ("math-to-manim",)

_CACHE: dict[str, tuple[float, dict[str, object]]] = {}
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def get_spec(server_id: str) -> McpServerSpec | None:
    return CATALOG.get(server_id)


def _run(args: list[str], timeout: float = 5.0):
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _parse_environment(raw: str) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        entries = shlex.split(raw or "")
    except ValueError:
        return values
    for entry in entries:
        key, separator, value = entry.partition("=")
        if separator and key:
            values[key] = value
    return values


def parse_environment(raw: str) -> dict[str, str]:
    return _parse_environment(raw)


def show_unit(spec: McpServerSpec) -> dict[str, str]:
    proc = _run(
        [
            "systemctl",
            "--user",
            "show",
            spec.unit,
            "--no-pager",
            "-p",
            "LoadState",
            "-p",
            "ActiveState",
            "-p",
            "SubState",
            "-p",
            "MainPID",
            "-p",
            "NRestarts",
            "-p",
            "MemoryCurrent",
            "-p",
            "ActiveEnterTimestamp",
            "-p",
            "FragmentPath",
            "-p",
            "UnitFileState",
            "-p",
            "Environment",
        ]
    )
    if proc is None or proc.returncode != 0:
        return {}
    values: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values[key.strip()] = value.strip()
    return values


def unit_snapshot(spec: McpServerSpec) -> UnitSnapshot:
    values = show_unit(spec)
    unit_file_state = values.get("UnitFileState", "")
    fragment_path = values.get("FragmentPath", "")
    if unit_file_state == "transient" or (
        "/transient/" in fragment_path and fragment_path.startswith("/run/user/")
    ):
        unit_kind = "transient"
    elif fragment_path and values.get("LoadState") != "not-found":
        unit_kind = "persistent"
    else:
        unit_kind = "none"
    persistent_installed = (
        unit_kind == "persistent" or (spec.unit_dir / spec.unit).is_file()
    )
    raw_pid = values.get("MainPID", "")
    main_pid = raw_pid if raw_pid.isdigit() and int(raw_pid) > 0 else None
    try:
        restarts = int(values.get("NRestarts") or 0)
    except ValueError:
        restarts = 0
    return UnitSnapshot(
        unit_kind=unit_kind,
        persistent_installed=persistent_installed,
        load_state=values.get("LoadState", "not-found"),
        active_state=values.get("ActiveState", "inactive"),
        sub_state=values.get("SubState", ""),
        main_pid=main_pid,
        restarts=restarts,
        memory_current=values.get("MemoryCurrent", ""),
        since=values.get("ActiveEnterTimestamp", ""),
        environment=_parse_environment(values.get("Environment", "")),
    )


def _health(
    *,
    tone: str,
    label: str,
    note: str,
    can_start: bool,
    can_stop: bool,
    can_install: bool,
    can_take_over: bool,
) -> dict[str, object]:
    return {
        "tone": tone,
        "label": label,
        "note": note,
        "can_start": can_start,
        "can_stop": can_stop,
        "can_install": can_install,
        "can_take_over": can_take_over,
    }


def classify_health(
    snapshot: UnitSnapshot,
    *,
    port_open: bool,
    port_owner_matches: bool,
    process_matches: bool,
    mcp_ok: bool,
) -> dict[str, object]:
    active = snapshot.active_state == "active"
    transition = snapshot.sub_state in STARTING | STOPPING
    port_conflict = port_open and not port_owner_matches
    can_stop = snapshot.unit_kind != "none" and (
        active or snapshot.sub_state in STOPPING
    )
    can_take_over = (
        snapshot.unit_kind == "transient"
        and snapshot.persistent_installed
        and active
        and port_owner_matches
        and process_matches
    )
    can_start = (
        snapshot.persistent_installed
        and snapshot.unit_kind == "persistent"
        and not active
        and not transition
        and not port_open
        and not process_matches
        and snapshot.sub_state != "failed"
    )
    can_install = not snapshot.persistent_installed and (
        (not port_open and not process_matches)
        or (
            snapshot.unit_kind == "transient"
            and active
            and port_owner_matches
            and process_matches
        )
    )

    if port_conflict:
        note = "端口被非匹配进程占用"
        if can_stop:
            note += "；仍可安全停止当前受管服务"
        return _health(
            tone="error",
            label="端口冲突",
            note=note,
            can_start=False,
            can_stop=can_stop,
            can_install=False,
            can_take_over=False,
        )

    if snapshot.unit_kind == "transient" and active:
        note = "端口和 MCP 协议正常" if port_open and mcp_ok else "临时 unit 正在运行"
        if port_open and not mcp_ok:
            note = "端口可连，但 MCP 协议不可用"
        elif not port_open:
            note = "临时 unit 在运行，但端口未监听"
        return _health(
            tone="warn",
            label="临时服务运行中",
            note=note,
            can_start=False,
            can_stop=can_stop,
            can_install=can_install,
            can_take_over=can_take_over,
        )

    if snapshot.unit_kind == "none" and process_matches:
        return _health(
            tone="warn",
            label="手动进程运行中",
            note="匹配的运行进程尚未由持久 systemd unit 管理",
            can_start=False,
            can_stop=False,
            can_install=False,
            can_take_over=False,
        )

    if transition:
        label = "启动中" if snapshot.sub_state in STARTING else "停止中"
        return _health(
            tone="warn",
            label=label,
            note="systemd 状态正在变化",
            can_start=False,
            can_stop=can_stop,
            can_install=False,
            can_take_over=False,
        )

    if active:
        if not port_open:
            return _health(
                tone="warn",
                label="运行中",
                note=f"进程在运行，但 {snapshot.main_pid or '主进程'} 的端口未监听",
                can_start=False,
                can_stop=True,
                can_install=False,
                can_take_over=False,
            )
        if not process_matches:
            return _health(
                tone="warn",
                label="运行中",
                note="unit 正在运行，但未发现匹配命令行的进程",
                can_start=False,
                can_stop=True,
                can_install=False,
                can_take_over=False,
            )
        if not mcp_ok:
            return _health(
                tone="error",
                label="运行但不可用",
                note="端口可连，但 MCP initialize/tools/list 失败",
                can_start=False,
                can_stop=True,
                can_install=False,
                can_take_over=False,
            )
        return _health(
            tone="ok",
            label="运行正常",
            note="systemd、端口和 MCP 协议均正常",
            can_start=False,
            can_stop=True,
            can_install=False,
            can_take_over=False,
        )

    if snapshot.sub_state == "failed":
        return _health(
            tone="error",
            label="启动失败",
            note="查看 systemd 用户服务日志以确认失败原因",
            can_start=can_start,
            can_stop=False,
            can_install=not snapshot.persistent_installed,
            can_take_over=False,
        )

    if snapshot.persistent_installed:
        return _health(
            tone="idle",
            label="已停止",
            note="持久 systemd unit 已安装，当前未运行",
            can_start=can_start,
            can_stop=False,
            can_install=False,
            can_take_over=False,
        )

    return _health(
        tone="idle",
        label="未安装",
        note="尚未安装 Math-To-Manim 的持久 systemd unit",
        can_start=False,
        can_stop=False,
        can_install=can_install,
        can_take_over=False,
    )


def _response_json(content_type: str, body: bytes) -> dict[str, object] | None:
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    if "text/event-stream" in content_type:
        for line in text.splitlines():
            if line.startswith("data:"):
                payload = json.loads(line[5:].strip())
                if isinstance(payload, dict):
                    return payload
        raise ValueError("MCP SSE 响应缺少 data JSON")
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("MCP 响应不是 JSON 对象")
    return payload


def _mcp_rpc(
    spec: McpServerSpec,
    session_id: str | None,
    payload: dict[str, object],
    timeout: float,
) -> tuple[dict[str, str], dict[str, object] | None]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    request = urllib.request.Request(
        f"http://{spec.host}:{spec.port}/mcp",
        data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            response_headers = {
                key.lower(): value for key, value in response.headers.items()
            }
            body = response.read()
            parsed = _response_json(
                response_headers.get("content-type", ""), body
            )
            return response_headers, parsed
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"MCP HTTP {exc.code}" + (f": {detail[:240]}" if detail else "")
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"MCP 连接失败：{exc.reason}") from exc


def _delete_session(
    spec: McpServerSpec, session_id: str, timeout: float
) -> None:
    request = urllib.request.Request(
        f"http://{spec.host}:{spec.port}/mcp",
        headers={"Mcp-Session-Id": session_id},
        method="DELETE",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout):
        pass


def probe_mcp(
    spec: McpServerSpec, timeout: float = 3.0
) -> dict[str, object]:
    started = time.monotonic()
    session_id: str | None = None
    try:
        headers, initialized = _mcp_rpc(
            spec,
            None,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "gen-studio", "version": "0.1"},
                },
            },
            timeout,
        )
        session_id = headers.get("mcp-session-id")
        if not session_id:
            raise ValueError("MCP initialize 未返回 Mcp-Session-Id")
        if not initialized or "result" not in initialized:
            raise ValueError("MCP initialize 响应缺少 result")
        result = initialized["result"]
        if not isinstance(result, dict):
            raise ValueError("MCP initialize result 格式无效")
        _mcp_rpc(
            spec,
            session_id,
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            timeout,
        )
        _, tool_response = _mcp_rpc(
            spec,
            session_id,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            timeout,
        )
        if not tool_response or not isinstance(tool_response.get("result"), dict):
            raise ValueError("MCP tools/list 响应缺少 result")
        raw_tools = tool_response["result"].get("tools")
        if not isinstance(raw_tools, list):
            raise ValueError("MCP tools/list 响应缺少 tools")
        tools = sorted(
            str(tool["name"])
            for tool in raw_tools
            if isinstance(tool, dict) and tool.get("name")
        )
        server_info = result.get("serverInfo")
        server_info = server_info if isinstance(server_info, dict) else {}
        latency = max(0, int((time.monotonic() - started) * 1000))
        return {
            "ok": True,
            "server_name": server_info.get("name"),
            "server_version": server_info.get("version"),
            "protocol_version": result.get("protocolVersion"),
            "tools": tools,
            "latency_ms": latency,
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "server_name": None,
            "server_version": None,
            "protocol_version": None,
            "tools": [],
            "latency_ms": None,
            "error": str(exc),
        }
    finally:
        if session_id:
            try:
                _delete_session(spec, session_id, timeout)
            except Exception:
                pass


def _memory(raw: str) -> str | None:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0 or value >= 2**63:
        return None
    return f"{value / 1024**3:.1f} GB"


def _port_owner_matches(spec: McpServerSpec) -> bool:
    pid = proc.listener_pid(spec.port)
    if pid is None:
        return False
    info = proc.proc_info(pid)
    return bool(info and proc.marker_match(info.cmdline, spec.markers))


def _collect_uncached(server_id: str) -> dict[str, object]:
    spec = get_spec(server_id)
    if spec is None:
        raise ValueError(f"未知 MCP server：{server_id}")
    snapshot = unit_snapshot(spec)
    port_open = proc.port_open(spec.port, host=spec.host, timeout=0.6)
    processes = proc.find_processes_by_markers(spec.markers)
    process_matches = bool(processes)
    port_owner_matches = _port_owner_matches(spec) if port_open else False
    mcp = (
        probe_mcp(spec)
        if snapshot.active_state == "active" and port_open
        else {
            "ok": False,
            "server_name": None,
            "server_version": None,
            "protocol_version": None,
            "tools": [],
            "latency_ms": None,
            "error": "服务未运行或端口未监听",
        }
    )
    health = classify_health(
        snapshot,
        port_open=port_open,
        port_owner_matches=port_owner_matches,
        process_matches=process_matches,
        mcp_ok=bool(mcp["ok"]),
    )
    return {
        "id": spec.server_id,
        "name": spec.name,
        "description": spec.description,
        "installed": snapshot.persistent_installed,
        "persistent_installed": snapshot.persistent_installed,
        "unit_kind": snapshot.unit_kind,
        "managed": snapshot.unit_kind != "none",
        "active": snapshot.active_state == "active",
        "state": snapshot.active_state,
        "sub": snapshot.sub_state,
        "pid": snapshot.main_pid,
        "memory": _memory(snapshot.memory_current),
        "restarts": snapshot.restarts,
        "since": snapshot.since,
        "host": spec.host,
        "port": spec.port,
        "endpoint": f"{spec.host}:{spec.port}",
        "port_open": port_open,
        "process_matches": process_matches,
        "port_owner_matches": port_owner_matches,
        "can_start": health["can_start"],
        "can_stop": health["can_stop"],
        "can_install": health["can_install"],
        "can_take_over": health["can_take_over"],
        "env": {"configured": False, "missing": list(spec.required_env)},
        "mcp": mcp,
        "health": health,
    }


def _lock_for(server_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(server_id, threading.Lock())


def collect_server(server_id: str) -> dict[str, object]:
    now = time.monotonic()
    cached = _CACHE.get(server_id)
    if cached is not None and cached[0] > now:
        return dict(cached[1])
    with _lock_for(server_id):
        now = time.monotonic()
        cached = _CACHE.get(server_id)
        if cached is not None and cached[0] > now:
            return dict(cached[1])
        value = _collect_uncached(server_id)
        _CACHE[server_id] = (now + CACHE_TTL, value)
        return dict(value)


def invalidate(server_id: str) -> None:
    _CACHE.pop(server_id, None)


def _read_env_file(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise RuntimeError(f"无法读取 MCP 环境文件：{exc}") from exc
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            values[key] = value.strip()
    return values


def _allowed_env(values: dict[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in values.items()
        if key.startswith(ENV_PREFIXES)
        and "\x00" not in value
        and "\n" not in value
        and "\r" not in value
    }


def _missing_env(spec: McpServerSpec, values: dict[str, str]) -> list[str]:
    missing = [key for key in spec.required_env if not values.get(key)]
    command = values.get("M2M_COMMAND", "")
    if command in API_COMMANDS:
        if not values.get("FUGU_BASE_URL"):
            missing.append("FUGU_BASE_URL")
        if not any(
            values.get(key)
            for key in ("FUGU_API_KEY", "SAKANA_API_KEY", "SAKAA_API_KEY")
        ):
            missing.append("FUGU_API_KEY")
    return missing


def _write_env_file(path: Path, values: dict[str, str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    content = "\n".join(f"{key}={values[key]}" for key in sorted(values)) + "\n"
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent), text=True
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def ensure_env_file(
    spec: McpServerSpec, snapshot: UnitSnapshot
) -> dict[str, object]:
    existing = _read_env_file(spec.env_file)
    values = _allowed_env(existing or snapshot.environment)
    missing = _missing_env(spec, values)
    if missing:
        return {"configured": False, "missing": sorted(set(missing))}
    if not spec.env_file.exists() or existing != values:
        _write_env_file(spec.env_file, values)
    try:
        spec.env_file.chmod(0o600)
    except OSError:
        pass
    return {"configured": True, "missing": []}


def render_unit(spec: McpServerSpec) -> str:
    return (
        "[Unit]\n"
        f"Description={spec.name} MCP server for gen-studio\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={spec.workdir}\n"
        f"Environment=HOME={Path.home()}\n"
        f"EnvironmentFile={spec.env_file}\n"
        f"ExecStart={spec.binary} serve-mcp --transport streamable-http "
        f"--host {spec.host} --port {spec.port}\n"
        "Restart=on-failure\n"
        "RestartSec=3\n"
        "TimeoutStopSec=20\n"
        "KillMode=mixed\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _write_unit(spec: McpServerSpec) -> Path:
    spec.unit_dir.mkdir(parents=True, exist_ok=True)
    target = spec.unit_dir / spec.unit
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{spec.unit}.", dir=str(spec.unit_dir), text=True
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(render_unit(spec))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o644)
        os.replace(temp_name, target)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return target


def _systemctl(*args: str, timeout: float = 20.0) -> None:
    proc_result = _run(["systemctl", "--user", *args], timeout=timeout)
    if proc_result is None:
        raise RuntimeError("无法执行 systemctl --user")
    if proc_result.returncode != 0:
        detail = (proc_result.stderr or proc_result.stdout or "").strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"systemctl {args[0]} 失败")


def _reset_failed(spec: McpServerSpec) -> None:
    proc_result = _run(
        ["systemctl", "--user", "reset-failed", spec.unit], timeout=20.0
    )
    if proc_result is None:
        raise RuntimeError("无法执行 systemctl --user reset-failed")
    if proc_result.returncode == 0:
        return
    detail = (proc_result.stderr or proc_result.stdout or "").strip()
    lowered = detail.lower()
    if "not loaded" in lowered or "not-found" in lowered:
        return
    raise RuntimeError(detail or "systemctl reset-failed 失败")


def install_unit(server_id: str) -> dict[str, object]:
    spec = get_spec(server_id)
    if spec is None:
        raise ValueError(f"未知 MCP server：{server_id}")
    snapshot = unit_snapshot(spec)
    env = ensure_env_file(spec, snapshot)
    if not env["configured"]:
        missing = "、".join(str(item) for item in env["missing"])
        raise RuntimeError(f"MCP 环境配置缺失：{missing}")
    _write_unit(spec)
    _systemctl("daemon-reload")
    invalidate(server_id)
    if snapshot.unit_kind == "transient" and snapshot.active_state == "active":
        return {
            "status": "takeover_required",
            "notice": "持久服务已安装，当前仍由临时服务运行；请执行显式接管",
        }
    _systemctl("enable", spec.unit)
    if snapshot.active_state == "active":
        return {"status": "already_running", "notice": "服务已在运行"}
    if proc.port_open(spec.port, host=spec.host, timeout=0.6):
        return {
            "status": "port_conflict",
            "notice": "持久服务已安装，但端口被占用，未自动启动",
        }
    _systemctl("start", spec.unit)
    invalidate(server_id)
    return {"status": "started", "notice": "持久服务已安装并启动"}


def control(server_id: str, action: str) -> None:
    spec = get_spec(server_id)
    if spec is None:
        raise ValueError(f"未知 MCP server：{server_id}")
    if action not in {"start", "stop"}:
        raise ValueError("不支持的 MCP 服务操作")
    status = _collect_uncached(server_id)
    allowed = status.get(f"can_{action}")
    if not allowed:
        health = status.get("health")
        note = health.get("note") if isinstance(health, dict) else None
        label = "启动" if action == "start" else "停止"
        suffix = f"：{note}" if note else ""
        raise RuntimeError(f"当前状态不能执行{label}{suffix}")
    _systemctl(action, spec.unit)
    invalidate(server_id)


def takeover(server_id: str) -> None:
    spec = get_spec(server_id)
    if spec is None:
        raise ValueError(f"未知 MCP server：{server_id}")
    snapshot = unit_snapshot(spec)
    if snapshot.unit_kind != "transient" or snapshot.active_state != "active":
        raise RuntimeError("当前服务不是运行中的临时 systemd unit，无法接管")
    if not (spec.unit_dir / spec.unit).is_file():
        raise RuntimeError("持久服务尚未安装，无法接管临时服务")
    env = ensure_env_file(spec, snapshot)
    if not env["configured"]:
        raise RuntimeError("持久服务环境配置缺失，无法接管临时服务")
    _systemctl("stop", spec.unit)
    _reset_failed(spec)
    _systemctl("daemon-reload")
    _systemctl("enable", spec.unit)
    _systemctl("start", spec.unit)
    invalidate(server_id)
    for _ in range(20):
        status = collect_server(server_id)
        if status.get("health", {}).get("tone") == "ok":
            return
        time.sleep(0.2)
    raise RuntimeError("持久服务已启动，但 MCP 健康检查未通过")


def read_logs(server_id: str, lines: int = 80) -> list[str]:
    spec = get_spec(server_id)
    if spec is None:
        raise ValueError(f"未知 MCP server：{server_id}")
    count = max(1, min(int(lines), 500))
    proc_result = _run(
        [
            "journalctl",
            "--user",
            "-u",
            spec.unit,
            "-o",
            "cat",
            "--no-pager",
            "-n",
            str(count),
        ],
        timeout=8.0,
    )
    if proc_result is None:
        raise RuntimeError("无法读取 systemd 用户服务日志")
    if proc_result.returncode != 0:
        detail = (proc_result.stderr or proc_result.stdout or "").strip()
        raise RuntimeError(detail or "读取 systemd 用户服务日志失败")
    return proc_result.stdout.splitlines()[-count:]
