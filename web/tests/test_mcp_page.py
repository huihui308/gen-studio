"""MCP page and API routes."""

from app.mcp_servers import get_spec

from conftest import csrf_token, login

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
    monkeypatch.setattr(
        "app.main.mcp_servers.get_spec", lambda server_id: PAYLOAD_SPEC
    )
    monkeypatch.setattr(
        "app.main.mcp_servers.collect_server", lambda server_id: PAYLOAD
    )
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
    monkeypatch.setattr(
        "app.main.mcp_servers.control",
        lambda server_id, action: calls.append((server_id, action)),
    )
    response = client.post(
        "/mcp/math-to-manim/action",
        data={"action": "stop", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/mcp?server=math-to-manim")
    assert calls == [("math-to-manim", "stop")]


def test_mutations_reject_bad_csrf_unknown_action_and_unknown_server(
    client, monkeypatch
):
    login(client)
    token = csrf_token(client, "/mcp")
    calls = []
    monkeypatch.setattr(
        "app.main.mcp_servers.control", lambda *args: calls.append(args)
    )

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


def test_mcp_state_and_logs_api_require_login(client):
    assert client.get("/api/mcp/state").status_code == 401
    assert client.get("/api/mcp/math-to-manim/logs").status_code == 401


def test_install_and_takeover_routes_preserve_selection(client, monkeypatch):
    login(client)
    token = csrf_token(client, "/mcp")
    calls = []
    monkeypatch.setattr(
        "app.main.mcp_servers.install_unit",
        lambda server_id: calls.append(("install", server_id))
        or {"status": "takeover_required", "notice": "等待接管"},
    )
    monkeypatch.setattr(
        "app.main.mcp_servers.takeover",
        lambda server_id: calls.append(("takeover", server_id)),
    )

    installed = client.post(
        "/mcp/math-to-manim/install",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    taken_over = client.post(
        "/mcp/math-to-manim/takeover",
        data={"csrf_token": token},
        follow_redirects=False,
    )

    assert installed.status_code == 303
    assert taken_over.status_code == 303
    assert installed.headers["location"].startswith("/mcp?server=math-to-manim")
    assert taken_over.headers["location"].startswith("/mcp?server=math-to-manim")
    assert calls == [("install", "math-to-manim"), ("takeover", "math-to-manim")]


def test_mcp_page_exposes_health_actions_and_lazy_log_hook(client, monkeypatch):
    login(client)
    monkeypatch.setattr(
        "app.main.mcp_servers.get_spec", lambda server_id: PAYLOAD_SPEC
    )
    monkeypatch.setattr(
        "app.main.mcp_servers.collect_server", lambda server_id: PAYLOAD
    )
    page = client.get("/mcp?server=math-to-manim")
    assert 'class="mcp-directory"' in page.text
    assert 'class="mcp-health-step"' in page.text
    assert 'data-mcp-logs-url="/api/mcp/math-to-manim/logs"' in page.text
    assert '<script src="/static/mcp.js' in page.text
