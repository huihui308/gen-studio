"""DSH upgrade: version compare, npm preflight, and guarded API routes."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from conftest import csrf_token, login
from app import dshupgrade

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
    "token": None,
    "urls": [],
    "lan_ip": None,
    "port": 3080,
}


def fake_npm(tmp_path: Path, name: str = "npm") -> tuple[Path, Path]:
    log = tmp_path / "npm-args.log"
    script = tmp_path / name
    script.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$*" >> {log}\n'
        'case "$*" in\n'
        '  *dist-tags*) echo \'{"latest":"0.2.3","next":"0.2.3"}\' ;;\n'
        '  *--dry-run*) echo "npm warn allow-scripts Run npm install -g --allow-scripts=koffi,node-pty" ;;\n'
        '  *) echo "changed 1 package" ;;\n'
        "esac\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script, log


def write_package(tmp_path: Path, version: str = "0.2.2-rc.5") -> Path:
    path = tmp_path / "package.json"
    path.write_text(json.dumps({"name": dshupgrade.PACKAGE, "version": version}), encoding="utf-8")
    return path


def test_compare_versions_handles_prerelease():
    assert dshupgrade.compare_versions("0.2.2-rc.5", "0.2.2-rc.5") == 0
    assert dshupgrade.compare_versions("0.2.2-rc.6", "0.2.2-rc.5") == 1
    assert dshupgrade.compare_versions("0.2.2", "0.2.2-rc.6") == 1
    assert dshupgrade.compare_versions("0.2.10", "0.2.9") == 1
    assert dshupgrade.compare_versions("0.2.2-rc.5", "0.2.2-rc.10") == -1
    assert dshupgrade.compare_versions("0.2.2-alpha", "0.2.2-beta") == -1


def test_is_version_rejects_command_shapes():
    assert dshupgrade.is_version("0.2.2-rc.5")
    assert dshupgrade.is_version("v0.2.3")
    assert not dshupgrade.is_version("0.2.2; rm -rf /")
    assert not dshupgrade.is_version("--force")
    assert not dshupgrade.is_version("")


def test_check_latest_reads_dist_tags(tmp_path, monkeypatch):
    script, _ = fake_npm(tmp_path)
    monkeypatch.setenv("GEN_STUDIO_NPM", str(script))
    assert dshupgrade.check_latest() == {"latest": "0.2.3", "error": None}


def test_upgrade_runs_preflight_then_allow_scripts(tmp_path, monkeypatch):
    script, log = fake_npm(tmp_path)
    package = write_package(tmp_path)
    monkeypatch.setenv("GEN_STUDIO_NPM", str(script))
    monkeypatch.setenv("GEN_STUDIO_DSH_PACKAGE_JSON", str(package))
    manager = dshupgrade.UpgradeManager()
    manager.start("0.2.3")
    deadline = time.time() + 10
    while manager.snapshot()["running"] and time.time() < deadline:
        time.sleep(0.05)
    state = manager.snapshot()
    assert state["error"] is None
    assert "changed 1 package" in state["log"]
    calls = log.read_text(encoding="utf-8").strip().splitlines()
    assert len(calls) == 2
    assert "--dry-run" in calls[0]
    assert calls[1].endswith("--allow-scripts=koffi,node-pty")
    assert "install -g @deepseek-ai/dsh@0.2.3" in calls[1]


def test_upgrade_rejects_bad_version_and_concurrency(tmp_path, monkeypatch):
    script, _ = fake_npm(tmp_path)
    monkeypatch.setenv("GEN_STUDIO_NPM", str(script))
    manager = dshupgrade.UpgradeManager()
    with pytest.raises(ValueError):
        manager.start("0.2.2; rm -rf /")
    manager.start("0.2.3")
    with pytest.raises(RuntimeError):
        manager.start("0.2.4")


def test_page_shows_upgrade_card(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    monkeypatch.setattr("app.main.dshupgrade.installed_version", lambda: "0.2.2-rc.5")
    page = client.get("/dsh")
    assert page.status_code == 200
    assert "版本升级" in page.text
    assert "升级 DSH" in page.text
    assert "0.2.2-rc.5" in page.text


def test_version_api_requires_login(client):
    assert client.get("/api/dsh/version").status_code == 401
    assert client.get("/api/dsh/upgrade/state").status_code == 401


def test_version_api_reports_update(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshupgrade.installed_version", lambda: "0.2.2-rc.5")
    monkeypatch.setattr("app.main.dshupgrade.check_latest", lambda: {"latest": "0.2.3", "error": None})
    data = client.get("/api/dsh/version").json()
    assert data == {
        "current": "0.2.2-rc.5",
        "latest": "0.2.3",
        "error": None,
        "updateAvailable": True,
    }


def test_upgrade_route_requires_csrf(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    monkeypatch.setattr("app.main.dshupgrade.installed_version", lambda: "0.2.2-rc.5")
    response = client.post("/api/dsh/upgrade", data={"version": "0.2.3"})
    assert response.status_code == 400
    assert "会话校验失败" in response.json()["detail"]


def test_upgrade_route_starts_manager(client, monkeypatch):
    login(client)
    monkeypatch.setattr("app.main.dshweb.collect", lambda lan_ip: dict(PAYLOAD))
    monkeypatch.setattr("app.main.dshupgrade.installed_version", lambda: "0.2.2-rc.5")
    token = csrf_token(client, "/dsh")
    seen = {}

    class FakeManager:
        def start(self, version):
            seen["version"] = version
            return {"running": True, "version": version}

    monkeypatch.setattr("app.main.dshupgrade.manager", FakeManager())
    response = client.post(
        "/api/dsh/upgrade",
        data={"version": "0.2.3", "csrf_token": token},
    )
    assert response.status_code == 200
    assert seen["version"] == "0.2.3"
    assert response.json()["running"] is True
