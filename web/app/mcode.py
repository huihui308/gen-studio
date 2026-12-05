"""MiniMax Code integration: project directories and the mcode-webui service.

Projects live in ``~/.minimax/v2/sqlite/runtime-state.sqlite`` (table
``local_runtime_projects``).  The sidebar only lists directories that have at
least one session, so "adding a directory" means running one throw-away
``mcode exec --cwd <dir>`` session; that is why this module runs the command in
a background thread and lets the page poll its progress.

The service half mirrors ``dshweb.py``: systemd *user* unit, status snapshot
from ``systemctl --user show``, and a whitelist for the action buttons.
"""

from __future__ import annotations

import os
import re
import socket
import sqlite3
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

UNIT = "mcode-webui.service"
PORT = 2233
ACTIONS = {"start", "stop", "restart"}
AUTOSTART_ACTIONS = {"enable", "disable"}

MCODE_BIN = Path.home() / ".minimax/packages/app-server-daemon/bin/mcode"
DB_PATH = Path.home() / ".minimax/v2/sqlite/runtime-state.sqlite"

# The prompt becomes the session title in the app; keeping it short and
# harmless means a single round trip that does not touch the workspace.
PROMPT = "只回复 ok，不要执行任何操作"
JOB_TIMEOUT = 300
MAX_JOBS = 20

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


# --------------------------------------------------------------------- helpers
def _run(args: list[str], timeout: float = 5.0):
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _human_time(ms) -> str:
    try:
        value = int(ms)
    except (TypeError, ValueError):
        return "—"
    return datetime.fromtimestamp(value / 1000).strftime("%Y-%m-%d %H:%M")


def _memory_gb(raw: str) -> str:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return "—"
    if value <= 0:
        return "—"
    return f"{value / (1024 ** 3):.1f} GB"


def _short_since(raw: str) -> str:
    """systemd prints 'Wed 2026-11-19 14:00:00 CST'; keep it, drop the weekday."""
    parts = raw.split(maxsplit=1)
    if len(parts) == 2:
        return parts[1]
    return raw or ""


def _port_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.6):
            return True
    except OSError:
        return False


# ------------------------------------------------------------------ service
def _show() -> dict[str, str]:
    proc = _run([
        "systemctl", "--user", "show", UNIT,
        "-p", "LoadState", "-p", "ActiveState", "-p", "SubState",
        "-p", "MainPID", "-p", "NRestarts", "-p", "MemoryCurrent",
        "-p", "ActiveEnterTimestamp", "-p", "UnitFileState",
    ])
    out: dict[str, str] = {}
    if proc is None or proc.returncode != 0:
        return out
    for line in proc.stdout.splitlines():
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip()
    return out


def _journal_token() -> str:
    proc = _run([
        "journalctl", "--user", "-u", UNIT, "-o", "cat", "--no-pager", "-n", "400",
    ], timeout=6.0)
    if proc is None or not proc.stdout:
        return ""
    matches = re.findall(r"token=([A-Za-z0-9_-]{16,})", proc.stdout)
    return matches[-1] if matches else ""


def webui_status() -> dict:
    show = _show()
    load_state = show.get("LoadState", "")
    installed = bool(load_state) and load_state != "not-found"
    state = show.get("ActiveState", "")
    active = state == "active"
    sub = show.get("SubState", "")
    restarts = 0
    try:
        restarts = int(show.get("NRestarts") or 0)
    except ValueError:
        restarts = 0
    port_open = _port_open()
    if not installed:
        health = {
            "tone": "error",
            "label": "未安装",
            "note": "缺少 ~/.config/systemd/user/mcode-webui.service",
            "restarts": restarts,
        }
    elif active:
        health = {
            "tone": "ok" if port_open else "warn",
            "label": "运行中",
            "note": f"{PORT} 端口{'监听中' if port_open else '未监听'}，手机端经云端 relay 连接",
            "restarts": restarts,
        }
    elif sub == "failed":
        health = {
            "tone": "error",
            "label": "启动失败",
            "note": "查看 journalctl --user -u mcode-webui 定位原因",
            "restarts": restarts,
        }
    else:
        health = {
            "tone": "idle",
            "label": "未运行",
            "note": "服务已停止，手机端会显示离线",
            "restarts": restarts,
        }
    token = _journal_token() if active else ""
    return {
        "installed": installed,
        "active": active,
        "state": state,
        "sub": sub,
        "enabled": show.get("UnitFileState") in {"enabled", "enabled-runtime"},
        "pid": (show.get("MainPID") or "").lstrip("0") if show.get("MainPID") else "",
        "restarts": restarts,
        "memory": _memory_gb(show.get("MemoryCurrent", "")),
        "since": _short_since(show.get("ActiveEnterTimestamp", "")),
        "port": PORT,
        "port_open": port_open,
        "token": token,
        "health": health,
    }


def control(action: str) -> None:
    if action not in ACTIONS:
        raise ValueError("不支持的服务操作")
    proc = _run(["systemctl", "--user", action, UNIT], timeout=20.0)
    if proc is None:
        raise RuntimeError("无法执行 systemctl")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"{action} 失败")


