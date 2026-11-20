# 设备控制台改版实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `web/` 从「Gen Studio 生成模型控制台」改为「设备控制台」，新增设备总览首页，并统一为商务风视觉。

**Architecture:** 沿用 FastAPI + Jinja2 服务端渲染。新增 `/overview` 页面与轻量采集路径（`StatusCollector.collect_overview()`，不做健康探测，3 秒 TTL 缓存），模型卡片只读并深链到 `/control`。仪表宏抽到共用模板，状态页与总览页共享。视觉改造通过 `app.css` 的设计令牌与共用组件完成。

**Tech Stack:** Python 3.10+、FastAPI、Jinja2、pytest、原生 CSS/JS（无构建步骤）

**Spec:** `docs/superpowers/specs/2026-11-20-device-console-design.md`

## Global Constraints

- `APP_NAME = "设备控制台"`，`APP_SUBTITLE = "本机 AI 模型运行平台"`；页面不得再出现 `Gen Studio`。
- 不引入外部字体、CDN、前端框架；CSP 保持 `default-src 'self'` 不变。
- 不新增 Python 依赖。
- 所有新增文案为简体中文；`/proc`、`nvidia-smi`、`PID`、`systemd` 等术语只允许出现在状态页的技术说明中，不进总览页首屏。
- 「运行中」= 归属为本系统或外部进程，且 `port_open` 为真；「启动中」= 进程存在但端口未监听。
- `collect_overview()` 不调用 `_probe_health`、不读日志，缓存 TTL 3 秒。
- 数字统一 `font-variant-numeric: tabular-nums`。
- 不修改启停、互斥、systemd 单元、模型访问地址、生成接口、API Key 逻辑。
- 所有页面在 1280px 与 390px 宽度下无横向溢出（导航允许横向滚动）。

## Review Focus

- **会话在 5 秒轮询时过期**：不应把登录页 HTML 注入总览容器，应整页跳转登录。
- **`nvidia-smi` 不可用**：KPI 与仪表显示「不可用」，不得出现 `0`、`NaN`、`undefined`。
- **模型正在加载（端口未开）**：总览与模型控制必须一致显示「启动中」，且不计入运行数。
- **`start()` 持锁或检测变慢**：总览仍能返回（TTL 缓存 + 不等待健康检查），不出现 500。
- **390px 移动端**：显卡表、KPI、模型卡片不得撑破页面。

---

### Task 1: 品牌改名

**Files:**
- Modify: `web/app/config.py:14-15`
- Modify: `web/app/templates/base.html:15-20,48-49`
- Modify: `web/app/templates/login.html:12,22`
- Modify: `web/app/__init__.py:1`
- Modify: `web/serve.sh:2,59`
- Test: `web/tests/test_web.py`

**Interfaces:**
- Produces: `APP_NAME = "设备控制台"`、`APP_SUBTITLE = "本机 AI 模型运行平台"`，后续任务直接引用模板变量 `app_name` / `app_subtitle`。

- [ ] **Step 1: 写失败测试**

在 `web/tests/test_web.py` 末尾追加：

```python
def test_device_console_branding(client):
    login(client)
    page = client.get("/control")
    assert "设备控制台" in page.text
    assert "本机 AI 模型运行平台" in page.text
    assert "Gen Studio" not in page.text
    assert '<span class="brand-mark" aria-hidden="true">DC</span>' in page.text
```

- [ ] **Step 2: 运行确认失败**

Run: `cd web && .venv/bin/python -m pytest tests/test_web.py::test_device_console_branding -q`
Expected: FAIL（页面仍是 Gen Studio / GS）

- [ ] **Step 3: 实现改名**

