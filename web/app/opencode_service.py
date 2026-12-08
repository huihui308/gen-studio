"""OpenCode server configuration, binary discovery, and lifecycle helpers."""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

DEFAULT_HOST = "100.87.176.67"
DEFAULT_PORT = 4096
DEFAULT_WORKDIR = Path("/mnt/sdb1/agent/david-wiki")
PORT = DEFAULT_PORT
UNIT = "opencode.service"
AUTH_USERNAME = "opencode"
PASSWORD_KEY = "OPENCODE_PASSWORD"
PASSWORD_ALIAS = "OPENCODE_SERVER_PASSWORD"
HOST_KEY = "GEN_STUDIO_OPENCODE_HOST"
PORT_KEY = "GEN_STUDIO_OPENCODE_PORT"
WORKDIR_KEY = "GEN_STUDIO_OPENCODE_WORKDIR"
ACTIONS = {"start", "stop", "restart"}
AUTOSTART_ACTIONS = {"enable", "disable"}
STARTING = {"activating", "start-pre", "start", "start-post", "reload", "auto-restart"}
STOPPING = {"deactivating", "stop-pre", "stop", "stop-post"}
LATEST_URL = "https://opencode.ai/update/api/latest/cli/npm"
UPGRADE_TIMEOUT = 900.0
VERIFY_TIMEOUT = 20.0
LOG_LIMIT = 200_000
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128