def set_autostart(action: str) -> None:
    if action not in AUTOSTART_ACTIONS:
        raise ValueError("不支持的开机自启操作")
    proc = _run(["systemctl", "--user", action, UNIT], timeout=15.0)
    if proc is None:
        raise RuntimeError("无法执行 systemctl")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"{action} 失败")


# ------------------------------------------------------------------ projects
def _project_rows(where: str, args: tuple = ()) -> list[tuple]:
    if not DB_PATH.exists():
        return []
    try:
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=3)
        try:
            return con.execute(
                f"""
                select project_id, workspace_dir, session_count,
                       latest_activity_at_ms, hidden
                  from local_runtime_projects
                 where project_kind = 'workspace' and workspace_dir is not null and {where}
                 order by session_count desc, latest_activity_at_ms desc
                """,
                args,
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []


def _find_project(path: str) -> dict | None:
    for row in _project_rows("workspace_dir = ?", (path,)):
        return {
            "project_id": row[0],
            "path": row[1],
            "sessions": row[2] or 0,
            "last": _human_time(row[3]),
            "hidden": bool(row[4]),
        }
    return None


def list_projects() -> list[dict]:
    """Directories the app actually shows: a project without sessions is skipped."""
    rows = _project_rows("session_count > 0")
    return [
        {
            "project_id": row[0],
            "path": row[1],
            "sessions": row[2] or 0,
            "last": _human_time(row[3]),
            "hidden": bool(row[4]),
        }
        for row in rows
    ]


def _session_count_for(path: str) -> int:
    if not DB_PATH.exists():
        return 0
    try:
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=3)
        try:
            row = con.execute(
                "select session_count from local_runtime_projects where workspace_dir = ?",
                (path,),
            ).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return 0
    return (row[0] or 0) if row else 0


# ---------------------------------------------------------------------- jobs
def _prune() -> None:
    finished = sorted(_jobs.values(), key=lambda job: job["started"], reverse=True)
    for job in finished[MAX_JOBS:]:
        _jobs.pop(job["id"], None)


def _run_job(job_id: str) -> None:
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        return
    job["status"] = "running"
    job["stage"] = "正在初始化会话"
    env = os.environ.copy()
    env.setdefault("HOME", str(Path.home()))
    try:
        proc = subprocess.run(
            [str(MCODE_BIN), "exec", "--cwd", job["path"], PROMPT],
            capture_output=True,
            text=True,
            timeout=JOB_TIMEOUT,
            env=env,
            cwd="/tmp",
            check=False,
        )
        output = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
        job["output"] = output[-1200:]
        if proc.returncode == 0:
            sessions = _session_count_for(job["path"])
            job.update(
                status="ok",
                sessions=sessions,
                note=f"已添加，会话数 {sessions}",
                finished=time.time(),
                finished_at=_now(),
            )
        else:
            job.update(
                status="error",
                note=f"命令退出码 {proc.returncode}",
                error=(proc.stderr or proc.stdout or "").strip()[-400:],
                finished=time.time(),
                finished_at=_now(),
            )
    except subprocess.TimeoutExpired:
        job.update(status="error", note="超时（300 秒）", finished=time.time(), finished_at=_now())
    except OSError as exc:
        job.update(status="error", note=str(exc), finished=time.time(), finished_at=_now())


def start_add(raw: str) -> dict:
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("请填写要添加的目录，绝对路径，例如 /mnt/sdb1/agent/my-project")
    if len(raw) > 4096 or "\x00" in raw:
        raise ValueError("路径不合法")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("请填绝对路径（以 / 开头）")
    if not path.exists():
        raise ValueError(f"目录不存在：{path}")
    if not path.is_dir():
        raise ValueError(f"不是目录：{path}")
    resolved = str(path.resolve())
    existing = _find_project(resolved)
    if existing and existing["sessions"] > 0:
        raise ValueError(f"已经是项目：{resolved}（会话数 {existing['sessions']}）")
    with _jobs_lock:
        for job in _jobs.values():
            if job["path"] == resolved and job["status"] in {"queued", "running"}:
                raise ValueError("这个目录正在添加中，等它跑完再试")
        job = {
            "id": uuid.uuid4().hex[:12],
            "path": resolved,
            "status": "queued",
            "stage": "排队中",
            "note": "",
            "output": "",
            "sessions": 0,
            "started": time.time(),
            "started_at": _now(),
            "finished": None,
            "finished_at": "",
        }
        _jobs[job["id"]] = job
        _prune()
    threading.Thread(target=_run_job, args=(job["id"],), daemon=True).start()
    return dict(job)


def jobs_snapshot() -> list[dict]:
    with _jobs_lock:
        jobs = sorted(_jobs.values(), key=lambda job: job["started"], reverse=True)
        return [dict(job) for job in jobs]


# -------------------------------------------------------------------- payload
def collect() -> dict:
    return {
        "service": webui_status(),
        "projects": list_projects(),
        "jobs": jobs_snapshot(),
        "mcode_bin": str(MCODE_BIN),
        "db_path": str(DB_PATH),
    }
