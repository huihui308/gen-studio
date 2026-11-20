"""Check and upgrade the globally installed DSH CLI (``@deepseek-ai/dsh``).

The console only drives npm: it reads the version from the global install
and runs ``npm install -g`` on request. No DSH state is read or written, and
the running DSH process keeps its old code until ``dsh-web`` is restarted
from the same page.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

PACKAGE = "@deepseek-ai/dsh"
DEFAULT_TIMEOUT = 900.0
PREFLIGHT_TIMEOUT = 180.0
LOG_LIMIT = 200_000

VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
ALLOW_SCRIPTS_RE = re.compile(r"--allow-scripts=([^\s`'\"]+)")


def compare_versions(left: str, right: str) -> int:
    """Semver-ish comparison; unknown shapes sort as ``0.0.0``."""
    a = _parse(left)
    b = _parse(right)
    if a[:3] != b[:3]:
        return 1 if a[:3] > b[:3] else -1
    return _compare_pre(a[3], b[3])


def _parse(version: str) -> tuple[int, int, int, list[str]]:
    match = VERSION_RE.match((version or "").strip())
    if not match:
        return (0, 0, 0, ["0"])
    major, minor, patch, pre = match.groups()
    return (int(major), int(minor), int(patch), (pre or "").split(".") if pre else [])


def _compare_pre(left: list[str], right: list[str]) -> int:
    if not left and not right:
        return 0
    if not left:
        return 1
    if not right:
        return -1
    for a, b in zip(left, right):
        if a == b:
            continue
        a_num, b_num = a.isdigit(), b.isdigit()
        if a_num and b_num:
            return 1 if int(a) > int(b) else -1
        if a_num != b_num:
            return -1 if a_num else 1
        return 1 if a > b else -1
    if len(left) == len(right):
        return 0
    return 1 if len(left) > len(right) else -1


def is_version(value: str) -> bool:
    """Only plain version strings reach npm's argument list."""
    return bool(VERSION_RE.match((value or "").strip())) and not (value or "").startswith("-")


def npm_bin() -> str | None:
    override = os.environ.get("GEN_STUDIO_NPM")
    if override:
        return override
    path = os.environ.get("PATH", "")
    local = str(Path.home() / ".npm-global" / "bin")
    found = shutil.which("npm", path=os.pathsep.join(part for part in (path, local) if part))
    return found


def _package_json_candidates() -> list[Path]:
    override = os.environ.get("GEN_STUDIO_DSH_PACKAGE_JSON")
    if override:
        return [Path(override)]
    candidates = [Path.home() / ".npm-global" / "lib" / "node_modules" / PACKAGE / "package.json"]
    dsh = shutil.which("dsh")
    if dsh:
        current = Path(dsh).resolve()
        for parent in list(current.parents)[:6]:
            candidate = parent / "package.json"
            if candidate.is_file():
                try:
                    if json.loads(candidate.read_text(encoding="utf-8")).get("name") == PACKAGE:
                        candidates.append(candidate)
                        break
                except (OSError, ValueError):
                    pass
    return candidates


def installed_version() -> str | None:
    for candidate in _package_json_candidates():
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("name") == PACKAGE and isinstance(data.get("version"), str):
            return data["version"]
    return None


def _run_npm(args: list[str], timeout: float) -> tuple[int | None, str, bool]:
    npm = npm_bin()
    if not npm:
        return (None, "", False)
    try:
        proc = subprocess.Popen(
            [npm, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except OSError as exc:
        return (None, str(exc), False)
    try:
        output, _ = proc.communicate(timeout=timeout)
        return (proc.returncode, output or "", False)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            output, _ = proc.communicate(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            output = ""
        return (proc.returncode, output or "", True)


def check_latest() -> dict:
    """Ask npm for the ``latest`` dist-tag; never raises."""
    code, output, timed_out = _run_npm(["view", PACKAGE, "dist-tags", "--json"], timeout=60.0)
    if timed_out:
        return {"latest": None, "error": "npm view 超时"}
    if code != 0:
        detail = output.strip().splitlines()[-1] if output.strip() else f"npm 退出码 {code}"
        return {"latest": None, "error": detail}
    try:
        tags = json.loads(output)
    except ValueError:
        return {"latest": None, "error": "npm 返回了无法解析的结果"}
    latest = tags.get("latest") if isinstance(tags, dict) else None
    if not isinstance(latest, str) or not is_version(latest):
        return {"latest": None, "error": "npm 未返回 latest 版本"}
    return {"latest": latest, "error": None}


class UpgradeManager:
    """One background npm install at a time, with a pollable log."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = {
            "running": False,
            "version": "",
            "log": "",
            "error": None,
            "started_at": 0.0,
            "finished_at": 0.0,
        }

    def snapshot(self) -> dict:
        with self._lock:
            data = dict(self._state)
        current = installed_version()
        data.update(
            package=PACKAGE,
            current=current,
            latest=None,
            update_available=None,
        )
        if current and data["version"]:
            data["update_available"] = compare_versions(data["version"], current) > 0
        return data

    def start(self, version: str) -> dict:
        version = (version or "").strip()
        if not is_version(version):
            raise ValueError("版本号不合法")
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("已有升级任务在进行")
            self._state = {
                "running": True,
                "version": version,
                "log": "",
                "error": None,
                "started_at": time.time(),
                "finished_at": 0.0,
            }
        threading.Thread(target=self._install, args=(version,), daemon=True).start()
        return self.snapshot()

    def _append(self, text: str) -> None:
        with self._lock:
            log = self._state["log"] + text
            self._state["log"] = log[-LOG_LIMIT:]

    def _install(self, version: str) -> None:
        npm = npm_bin()
        if not npm:
            self._finish("找不到 npm，可设置环境变量 GEN_STUDIO_NPM 指向 npm 可执行文件")
            return
        base = ["install", "-g", f"{PACKAGE}@{version}", "--no-fund", "--no-audit"]
        try:
            # npm 11.11+ 默认不跑依赖的安装脚本；先 dry-run 让 npm 自己给出
            # 本次要放行的名单，再带进真实安装，否则 node-pty 等原生依赖缺失。
            self._append(f"$ {Path(npm).name} {' '.join([*base, '--dry-run'])}\n")
            code, output, timed_out = _run_npm([*base, "--dry-run"], timeout=PREFLIGHT_TIMEOUT)
            self._append(output)
            if timed_out:
                self._finish("预检超时")
                return
            if code != 0:
                self._finish(output.strip().splitlines()[-1] if output.strip() else f"预检失败（退出码 {code}）")
                return
            args = list(base)
            match = ALLOW_SCRIPTS_RE.search(output)
            if match:
                args.append(f"--allow-scripts={match.group(1)}")
            self._append(f"$ {Path(npm).name} {' '.join(args)}\n")
            code, output, timed_out = _run_npm(args, timeout=DEFAULT_TIMEOUT)
            self._append(output)
            if timed_out:
                self._finish("安装超时")
                return
            if code != 0:
                self._finish(output.strip().splitlines()[-1] if output.strip() else f"npm 退出码 {code}")
                return
            self._finish(None)
        except Exception as exc:  # pragma: no cover - defensive
            self._finish(str(exc))

    def _finish(self, error: str | None) -> None:
        with self._lock:
            self._state.update(running=False, error=error, finished_at=time.time())


manager = UpgradeManager()