- `config.py`：`APP_NAME = "设备控制台"`，`APP_SUBTITLE = "本机 AI 模型运行平台"`，同步更新模块 docstring 首行。
- `base.html`：品牌字样 `GS` → `DC`；品牌 `aria-label` 使用 `{{ app_name }} 首页`；页脚第一段改为 `{{ app_name }} · {{ app_subtitle }}`，第二段改为 `本机部署 · 单用户 · 默认仅本机访问，模型访问地址可在「模型控制」按模型切换`。
- `login.html`：`brand-mark` 文本 `GS` → `DC`；`<h1 class="login-headline">` 改为 `这台设备的<br>统一控制台`；`login-copy` 改为 `集中管理本机 AI 模型的启动、停止、生成与运行状态，所有指标取自真实进程与系统接口。`；`login-lede` 改为 `使用管理员账号继续。未登录状态下无法访问设备总览、模型控制与运行状态页面。`
- `app/__init__.py` docstring 改为 `"""Device Console web app (login, device overview, model control, generation)."""`
- `serve.sh` 两处 `Gen Studio` → `设备控制台`。

- [ ] **Step 4: 运行测试**

Run: `cd web && .venv/bin/python -m pytest tests/test_web.py -q`
Expected: PASS（全部）

- [ ] **Step 5: 提交**

```bash
git add web/app/config.py web/app/templates/base.html web/app/templates/login.html web/app/__init__.py web/serve.sh web/tests/test_web.py
git commit -m "refactor(web): rename console to device console"
```

---

### Task 2: 抽出共用仪表宏

**Files:**
- Create: `web/app/templates/_macros.html`
- Modify: `web/app/templates/_status_body.html:1-67`
- Test: `web/tests/test_device_gauges.py`（不改）

**Interfaces:**
- Produces: `_macros.html` 中的 `gauge(title, pct, tone, value, sub, bar_pct=none, bar_tone='ok', warn=none)`，标记结构与现有实现完全一致（含 `gauge-needle`、`gauge-tick`）。

- [ ] **Step 1: 基线测试**

Run: `cd web && .venv/bin/python -m pytest tests/test_device_gauges.py -q`
Expected: PASS（记录基线）

- [ ] **Step 2: 抽取宏**

把 `_status_body.html` 第 1–67 行的两个 `{% macro %}` 原样搬到新文件 `_macros.html`（不写 `{% extends %}`，只放宏定义）。在 `_status_body.html` 顶部改为：

```jinja
{% from "_macros.html" import gauge with context %}
```

删除原宏定义，保留第 69 行起的正文。

- [ ] **Step 3: 验证结构未变**

Run: `cd web && .venv/bin/python -m pytest tests/test_device_gauges.py tests/test_web.py -q`
Expected: PASS，且状态页仍含 4 个 `gauge-card`。

- [ ] **Step 4: 提交**

```bash
git add web/app/templates/_macros.html web/app/templates/_status_body.html
git commit -m "refactor(web): extract shared gauge macro"
```

---

### Task 3: 归属语义统一与总览采集器

**Files:**
- Create: `web/app/overview.py`
- Modify: `web/app/status.py:217-266`（`__init__` 与新增方法）
- Modify: `web/app/main.py:300-330`（`control_context` 状态标签）
- Test: `web/tests/test_overview.py`（新建）
- Test: `web/tests/test_web.py:337`

**Interfaces:**
- Produces:
  - `app/overview.py`：`def ownership_state(detection: Detection, state: ModelState) -> tuple[str, str]`，返回 `(label, tone)`，tone ∈ `{"success","warning","danger","neutral"}`。
  - `StatusCollector.collect_overview(self) -> dict[str, Any]`，返回结构：

```python
{
  "generated_at": str, "generated_at_local": str,
  "gpus": {"available": bool, "error": str | None, "items": [...]},   # 同 collect()
  "device": {"cpu": {...}, "memory": {...}, "disk": {...}},            # 同 collect()
  "models": {
    model_id: {
      "id": str, "name": str, "vendor": str, "summary": str,
      "port": int, "port_open": bool, "pid": int | None,
      "unit_name": str | None, "gpu_index": int | None,
      "started_at": str | None, "uptime_label": str | None,
      "state": {"label": str, "tone": str},
      "access_host": None,          # 由 main.py 填充
    }
  },
  "kpi": {
    "running": {"count": int, "total": 2, "current": str | None},
    "gpu_util": {"available": bool, "percent": float | None},
    "memory": {"available": bool, "percent": float | None,
               "used_gb": float | None, "total_gb": float | None},
    "disk": {"available": bool, "percent": float | None, "mount": str | None},
  },
}
```

