"""The health-first status page and its collapsed diagnostic sections."""

import time
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

from fastapi.testclient import TestClient

from app import status as status_module
from app.manager import Detection
from conftest import FakeProbe, Gpu, csrf_token, login


class _DetailsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.details = []

    def handle_starttag(self, tag, attrs):
        if tag != "details":
            return
        attributes = dict(attrs)
        detail = {
            "classes": set((attributes.get("class") or "").split()),
            "open": "open" in attributes,
            "text": [],
        }
        self.details.append(detail)
        self.stack.append(detail)

    def handle_endtag(self, tag):
        if tag == "details" and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        for detail in self.stack:
            detail["text"].append(data)


def _details(html):
    parser = _DetailsParser()
    parser.feed(html)
    for detail in parser.details:
        detail["text"] = " ".join(detail["text"])
    return parser.details


def fake_detection(model_id="qwen-image2.0", *, port_open=True, managed=True,
                   unmanaged=False, marker_match=False):
    return Detection(
        model_id=model_id, managed=managed, pid=4242, pgid=4242,
        cmdline="fake", start_epoch=time.time() - 120, gpu_index=1,
        gpu_source="测试注入", listener_pid=4242, unmanaged=unmanaged,
        marker_match=marker_match, port_open=port_open, log_path=None,
        note=None, unit_name=None,
    )


def test_collect_includes_device_kpi(make_app):
    app = make_app()
    payload = app.state.collector.collect()
    assert set(payload) == {"generated_at", "generated_at_local", "gpus", "device", "models", "kpi"}
    assert payload["kpi"]["running"] == {"count": 0, "total": 1, "current": None}
    assert payload["kpi"]["gpu_util"]["available"] is True
    assert payload["kpi"]["memory"]["available"] is True
    assert payload["kpi"]["disk"]["available"] is True
    assert payload["models"]["minimax-h3"]["deployed"] is False
    assert payload["models"]["qwen-image2.0"]["deployed"] is True


