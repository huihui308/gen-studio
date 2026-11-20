import time

import pytest
from fastapi.testclient import TestClient

from app.manager import Detection
from conftest import FakeProbe, login


def fake_detection(model_id="qwen-image2.0", *, port_open=True, managed=True,
                   unmanaged=False, marker_match=False):
    return Detection(
        model_id=model_id, managed=managed, pid=4242, pgid=4242,
        cmdline="fake", start_epoch=time.time() - 120, gpu_index=1,
        gpu_source="测试注入", listener_pid=4242, unmanaged=unmanaged,
        marker_match=marker_match, port_open=port_open, log_path=None,
        note=None, unit_name=None,
    )


def test_collect_overview_shape(make_app):
    app = make_app()
    payload = app.state.collector.collect_overview()
    assert set(payload) == {"generated_at", "generated_at_local", "gpus", "device", "models", "kpi"}
    assert set(payload["models"]) == {"minimax-h3", "qwen-image2.0"}
    assert payload["kpi"]["running"] == {"count": 0, "total": 2, "current": None}
    assert payload["device"]["cpu"]["source"] == "/proc/stat"
    assert payload["models"]["minimax-h3"]["access_host"] is None


def test_collect_overview_reports_loading_model(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(app.state.manager, "detect", lambda mid: fake_detection(mid, port_open=False))
    payload = app.state.collector.collect_overview()
    model = payload["models"]["qwen-image2.0"]
    assert model["state"] == {"label": "启动中（本系统）", "tone": "warning"}
    assert payload["kpi"]["running"]["count"] == 0


def test_collect_overview_counts_listening_model(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(
        app.state.manager, "detect",
        lambda mid: fake_detection(mid, port_open=(mid == "qwen-image2.0")),
    )
    payload = app.state.collector.collect_overview()
    assert payload["kpi"]["running"]["count"] == 1
    assert payload["kpi"]["running"]["current"] == "Qwen-Image-2.1-Turbo int8"


def test_collect_overview_skips_health_and_logs(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(app.state.collector, "_probe_health",
                        lambda *a, **k: pytest.fail("总览不得做健康探测"))
    monkeypatch.setattr(app.state.collector, "_read_log",
                        lambda *a, **k: pytest.fail("总览不得读日志"))
    app.state.collector.collect_overview()


def test_collect_overview_uses_three_second_cache(make_app, monkeypatch):
    app = make_app()
    calls = []
    monkeypatch.setattr(app.state.manager, "detect",
                        lambda mid: calls.append(mid) or fake_detection(mid))
    app.state.collector.collect_overview()
    app.state.collector.collect_overview()
    assert len(calls) == 2          # 每个模型各探测一次，第二次命中缓存


def test_collect_overview_cache_expires(make_app, monkeypatch):
    app = make_app()
    calls = []
    monkeypatch.setattr(app.state.manager, "detect",
                        lambda mid: calls.append(mid) or fake_detection(mid))
    monkeypatch.setattr("app.status.OVERVIEW_TTL_S", 0)
    app.state.collector.collect_overview()
    app.state.collector.collect_overview()
    assert len(calls) == 4


def test_overview_requires_login(make_app):
    client = TestClient(make_app())
    response = client.get("/overview", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")
    response = client.get("/overview/partial", follow_redirects=False)
    assert response.status_code == 303


def test_root_redirects_to_overview_when_logged_in(make_app):
    client = TestClient(make_app())
    login(client)
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/overview"


def test_login_defaults_to_overview(client):
    response = client.post(
        "/login",
        data={"username": "admin", "password": "admin", "next_path": ""},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/overview"