- Consumes: `Settings`、`GpuProbe`、`ModelManager`、`CATALOG`、`MODEL_ORDER`、`_human_duration()`。

**归属状态规则（`ownership_state`，总览与控制页共用）：**

| 条件 | label | tone |
|---|---|---|
| `detection.managed and detection.port_open` | `运行中（本系统）` / 有单元时 `运行中（systemd 单元）` | `success` |
| `detection.managed and not detection.port_open` | 有单元时 `启动中（systemd 单元）`，否则 `启动中（本系统）` | `warning` |
| `detection.unmanaged and detection.marker_match and not detection.port_open` | `启动中（外部进程）` | `warning` |
| `detection.unmanaged and detection.marker_match` | `运行中（外部进程）` | `warning` |
| `detection.unmanaged and not detection.marker_match` | `端口冲突` | `danger` |
| `not any(...) and state.last_status == "failed"` | `已停止（上次启动失败）` | `danger` |
| 其余 | `已停止` | `neutral` |

- [ ] **Step 1: 写失败测试**

新建 `web/tests/test_overview.py`：

```python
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
```

- [ ] **Step 2: 运行确认失败**

Run: `cd web && .venv/bin/python -m pytest tests/test_overview.py -q`
Expected: FAIL（`collect_overview` 不存在）

- [ ] **Step 3: 实现 `app/overview.py`**

```python
"""Ownership semantics shared by the control page and the device overview."""
from .manager import Detection, ModelState

def ownership_state(detection: Detection, state: ModelState) -> tuple[str, str]:
    ...
```

按上表实现，纯函数、无副作用。

- [ ] **Step 4: 实现 `StatusCollector.collect_overview()`**

在 `app/status.py` 顶部加 `OVERVIEW_TTL_S = 3.0` 与 `import copy`，在 `__init__` 中初始化 `self._overview_lock = threading.Lock()`、`self._overview_cache: tuple[float, dict] | None = None`。

方法要点：
1. 加锁；若 `time.time() - cached_at < OVERVIEW_TTL_S`，返回 `copy.deepcopy(cached_payload)`。
2. 组装 `gpus`（与 `collect()` 同一段代码，可抽私有 `_gpu_payload(listing)` 复用）、`device`。
3. 每个模型：`manager.detect()`、`manager.state()`、`ownership_state()`；`uptime_label` 用 `_human_duration(time.time() - detection.start_epoch)`；`started_at` 用 `_iso(detection.start_epoch)`。
4. 计算 KPI：
   - `running.count` = `port_open and (managed or (unmanaged and marker_match))` 的模型数；
   - `running.current` = 第一个满足条件模型的 `name`，否则 `None`；
   - `gpu_util.percent` = 可用 GPU 中非 None `utilization_pct` 的均值，`round(..., 1)`；
   - `memory` 取 `device["memory"]` 的 `percent` 与 `used_mb/1024`、`total_mb/1024`；
   - `disk` 取 `device["disk"]["items"]` 中 `available` 项里 `percent` 最大者的 `percent` 与 `mount`。
5. 写缓存并返回深拷贝。

- [ ] **Step 5: 让 `control_context` 复用 `ownership_state`**

把 `main.py` 中现有的标签分支整段替换为：

```python
label, tone = ownership_state(detection, state)
```

删除不再使用的分支；`from .overview import ownership_state`。

- [ ] **Step 6: 更新既有断言**

`web/tests/test_web.py:337` 的 `assert "运行中（本系统）" in ...` 改为：

```python
    assert "启动中（本系统）" in client.get("/control").text
```

（测试脚本不监听端口，进程在但端口未开，属于启动中。）

- [ ] **Step 7: 运行测试**

Run: `cd web && .venv/bin/python -m pytest tests/test_overview.py tests/test_web.py tests/test_device_gauges.py -q`
Expected: PASS

- [ ] **Step 8: 提交**

```bash
git add web/app/overview.py web/app/status.py web/app/main.py web/tests/test_overview.py web/tests/test_web.py
git commit -m "feat(web): add lightweight device overview collector"
```

---

### Task 4: `/overview` 路由、登录落点与导航

