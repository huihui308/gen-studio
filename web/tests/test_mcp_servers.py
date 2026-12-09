"""MCP server catalog, systemd observation, and health classification."""

from pathlib import Path
from types import SimpleNamespace

from app.mcp_servers import UnitSnapshot, classify_health, get_spec, unit_snapshot


def test_catalog_defines_math_to_manim():
    spec = get_spec("math-to-manim")
    assert spec is not None
    assert spec.unit == "math-to-manim-mcp.service"
    assert spec.host == "192.168.171.198"
    assert spec.port == 8643
    assert spec.workdir == Path("/mnt/sdb1/agent/mcp-server/Math-To-Manim")


def test_transient_service_is_running_but_not_persistently_installed():
    snapshot = UnitSnapshot(
        unit_kind="transient",
        persistent_installed=False,
        load_state="loaded",
        active_state="active",
        sub_state="running",
        main_pid="159839",
        restarts=0,
        memory_current="53137408",
        since="2026-12-09 10:27:55 CST",
        environment={},
    )
    health = classify_health(
        snapshot,
        port_open=True,
        port_owner_matches=True,
        process_matches=True,
        mcp_ok=True,
    )
    assert health["label"] == "临时服务运行中"
    assert health["can_stop"] is True
    assert health["can_take_over"] is True
    assert health["can_install"] is True


def test_unit_snapshot_detects_transient_service(monkeypatch):
    spec = get_spec("math-to-manim")
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda *a, **k: SimpleNamespace(
            returncode=0,
            stdout=(
                "LoadState=loaded\n"
                "ActiveState=active\n"
                "SubState=running\n"
                "MainPID=159839\n"
                "UnitFileState=transient\n"
                "FragmentPath=/run/user/1000/systemd/transient/"
                "math-to-manim-mcp.service\n"
            ),
            stderr="",
        ),
    )
    snapshot = unit_snapshot(spec)
    assert snapshot.unit_kind == "transient"
    assert snapshot.persistent_installed is False


def test_port_conflict_does_not_disable_stopping_an_active_unit():
    snapshot = UnitSnapshot(
        unit_kind="persistent",
        persistent_installed=True,
        load_state="loaded",
        active_state="active",
        sub_state="running",
        main_pid="4242",
        restarts=0,
        memory_current="0",
        since="",
        environment={},
    )
    health = classify_health(
        snapshot,
        port_open=True,
        port_owner_matches=False,
        process_matches=True,
        mcp_ok=False,
    )
    assert health["tone"] == "error"
    assert health["can_start"] is False
    assert health["can_stop"] is True
