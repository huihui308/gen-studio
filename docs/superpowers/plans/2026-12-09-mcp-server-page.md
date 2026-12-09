# MCP Server Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `/mcp` management page that shows Math-To-Manim's systemd, port, and MCP protocol health and can install, start, stop, and explicitly take over the service.

**Architecture:** A focused `web/app/mcp_servers.py` module owns the static server catalog, systemd/process/port observation, MCP streamable-HTTP probe, environment import, persistent-unit installation, control, takeover, and logs. FastAPI routes call that module through `run_in_threadpool`; Jinja/CSS render a catalog-plus-detail page without adding a frontend framework.

**Tech Stack:** Python 3.12+, FastAPI, Jinja2, systemd user units, stdlib `urllib.request`, pytest, native CSS/JavaScript.

**Spec:** `docs/superpowers/specs/2026-12-09-mcp-server-page-design.md`

## Global Constraints

- Default branch for work is `develop`; do not develop on `master`.
- The live Math-To-Manim service is a transient systemd unit, not a manual process.
- Persistent installation means a unit under `~/.config/systemd/user/`; `FragmentPath` alone does not prove installation.
- Required runtime configuration comes from `web/data/math-to-manim-mcp.env`, mode `0600`, and must not enter git, unit files, logs, API responses, or notices.
- The env import whitelist is limited to `M2M_*`, `FUGU_*`, `SAKANA_*`, and `SAKAA_*`.
- The only write actions are `install`, `takeover`, `start`, and `stop`; all require login and CSRF.
- Never signal a third-party process that merely owns port `8643`.
- MCP probe protocol is streamable HTTP with `Accept: application/json, text/event-stream`; close every created session with best-effort `DELETE`.
- Status cache uses a short TTL and per-server lock/single-flight.
- No new Python runtime dependency, frontend framework, CDN, external font, or CSP relaxation.
- Show unavailable/error reasons; do not fabricate metrics or tool counts.

## Review Focus

- A transient, persistent, inactive, failed, or unmanaged service must map to the correct label and action permissions.
- Missing or improperly imported backend environment variables must block install and never expose secrets.
- A non-MCP listener on port `8643` must be reported as a protocol/port conflict rather than a healthy server.
- Concurrent page/API probes must create at most one MCP session per cache window.
- Unknown `server_id`, unknown action, missing CSRF, and incorrect redirects must never invoke systemd or leak selection state.

---

### Task 1: Catalog and State Classification

**Files:**
- Create: `web/app/mcp_servers.py`
- Create: `web/tests/test_mcp_servers.py`

**Interfaces:**
- Consumes: `app.proc.find_processes_by_markers(markers: tuple[str, ...]) -> list[ProcInfo]`, `app.proc.port_open(port: int, host: str, timeout: float) -> bool`.
- Produces:
  - `McpServerSpec` frozen dataclass with `server_id`, `name`, `description`, `unit`, `workdir`, `binary`, `host`, `port`, `markers`, `env_file`, `required_env`, `unit_dir`.
  - `UnitSnapshot` frozen dataclass with `unit_kind: str`, `persistent_installed: bool`, `load_state`, `active_state`, `sub_state`, `main_pid`, `restarts`, `memory_current`, `since`, `environment`.
  - `get_spec(server_id: str) -> McpServerSpec | None`
  - `show_unit(spec: McpServerSpec) -> dict[str, str]`
  - `unit_snapshot(spec: McpServerSpec) -> UnitSnapshot`
  - `classify_health(snapshot: UnitSnapshot, *, port_open: bool, port_owner_matches: bool, process_matches: bool, mcp_ok: bool) -> dict[str, object]`

- [ ] **Step 1: Write failing catalog and state tests**

```python
from types import SimpleNamespace
from pathlib import Path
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
                "FragmentPath=/run/user/1000/systemd/transient/math-to-manim-mcp.service\n"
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_servers.py -q`

Expected: FAIL because `app.mcp_servers` does not exist.

- [ ] **Step 3: Implement the catalog and pure classifier**

