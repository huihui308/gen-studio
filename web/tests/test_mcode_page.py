"""MiniMax Code page: auth gate, project list, directory validation, actions."""

from __future__ import annotations

from conftest import csrf_token, login

from app import mcode

PAYLOAD = {
    "service": {
        "installed": True,
        "active": True,
        "state": "active",
        "sub": "running",
        "enabled": True,
        "pid": "4242",
        "restarts": 0,
        "memory": "0.2 GB",
        "since": "2026-12-04 21:40:00 CST",
        "port": 2233,
        "port_open": True,
        "token": "1d76e770-f508-4504-9453-34108c78b3b8",
        "health": {
            "tone": "ok",
            "label": "运行中",
            "note": "2233 端口监听中，手机端经云端 relay 连接",
            "restarts": 0,
        },
    },
    "projects": [
        {"project_id": 1, "path": "/mnt/sdb1/agent/david-wiki", "sessions": 5,
         "last": "2026-12-04 21:20", "hidden": False},
        {"project_id": 26, "path": "/mnt/sdb1/agent/dsh-sound-picture-desk", "sessions": 1,
         "last": "2026-12-04 21:26", "hidden": False},
    ],
    "jobs": [],
    "mcode_bin": "/home/david/.minimax/packages/app-server-daemon/bin/mcode",
    "db_path": "/home/david/.minimax/v2/sqlite/runtime-state.sqlite",
}


def test_page_requires_login(client):
    response = client.get("/mcode", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_api_requires_login(client):
    response = client.get("/api/mcode/state")
    assert response.status_code == 401


def test_page_lists_projects(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.mcode.collect", lambda: dict(PAYLOAD))
    page = client.get("/mcode")
    assert page.status_code == 200
    assert "/mnt/sdb1/agent/david-wiki" in page.text
    assert "/mnt/sdb1/agent/dsh-sound-picture-desk" in page.text
    assert "MiniMax Code" in page.text
    assert page.headers["cache-control"] == "no-store"


def test_add_rejects_relative_path(client, monkeypatch):
    login(client)
    token = csrf_token(client, "/mcode")
    response = client.post(
        "/mcode/add",
        data={"dir": "agent/foo", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=" in response.headers["location"]


def test_add_rejects_missing_dir(client):
    login(client)
    token = csrf_token(client, "/mcode")
    response = client.post(
        "/mcode/add",
        data={"dir": "/tmp/definitely-not-here-29471", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "%E7%9B%AE%E5%BD%95%E4%B8%8D%E5%AD%98%E5%9C%A8" in response.headers["location"]


def test_add_without_csrf_is_rejected(client, monkeypatch):
    login(client)
    called = []
    monkeypatch.setattr("app.main.mcode.start_add", lambda path: called.append(path))
    response = client.post(
        "/mcode/add", data={"dir": "/tmp", "csrf_token": "bogus"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert called == []


def test_action_whitelist(client):
    login(client)
    token = csrf_token(client, "/mcode")
    # 未在白名单里的动作在 mcode.control 里就抛 ValueError，不会碰 systemctl。
    response = client.post(
        "/mcode/action", data={"action": "reboot", "csrf_token": token}, follow_redirects=False
    )
    assert response.status_code == 303
    assert "error=" in response.headers["location"]


def test_start_add_validates_paths(tmp_path):
    try:
        mcode.start_add("relative/dir")
    except ValueError as exc:
        assert "绝对路径" in str(exc)
    else:  # pragma: no cover - guard against silent acceptance
        raise AssertionError("relative path accepted")

    try:
        mcode.start_add(str(tmp_path / "missing"))
    except ValueError as exc:
        assert "不存在" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("missing dir accepted")
