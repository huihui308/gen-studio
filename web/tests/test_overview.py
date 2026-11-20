import time

import pytest
from fastapi.testclient import TestClient

from app.manager import Detection
from conftest import FakeProbe, Gpu, login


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


def test_overview_page_renders_dashboard(client):
    login(client)
    page = client.get("/overview")
    assert page.status_code == 200
    assert "<h1>设备总览</h1>" in page.text
    assert "运行中的模型" in page.text
    assert "GPU 平均利用率" in page.text
    assert "内存使用率" in page.text
    assert "磁盘最高占用" in page.text
    assert page.text.count('class="gauge-card"') == 4
    assert page.text.count("data-overview-model=") == 2
    assert "/static/overview.js" in page.text
    assert 'id="overview-root"' in page.text
    assert "NaN" not in page.text
    assert "undefined" not in page.text


def test_overview_partial_is_body_only(client):
    login(client)
    page = client.get("/overview/partial")
    assert page.status_code == 200
    assert "<html" not in page.text
    assert page.text.count("data-overview-model=") == 2


def test_overview_marks_unavailable_gpu(make_app):
    app = make_app(FakeProbe(error="nvidia-smi 测试注入"))
    client = TestClient(app)
    login(client)
    page = client.get("/overview")
    assert page.status_code == 200
    assert "不可用" in page.text


def test_overview_renders_dash_for_partial_gpu_metrics(make_app):
    probe = FakeProbe((
        Gpu(0, "GPU-aaaa", "NVIDIA GeForce RTX 3080 Ti", 12288, 1024, 11264, None, None),
    ))
    app = make_app(probe)
    client = TestClient(app)
    login(client)
    page = client.get("/overview")
    assert page.status_code == 200
    assert "None" not in page.text


def test_overview_keeps_internal_terms_off_the_page(client):
    login(client)
    page = client.get("/overview")
    assert page.status_code == 200
    assert "/proc" not in page.text
    assert "nvidia-smi" not in page.text