Use `/mnt/sdb1/soft/miniconda3/envs/math-to-manim-mcp/bin/math-to-manim-mythos`, workdir `/mnt/sdb1/agent/mcp-server/Math-To-Manim`, env file under `web/data/math-to-manim-mcp.env`, and the exact required variables from the spec. In `unit_snapshot`, classify `UnitFileState=transient` or a `/run/user/.../transient/` fragment as transient; classify a fragment under `~/.config/systemd/user/` as persistent. `classify_health` returns at least `tone`, `label`, `note`, `can_start`, `can_stop`, `can_install`, `can_take_over`.

- [ ] **Step 4: Run the focused tests and the existing process tests**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_servers.py tests/test_units.py tests/test_web.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/app/mcp_servers.py web/tests/test_mcp_servers.py
git commit -m "feat(web): add MCP server catalog and health states"
```

---

### Task 2: MCP Probe and Single-Flight Status Collection

**Files:**
- Modify: `web/app/mcp_servers.py`
- Modify: `web/tests/test_mcp_servers.py`

**Interfaces:**
- Consumes: Task 1 dataclasses and classifier.
- Produces:
  - `probe_mcp(spec: McpServerSpec, timeout: float = 3.0) -> dict[str, object]`
  - `collect_server(server_id: str) -> dict[str, object]`
  - `invalidate(server_id: str) -> None`

- [ ] **Step 1: Add failing protocol and cache tests**

```python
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
                "result": {"tools": [{"name": "m2m_get_job"}, {"name": "m2m_list_runs"}]}
            }
        return {"mcp-session-id": "sid-1"}, None

    monkeypatch.setattr("app.mcp_servers._mcp_rpc", fake_rpc)
    monkeypatch.setattr("app.mcp_servers._delete_session", lambda *a: calls.append((a[1], "DELETE")))
    result = probe_mcp(spec)

    assert result["ok"] is True
    assert result["server_name"] == "math_to_manim_mcp"
    assert result["tools"] == ["m2m_get_job", "m2m_list_runs"]
    assert calls[-1] == ("sid-1", "DELETE")


def test_non_mcp_listener_reports_protocol_error(monkeypatch):
    spec = get_spec("math-to-manim")
    monkeypatch.setattr("app.mcp_servers._mcp_rpc", lambda *a: (_ for _ in ()).throw(ValueError("expected JSON")))
    result = probe_mcp(spec)
    assert result["ok"] is False
    assert "expected JSON" in result["error"]


def test_concurrent_collection_uses_one_probe(monkeypatch):
    import threading
    import time

    spec = get_spec("math-to-manim")
    calls = 0
    calls_lock = threading.Lock()

    def slow_probe(server_id):
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(0.05)
        return {"id": server_id, "health": {"tone": "ok"}}

    monkeypatch.setattr("app.mcp_servers._collect_uncached", slow_probe)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(collect_server("math-to-manim")))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert calls == 1
    assert len(results) == 2
```

- [ ] **Step 2: Run the new tests to verify they fail**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_servers.py -q`

Expected: FAIL because `probe_mcp` is not defined.

- [ ] **Step 3: Implement JSON-RPC/SSE probing and cached collection**

Implement `_mcp_rpc` with stdlib `urllib.request`; accept JSON or SSE `data:` responses. Send `initialize`, `notifications/initialized`, and `tools/list`, then call `_delete_session` in a `finally` block. `collect_server` combines the unit snapshot, port probe, matching process check, `probe_mcp`, health classification, and public fields. Use a module-level `dict[str, tuple[float, dict]]` cache plus `dict[str, threading.Lock]`; callers that find a valid cache entry return it, and concurrent misses serialize on the per-server lock.