**Files:**
- Modify: `web/app/main.py:83-86,392-396,405-411,455-470`
- Modify: `web/app/templates/base.html:15-30`
- Test: `web/tests/test_overview.py`
- Test: `web/tests/test_web.py:52-62`

**Interfaces:**
- Consumes: `collector.collect_overview()`、`model_access_store.get(model_id)`。
- Produces:
  - `GET /overview` → `overview.html`，context `payload`
  - `GET /overview/partial` → `_overview_body.html`，context `payload`
  - `def overview_context(request: Request) -> dict`（闭包内），为每个模型填 `access_host`
  - `_safe_next()` 默认返回 `/overview`

- [ ] **Step 1: 写失败测试**

追加到 `web/tests/test_overview.py`：

```python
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
```

- [ ] **Step 2: 运行确认失败**

Run: `cd web && .venv/bin/python -m pytest tests/test_overview.py -q`
Expected: FAIL（404 / 重定向仍到 /control）

- [ ] **Step 3: 实现路由与落点**

- `_safe_next` 的兜底由 `"/control"` 改为 `"/overview"`；`login_submit` 的 `Form` 默认值同步改为 `"/overview"`。
- 新增闭包：

```python
    def overview_context(request: Request) -> dict:
        payload = collector.collect_overview()
        store = request.app.state.model_access_store
        for model_id, model in payload["models"].items():
            model["access_host"] = store.get(model_id)
        return payload
```

- 在 `/status` 路由之前新增：

```python
    @app.get("/overview", response_class=HTMLResponse)
    async def overview_page(request: Request):
        session = require_user(request)
        return render(request, "overview.html", session=session,
                      active="overview", payload=overview_context(request))

    @app.get("/overview/partial", response_class=HTMLResponse)
    async def overview_partial(request: Request):
        session = require_user(request)
        return render(request, "_overview_body.html", session=session,
                      payload=overview_context(request))
```

- `/` 的已登录分支 `RedirectResponse("/control")` → `RedirectResponse("/overview")`。
- 登录成功/失败后的跳转沿用 `_safe_next`，无需另改。
- `logout` 校验失败仍回 `/control` 可保留。

- [ ] **Step 4: 更新导航与品牌链接（`base.html`）**

品牌 `href` → `/overview`。导航替换为：

```html
<nav class="nav" aria-label="主导航">
  <a href="/overview" class="nav-link{% if active == 'overview' %} is-active{% endif %}">设备总览</a>
  <span class="nav-sep" aria-hidden="true"></span>
  <a href="/control" class="nav-link{% if active == 'control' %} is-active{% endif %}">模型控制</a>
  <a href="/status" class="nav-link{% if active == 'status' %} is-active{% endif %}">运行状态</a>
  <span class="nav-sep" aria-hidden="true"></span>
  <a href="/generate" class="nav-link{% if active == 'generate' %} is-active{% endif %}">视频生成</a>
  <a href="/image" class="nav-link{% if active == 'image' %} is-active{% endif %}">图像生成</a>
  <span class="nav-sep" aria-hidden="true"></span>
  <a href="/apikeys" class="nav-link{% if active == 'apikeys' %} is-active{% endif %}">API Keys</a>
  <a href="/dsh" class="nav-link{% if active == 'dsh' %} is-active{% endif %}">DSH Web</a>
  <a href="/password" class="nav-link{% if active == 'password' %} is-active{% endif %}">密码设置</a>
</nav>
```

- [ ] **Step 5: 更新未登录断言**

`web/tests/test_web.py` 的 `test_unauthenticated_pages_redirect_to_login` 列表加入 `"/overview"`、`"/overview/partial"`，`/` 仍断言 `location == "/login"`。

- [ ] **Step 6: 运行测试**

Run: `cd web && .venv/bin/python -m pytest tests/test_overview.py tests/test_web.py tests/test_apikeys.py -q`
Expected: PASS

- [ ] **Step 7: 提交**

```bash
git add web/app/main.py web/app/templates/base.html web/tests/test_overview.py web/tests/test_web.py
git commit -m "feat(web): serve device overview and land users there"
```

---

### Task 5: 总览页模板与轮询

