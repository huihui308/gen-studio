"""MCP server catalog and systemd-backed runtime observation."""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parents[1]
STARTING = {"activating", "start", "start-pre", "start-post", "reload"}
STOPPING = {"deactivating", "stop", "stop-pre", "stop-post"}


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
    raw_pid = values.get("MainPID", "")
    main_pid = raw_pid if raw_pid.isdigit() and int(raw_pid) > 0 else None
    try:
        restarts = int(values.get("NRestarts") or 0)
    except ValueError:
        restarts = 0
    return UnitSnapshot(
        unit_kind=unit_kind,
        persistent_installed=unit_kind == "persistent",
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
        (not port_open and not process_matches) or can_take_over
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
            can_start=snapshot.persistent_installed,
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