def test_collect_kpi_does_not_count_loading_model(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(app.state.manager, "detect", lambda mid: fake_detection(mid, port_open=False))
    monkeypatch.setattr(
        status_module,
        "_http_get_json",
        lambda url, timeout: status_module._HttpResult(
            False, None, None, None, "测试：未监听"
        ),
    )
    payload = app.state.collector.collect()
    assert payload["kpi"]["running"]["count"] == 0
    assert payload["models"]["qwen-image2.0"]["state"]["label"] == "启动中"


def test_collect_kpi_counts_running_model(make_app, monkeypatch):
    app = make_app()
    monkeypatch.setattr(
        app.state.manager,
        "detect",
        lambda mid: fake_detection(mid, port_open=(mid == "qwen-image2.0"), managed=(mid == "qwen-image2.0")),
    )
    payload = app.state.collector.collect()
    assert payload["kpi"]["running"]["count"] == 1
    assert "Qwen-Image-2.1-Turbo" in payload["kpi"]["running"]["current"]


def test_root_redirects_to_status_when_logged_in(make_app):
    client = TestClient(make_app())
    login(client)
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/status"


def test_login_defaults_to_status(client):
    response = client.post(
        "/login",
        data={"username": "admin", "password": "admin", "next_path": ""},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/status"


def test_overview_redirects_to_status(client):
    login(client)
    response = client.get("/overview", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/status"
    partial = client.get("/overview/partial", follow_redirects=False)
    assert partial.status_code == 303
    assert partial.headers["location"] == "/status"


def test_status_page_renders_health_first_dashboard(client):
    login(client)
    page = client.get("/status")
    assert page.status_code == 200
    assert "<h1>运行状态</h1>" in page.text
    assert "设备服务后台" in page.text
    assert "设备运行正常" in page.text
    assert "已部署模型" in page.text
    assert "MiniMax H3" not in page.text
    assert "Qwen-Image-2.1-Turbo" in page.text
    assert "CPU" in page.text
    assert "GPU 0" in page.text
    assert "GPU 1" in page.text
    assert "内存" in page.text
    assert "最近活动" not in page.text
    assert page.text.count("data-status-tab=") == 0
    assert page.text.count("status-model-row") == 1
    assert page.text.count('class="status-gauge-card"') >= 7
    assert "/static/status.js" in page.text
    assert "/static/overview.js" not in page.text
    assert 'id="status-root"' in page.text
    assert "NaN" not in page.text
    assert "undefined" not in page.text


def test_status_partial_is_body_only_and_has_dashboard(client):
    login(client)
    page = client.get("/status/partial")
    assert page.status_code == 200
    assert "<html" not in page.text
    assert "已部署模型" in page.text
    assert "模型详情" in page.text
    assert "资源与诊断" in page.text


def test_status_page_keeps_secondary_details_collapsed(client):
    login(client)
    page = client.get("/status")
    details = _details(page.text)
    model_details = [item for item in details if "status-deployed-model" in item["classes"]]
    resource_details = [item for item in details if "status-resource-details" in item["classes"]]

    assert len(model_details) == 1
    assert len(resource_details) == 1
    assert all(item["open"] is False for item in model_details)
    assert resource_details[0]["open"] is False
    assert all("运行指标" in item["text"] and "最近日志" in item["text"] for item in model_details)
    assert all(label in resource_details[0]["text"] for label in ("磁盘空间", "显卡概览"))


def test_status_marks_unavailable_gpu(make_app):
    app = make_app(FakeProbe(error="nvidia-smi 测试注入"))
    client = TestClient(app)
    login(client)
    page = client.get("/status")
    assert page.status_code == 200
    assert "不可用" in page.text


def test_status_renders_dash_for_partial_gpu_metrics(make_app):
    probe = FakeProbe((
        Gpu(0, "GPU-aaaa", "NVIDIA GeForce RTX 3080 Ti", 12288, 1024, 11264, None, None),
    ))
    app = make_app(probe)
    client = TestClient(app)
    login(client)
    page = client.get("/status")
    assert page.status_code == 200
    assert "None" not in page.text


def test_status_shows_configured_access_host(client):
    login(client)
    token = csrf_token(client, "/control")
    response = client.post(
        "/control/qwen-image2.0/access",
        data={"csrf_token": token, "access_host": "0.0.0.0"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    page = client.get("/status")
    assert "0.0.0.0" in page.text
    assert "下次启动生效" in page.text


def test_nav_has_no_separate_overview_entry(client):
    login(client)
    page = client.get("/status")
    assert '<a class="brand" href="/status"' in page.text
    assert "设备总览" not in page.text


def test_header_fields_counts_only_danger_models():
    from app.main import _header_fields

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    assert _header_fields({"generated_at": now, "models": {}})["attention"] == 0
    payload = {
        "generated_at": now,
        "models": {
            "a": {"state": {"tone": "neutral"}},
            "b": {"state": {"tone": "warning"}},
            "c": {"state": {"tone": "success"}},
            "d": {"state": {"tone": "danger"}},
        },
    }
    assert _header_fields(payload)["attention"] == 1


def test_header_fields_greeting_and_sync_ago():
    from app.main import _header_fields

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    fields = _header_fields({"generated_at": now, "models": {}})
    assert fields["greeting"] in {
        "早上好，设备管理员",
        "下午好，设备管理员",
        "晚上好，设备管理员",
    }
    assert fields["sync_ago"] == "刚刚"

    stale = (datetime.now(timezone.utc) - timedelta(minutes=6, seconds=30)).isoformat(
        timespec="seconds"
    )
    assert _header_fields({"generated_at": stale, "models": {}})["sync_ago"] == "6 分钟前"


def test_status_header_lives_inside_status_root_but_actions_do_not(client):
    login(client)
    text = client.get("/status").text
    assert 'id="poll-state"' in text
    assert 'id="refresh-now"' in text
    root_at = text.index('id="status-root"')
    assert text.index('id="poll-state"') < root_at
    assert text.index('id="refresh-now"') < root_at
    assert text.index("<h1>运行状态</h1>") > root_at
    assert "每 5 秒自动刷新" not in text

    partial = client.get("/status/partial").text
    assert 'id="poll-state"' not in partial
    assert 'id="refresh-now"' not in partial
    assert "<html" not in partial


def test_status_header_renders_health_summary_without_greeting(client):
    login(client)
    page = client.get("/status")
    assert page.status_code == 200
    assert "设备运行正常" in page.text
    assert "个服务需要关注" not in page.text
    assert not any(greeting in page.text for greeting in ("早上好", "下午好", "晚上好"))


def test_status_page_orders_health_before_collapsed_diagnostics(client):
    login(client)
    text = client.get("/status").text

    markers = [
        "status-health-hero",
        "status-gauge-grid",
        "status-deployed-models",
        "status-resource-details",
    ]
    order = [
        text.index(marker)
        for marker in markers
    ]
    assert order == sorted(order)
    assert 'class="status-tabs"' not in text

    partial = client.get("/status/partial")
    assert "<html" not in partial.text
    assert 'id="status-root"' not in partial.text
    assert "资源与诊断" in partial.text and "磁盘空间" in partial.text


def test_header_fields_ignore_undeployed_model_errors():
    from app.main import _header_fields

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload = {
        "generated_at": now,
        "models": {
            "hidden": {"deployed": False, "state": {"tone": "danger"}},
            "visible": {"deployed": True, "state": {"tone": "success"}},
        },
    }
    assert _header_fields(payload)["attention"] == 0