- [ ] **Step 4: Run focused tests**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_servers.py -q`

Expected: PASS, including a thread test proving two concurrent `collect_server()` calls invoke the probe once.

- [ ] **Step 5: Commit**

```bash
git add web/app/mcp_servers.py web/tests/test_mcp_servers.py
git commit -m "feat(web): probe MCP protocol health"
```

---

### Task 3: Environment Import and Persistent Unit Rendering

**Files:**
- Modify: `web/app/mcp_servers.py`
- Create: `web/tests/test_mcp_install.py`

**Interfaces:**
- Consumes: `McpServerSpec`, `UnitSnapshot`, and systemd output from Task 1.
- Produces:
  - `parse_environment(raw: str) -> dict[str, str]`
  - `ensure_env_file(spec: McpServerSpec, snapshot: UnitSnapshot) -> dict[str, object]`
  - `render_unit(spec: McpServerSpec) -> str`
  - `install_unit(server_id: str) -> dict[str, object]`

- [ ] **Step 1: Write failing environment and unit tests**

```python
from dataclasses import replace
import pytest
from app.mcp_servers import (
    UnitSnapshot,
    ensure_env_file,
    get_spec,
    install_unit,
    render_unit,
)


def test_env_import_keeps_whitelist_and_never_renders_secret(tmp_path, monkeypatch):
    spec = replace(get_spec("math-to-manim"), env_file=tmp_path / "mcp.env")
    snapshot = UnitSnapshot(
        "transient", False, "loaded", "active", "running", "1", 0, "0", "",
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
        "persistent", True, "loaded", "inactive", "dead", None, 0, "0", "",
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
    monkeypatch.setattr("app.mcp_servers.unit_snapshot", lambda spec: UnitSnapshot(
        "transient", False, "loaded", "active", "running", "1", 0, "0", "", {}
    ))
    monkeypatch.setattr("app.mcp_servers.ensure_env_file", lambda spec, snapshot: {
        "configured": True, "missing": []
    })
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda args, timeout=5: calls.append(args) or __import__("types").SimpleNamespace(
            returncode=0, stdout="", stderr=""
        ),
    )

    result = install_unit("math-to-manim")

    assert (tmp_path / "systemd" / "math-to-manim-mcp.service").is_file()
    assert result["status"] == "takeover_required"
    assert calls == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "math-to-manim-mcp.service"],
    ]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_install.py -q`

Expected: FAIL because the functions do not exist.

- [ ] **Step 3: Implement env parsing, atomic write, and unit rendering**

Use `shlex.split` for the `systemctl show -p Environment` value. Validate all `required_env`; when `M2M_COMMAND` is an API backend, require `FUGU_BASE_URL` and one key from `FUGU_API_KEY`, `SAKANA_API_KEY`, or `SAKAA_API_KEY`. Write env files through a same-directory temp file, fsync, `chmod 0600`, and `os.replace`. Render a unit containing `EnvironmentFile=<spec.env_file>` but no credential values. `install_unit` must write the persistent unit, run `daemon-reload` and `enable`, then either start it or return `{"status": "takeover_required", "notice": ...}` when a transient unit is active.

- [ ] **Step 4: Run focused tests**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_install.py tests/test_mcp_servers.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/app/mcp_servers.py web/tests/test_mcp_install.py
git commit -m "feat(web): install persistent MCP service safely"
```

---

### Task 4: Control, Takeover, and Logs

**Files:**
- Modify: `web/app/mcp_servers.py`
- Modify: `web/tests/test_mcp_install.py`

**Interfaces:**
- Consumes: `get_spec`, `unit_snapshot`, `collect_server`, `invalidate`, and the unit/env helpers from Tasks 1–3.
- Produces:
  - `control(server_id: str, action: str) -> None`
  - `takeover(server_id: str) -> None`
  - `read_logs(server_id: str, lines: int = 80) -> list[str]`

- [ ] **Step 1: Add failing control tests**

