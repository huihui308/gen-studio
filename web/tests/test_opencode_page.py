"""OpenCode page: authentication, service controls, and upgrade API."""

from __future__ import annotations

from conftest import csrf_token, login

PAYLOAD = {
    "installed": True,
    "active": True,
    "state": "active",
    "sub": "running",
    "enabled": True,
    "pid": "4242",
    "restarts": 0,
    "memory": "0.2 GB",
    "since": "2026-12-08 10:00:00 CST",
    "port": 4096,
    "host": "100.87.176.67",
    "port_open": True,
    "version": "2.4.5",
    "binary": "/home/david/.opencode/bin/opencode",
    "password": "fixed-test-secret",
    "username": "opencode",
    "url": "http://100.87.176.67:4096",
    "workdir": "/mnt/sdb1/agent/david-wiki",
    "health": {
        "tone": "ok",
        "label": "运行中",
        "note": "端口和鉴权 API 均正常",
        "restarts": 0,
    },
}


def patch_page(client, monkeypatch, payload=None):
    monkeypatch.setattr(
        "app.main.opencode_service.collect",
        lambda env_file: dict(payload or PAYLOAD),
    )


def test_page_requires_login(client):
    response = client.get("/opencode", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_state_and_version_apis_require_login(client):
    for path in (
        "/api/opencode/state",
        "/api/opencode/version",
        "/api/opencode/upgrade/state",
    ):
        assert client.get(path).status_code == 401


def test_page_renders_sheet_controls_and_navigation(client, monkeypatch):
    login(client)
    patch_page(client, monkeypatch)
    page = client.get("/opencode")

    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert 'href="/opencode"' in page.text
    assert "OpenCode" in page.text
    assert 'data-opencode-tab="service"' in page.text
    assert 'data-opencode-tab="upgrade"' in page.text
    assert "http://100.87.176.67:4096" in page.text
    assert "/mnt/sdb1/agent/david-wiki" in page.text
    assert 'data-password="fixed-test-secret"' in page.text
    assert 'action="/opencode/password"' in page.text
    assert "保存固定密码" in page.text
    assert "随机重置密码" in page.text
    assert "2.4.5" in page.text
    assert "检查更新" in page.text
    assert "升级并重启" in page.text
    assert '<script src="/static/opencode.js' in page.text


def test_install_enables_starts_and_redirects(client, monkeypatch):
    login(client)
    patch_page(client, monkeypatch)
    token = csrf_token(client, "/opencode")
    calls: list[tuple] = []
    monkeypatch.setattr(
        "app.main.opencode_service.install_unit",
        lambda env_file: calls.append(("install", env_file)),
    )
    monkeypatch.setattr(
        "app.main.opencode_service.set_autostart",
        lambda action: calls.append(("autostart", action)),
    )
    monkeypatch.setattr(
        "app.main.opencode_service.control",
        lambda action: calls.append(("control", action)),
    )

    response = client.post(
        "/opencode/install",
        data={"csrf_token": token},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert [item[0] for item in calls] == ["install", "autostart", "control"]
    assert calls[1][1] == "enable"
    assert calls[2][1] == "start"
    assert "notice=" in response.headers["location"]


def test_service_action_rejects_bad_csrf_and_unknown_action(client, monkeypatch):
    login(client)
    patch_page(client, monkeypatch)
    token = csrf_token(client, "/opencode")
    called: list[str] = []
    monkeypatch.setattr(
        "app.main.opencode_service.control",
        lambda action: called.append(action),
    )

    bad = client.post(
        "/opencode/action",
        data={"action": "restart", "csrf_token": "bad"},
        follow_redirects=False,
    )
    unknown = client.post(
        "/opencode/action",
        data={"action": "reboot", "csrf_token": token},
        follow_redirects=False,
    )

    assert bad.status_code == 303
    assert unknown.status_code == 303
    assert called == []


def test_autostart_and_password_reset_routes(client, monkeypatch):
    login(client)
    patch_page(client, monkeypatch)
    token = csrf_token(client, "/opencode")
    calls: list[tuple] = []
    monkeypatch.setattr(
        "app.main.opencode_service.set_autostart",
        lambda action: calls.append(("autostart", action)),
    )
    monkeypatch.setattr(
        "app.main.opencode_service.reset_password",
        lambda env_file: calls.append(("reset", env_file)),
    )

    autostart = client.post(
        "/opencode/autostart",
        data={"action": "enable", "csrf_token": token},
        follow_redirects=False,
    )
    reset = client.post(
        "/opencode/password/reset",
        data={"csrf_token": token},
        follow_redirects=False,
    )

    assert autostart.status_code == 303
    assert reset.status_code == 303
    assert [item[0] for item in calls] == ["autostart", "reset"]


def test_fixed_password_route_requires_matching_secret(client, monkeypatch):
    login(client)
    patch_page(client, monkeypatch)
    token = csrf_token(client, "/opencode")
    calls: list[tuple] = []
    monkeypatch.setattr(
        "app.main.opencode_service.set_password",
        lambda env_file, password: calls.append((env_file, password)),
    )

    mismatch = client.post(
        "/opencode/password",
        data={
            "password": "fixed-pass-123",
            "confirm_password": "different-pass",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    invalid = client.post(
        "/opencode/password",
        data={
            "password": "short",
            "confirm_password": "short",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    valid = client.post(
        "/opencode/password",
        data={
            "password": "fixed-pass-123",
            "confirm_password": "fixed-pass-123",
            "csrf_token": token,
        },
        follow_redirects=False,
    )

    assert mismatch.status_code == 303
    assert invalid.status_code == 303
    assert valid.status_code == 303
    assert len(calls) == 1
    assert calls[0][1] == "fixed-pass-123"
    assert str(calls[0][0]).endswith("opencode.env")


def test_version_api_reports_update(client, monkeypatch):
    login(client)
    running = dict(PAYLOAD)
    running["version"] = "2.3.2"
    monkeypatch.setattr(
        "app.main.opencode_service.collect", lambda env_file: dict(running)
    )
    monkeypatch.setattr(
        "app.main.opencode_service.check_latest",
        lambda: {"latest": "2.4.5", "error": None},
    )

    data = client.get("/api/opencode/version").json()

    assert data == {
        "current": "2.3.2",
        "latest": "2.4.5",
        "error": None,
        "updateAvailable": True,
    }


def test_upgrade_route_requires_csrf_and_starts_manager(client, monkeypatch):
    login(client)
    patch_page(client, monkeypatch)
    token = csrf_token(client, "/opencode")
    seen: dict = {}

    class FakeManager:
        def start(self, version, env_file):
            seen.update(version=version, env_file=env_file)
            return {"running": True, "version": version}

    monkeypatch.setattr("app.main.opencode_service.upgrade_manager", FakeManager())
    missing = client.post(
        "/api/opencode/upgrade",
        data={"version": "2.4.5"},
    )
    valid = client.post(
        "/api/opencode/upgrade",
        data={"version": "2.4.5", "csrf_token": token},
    )

    assert missing.status_code == 400
    assert valid.status_code == 200
    assert seen["version"] == "2.4.5"
    assert str(seen["env_file"]).endswith("opencode.env")
