"""DSH Web page: auth gate, entry URLs, state colour, and action guard."""

from __future__ import annotations

from pathlib import Path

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
        {
            "kind": "lan",
            "label": "局域网 · 192.168.171.198",
            "url": f"https://192.168.171.198:3080/?token={TOKEN}",
        },
        {
            "kind": "tailnet:100.87.176.67",
            "label": "Tailscale · 100.87.176.67",
            "url": f"https://100.87.176.67:3080/?token={TOKEN}",
        },
        {
            "kind": "loopback",
            "label": "本机 · 127.0.0.1",
            "url": f"https://127.0.0.1:3080/?token={TOKEN}",
        },
    ],
    "tailnet": ["100.87.176.67"],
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
    assert f"https://100.87.176.67:3080/?token={TOKEN}" in page.text
    assert "tailscale serve" in page.text
    assert page.headers["cache-control"] == "no-store"


def test_page_omits_the_tailnet_hint_when_no_forward(client, monkeypatch):
    login(client)
    payload = {k: v for k, v in PAYLOAD.items() if k != "tailnet"}
    payload["urls"] = [item for item in PAYLOAD["urls"] if not item["label"].startswith("Tailscale")]
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: payload)
    page = client.get("/dsh")
    assert "100.87.176.67" not in page.text
    assert "tailscale serve" not in page.text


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
    monkeypatch.setattr(dshweb, "_serve_forward", lambda: "192.168.171.198:3080")
    monkeypatch.setattr(dshweb, "_tailnet_ips", lambda: ["100.87.176.67"])
    payload = dshweb.collect("192.168.171.198")
    # dsh binds the LAN address only: probing loopback would lie about both.
    assert probed == [("port", "192.168.171.198"), ("scheme", "192.168.171.198")]
    assert payload["scheme"] == "https"
    assert payload["health"]["tone"] == "ok"
    assert payload["memory"] == "0.4 GB"
    assert payload["tailnet"] == ["100.87.176.67"]
    assert payload["urls"] == [
        {
            "kind": "lan",
            "label": "局域网 · 192.168.171.198",
            "url": f"https://192.168.171.198:3080/?token={TOKEN}",
        },
        {
            "kind": "tailnet:100.87.176.67",
            "label": "Tailscale · 100.87.176.67",
            "url": f"https://100.87.176.67:3080/?token={TOKEN}",
        },
        {
            "kind": "loopback",
            "label": "本机 · 127.0.0.1",
            "url": f"https://127.0.0.1:3080/?token={TOKEN}",
        },
    ]


def test_collect_drops_the_tailnet_entry_when_the_forward_points_elsewhere(monkeypatch):
    monkeypatch.setattr(dshweb, "_show", lambda: {"ActiveState": "active", "SubState": "running"})
    monkeypatch.setattr(dshweb, "_token", lambda: TOKEN)
    monkeypatch.setattr(dshweb, "_port_open", lambda host=None: True)
    monkeypatch.setattr(dshweb, "_scheme", lambda port_open, host=None: "https")
    monkeypatch.setattr(dshweb, "_tailnet_ips", lambda: ["100.87.176.67"])
    # A stale LAN address in the forward would click through to a dead port.
    monkeypatch.setattr(dshweb, "_serve_forward", lambda: "192.168.171.99:3080")
    payload = dshweb.collect("192.168.171.198")
    assert payload["tailnet"] == []
    assert all(not item["label"].startswith("Tailscale") for item in payload["urls"])


def test_tailnet_needs_a_forward_pointing_at_the_bind_address(monkeypatch):
    monkeypatch.setattr(dshweb, "_serve_forward", lambda: "192.168.171.198:3080")
    assert dshweb.tailnet_forward_ok("192.168.171.198") is True
    assert dshweb.tailnet_forward_ok(None) is False
    monkeypatch.setattr(dshweb, "_serve_forward", lambda: None)
    assert dshweb.tailnet_forward_ok("192.168.171.198") is False


def test_parse_global_ipv4_keeps_cgnat_and_skips_headers():
    output = (
        "2: enp61s0f0    inet 192.168.171.198/23 brd 192.168.171.255 scope global dynamic enp61s0f0\\       valid_lft 68888sec\n"
        "53: tailscale0    inet 100.87.176.67/32 scope global tailscale0\\       valid_lft forever\n"
        "44: docker0    inet 172.31.0.1/24 brd 172.31.0.255 scope global docker0\\       valid_lft forever\n"
    )
    assert dshweb.parse_global_ipv4(output) == ["192.168.171.198", "100.87.176.67", "172.31.0.1"]
    assert dshweb.parse_global_ipv4("") == []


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


def test_page_watches_for_the_new_token_right_after_a_restart(client, monkeypatch):
    """A restart returns before dsh prints its token: the page must self-refresh."""
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    page = client.get("/dsh?notice=已重启")
    assert page.status_code == 200
    assert 'data-dsh-watch="1"' in page.text
    assert f'data-dsh-token="{TOKEN}"' in page.text
    assert 'data-dsh-row="lan"' in page.text

    # A steady page has nothing to update, so it does not poll at all.
    assert 'data-dsh-watch="1"' not in client.get("/dsh").text

    # Nor does a page whose port is closed: links are dead until it comes up.
    down = dict(PAYLOAD)
    down["port_open"] = False
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: down)
    assert 'data-dsh-watch="1"' in client.get("/dsh").text


def test_state_endpoint_returns_the_stored_token(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    response = client.get("/api/dsh/state")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    state = response.json()
    assert state["token"] == TOKEN
    assert state["active"] is True
    assert state["port_open"] is True
    assert [item["kind"] for item in state["urls"]] == [
        "lan",
        "tailnet:100.87.176.67",
        "loopback",
    ]


def test_state_endpoint_requires_login(client):
    # API paths answer 401 instead of bouncing to the login form.
    assert client.get("/api/dsh/state", follow_redirects=False).status_code == 401


def test_page_script_rewrites_the_links_from_the_state_endpoint():
    script = Path("app/static/dsh.js").read_text(encoding="utf-8")
    assert '"/api/dsh/state"' in script
    assert "data-dsh-row" in script
    assert "data-copy-url" in script