```python
from types import SimpleNamespace
import pytest
from app.mcp_servers import UnitSnapshot, control, read_logs, takeover


def test_control_whitelists_start_and_stop(monkeypatch):
    called = []
    monkeypatch.setattr("app.mcp_servers._run", lambda args, timeout=5: called.append(args) or SimpleNamespace(returncode=0, stdout="", stderr=""))
    control("math-to-manim", "start")
    control("math-to-manim", "stop")
    assert called == [
        ["systemctl", "--user", "start", "math-to-manim-mcp.service"],
        ["systemctl", "--user", "stop", "math-to-manim-mcp.service"],
    ]
    with pytest.raises(ValueError):
        control("math-to-manim", "restart")


def test_takeover_stops_only_transient_unit_then_starts_persistent(monkeypatch):
    calls = []
    monkeypatch.setattr("app.mcp_servers.unit_snapshot", lambda spec: UnitSnapshot("transient", True, "loaded", "active", "running", "1", 0, "0", "", {}))
    monkeypatch.setattr("app.mcp_servers._run", lambda args, timeout=5: calls.append(args) or SimpleNamespace(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr("app.mcp_servers.collect_server", lambda server_id: {"health": {"tone": "ok"}})
    takeover("math-to-manim")
    assert calls == [
        ["systemctl", "--user", "stop", "math-to-manim-mcp.service"],
        ["systemctl", "--user", "reset-failed", "math-to-manim-mcp.service"],
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "start", "math-to-manim-mcp.service"],
    ]


def test_logs_read_only_the_last_requested_lines(monkeypatch):
    monkeypatch.setattr(
        "app.mcp_servers._run",
        lambda args, timeout=5: SimpleNamespace(
            returncode=0, stdout="line one\nline two\n", stderr=""
        ),
    )
    assert read_logs("math-to-manim", lines=2) == ["line one", "line two"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_install.py -q`

Expected: FAIL because the new functions do not exist.

- [ ] **Step 3: Implement control, takeover, and logs**

All functions resolve the catalog ID first and raise `ValueError` for unknown IDs/actions. `control` uses only `systemctl --user <action> <unit>` and raises a concise `RuntimeError` on nonzero exit. `takeover` refuses unless the current unit is transient; it stops that systemd unit, runs `reset-failed` and `daemon-reload` so the persistent definition replaces the transient one, starts the persistent unit, waits briefly for active/running, and fails if the resulting MCP health is not `ok`. `read_logs` runs `journalctl --user -u <unit> -o cat --no-pager -n <lines>` and returns lines. Every control/install/takeover path calls `invalidate(server_id)`.

- [ ] **Step 4: Run focused tests**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_install.py tests/test_mcp_servers.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/app/mcp_servers.py web/tests/test_mcp_install.py
git commit -m "feat(web): control and migrate MCP services"
```

---

### Task 5: FastAPI Routes and Basic MCP Page

**Files:**
- Modify: `web/app/main.py`
- Modify: `web/app/templates/base.html`
- Create: `web/app/templates/mcp.html`
- Create: `web/tests/test_mcp_page.py`

**Interfaces:**
- Consumes: `mcp_servers.get_spec`, `collect_server`, `install_unit`, `control`, `takeover`, `read_logs`.
- Produces:
  - `GET /mcp?server=<server_id>`
  - `GET /api/mcp/state -> {"servers": [collect_server(id), ...]}`
  - `GET /api/mcp/{server_id}/logs -> {"server_id": str, "lines": list[str]}`
  - `POST /mcp/{server_id}/action`
  - `POST /mcp/{server_id}/install`
  - `POST /mcp/{server_id}/takeover`

- [ ] **Step 1: Write failing page and route tests**

```python
from app.mcp_servers import get_spec

PAYLOAD_SPEC = get_spec("math-to-manim")
PAYLOAD = {
    "id": "math-to-manim",
    "name": "Math-To-Manim",
    "description": "Mythos pipeline",
    "installed": True,
    "persistent_installed": True,
    "unit_kind": "persistent",
    "managed": True,
    "active": True,
    "state": "active",
    "sub": "running",
    "pid": "4242",
    "memory": "50.6 MB",
    "restarts": 0,
    "since": "2026-12-09 10:27:55 CST",
    "host": "192.168.171.198",
    "port": 8643,
    "endpoint": "192.168.171.198:8643",
    "port_open": True,
    "process_matches": True,
    "port_owner_matches": True,
    "can_start": False,
    "can_stop": True,
    "can_install": False,
    "can_take_over": False,
    "env": {"configured": True, "missing": []},
    "mcp": {
        "ok": True,
        "server_name": "math_to_manim_mcp",
        "server_version": "1.1.0",
        "protocol_version": "2025-06-18",
        "tools": ["m2m_get_job", "m2m_list_runs"],
        "latency_ms": 12,
        "error": None,
    },
    "health": {"tone": "ok", "label": "运行正常", "note": "7 tools"},
}