**Files:**
- Create: `web/app/templates/overview.html`
- Create: `web/app/templates/_overview_body.html`
- Create: `web/app/static/overview.js`
- Test: `web/tests/test_overview.py`

**Interfaces:**
- Consumes: Task 3 payload、Task 2 `gauge` 宏。
- Produces: DOM 契约 —— `#overview-root`、`[data-overview-model]`、`#overview-state`。

- [ ] **Step 1: 写失败测试**

追加到 `web/tests/test_overview.py`：

```python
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
```

- [ ] **Step 2: 运行确认失败**

Run: `cd web && .venv/bin/python -m pytest tests/test_overview.py -q`
Expected: FAIL（模板不存在）

- [ ] **Step 3: 创建 `overview.html`**

```jinja
{% extends "base.html" %}
{% block title %}设备总览{% endblock %}
{% block content %}
<section class="page-head">
  <div>
    <p class="eyebrow">DEVICE CONSOLE</p>
    <h1>设备总览</h1>
    <p class="lede">本机 AI 服务的统一操作界面：模型运行、显卡与存储占用、对外访问入口，一屏掌握。</p>
  </div>
  <div class="head-meta">
    <span class="live-dot" aria-hidden="true"></span>
    <span>每 5 秒自动刷新</span>
    <span class="poll-state" id="overview-state" data-state="idle">等待刷新</span>
  </div>
</section>
<div id="overview-root">
  {% include "_overview_body.html" %}
</div>
{% endblock %}
{% block scripts %}<script src="/static/overview.js" defer></script>{% endblock %}
```

- [ ] **Step 4: 创建 `_overview_body.html`**

结构（类名在 Task 7 统一定义）：

1. `{% from "_macros.html" import gauge with context %}`
2. KPI 条 `<div class="kpi-row">` 四格：`运行中的模型`（`{{ kpi.running.count }} / {{ kpi.running.total }}`，sub 为当前模型名或「空闲」）、`GPU 平均利用率`（不可用显示 `不可用`）、`内存使用率`（sub `已用 x / y GiB`）、`磁盘最高占用`（sub 挂载点）。
3. `<section class="card">` 设备仪表，`gauge-grid` 内 CPU、内存、每个 GPU 一张（复用 `_status_body.html` 中现有的 gauge 调用参数；GPU 不可用时渲染告警行「显卡仪表不可用」而非空表盘）。
4. `<section class="card">` 显卡概览表，列：索引 / 型号 / 显存（已用 / 总量）/ 剩余 / 利用率 / 温度；数字列加 `class="num"`。
5. `<div class="model-grid">` 两张 `<article class="card model-card" data-overview-model="{{ id }}">`：
   - 头部厂商 + 名称 + 状态 pill；
   - 简介；
   - `dl.facts-row`：服务端口（监听中/未监听）、所在显卡、运行时长、访问地址（`access_host:port`）；
   - 底部 `<a class="btn btn-outline" href="/control#model-{{ id }}">管理模型</a>`。
6. 底部一行互斥提示：`MiniMax H3 与 Qwen-Image 只能同时运行一个；启停与显卡选择在模型控制页完成。`

所有 `None` 值渲染为 `—`，不可用渲染为 `不可用`，禁止 Jinja 直接输出 `None`。

- [ ] **Step 5: 创建 `overview.js`**

复制 `status.js` 的轮询骨架并精简（不需要 tab/details 逻辑）：

- `REFRESH_MS = 5000`；`root = document.getElementById("overview-root")`；
- `refresh()`：`fetch("/overview/partial", {credentials:"same-origin", headers:{Accept:"text/html"}, cache:"no-store"})`；
- 若 `response.redirected && /\/login(\?|$)/.test(response.url)`：`window.location.assign("/login?next=%2Foverview")` 并返回；
- 非 2xx → 状态置 `error`，保留旧内容；
- 成功 → `root.innerHTML = html`，状态置 `ok`；
- `document.hidden` 时跳过本轮；`visibilitychange` 回到前台立即刷新。

- [ ] **Step 6: 运行测试**

Run: `cd web && .venv/bin/python -m pytest tests/test_overview.py -q`
Expected: PASS

- [ ] **Step 7: 提交**

