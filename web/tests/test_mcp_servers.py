"""MCP server catalog, systemd observation, and health classification."""

from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace

from app.mcp_servers import (
    UnitSnapshot,
    classify_health,
    collect_server,
    get_spec,
    invalidate,
    probe_mcp,
    unit_snapshot,
)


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
    assert health["can_take_over"] is False
    assert health["can_install"] is True


def test_installed_transient_service_can_be_taken_over():
    snapshot = UnitSnapshot(
        "transient", True, "loaded", "active", "running", "1", 0, "0", "", {}
    )
    health = classify_health(
        snapshot,
        port_open=True,
        port_owner_matches=True,
        process_matches=True,
        mcp_ok=True,
    )
    assert health["can_install"] is False
    assert health["can_take_over"] is True


def test_unit_snapshot_detects_transient_service(monkeypatch, tmp_path):
    spec = replace(
        get_spec("math-to-manim"),
        unit_dir=tmp_path / "systemd",
    )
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


def test_unit_snapshot_sees_persistent_file_behind_transient_unit(
    monkeypatch, tmp_path
):
    spec = replace(
        get_spec("math-to-manim"),
        unit_dir=tmp_path / "systemd",
    )
    spec.unit_dir.mkdir()
    (spec.unit_dir / spec.unit).write_text("[Unit]\n", encoding="utf-8")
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
    assert snapshot.persistent_installed is True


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


def test_failed_state_does_not_start_while_port_or_process_is_present():
    snapshot = UnitSnapshot(
        "persistent", True, "loaded", "failed", "failed", None, 0, "0", "", {}
    )
    health = classify_health(
        snapshot,
        port_open=True,
        port_owner_matches=True,
        process_matches=True,
        mcp_ok=False,
    )
    assert health["can_start"] is False


def test_probe_runs_initialize_initialized_tools_list_and_delete(monkeypatch):
    spec = get_spec("math-to-manim")
    calls = []

    def fake_rpc(spec, session_id, payload, timeout):
        calls.append((session_id, payload["method"]))
        if payload["method"] == "initialize":
            return {"mcp-session-id": "sid-1"}, {
                "result": {
                    "protocolVersion": "2025-06-18",
                    "serverInfo": {"name": "math_to_manim_mcp", "version": "1.1.0"},
                }
            }
        if payload["method"] == "tools/list":
            return {"mcp-session-id": "sid-1"}, {
                "result": {
                    "tools": [
                        {"name": "m2m_get_job"},
                        {"name": "m2m_list_runs"},
                    ]
                }
            }
        return {"mcp-session-id": "sid-1"}, None

    monkeypatch.setattr("app.mcp_servers._mcp_rpc", fake_rpc)
    monkeypatch.setattr(
        "app.mcp_servers._delete_session",
        lambda *args: calls.append((args[1], "DELETE")),
    )
    result = probe_mcp(spec)

    assert result["ok"] is True
    assert result["server_name"] == "math_to_manim_mcp"
    assert result["tools"] == ["m2m_get_job", "m2m_list_runs"]
    assert calls[-1] == ("sid-1", "DELETE")


def test_non_mcp_listener_reports_protocol_error(monkeypatch):
    spec = get_spec("math-to-manim")
    monkeypatch.setattr(
        "app.mcp_servers._mcp_rpc",
        lambda *args: (_ for _ in ()).throw(ValueError("expected JSON")),
    )
    result = probe_mcp(spec)
    assert result["ok"] is False
    assert "expected JSON" in result["error"]


def test_concurrent_collection_uses_one_probe(monkeypatch):
    import threading
    import time

    calls = 0
    calls_lock = threading.Lock()
    invalidate("math-to-manim")

    def slow_probe(server_id):
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(0.05)
        return {"id": server_id, "health": {"tone": "ok"}}

    monkeypatch.setattr("app.mcp_servers._collect_uncached", slow_probe)
    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(collect_server("math-to-manim"))
        )
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    invalidate("math-to-manim")
    assert calls == 1
    assert len(results) == 2
