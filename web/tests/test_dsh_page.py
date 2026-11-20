"""DSH Web page: auth gate, full token URL, and action guard."""

from __future__ import annotations

from conftest import csrf_token, login

TOKEN = "vCM4WptNpY38xc5rKUPpYinwUQaJ0IgR_A1qQBO7pi0"
PAYLOAD = {
    "installed": True,
    "enabled": True,
    "active": True,
    "sub": "running",
    "pid": "4242",
    "restarts": "0",
    "memory": "0.4 GB",
    "since": "Wed 2026-11-19 14:00:00 CST",
    "port_open": True,
    "token": TOKEN,
    "urls": [
        {"label": "局域网 · 192.168.171.198", "url": f"http://192.168.171.198:3080/?token={TOKEN}"},
        {"label": "本机 · 127.0.0.1", "url": f"http://127.0.0.1:3080/?token={TOKEN}"},
    ],
    "lan_ip": "192.168.171.198",
    "port": 3080,
}


def test_page_requires_login(client):
    response = client.get("/dsh", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_page_shows_full_connection_url(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    page = client.get("/dsh")
    assert page.status_code == 200
    assert f"http://127.0.0.1:3080/?token={TOKEN}" in page.text
    assert f"http://192.168.171.198:3080/?token={TOKEN}" in page.text
    assert page.headers["cache-control"] == "no-store"


def test_restart_button_asks_for_confirmation(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    page = client.get("/dsh")
    assert page.status_code == 200
    assert 'data-confirm="确认重启 DSH Web？' in page.text
    script = client.get("/static/dsh.js").text
    assert 'button[data-confirm]' in script


def test_unknown_action_redirects_with_error(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    token = csrf_token(client, "/dsh")
    response = client.post(
        "/dsh/action",
        data={"action": "purge", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "/dsh" in response.headers["location"]
    assert "error=" in response.headers["location"]