```bash
git add web/app/templates/overview.html web/app/templates/_overview_body.html web/app/static/overview.js web/tests/test_overview.py
git commit -m "feat(web): add device overview dashboard"
```

---

### Task 6: 修复轮询时的登录跳转

**Files:**
- Modify: `web/app/static/status.js:136-160`
- Modify: `web/app/static/overview.js`（Task 5 已含，若已实现则跳过）

**Interfaces:**
- 无后端变更；`/status/partial` 与 `/overview/partial` 保持 303。

- [ ] **Step 1: 修改 `status.js`**

把 `fetch` 成功分支的判断改为先检测重定向：

```javascript
      .then(function (response) {
        if (response.redirected && /\/login(\?|$)/.test(response.url)) {
          window.location.assign("/login?next=%2Fstatus");
          throw new Error("unauthenticated");
        }
        if (!response.ok) {
          throw new Error("HTTP " + response.status);
        }
        return response.text();
      })
```

保留原有 `response.status === 401` 分支作为额外兜底。

- [ ] **Step 2: 语法检查**

Run: `node --check web/app/static/status.js && node --check web/app/static/overview.js`
Expected: 无输出、退出码 0。

- [ ] **Step 3: 端到端手测（会话过期）**

1. 启动服务：`cd web && ./serve.sh`（临时端口可用 `GEN_STUDIO_PORT`，按 `serve.sh` 实际变量）。
2. 登录后打开 `/status`，在浏览器开发者工具删除会话 cookie。
3. 等下一轮轮询：页面应整页跳到 `/login?next=%2Fstatus`，不得把登录表单嵌进状态区域。
4. 对 `/overview` 重复一次。

- [ ] **Step 4: 提交**

```bash
git add web/app/static/status.js web/app/static/overview.js
git commit -m "fix(web): redirect to login when partial polling loses session"
```

---

### Task 7: 商务风视觉与响应式

**Files:**
- Modify: `web/app/static/app.css`
- Test: `web/tests/test_web.py::test_business_style_assets_are_served`（不改）

**Interfaces:**
- 新增类：`.nav-sep`、`.kpi-row`、`.kpi`、`.kpi-label`、`.kpi-value`、`.kpi-sub`、`.model-grid`、`.num`。
- 保留既有类名与 DOM 结构，避免影响 JS 与测试。

- [ ] **Step 1: 调整设计令牌**

`:root` 改为：

```css
--bg: #f5f6f8;
--radius: 8px;
--radius-lg: 10px;
--shadow-sm: 0 1px 1px rgba(15, 29, 47, 0.04);
--shadow-md: 0 1px 2px rgba(15, 29, 47, 0.05), 0 8px 20px -16px rgba(15, 29, 47, 0.18);
```

`body` 字号 13.5px；`.page` 最大宽度 1280px、左右 32px；`h1` 22px/600。

- [ ] **Step 2: 顶栏与导航**

- `.topbar-inner` 高度 60px、gap 28px。
- `.brand-mark` 32px、字号 13px；`.brand-name` 14px；`.brand-sub` 10.5px。
- `.nav-link` 13px、内边距 `8px 12px`、圆角 4px。
- `.nav-link.is-active`：`background: transparent; box-shadow: inset 0 -2px 0 var(--gold);`。
- 新增 `.nav-sep { width:1px; height:18px; background:rgba(255,255,255,.16); margin:0 6px; flex:none; }`。

- [ ] **Step 3: 卡片、KPI 与表格**

- `.card`：1px `var(--line)` 边框、`box-shadow: var(--shadow-sm)`、hover 仅改 `border-color`。
- 新增：

```css
.kpi-row { display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:16px; }
.kpi { background:var(--surface); border:1px solid var(--line); border-radius:var(--radius); padding:16px 18px; }
.kpi-label { font-size:11px; letter-spacing:.12em; color:var(--muted); }
.kpi-value { margin-top:6px; font-family:var(--font-mono); font-size:28px; font-weight:600; font-variant-numeric:tabular-nums; }
.kpi-sub { margin-top:4px; font-size:12px; color:var(--muted); }
```

