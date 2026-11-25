"""DSH Web page: auth gate, entry URLs, state colour, and action guard."""

from __future__ import annotations

from conftest import csrf_token, login
from app import dshweb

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
    "scheme": "https",
    "health": {"tone": "ok", "label": "运行中", "note": "3080 端口监听中，入口可用", "restarts": 0},
    "token": TOKEN,
    "urls": [
        {"label": "局域网 · 192.168.171.198", "url": f"https://192.168.171.198:3080/?token={TOKEN}"},
        {"label": "本机 · 127.0.0.1", "url": f"https://127.0.0.1:3080/?token={TOKEN}"},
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
    assert f"https://127.0.0.1:3080/?token={TOKEN}" in page.text
    assert f"https://192.168.171.198:3080/?token={TOKEN}" in page.text
    assert page.headers["cache-control"] == "no-store"


def test_status_chip_carries_the_health_tone(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    page = client.get("/dsh")
    assert 'class="card dsh-hero" data-tone="ok"' in page.text
    assert "运行中" in page.text


def test_actions_sit_above_the_sections(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    text = client.get("/dsh").text
    assert text.index("dsh-actions-title") < text.index("访问地址")
    assert text.index("dsh-actions-title") < text.index("dsh-upgrade-title")


def test_health_tones_follow_systemd_state():
    ok = dshweb.health(True, "running", True, "0")
    assert (ok["tone"], ok["label"], ok["restarts"]) == ("ok", "运行中", 0)
    # Running but deaf, and running after a crash loop, are both amber.
    assert dshweb.health(True, "running", False, "0")["tone"] == "warn"
    assert dshweb.health(True, "running", True, "3")["tone"] == "warn"
    assert dshweb.health(True, "activating", False, "0")["tone"] == "warn"
    assert dshweb.health(True, "deactivating", True, "0")["tone"] == "warn"
    assert dshweb.health(False, "failed", False, "0")["tone"] == "error"
    # A deliberately stopped unit is neutral, not an error.
    assert dshweb.health(False, "dead", False, "0")["tone"] == "idle"


def test_collect_probes_the_scheme_and_builds_https_urls(monkeypatch):
    state = {
        "LoadState": "loaded",
        "ActiveState": "active",
        "SubState": "running",
        "MainPID": "4242",
        "NRestarts": "0",
        "MemoryCurrent": str(int(0.4 * 1024**3)),
        "ActiveEnterTimestamp": "Wed 2026-11-25 11:00:00 CST",
        "FragmentPath": "/home/david/.config/systemd/user/dsh-web.service",
        "UnitFileState": "enabled",
    }
    monkeypatch.setattr(dshweb, "_show", lambda: dict(state))
    monkeypatch.setattr(dshweb, "_token", lambda: TOKEN)
    probed: list[tuple[str, str | None]] = []
    monkeypatch.setattr(dshweb, "_port_open", lambda host=None: probed.append(("port", host)) or True)
    monkeypatch.setattr(dshweb, "_scheme", lambda port_open, host=None: probed.append(("scheme", host)) or "https")
    payload = dshweb.collect("192.168.171.198")
    # dsh binds the LAN address only: probing loopback would lie about both.
    assert probed == [("port", "192.168.171.198"), ("scheme", "192.168.171.198")]
    assert payload["scheme"] == "https"
    assert payload["health"]["tone"] == "ok"
    assert payload["memory"] == "0.4 GB"
    assert payload["urls"] == [
        {"label": "局域网 · 192.168.171.198", "url": f"https://192.168.171.198:3080/?token={TOKEN}"},
        {"label": "本机 · 127.0.0.1", "url": f"https://127.0.0.1:3080/?token={TOKEN}"},
    ]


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
