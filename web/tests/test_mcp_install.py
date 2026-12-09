"""MCP environment import and persistent systemd unit installation."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.mcp_servers import (
    UnitSnapshot,
    control,
    ensure_env_file,
    get_spec,
    install_unit,
    read_logs,
    render_unit,
    takeover,
)


def test_env_import_keeps_whitelist_and_never_renders_secret(tmp_path):
    spec = replace(get_spec("math-to-manim"), env_file=tmp_path / "mcp.env")
    snapshot = UnitSnapshot(
        "transient",
        False,
        "loaded",
        "active",
        "running",
        "1",
        0,
        "0",
        "",
        {
            "M2M_COMMAND": "fugu-api",
            "M2M_MODEL": "mimo-v2.6-flash",
            "M2M_TIMEOUT": "900",
            "M2M_RUNS_DIR": "/tmp/runs",
            "M2M_MCP_HOST": "192.168.171.198",
            "FUGU_BASE_URL": "https://example.invalid/v1",
            "FUGU_API_KEY": "secret-value",
            "UNRELATED": "drop-me",
        },
    )
    result = ensure_env_file(spec, snapshot)
    text = spec.env_file.read_text()

    assert result == {"configured": True, "missing": []}
    assert "FUGU_API_KEY=secret-value" in text
    assert "UNRELATED" not in text
    assert spec.env_file.stat().st_mode & 0o777 == 0o600
    assert "FUGU_API_KEY" not in render_unit(spec)


def test_missing_backend_key_blocks_install_without_echoing_values(tmp_path):
    spec = replace(get_spec("math-to-manim"), env_file=tmp_path / "mcp.env")
    snapshot = UnitSnapshot(
        "persistent",
        True,
        "loaded",
        "inactive",
        "dead",
        None,
        0,
        "0",
        "",
        {
            "M2M_COMMAND": "fugu-api",
            "M2M_MODEL": "mimo-v2.6-flash",
            "M2M_TIMEOUT": "900",
            "M2M_RUNS_DIR": "/tmp/runs",
            "M2M_MCP_HOST": "127.0.0.1",
        },
    )
    result = ensure_env_file(spec, snapshot)
    assert result["configured"] is False
    assert "FUGU_API_KEY" in result["missing"]


def test_install_writes_unit_enables_and_waits_for_takeover(tmp_path, monkeypatch):
    spec = replace(
        get_spec("math-to-manim"),
        env_file=tmp_path / "mcp.env",
        unit_dir=tmp_path / "systemd",
    )
    calls = []
    monkeypatch.setattr("app.mcp_servers.get_spec", lambda server_id: spec)
    monkeypatch.setattr(
        "app.mcp_servers.unit_snapshot",
        lambda spec: UnitSnapshot(
            "transient", False, "loaded", "active", "running", "1", 0, "0", "", {}
        ),
    )
    monkeypatch.setattr(
        "app.mcp_servers.ensure_env_file",
        lambda spec, snapshot: {"configured": True, "missing": []},
    )
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda args, timeout=5: calls.append(args)
        or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )

    result = install_unit("math-to-manim")

    assert (tmp_path / "systemd" / "math-to-manim-mcp.service").is_file()
    assert result["status"] == "takeover_required"
    assert calls == [
        ["systemctl", "--user", "daemon-reload"],
    ]


def test_control_whitelists_start_and_stop(monkeypatch):
    called = []
    monkeypatch.setattr(
        "app.mcp_servers._collect_uncached",
        lambda server_id: {"can_start": True, "can_stop": True, "health": {}},
    )
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda args, timeout=5: called.append(args)
        or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    control("math-to-manim", "start")
    control("math-to-manim", "stop")
    assert called == [
        ["systemctl", "--user", "start", "math-to-manim-mcp.service"],
        ["systemctl", "--user", "stop", "math-to-manim-mcp.service"],
    ]
    with pytest.raises(ValueError):
        control("math-to-manim", "restart")


def test_control_rechecks_current_health_permission(monkeypatch):
    called = []
    monkeypatch.setattr(
        "app.mcp_servers._collect_uncached",
        lambda server_id: {
            "can_start": False,
            "can_stop": True,
            "health": {"note": "端口冲突；仍可安全停止当前受管服务"},
        },
    )
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda args, timeout=5: called.append(args)
        or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    with pytest.raises(RuntimeError, match="不能执行启动"):
        control("math-to-manim", "start")
    assert called == []


def test_takeover_stops_only_transient_unit_then_starts_persistent(
    monkeypatch, tmp_path
):
    calls = []
    spec = replace(
        get_spec("math-to-manim"),
        env_file=tmp_path / "mcp.env",
        unit_dir=tmp_path / "systemd",
    )
    spec.unit_dir.mkdir()
    (spec.unit_dir / spec.unit).write_text("[Unit]\n", encoding="utf-8")
    monkeypatch.setattr("app.mcp_servers.get_spec", lambda server_id: spec)
    monkeypatch.setattr(
        "app.mcp_servers.unit_snapshot",
        lambda spec: UnitSnapshot(
            "transient", True, "loaded", "active", "running", "1", 0, "0", "", {}
        ),
    )
    monkeypatch.setattr(
        "app.mcp_servers.ensure_env_file",
        lambda spec, snapshot: {"configured": True, "missing": []},
    )
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda args, timeout=5: calls.append(args)
        or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    monkeypatch.setattr(
        "app.mcp_servers.collect_server",
        lambda server_id: {"health": {"tone": "ok"}},
    )
    takeover("math-to-manim")
    assert calls == [
        ["systemctl", "--user", "stop", "math-to-manim-mcp.service"],
        ["systemctl", "--user", "reset-failed", "math-to-manim-mcp.service"],
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "math-to-manim-mcp.service"],
        ["systemctl", "--user", "start", "math-to-manim-mcp.service"],
    ]


def test_takeover_refuses_before_persistent_unit_is_installed(
    monkeypatch, tmp_path
):
    calls = []
    spec = replace(
        get_spec("math-to-manim"),
        env_file=tmp_path / "mcp.env",
        unit_dir=tmp_path / "systemd",
    )
    monkeypatch.setattr("app.mcp_servers.get_spec", lambda server_id: spec)
    monkeypatch.setattr(
        "app.mcp_servers.unit_snapshot",
        lambda spec: UnitSnapshot(
            "transient", False, "loaded", "active", "running", "1", 0, "0", "", {}
        ),
    )
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda args, timeout=5: calls.append(args)
        or SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    with pytest.raises(RuntimeError, match="尚未安装"):
        takeover("math-to-manim")
    assert calls == []


def test_takeover_tolerates_transient_unit_auto_unload(monkeypatch, tmp_path):
    calls = []
    spec = replace(
        get_spec("math-to-manim"),
        env_file=tmp_path / "mcp.env",
        unit_dir=tmp_path / "systemd",
    )
    spec.unit_dir.mkdir()
    (spec.unit_dir / spec.unit).write_text("[Unit]\n", encoding="utf-8")
    monkeypatch.setattr("app.mcp_servers.get_spec", lambda server_id: spec)
    monkeypatch.setattr(
        "app.mcp_servers.unit_snapshot",
        lambda spec: UnitSnapshot(
            "transient", True, "loaded", "active", "running", "1", 0, "0", "", {}
        ),
    )
    monkeypatch.setattr(
        "app.mcp_servers.ensure_env_file",
        lambda spec, snapshot: {"configured": True, "missing": []},
    )

    def fake_run(args, timeout=5):
        calls.append(args)
        if args[-2:] == ["reset-failed", "math-to-manim-mcp.service"]:
            return SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="Unit math-to-manim-mcp.service not loaded.",
            )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("app.mcp_servers._run", fake_run)
    monkeypatch.setattr(
        "app.mcp_servers.collect_server",
        lambda server_id: {"health": {"tone": "ok"}},
    )
    takeover("math-to-manim")
    assert ["systemctl", "--user", "start", "math-to-manim-mcp.service"] in calls


def test_logs_read_only_the_last_requested_lines(monkeypatch):
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda args, timeout=5: SimpleNamespace(
            returncode=0, stdout="line one\nline two\n", stderr=""
        ),
    )
    assert read_logs("math-to-manim", lines=2) == ["line one", "line two"]