- `.field-table thead th`：11px、`letter-spacing:.08em`、`text-transform:uppercase`、背景 `var(--surface-2)`。
- `.field-table td.num, .field-table th.num { text-align:right; font-family:var(--font-mono); font-variant-numeric:tabular-nums; }`
- 去掉斑马纹（若存在），行 hover 用 `#f6f8fa`。
- `.model-grid { display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:20px; }`

- [ ] **Step 4: 仪表收敛**

- `.gauge-track` 描边 6px、颜色 `var(--line-strong)`。
- `.gauge-tick { opacity:.35; }`，`.gauge-tick--major { opacity:.55; }`。
- `.gauge-needle { stroke-width:2; }`。
- `.gauge-value { font-size:20px; font-weight:600; }`。

- [ ] **Step 5: 响应式**

```css
@media (max-width: 1024px) {
  .kpi-row { grid-template-columns:repeat(2, minmax(0,1fr)); }
  .model-grid { grid-template-columns:1fr; }
}
@media (max-width: 680px) {
  .kpi-row { grid-template-columns:1fr; }
  .page { padding-left:16px; padding-right:16px; }
  .nav { overflow-x:auto; flex-wrap:nowrap; }
  .nav-sep { display:none; }
  .field-table { display:block; overflow-x:auto; }
}
```

- [ ] **Step 6: 跑测试**

Run: `cd web && .venv/bin/python -m pytest -q`
Expected: PASS

- [ ] **Step 7: 视觉验收**

1. `cd web && ./serve.sh`。
2. 用浏览器分别以 1280×800 与 390×844 打开 `/overview`、`/control`、`/status`、`/image`、`/apikeys`、`/dsh`、`/password`。
3. 确认：无横向滚动条（导航除外）；KPI 4/2/1 列变化；仪表数值居中不溢出；顶栏激活项为金色下划线；表格数字右对齐。

- [ ] **Step 8: 提交**

```bash
git add web/app/static/app.css
git commit -m "style(web): business console visual pass"
```

---

### Task 8: 文档同步与全量验证

**Files:**
- Modify: `web/README.md`
- Modify: `README.md`、`README.zh-CN.md`（仅 `web/` 段落与页面清单）
- Test: 全部

- [ ] **Step 1: 更新文档**

- `web/README.md` 标题改为 `# 设备控制台 — 本机 AI 模型运行平台`；功能清单加入「设备总览」，登录落点写 `/overview`；页面列表按新导航顺序排列。
- 根 `README.md` / `README.zh-CN.md`：把 Web 控制台描述改为设备控制台，补充「登录后默认进入设备总览」。

- [ ] **Step 2: 全量测试**

Run: `cd web && .venv/bin/python -m pytest -q`
Expected: 全部 PASS，无 warning 新增。

- [ ] **Step 3: 启动冒烟**

```bash
cd web && ./serve.sh
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:${PORT:-8080}/login
```

Expected: `200`

- [ ] **Step 4: 检查命名残留**

Run: `grep -rn "Gen Studio" --include='*.py' --include='*.html' --include='*.md' --include='*.sh' web || true`
Expected: 无输出（`docs/` 与历史计划除外）。

- [ ] **Step 5: 提交**

```bash
git add web/README.md README.md README.zh-CN.md
git commit -m "docs: describe the device console"
```

---

## Self-Review

- **Spec coverage:** 命名（Task 1）、导航（Task 4）、总览内容（Task 5）、采集与 TTL（Task 3）、视觉规范（Task 7）、验收与响应式（Task 7/8）、`/api/status` 不变（Task 3 未触碰）。
- **类型一致性：** `ownership_state(detection, state) -> tuple[str, str]` 在 Task 3 定义并被 Task 4 的 `control_context` 复用；`collect_overview()` 的 `access_host` 在 Task 4 由 `main.py` 填充，Task 5 模板只读。
- **测试覆盖 Review Focus：** 会话过期（Task 6 手测）、GPU 不可用（Task 5）、加载中（Task 3/5）、检测变慢（Task 3 缓存）、390px（Task 7 手测）。
- **刻意不做：** `/api/status` 不新增字段（现有测试断言精确键集合）；仪表宏标记结构不改（保护 `test_device_gauges.py`）。