_VERSION_RE = re.compile(
    r"(?<!\d)v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)(?!\d)"
)
_SEMVER_RE = re.compile(
    r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
_PASSWORD_RE = re.compile(r"^[A-Za-z0-9._~!@#%^+=:?/-]+$")


class OpencodeConfigError(RuntimeError):
    """The persisted OpenCode connection settings are missing or invalid."""


@dataclass(frozen=True)
class OpencodeConfig:
    env_file: Path
    password: str
    host: str
    port: int
    workdir: Path


def config_path(default_dir: Path) -> Path:
    override = os.environ.get("GEN_STUDIO_OPENCODE_ENV_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    return Path(default_dir) / "opencode.env"


def _parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if key:
            values[key] = value
    return values


def _write_env(env_file: Path, values: dict[str, str]) -> None:
    env_file = Path(env_file)
    env_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        env_file.parent.chmod(0o700)
    except OSError:
        pass
    ordered = "\n".join(f"{key}={values[key]}" for key in sorted(values)) + "\n"
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{env_file.name}.", dir=str(env_file.parent), text=True
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(ordered)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, env_file)
        os.chmod(env_file, 0o600)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _config_from_values(env_file: Path, values: dict[str, str]) -> OpencodeConfig:
    password = (values.get(PASSWORD_KEY) or values.get(PASSWORD_ALIAS) or "").strip()
    if not password or "\x00" in password or "\n" in password or "\r" in password:
        raise OpencodeConfigError(
            f"{env_file} 缺少有效密码；请检查 {PASSWORD_KEY}"
        )
    host = (values.get(HOST_KEY) or DEFAULT_HOST).strip()
    if not host or any(character.isspace() for character in host):
        raise OpencodeConfigError(f"{env_file} 中的监听地址无效")
    raw_port = (values.get(PORT_KEY) or str(DEFAULT_PORT)).strip()
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise OpencodeConfigError(f"{env_file} 中的端口无效：{raw_port}") from exc
    if not 1 <= port <= 65535:
        raise OpencodeConfigError(f"{env_file} 中的端口超出范围：{port}")
    raw_workdir = (values.get(WORKDIR_KEY) or str(DEFAULT_WORKDIR)).strip()
    workdir = Path(raw_workdir).expanduser()
    if not workdir.is_absolute():
        raise OpencodeConfigError(f"{env_file} 中的会话目录必须是绝对路径")
    return OpencodeConfig(
        env_file=Path(env_file),
        password=password,
        host=host,
        port=port,
        workdir=workdir,
    )


def read_config(env_file: Path) -> OpencodeConfig:
    env_file = Path(env_file)
    try:
        text = env_file.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise OpencodeConfigError(
            f"OpenCode 配置文件不存在（无固定密码）：{env_file}"
        ) from exc
    except OSError as exc:
        raise OpencodeConfigError(f"无法读取 OpenCode 配置：{env_file}：{exc}") from exc
    try:
        env_file.chmod(0o600)
    except OSError:
        pass
    return _config_from_values(env_file, _parse_env(text))


def ensure_config(env_file: Path) -> OpencodeConfig:
    env_file = Path(env_file)
    if env_file.exists():
        return read_config(env_file)
    values = {
        PASSWORD_KEY: secrets.token_urlsafe(32),
        HOST_KEY: DEFAULT_HOST,
        PORT_KEY: str(DEFAULT_PORT),
        WORKDIR_KEY: str(DEFAULT_WORKDIR),
    }
    _write_env(env_file, values)
    return _config_from_values(env_file, values)


def _version_tuple(version: str) -> tuple[int, int, int, int, str]:
    core, _, suffix = version.partition("-")
    parts = [int(part) for part in core.split(".")[:3]]
    while len(parts) < 3:
        parts.append(0)
    # A release sorts after its prerelease for the same numeric version.
    return parts[0], parts[1], parts[2], 1 if not suffix else 0, suffix


def installed_version(binary: Path | None = None) -> str | None:
    candidate = Path(binary) if binary is not None else resolve_binary()
    if candidate is None:
        return None
    try:
        proc = subprocess.run(
            [str(candidate), "--version"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    match = _VERSION_RE.search(f"{proc.stdout}\n{proc.stderr}")
    return match.group(1) if match else None


def _candidate_list() -> list[Path]:
    home = Path(os.environ.get("HOME", str(Path.home())))
    candidates: list[Path] = []
    explicit = os.environ.get("GEN_STUDIO_OPENCODE_BIN", "").strip()
    if explicit:
        candidates.append(Path(explicit).expanduser())
    candidates.append(home / ".opencode" / "bin" / "opencode")
    desktop_root = home / ".opencode" / "desktop-ssh"
    try:
        versions = sorted(
            (item for item in desktop_root.iterdir() if item.is_dir()),
            key=lambda item: _version_tuple(item.name) if _SEMVER_RE.match(item.name) else (0, 0, 0, 0, ""),
            reverse=True,
        )
    except OSError:
        versions = []
    candidates.extend(version / "opencode" for version in versions)
    deduplicated: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        try:
            normalized = candidate.expanduser().resolve()
        except OSError:
            normalized = candidate.expanduser()
        if normalized not in seen:
            seen.add(normalized)
            deduplicated.append(normalized)
    return deduplicated


def resolve_binary() -> Path | None:
    for candidate in _candidate_list():
        if candidate.is_file() and os.access(candidate, os.X_OK):
            if installed_version(candidate):
                return candidate
    return None


def _run(args: list[str], timeout: float = 5.0):
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _show() -> dict[str, str]:
    proc = _run(
        [
            "systemctl",
            "--user",
            "show",
            UNIT,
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


def _is_active() -> bool:
    return _show().get("ActiveState") == "active"


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.8):
            return True
    except OSError:
        return False


def _api_info(config: OpencodeConfig) -> dict | None:
    credentials = base64.b64encode(
        f"{AUTH_USERNAME}:{config.password}".encode("utf-8")
    ).decode("ascii")
    request = urllib.request.Request(
        f"http://{config.host}:{config.port}/api/info",
        headers={"Authorization": f"Basic {credentials}", "Accept": "application/json"},
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=1.5) as response:
            if response.status != 200:
                return None
            data = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return data if isinstance(data, dict) else None


def _memory(raw: str) -> str:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return "—"
    if value <= 0 or value >= 2**63:
        return "—"
    return f"{value / 1024**3:.1f} GB"


def _short_since(raw: str) -> str:
    parts = raw.split(maxsplit=1)
    return parts[1] if len(parts) == 2 else (raw or "")


def _health(
    *,
    installed: bool,
    active: bool,
    sub: str,
    port_open: bool,
    api_ok: bool,
    restarts: int,
    port: int,
) -> dict:
    if not installed:
        return {
            "tone": "error",
            "label": "未安装",
            "note": f"缺少 ~/.config/systemd/user/{UNIT}",
            "restarts": restarts,
        }
    if active:
        if sub in STARTING:
            return {
                "tone": "warn",
                "label": "启动中",
                "note": "systemd 正在拉起 OpenCode",
                "restarts": restarts,
            }
        if sub in STOPPING:
            return {
                "tone": "warn",
                "label": "停止中",
                "note": "systemd 正在停止 OpenCode",
                "restarts": restarts,
            }
        if not port_open:
            return {
                "tone": "warn",
                "label": "运行中",
                "note": f"进程在跑，但 {port} 端口未监听",
                "restarts": restarts,
            }
        if not api_ok:
            return {
                "tone": "warn",
                "label": "运行中",
                "note": "端口监听中，但需要密码的 OpenCode API 无法验证",
                "restarts": restarts,
            }
        if restarts:
            return {
                "tone": "warn",
                "label": "运行中",
                "note": f"被 systemd 自动重启过 {restarts} 次，建议查看日志",
                "restarts": restarts,
            }
        return {
            "tone": "ok",
            "label": "运行中",
            "note": "端口和鉴权 API 均正常",
            "restarts": restarts,
        }
    if sub == "failed":
        return {
            "tone": "error",
            "label": "启动失败",
            "note": f"journalctl --user -u {UNIT} 查看失败原因",
            "restarts": restarts,
        }
    return {
        "tone": "idle",
        "label": "未运行",
        "note": "服务已停止",
        "restarts": restarts,
    }


def collect(env_file: Path) -> dict:
    config = ensure_config(env_file)
    state = _show()
    load_state = state.get("LoadState", "")
    installed = bool(load_state) and load_state != "not-found"
    active = state.get("ActiveState") == "active"
    sub = state.get("SubState", "")
    try:
        restarts = int(state.get("NRestarts") or 0)
    except ValueError:
        restarts = 0
    port_open = _port_open(config.host, config.port)
    info = _api_info(config) if active and port_open else None
    binary = resolve_binary()
    version = str(info.get("version")) if info and info.get("version") else None
    if version is None:
        version = installed_version(binary)
    return {
        "installed": installed,
        "active": active,
        "state": state.get("ActiveState", ""),
        "sub": sub,
        "enabled": state.get("UnitFileState") in {"enabled", "enabled-runtime"},
        "pid": (state.get("MainPID") or "").lstrip("0")
        if state.get("MainPID")
        else "",
        "restarts": restarts,
        "memory": _memory(state.get("MemoryCurrent", "")),
        "since": _short_since(state.get("ActiveEnterTimestamp", "")),
        "port": config.port,
        "host": config.host,
        "port_open": port_open,
        "version": version,
        "binary": str(binary) if binary else "",
        "password": config.password,
        "username": AUTH_USERNAME,
        "url": f"http://{config.host}:{config.port}",
        "workdir": str(config.workdir),
        "health": _health(
            installed=installed,
            active=active,
            sub=sub,
            port_open=port_open,
            api_ok=info is not None,
            restarts=restarts,
            port=config.port,
        ),
    }


def _unit_dir() -> Path:
    override = os.environ.get("GEN_STUDIO_OPENCODE_UNIT_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    return Path(os.environ.get("HOME", str(Path.home()))) / ".config/systemd/user"


def install_unit(env_file: Path) -> None:
    env_file = Path(env_file).resolve()
    launcher = Path(__file__).resolve().parents[2] / "web/bin/opencode-service.sh"
    if not launcher.is_file():
        raise RuntimeError(f"找不到 OpenCode 启动器：{launcher}")
    unit_dir = _unit_dir()
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit = f"""\
[Unit]
Description=OpenCode server for Tailscale access
Documentation=file://{Path(__file__).resolve().parents[2] / "web/README.md"}
After=network-online.target tailscaled.service
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=simple
WorkingDirectory={Path(os.environ.get("HOME", str(Path.home())))}
Environment=HOME={Path(os.environ.get("HOME", str(Path.home())))}
EnvironmentFile={env_file}
ExecStart={launcher}
Restart=always
RestartSec=3
TimeoutStopSec=10
KillMode=mixed

[Install]
WantedBy=default.target
"""
    target = unit_dir / UNIT
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{UNIT}.", dir=str(unit_dir), text=True
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(unit)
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
    proc = _run(["systemctl", "--user", "daemon-reload"], timeout=15.0)
    if proc is None or proc.returncode != 0:
        detail = (proc.stderr or proc.stdout) if proc else "无法执行 systemctl"
        raise RuntimeError((detail or "").strip() or "systemd daemon-reload 失败")


def control(action: str) -> None:
    if action not in ACTIONS:
        raise ValueError("不支持的 OpenCode 服务操作")
    proc = _run(["systemctl", "--user", action, UNIT], timeout=30.0)
    if proc is None:
        raise RuntimeError("无法执行 systemctl")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"{action} 失败")


def set_autostart(action: str) -> None:
    if action not in AUTOSTART_ACTIONS:
        raise ValueError("不支持的开机自启操作")
    proc = _run(["systemctl", "--user", action, UNIT], timeout=20.0)
    if proc is None:
        raise RuntimeError("无法执行 systemctl")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"{action} 失败")


def reset_password(env_file: Path) -> OpencodeConfig:
    current = ensure_config(env_file)
    values = {
        PASSWORD_KEY: secrets.token_urlsafe(32),
        HOST_KEY: current.host,
        PORT_KEY: str(current.port),
        WORKDIR_KEY: str(current.workdir),
    }
    _write_env(Path(env_file), values)
    updated = read_config(env_file)
    if _is_active():
        control("restart")
    return updated


def validate_password(value: str) -> str:
    if not PASSWORD_MIN_LENGTH <= len(value or "") <= PASSWORD_MAX_LENGTH:
        raise ValueError(
            f"密码长度必须为 {PASSWORD_MIN_LENGTH}–{PASSWORD_MAX_LENGTH} 个字符"
        )
    if not _PASSWORD_RE.fullmatch(value):
        raise ValueError(
            "密码只能包含字母、数字和 . _ ~ ! @ # % ^ + = : ? / -"
        )
    return value


def set_password(env_file: Path, password: str) -> OpencodeConfig:
    password = validate_password(password)
    current = ensure_config(env_file)
    values = {
        PASSWORD_KEY: password,
        HOST_KEY: current.host,
        PORT_KEY: str(current.port),
        WORKDIR_KEY: str(current.workdir),
    }
    _write_env(Path(env_file), values)
    updated = read_config(env_file)
    if _is_active():
        control("restart")
    return updated


def is_version(value: str) -> bool:
    value = (value or "").strip()
    if value.startswith("v"):
        value = value[1:]
    return bool(value and len(value) <= 80 and _SEMVER_RE.fullmatch(value))


def check_latest() -> dict:
    request = urllib.request.Request(
        LATEST_URL,
        headers={"Accept": "application/json", "User-Agent": "gen-studio-console"},
    )
    try:
        with urllib.request.urlopen(request, timeout=6.0) as response:
            if response.status != 200:
                return {
                    "latest": None,
                    "error": f"OpenCode 更新接口返回 HTTP {response.status}",
                }
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError) as exc:
        return {"latest": None, "error": f"检查更新失败：{exc}"}
    latest = payload.get("version") if isinstance(payload, dict) else None
    if not isinstance(latest, str) or not is_version(latest):
        return {"latest": None, "error": "OpenCode 更新接口返回的版本号无效"}
    return {"latest": latest, "error": None}


class UpgradeManager:
    """One background OpenCode upgrade at a time with a pollable log."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = {
            "running": False,
            "version": "",
            "log": "",
            "error": None,
            "started_at": 0.0,
            "finished_at": 0.0,
            "restarted": False,
            "verified_version": None,
        }

    def snapshot(self) -> dict:
        with self._lock:
            data = dict(self._state)
        data["current"] = installed_version()
        return data

    def start(self, version: str, env_file: Path) -> dict:
        version = (version or "").strip().removeprefix("v")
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
                "restarted": False,
                "verified_version": None,
            }
        thread = threading.Thread(
            target=self._upgrade,
            args=(version, Path(env_file)),
            daemon=True,
            name=f"opencode-upgrade-{version}",
        )
        thread.start()
        with self._lock:
            return dict(self._state)

    def _append(self, text: str) -> None:
        if not text:
            return
        with self._lock:
            self._state["log"] = (self._state["log"] + text)[-LOG_LIMIT:]

    def _finish(self, error: str | None) -> None:
        with self._lock:
            self._state.update(
                running=False,
                error=error,
                finished_at=time.time(),
            )

    def _upgrade(self, version: str, env_file: Path) -> None:
        try:
            config = ensure_config(env_file)
            binary = resolve_binary()
            if binary is None:
                self._finish("找不到可用的 OpenCode 可执行文件")
                return
            command = [str(binary), "upgrade", "--method", "curl", version]
            self._append("$ " + " ".join(command) + "\n")
            proc = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=UPGRADE_TIMEOUT,
                check=False,
            )
            self._append(proc.stdout)
            self._append(proc.stderr)
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                summary = detail[-1200:] if detail else f"退出码 {proc.returncode}"
                self._finish(f"OpenCode 升级失败（退出码 {proc.returncode}）：{summary}")
                return

            control("restart")
            with self._lock:
                self._state["restarted"] = True
            self._append(f"service restarted; waiting for OpenCode {version}\n")
            deadline = time.monotonic() + VERIFY_TIMEOUT
            last_version = None
            while time.monotonic() < deadline:
                info = _api_info(config)
                if info:
                    last_version = str(info.get("version") or "") or None
                    if last_version == version:
                        with self._lock:
                            self._state["verified_version"] = version
                        self._append(f"verified OpenCode {version}\n")
                        self._finish(None)
                        return
                time.sleep(0.5)
            suffix = f"，当前版本 {last_version}" if last_version else ""
            self._finish(f"升级命令成功，但重启后 API 未返回 {version}{suffix}")
        except subprocess.TimeoutExpired:
            self._finish("OpenCode 升级超时（900 秒）")
        except Exception as exc:  # pragma: no cover - defensive thread boundary
            self._finish(f"OpenCode 升级异常：{exc}")


upgrade_manager = UpgradeManager()