def test_mcp_page_requires_login(client):
    response = client.get("/mcp", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_mcp_page_renders_selected_server(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.mcp_servers.get_spec", lambda server_id: PAYLOAD_SPEC)
    monkeypatch.setattr("app.main.mcp_servers.collect_server", lambda server_id: PAYLOAD)
    page = client.get("/mcp?server=math-to-manim")
    assert page.status_code == 200
    assert 'href="/mcp"' in page.text
    assert "Math-To-Manim" in page.text
    assert "192.168.171.198:8643" in page.text
    assert "m2m_get_job" in page.text


def test_action_redirect_preserves_selected_server(client, monkeypatch):
    login(client)
    token = csrf_token(client, "/mcp")
    calls = []
    monkeypatch.setattr("app.main.mcp_servers.control", lambda server_id, action: calls.append((server_id, action)))
    response = client.post(
        "/mcp/math-to-manim/action",
        data={"action": "stop", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/mcp?server=math-to-manim")
    assert calls == [("math-to-manim", "stop")]


def test_mutations_reject_bad_csrf_unknown_action_and_unknown_server(client, monkeypatch):
    login(client)
    token = csrf_token(client, "/mcp")
    calls = []
    monkeypatch.setattr("app.main.mcp_servers.control", lambda *a: calls.append(a))

    bad_csrf = client.post(
        "/mcp/math-to-manim/action",
        data={"action": "stop", "csrf_token": "bad"},
        follow_redirects=False,
    )
    bad_action = client.post(
        "/mcp/math-to-manim/action",
        data={"action": "reboot", "csrf_token": token},
        follow_redirects=False,
    )
    unknown = client.post(
        "/mcp/not-a-server/action",
        data={"action": "stop", "csrf_token": token},
        follow_redirects=False,
    )

    assert bad_csrf.status_code == 303
    assert bad_action.status_code == 303
    assert unknown.status_code == 303
    assert calls == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_page.py -q`

Expected: FAIL because `/mcp` is not defined.

- [ ] **Step 3: Add routes and minimal template**

Add the navigation link between OpenCode and Settings with `active="mcp"`. Build `mcp_context(server_id)` using catalog order, defaulting to `math-to-manim`; an unknown query value redirects to the default with an error. Wrap blocking module calls in `run_in_threadpool`. Validate CSRF before every POST, call the whitelisted module function, invalidate through the module, and redirect to `/mcp?server=<server_id>` with `notice` or `error`. Render a minimal page containing the directory link, status, endpoint, health rows, tools, actions, and a log `<details>` container.

- [ ] **Step 4: Run route and service tests**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_page.py tests/test_opencode_page.py tests/test_apikeys.py tests/test_web.py -q`

Expected: PASS; existing navigation assertions remain intact.

- [ ] **Step 5: Commit**

```bash
git add web/app/main.py web/app/templates/base.html web/app/templates/mcp.html web/tests/test_mcp_page.py
git commit -m "feat(web): add MCP server routes and page"
```

---

### Task 6: Complete MCP Page UI and Lazy Logs

**Files:**
- Modify: `web/app/templates/mcp.html`
- Modify: `web/app/static/app.css`
- Create: `web/app/static/mcp.js`
- Modify: `web/tests/test_mcp_page.py`

**Interfaces:**
- Consumes: the page context and JSON endpoints from Task 5.
- Produces: responsive catalog/detail UI, lazy log loading, and browser refresh behavior.

- [ ] **Step 1: Add failing HTML/static tests**

```python
def test_mcp_page_exposes_health_actions_and_lazy_log_hook(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.mcp_servers.get_spec", lambda server_id: PAYLOAD_SPEC)
    monkeypatch.setattr("app.main.mcp_servers.collect_server", lambda server_id: PAYLOAD)
    page = client.get("/mcp?server=math-to-manim")
    assert 'class="mcp-directory"' in page.text
    assert 'class="mcp-health-step"' in page.text
    assert 'data-mcp-logs-url="/api/mcp/math-to-manim/logs"' in page.text
    assert '<script src="/static/mcp.js' in page.text
    assert "/static/mcp.js" in page.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_page.py -q`

Expected: FAIL on the new selectors/hook.

- [ ] **Step 3: Implement the full UI and `mcp.js`**

Use the approved visual structure: left server directory, right detail with status chip, separate process/port/protocol rows, metrics, tools, operational buttons, and collapsed logs. Add CSS classes prefixed `mcp-` and responsive rules that collapse to one column without hiding navigation. `mcp.js` listens to the log `<details>` first-open event, fetches the data URL with same-origin credentials, renders text with `textContent`, and turns the refresh button into `window.location.reload()`. Do not put secrets or systemd output into inline script.

- [ ] **Step 4: Run the page suite and inspect both widths**

Run: `cd web && .venv/bin/python -m pytest tests/test_mcp_page.py tests/test_web.py -q`

Expected: PASS. Start the console locally, capture `/mcp` at 1280px and 390px, and confirm no horizontal overflow, clipped text, overlapping controls, or console errors.

- [ ] **Step 5: Commit**

```bash
git add web/app/templates/mcp.html web/app/static/app.css web/app/static/mcp.js web/tests/test_mcp_page.py
git commit -m "feat(web): style MCP server management page"
```

---

### Task 7: Documentation and Live Verification

**Files:**
- Modify: `web/README.md`
- Modify: `README.md`
- Modify: `README.zh-CN.md`

**Interfaces:**
- Consumes: completed `/mcp` page and service module.
- Produces: operator documentation and an end-to-end verified deployment.

- [ ] **Step 1: Write failing documentation checks**

Run:

```bash
rg -n "MCP Servers|math-to-manim-mcp.env|math-to-manim-mcp.service" web/README.md README.md README.zh-CN.md
```

Expected: FAIL until all three docs describe the page, persistent unit, env file, and takeover behavior.

- [ ] **Step 2: Update the three READMEs**

Add the `/mcp` route to page/navigation lists, document `math-to-manim-mcp.service`, explain transient-to-persistent takeover, and state that `web/data/math-to-manim-mcp.env` is mode `0600` and never committed. Include a minimal operator recovery sequence for inspecting `systemctl --user status` and journal logs.

- [ ] **Step 3: Run the full automated suite**

Run: `cd web && .venv/bin/python -m pytest -q`

Expected: all tests PASS.

- [ ] **Step 4: Verify the real service from the UI**

Start the console, open `/mcp`, verify the transient service is identified correctly, install the persistent unit, execute the explicit takeover, then verify:

```bash
systemctl --user show math-to-manim-mcp.service -p Id -p UnitFileState -p ActiveState -p SubState -p MainPID
curl -sS -D - -o /tmp/mcp-init.body \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -X POST http://192.168.171.198:8643/mcp \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"verify","version":"1"}}}'
```

Expected: persistent unit active/running, `main_pid` present, HTTP 200, and initialize response names `math_to_manim_mcp`. Use the returned session ID to verify `tools/list` contains 7 tools, then DELETE the session. Do not print `FUGU_API_KEY` or other secret values.

- [ ] **Step 5: Commit**

```bash
git add web/README.md README.md README.zh-CN.md
git commit -m "docs: document MCP server management"
```

---

## Plan Self-Review

- Spec coverage: navigation, catalog/detail UI, transient/persistent status, three-layer health, install, start, stop, takeover, env safety, logs, auth, CSRF, tests, docs, and live validation each have an owning task.
- Interface consistency: `McpServerSpec`, `UnitSnapshot`, `collect_server`, `invalidate`, `install_unit`, `control`, `takeover`, and `read_logs` are introduced before their consumers.
- Review-focus mapping: transient/persistent mapping is Task 1; protocol listener errors and single-flight are Task 2; secret/missing-env handling is Task 3; takeover/port safety is Task 4; invalid IDs/actions/CSRF and selected-server redirects are Task 5.
- Deliberate exclusions: no dynamic catalog editor, no stdio MCP support, no tool invocation UI, and no autostart toggle.
