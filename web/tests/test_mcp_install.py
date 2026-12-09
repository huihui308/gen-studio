"""MCP environment import and persistent systemd unit installation."""

from dataclasses import replace
from types import SimpleNamespace

from app.mcp_servers import (
    UnitSnapshot,
    ensure_env_file,
    get_spec,
    install_unit,
    render_unit,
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
        ["systemctl", "--user", "enable", "math-to-manim-mcp.service"],
    ]
