"""OpenCode service configuration and binary-discovery tests."""

from __future__ import annotations

import os
import json
import subprocess
import time
from pathlib import Path

import pytest

from app import opencode_service


def make_executable(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_ensure_config_creates_fixed_0600_password(tmp_path):
    env_file = tmp_path / "opencode.env"

    first = opencode_service.ensure_config(env_file)
    second = opencode_service.ensure_config(env_file)

    assert first.password == second.password
    assert len(first.password) >= 32
    assert first.host == "100.87.176.67"
    assert first.port == 4096
    assert first.workdir == Path("/mnt/sdb1/agent/david-wiki")
    assert env_file.stat().st_mode & 0o777 == 0o600


def test_config_path_honours_environment_override(tmp_path, monkeypatch):
    override = tmp_path / "custom/opencode.env"
    monkeypatch.setenv("GEN_STUDIO_OPENCODE_ENV_FILE", str(override))

    assert opencode_service.config_path(tmp_path / "default") == override


def test_read_config_accepts_server_password_alias_and_ignores_junk(tmp_path):
    env_file = tmp_path / "opencode.env"
    env_file.write_text(
        "\n".join(
            [
                "not-an-assignment",
                "# comment",
                "OPENCODE_SERVER_PASSWORD=legacy-secret",
                "GEN_STUDIO_OPENCODE_HOST=127.0.0.1",
                "GEN_STUDIO_OPENCODE_PORT=5000",
                "GEN_STUDIO_OPENCODE_WORKDIR=/tmp/session-project",
                "",
            ]
        ),
        encoding="utf-8",
    )
    env_file.chmod(0o644)

    config = opencode_service.read_config(env_file)

    assert config.password == "legacy-secret"
    assert config.host == "127.0.0.1"
    assert config.port == 5000
    assert config.workdir == Path("/tmp/session-project")
    assert env_file.stat().st_mode & 0o777 == 0o600


def test_read_config_rejects_missing_or_invalid_password(tmp_path):
    missing = tmp_path / "missing.env"
    with pytest.raises(opencode_service.OpencodeConfigError, match="密码"):
        opencode_service.read_config(missing)

    invalid = tmp_path / "invalid.env"
    invalid.write_text("OPENCODE_PASSWORD=\n", encoding="utf-8")
    with pytest.raises(opencode_service.OpencodeConfigError, match="密码"):
        opencode_service.read_config(invalid)


def test_resolve_binary_prefers_stable_then_newest_desktop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    stable = make_executable(
        home / ".opencode/bin/opencode",
        "#!/bin/sh\nprintf 'opencode v2.5.0\\n'\n",
    )
    make_executable(
        home / ".opencode/desktop-ssh/2.3.2/opencode",
        "#!/bin/sh\nprintf 'opencode v2.3.2\\n'\n",
    )
    make_executable(
        home / ".opencode/desktop-ssh/2.4.5/opencode",
        "#!/bin/sh\nprintf 'opencode v2.4.5\\n'\n",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GEN_STUDIO_OPENCODE_BIN", raising=False)

    assert opencode_service.resolve_binary() == stable


def test_resolve_binary_honours_explicit_override(tmp_path, monkeypatch):
    home = tmp_path / "home"
    stable = make_executable(
        home / ".opencode/bin/opencode",
        "#!/bin/sh\nprintf 'opencode v2.5.0\\n'\n",
    )
    explicit = make_executable(
        tmp_path / "custom/opencode",
        "#!/bin/sh\nprintf 'opencode v9.1.0\\n'\n",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GEN_STUDIO_OPENCODE_BIN", str(explicit))

    assert opencode_service.resolve_binary() == explicit
    assert opencode_service.resolve_binary() != stable


def test_resolve_binary_skips_invalid_and_chooses_newest_desktop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    newer = make_executable(
        home / ".opencode/desktop-ssh/2.4.5/opencode",
        "#!/bin/sh\nprintf 'opencode v2.4.5\\n'\n",
    )
    make_executable(
        home / ".opencode/desktop-ssh/2.10.0/opencode",
        "#!/bin/sh\nexit 1\n",
    )
    make_executable(
        home / ".opencode/desktop-ssh/2.3.2/opencode",
        "#!/bin/sh\nprintf 'opencode v2.3.2\\n'\n",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GEN_STUDIO_OPENCODE_BIN", raising=False)

    assert opencode_service.resolve_binary() == newer
    assert opencode_service.installed_version(newer) == "2.4.5"


def test_resolve_binary_returns_none_when_nothing_is_usable(tmp_path, monkeypatch):
    home = tmp_path / "home"
    make_executable(
        home / ".opencode/desktop-ssh/2.4.5/opencode",
        "#!/bin/sh\nexit 9\n",
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GEN_STUDIO_OPENCODE_BIN", raising=False)

    assert opencode_service.resolve_binary() is None


def test_launcher_execs_stable_binary_with_host_port_and_password(tmp_path, monkeypatch):
    home = tmp_path / "home"
    stable = make_executable(
        home / ".opencode/bin/opencode",
        "\n".join(
            [
                "#!/bin/sh",
                'if [ "${1:-}" = "--version" ]; then printf "opencode v2.5.0\\n"; exit 0; fi',
                'printf "%s\\n" "$@" > "$HOME/called-args"',
                'printf "%s" "$OPENCODE_PASSWORD" > "$HOME/called-password"',
                'printf "%s" "$PWD" > "$HOME/called-workdir"',
                "",
            ]
        ),
    )
    make_executable(
        home / ".opencode/desktop-ssh/2.4.5/opencode",
        "#!/bin/sh\nprintf 'opencode v2.4.5\\n'\n",
    )
    env = {
        **os.environ,
        "HOME": str(home),
        "OPENCODE_PASSWORD": "fixed-secret",
        "GEN_STUDIO_OPENCODE_HOST": "100.87.176.67",
        "GEN_STUDIO_OPENCODE_PORT": "4096",
        "GEN_STUDIO_OPENCODE_WORKDIR": str(tmp_path / "session-project"),
    }
    env.pop("GEN_STUDIO_OPENCODE_BIN", None)
    (tmp_path / "session-project").mkdir()

    result = subprocess.run(
        [str(Path(__file__).parents[1] / "bin/opencode-service.sh")],
        capture_output=True,
        text=True,
        env=env,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "OpenCode server: 2.5.0" in result.stdout
    assert (home / "called-args").read_text(encoding="utf-8").splitlines() == [
        "serve",
        "--hostname",
        "100.87.176.67",
        "--port",
        "4096",
    ]
    assert (home / "called-password").read_text(encoding="utf-8") == "fixed-secret"
    assert (home / "called-workdir").read_text(encoding="utf-8") == str(
        tmp_path / "session-project"
    )
    assert stable.exists()


def test_launcher_rejects_missing_password(tmp_path):
    env = {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "GEN_STUDIO_OPENCODE_HOST": "100.87.176.67",
        "GEN_STUDIO_OPENCODE_PORT": "4096",
    }
    env.pop("OPENCODE_PASSWORD", None)
    env.pop("OPENCODE_SERVER_PASSWORD", None)

    result = subprocess.run(
        [str(Path(__file__).parents[1] / "bin/opencode-service.sh")],
        capture_output=True,
        text=True,
        env=env,
        timeout=5,
        check=False,
    )

    assert result.returncode != 0
    assert "OPENCODE_PASSWORD" in result.stderr


def test_install_unit_is_version_free_and_has_watchdog(tmp_path, monkeypatch):
    unit_dir = tmp_path / "systemd/user"
    env_file = tmp_path / "data/opencode.env"
    opencode_service.ensure_config(env_file)
    monkeypatch.setenv("GEN_STUDIO_OPENCODE_UNIT_DIR", str(unit_dir))
    calls: list[list[str]] = []

    def fake_run(args, timeout=5.0):
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(opencode_service, "_run", fake_run)
    opencode_service.install_unit(env_file)

    unit = (unit_dir / "opencode.service").read_text(encoding="utf-8")
    assert "Restart=always" in unit
    assert "RestartSec=3" in unit
    assert "StartLimitIntervalSec=0" in unit
    assert f"EnvironmentFile={env_file}" in unit
    assert "ExecStart=" + str(
        Path(__file__).parents[1] / "bin/opencode-service.sh"
    ) in unit
    assert "desktop-ssh/" not in unit
    assert calls == [["systemctl", "--user", "daemon-reload"]]


def test_collect_distinguishes_missing_stopped_and_unhealthy_units(tmp_path, monkeypatch):
    env_file = tmp_path / "data/opencode.env"
    config = opencode_service.ensure_config(env_file)

    monkeypatch.setattr(
        opencode_service,
        "_show",
        lambda: {"LoadState": "not-found", "ActiveState": "inactive"},
    )
    missing = opencode_service.collect(env_file)
    assert missing["installed"] is False
    assert missing["health"]["tone"] == "error"

    monkeypatch.setattr(
        opencode_service,
        "_show",
        lambda: {
            "LoadState": "loaded",
            "ActiveState": "inactive",
            "SubState": "dead",
            "MainPID": "0",
            "NRestarts": "0",
            "UnitFileState": "disabled",
        },
    )
    monkeypatch.setattr(opencode_service, "_port_open", lambda host, port: False)
    stopped = opencode_service.collect(env_file)
    assert stopped["installed"] is True
    assert stopped["health"]["tone"] == "idle"

    monkeypatch.setattr(
        opencode_service,
        "_show",
        lambda: {
            "LoadState": "loaded",
            "ActiveState": "active",
            "SubState": "running",
            "MainPID": "4242",
            "NRestarts": "0",
            "MemoryCurrent": str(128 * 1024**2),
            "ActiveEnterTimestamp": "Mon 2026-12-08 10:00:00 CST",
            "UnitFileState": "enabled",
        },
    )
    monkeypatch.setattr(opencode_service, "_port_open", lambda host, port: True)
    monkeypatch.setattr(opencode_service, "_api_info", lambda current_config: None)
    unhealthy = opencode_service.collect(env_file)
    assert unhealthy["health"]["tone"] == "warn"
    assert "API" in unhealthy["health"]["note"]


def test_collect_reports_healthy_version_and_restart_penalty(tmp_path, monkeypatch):
    env_file = tmp_path / "data/opencode.env"
    opencode_service.ensure_config(env_file)
    monkeypatch.setattr(
        opencode_service,
        "_show",
        lambda: {
            "LoadState": "loaded",
            "ActiveState": "active",
            "SubState": "running",
            "MainPID": "5151",
            "NRestarts": "2",
            "MemoryCurrent": str(256 * 1024**2),
            "ActiveEnterTimestamp": "Mon 2026-12-08 10:00:00 CST",
            "UnitFileState": "enabled",
        },
    )
    monkeypatch.setattr(opencode_service, "_port_open", lambda host, port: True)
    monkeypatch.setattr(
        opencode_service,
        "_api_info",
        lambda config: {"version": "2.4.5", "pid": 5151, "urls": []},
    )

    payload = opencode_service.collect(env_file)

    assert payload["version"] == "2.4.5"
    assert payload["health"]["tone"] == "warn"
    assert "自动重启过 2 次" in payload["health"]["note"]
    assert payload["url"] == "http://100.87.176.67:4096"
    assert payload["username"] == "opencode"


def test_control_and_autostart_reject_unknown_actions(tmp_path, monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(
        opencode_service,
        "_run",
        lambda args, timeout=5.0: calls.append(list(args))
        or subprocess.CompletedProcess(args, 0, "", ""),
    )

    with pytest.raises(ValueError):
        opencode_service.control("reboot")
    with pytest.raises(ValueError):
        opencode_service.set_autostart("mask")
    assert calls == []


def test_reset_password_persists_new_secret_and_restarts_active_service(
    tmp_path, monkeypatch
):
    env_file = tmp_path / "data/opencode.env"
    original = opencode_service.ensure_config(env_file).password
    monkeypatch.setattr(opencode_service, "_is_active", lambda: True)
    restarted: list[str] = []
    monkeypatch.setattr(
        opencode_service, "control", lambda action: restarted.append(action)
    )

    updated = opencode_service.reset_password(env_file)

    assert updated.password != original
    assert updated.password == opencode_service.read_config(env_file).password
    assert env_file.stat().st_mode & 0o777 == 0o600
    assert restarted == ["restart"]


def test_set_password_persists_exact_secret_and_restarts_active_service(
    tmp_path, monkeypatch
):
    env_file = tmp_path / "data/opencode.env"
    original = opencode_service.ensure_config(env_file)
    monkeypatch.setattr(opencode_service, "_is_active", lambda: True)
    restarted: list[str] = []
    monkeypatch.setattr(
        opencode_service, "control", lambda action: restarted.append(action)
    )

    updated = opencode_service.set_password(env_file, "fixed-pass-123")

    assert updated.password == "fixed-pass-123"
    assert updated.password != original.password
    assert updated.host == original.host
    assert updated.port == original.port
    assert updated.workdir == original.workdir
    assert opencode_service.read_config(env_file).password == "fixed-pass-123"
    assert env_file.stat().st_mode & 0o777 == 0o600
    assert restarted == ["restart"]


@pytest.mark.parametrize(
    "value",
    ["short", "has space 123", 'has"quote', "has\\slash", "has$dollar", "x" * 129],
)
def test_set_password_rejects_unsafe_or_out_of_range_values(tmp_path, value):
    env_file = tmp_path / "data/opencode.env"
    original = opencode_service.ensure_config(env_file).password

    with pytest.raises(ValueError, match="密码"):
        opencode_service.set_password(env_file, value)

    assert opencode_service.read_config(env_file).password == original


def test_launcher_rejects_missing_workdir(tmp_path):
    env = {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "OPENCODE_PASSWORD": "fixed-secret",
        "GEN_STUDIO_OPENCODE_HOST": "100.87.176.67",
        "GEN_STUDIO_OPENCODE_PORT": "4096",
        "GEN_STUDIO_OPENCODE_WORKDIR": str(tmp_path / "missing-project"),
    }

    result = subprocess.run(
        [str(Path(__file__).parents[1] / "bin/opencode-service.sh")],
        capture_output=True,
        text=True,
        env=env,
        timeout=5,
        check=False,
    )

    assert result.returncode != 0
    assert "GEN_STUDIO_OPENCODE_WORKDIR" in result.stderr


def test_is_version_rejects_command_shapes():
    assert opencode_service.is_version("2.4.5")
    assert opencode_service.is_version("v2.4.5-rc.1")
    assert not opencode_service.is_version("2.4.5; rm -rf /")
    assert not opencode_service.is_version("--method")
    assert not opencode_service.is_version("")


def test_check_latest_reads_official_version(monkeypatch):
    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"version": "2.4.5"}).encode("utf-8")

    monkeypatch.setattr(
        opencode_service.urllib.request, "urlopen", lambda request, timeout: Response()
    )

    assert opencode_service.check_latest() == {"latest": "2.4.5", "error": None}


def test_check_latest_rejects_invalid_payload(monkeypatch):
    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"version":"2.4.5; reboot"}'

    monkeypatch.setattr(
        opencode_service.urllib.request, "urlopen", lambda request, timeout: Response()
    )

    payload = opencode_service.check_latest()
    assert payload["latest"] is None
    assert "版本" in payload["error"]


def test_api_info_bypasses_environment_proxy(tmp_path, monkeypatch):
    config = opencode_service.ensure_config(tmp_path / "opencode.env")
    seen: dict = {}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"version":"2.4.5","pid":777,"urls":[]}'

    class Opener:
        def open(self, request, timeout):
            return Response()

    def build_opener(proxy_handler):
        seen["proxies"] = proxy_handler.proxies
        return Opener()

    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setattr(opencode_service.urllib.request, "build_opener", build_opener)

    info = opencode_service._api_info(config)

    assert info["version"] == "2.4.5"
    assert seen["proxies"] == {}


def test_upgrade_manager_installs_then_restarts_and_verifies(tmp_path, monkeypatch):
    env_file = tmp_path / "data/opencode.env"
    config = opencode_service.ensure_config(env_file)
    log = tmp_path / "upgrade-args"
    binary = make_executable(
        tmp_path / "bin/opencode",
        "\n".join(
            [
                "#!/bin/sh",
                'if [ "${1:-}" = "--version" ]; then printf "opencode v2.4.4\\n"; exit 0; fi',
                'printf "%s\\n" "$@" > "$UPGRADE_LOG"',
                'printf "updated successfully\\n"',
                "",
            ]
        ),
    )
    monkeypatch.setenv("UPGRADE_LOG", str(log))
    monkeypatch.setattr(opencode_service, "resolve_binary", lambda: binary)
    restarted: list[str] = []
    monkeypatch.setattr(
        opencode_service, "control", lambda action: restarted.append(action)
    )
    monkeypatch.setattr(
        opencode_service,
        "_api_info",
        lambda current_config: {
            "version": "2.4.5",
            "pid": 777,
            "urls": [],
        },
    )
    manager = opencode_service.UpgradeManager()

    state = manager.start("2.4.5", env_file)
    deadline = time.time() + 5
    while manager.snapshot()["running"] and time.time() < deadline:
        time.sleep(0.02)
    final = manager.snapshot()

    assert state["running"] is True
    assert final["error"] is None
    assert final["verified_version"] == "2.4.5"
    assert "updated successfully" in final["log"]
    assert log.read_text(encoding="utf-8").splitlines() == [
        "upgrade",
        "--method",
        "curl",
        "2.4.5",
    ]
    assert restarted == ["restart"]
    assert config.password


def test_upgrade_failure_does_not_restart(tmp_path, monkeypatch):
    env_file = tmp_path / "data/opencode.env"
    opencode_service.ensure_config(env_file)
    binary = make_executable(
        tmp_path / "bin/opencode",
        "#!/bin/sh\nprintf 'download failed\\n' >&2\nexit 42\n",
    )
    monkeypatch.setattr(opencode_service, "resolve_binary", lambda: binary)
    restarted: list[str] = []
    monkeypatch.setattr(
        opencode_service, "control", lambda action: restarted.append(action)
    )
    manager = opencode_service.UpgradeManager()

    manager.start("2.4.5", env_file)
    deadline = time.time() + 5
    while manager.snapshot()["running"] and time.time() < deadline:
        time.sleep(0.02)
    final = manager.snapshot()

    assert final["error"]
    assert "42" in final["error"]
    assert "download failed" in final["log"]
    assert restarted == []


def test_upgrade_manager_serializes_jobs(tmp_path, monkeypatch):
    env_file = tmp_path / "data/opencode.env"
    opencode_service.ensure_config(env_file)
    binary = make_executable(
        tmp_path / "bin/opencode",
        "#!/bin/sh\nsleep 0.4\nprintf 'ok\\n'\n",
    )
    monkeypatch.setattr(opencode_service, "resolve_binary", lambda: binary)
    monkeypatch.setattr(opencode_service, "control", lambda action: None)
    monkeypatch.setattr(
        opencode_service,
        "_api_info",
        lambda current_config: {"version": "2.4.5", "pid": 778, "urls": []},
    )
    manager = opencode_service.UpgradeManager()
    manager.start("2.4.5", env_file)

    with pytest.raises(RuntimeError, match="已有升级任务"):
        manager.start("2.4.6", env_file)

    deadline = time.time() + 5
    while manager.snapshot()["running"] and time.time() < deadline:
        time.sleep(0.02)
