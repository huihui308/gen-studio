# 窄轨侧栏与状态页重排 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把设备控制台的左侧导航改成参考图的 74px 图标窄轨，把状态页改成参考图的问候式页头 + 两栏卡片版式，全部使用现有真实数据。

**Architecture:** 只动模板、CSS 与两个 JS/Python 小函数，不碰路由、表单、CSRF 与 `/status/partial` 的 body-only 契约。侧栏与操作簇改在 `base.html` 一处，所有已认证页面自动继承；状态页的页头移进 `#status-root` 以便随 5 秒轮询刷新，操作簇留在 `#status-root` 之外以免 JS 引用失效。

**Tech Stack:** FastAPI + Jinja2、原生 CSS/JS（无构建步骤）、pytest + TestClient。

**Spec:** `docs/superpowers/specs/2026-12-08-console-shell-redesign-design.md`

## Global Constraints

- 分支 `develop`；`AGENTS.md` 要求先在 develop 开发、测试通过后再合 master。
- **既有测试断言一条都不许改**；允许且要求新增测试函数。
- CSP 严格：不引入外部字体 / 图片 / JS / CDN；图标一律内联 SVG。
- **字面锁死**（原样出现在 HTML 中）：
  - `<span class="brand-mark" aria-hidden="true">DC</span>`、`class="console-sidebar"`、
    `class="console-shell"`、`aria-label="主导航"`、`<a class="brand" href="/status"`
  - `<a href="/apikeys" class="nav-link is-active">` —— `<a>` 上不得有其它属性，
    `href` 与 `class` 之间不得插入任何东西，`class="…"` 后直接跟 `>`
  - `设置</span>`、`运行状态`、`模型控制`、`设备控制台`、`本机 AI 模型运行平台`，
    且 `Gen Studio`、`设备总览`、`href="/mcode" class="nav-link` **不得**出现
  - `<h1>运行状态</h1>`（h1 不得带属性）、`设备服务后台`、`设备仪表`、`设备仪表盘`、
    `核心服务`、`资源占用`、`最近活动`、`磁盘空间`、`显卡概览`、
    `运行中的模型`、`GPU 平均利用率`、`内存使用率`、`磁盘最高占用`
  - `class="gauge-card"` 恰好 4 处、`data-status-tab=` 恰好 2 处、
    `data-status-tab="minimax-h3"`、`data-status-tab="qwen-image2.0"`、`id="status-root"`
- **`/status/partial` 契约**：返回 `#status-root` 的 innerHTML，不含 `<html`；
  `id="poll-state"` 与 `id="refresh-now"` **必须留在 `#status-root` 之外**。
- **`attention` 只统计 `model.state.tone == "danger"`**；`warning` / `neutral` 一律不算。
- **状态页左栏始终单列**，不得引入 `.left-stack` / `.bottom-grid`；两张 6 列宽表必须拿整宽。
- **窄轨任何断点都不得 `display:none`**（参考图在 680px 直接隐藏，这里禁止照抄）。
- `collector.collect()` 的键集合保持
  `{"generated_at", "generated_at_local", "gpus", "device", "models", "kpi"}` 不变。

## Review Focus

以下五条是规范隐含、但没有哪个任务的既有测试覆盖的失败模式，每条都已挂到对应任务的新测试上：

1. **`#poll-state` 被移进 `#status-root`** → 5 秒后 `root.innerHTML` 替换把它冲掉，
   `status.js` 持有的引用变脱离文档的节点，状态标签从此不再更新。
   → Task 4 的测试断言 `#poll-state` 在 HTML 中先于 `#status-root` 出现，且 `/status/partial` 不含它。
2. **`attention` 用错 tone 词表**（把 `"ok"` 当模型 tone，或把 `neutral`/`warning` 算进去）
   → 副标题永久显示红色假警报。
   → Task 1 的测试对四种 tone 逐一断言计数。
3. **`/status/partial` 契约被破坏**（页头整块进了片段、或片段里出现 `<html`）
   → 轮询把整页结构塞进 `#status-root`，产生重复 id 与布局崩坏。
   → Task 5 的测试断言 partial 不含 `<html`、不含 `id="status-root"`、不含 `id="poll-state"`。
4. **窄轨在小屏被隐藏**（照抄 mockup 的 `.rail{display:none}`）
   → 手机上完全没有导航和退出登录。
   → Task 2 的测试断言 CSS 中不存在 `.console-sidebar` 的 `display: none` 规则，
     并在 Task 6 做 390px 浏览器核对。
5. **`.console-actions` 与 `.head-meta` 在 900–1150px 相撞**（原稿预留 240px < 实测 275–290px）
   → dsh / mcode / opencode 三页的右上角文字叠在头像上。
   → Task 3 的测试断言 `--actions-w: 300px` 与 ≤1150px 的 `.user-name{display:none}` 规则存在，
     并在 Task 6 做 1000px 浏览器核对。

---

### Task 1: `status_payload` 头部字段（greeting / attention / sync_ago）

**Files:**
- Modify: `web/app/main.py`（`status_payload` 在 L378-383；新函数加在它上方的模块级）
- Test: `web/tests/test_status_dashboard.py`（文件头部已 `from datetime import ...` 无，需新增 import）

**Interfaces:**
- Consumes: `payload["generated_at"]`（UTC ISO，`status.py:35` 生成，形如 `2026-12-08T04:30:00+00:00`）、`payload["models"][id]["state"]["tone"] ∈ {success, warning, danger, neutral}`
- Produces: `_header_fields(payload: dict) -> dict`，返回 `{"greeting": str, "attention": int, "sync_ago": str}`；`status_payload()` 返回的 dict 在原有 6 键之外多出这三个键。

- [ ] **Step 1: 写失败测试**

在 `web/tests/test_status_dashboard.py` 顶部补 `from datetime import datetime, timedelta, timezone`，
文件末尾追加：

```python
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
        "早上好，设备管理员", "下午好，设备管理员", "晚上好，设备管理员",
    }
    assert fields["sync_ago"] == "刚刚"

    stale = (datetime.now(timezone.utc) - timedelta(minutes=6, seconds=30)).isoformat(
        timespec="seconds"
    )
    assert _header_fields({"generated_at": stale, "models": {}})["sync_ago"] == "6 分钟前"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd web && .venv/bin/pytest tests/test_status_dashboard.py -k header_fields -v`
Expected: FAIL，`ImportError: cannot import name '_header_fields'`

- [ ] **Step 3: 实现 `_header_fields(payload: dict) -> dict`**

在 `web/app/main.py` 中、`status_payload` 定义的正上方加模块级函数：

- `greeting`：`datetime.now().astimezone().hour`，`5 <= h < 12` → `早上好`，`12 <= h < 18` → `下午好`，
  其余 → `晚上好`，再拼 `f"{词}，设备管理员"`。
- `attention`：`sum(1 for m in payload.get("models", {}).values()
  if (m.get("state") or {}).get("tone") == "danger")`。
- `sync_ago`：`datetime.fromisoformat(payload["generated_at"])`（naive 则补 `tzinfo=timezone.utc`）
  与 `datetime.now(timezone.utc)` 的差，负数截为 0；
  `< 60` → `刚刚`，`< 3600` → `f"{秒 // 60} 分钟前"`，`< 86400` → `f"{秒 // 3600} 小时前"`，
  否则 `f"{秒 // 86400} 天前"`。解析失败时 `sync_ago = "刚刚"`、`attention = 0`。

`status_payload` 末尾改为 `payload.update(_header_fields(payload))` 后返回。
**不要**动 `collector.collect()`。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd web && .venv/bin/pytest tests/test_status_dashboard.py -k header_fields -v`
Expected: PASS（2 项）

- [ ] **Step 5: 跑该文件全部测试**

Run: `cd web && .venv/bin/pytest tests/test_status_dashboard.py -v`
Expected: PASS（全文件）

（端到端的"页面上出现问候语与零态文案"断言**不在本任务加**——此时模板还没渲染这些字段，
要等 Task 4 落地 markup 后再加，见 Task 4 Step 1。）

- [ ] **Step 6: Commit**

```bash
cd web && git add app/main.py tests/test_status_dashboard.py
git commit -m "feat: expose greeting, attention and sync age on status payload"
```

---

### Task 2: 74px 图标窄轨侧栏

**Files:**
- Modify: `web/app/templates/base.html:14-41`
- Modify: `web/app/static/app.css:74-85`（`.console-sidebar`）、`:156-278`（`.brand*` / `.nav*` / `.userbox`）
- Test: `web/tests/test_web.py`（新增函数）

**Interfaces:**
- Consumes: `app_name` / `app_subtitle` / `username` / `csrf_token` / `active`（`main.py:render` L256-280 注入）
- Produces: `<span class="nav-label">…</span>`（视觉隐藏但参与可访问名与断言）、
  `.console-sidebar` 74px、`.rail-logout` 轨底退出表单。

- [ ] **Step 1: 写失败测试**

`web/tests/test_web.py` 末尾追加：

```python
def test_sidebar_is_icon_rail_with_hidden_labels(client):
    login(client)
    page = client.get("/control")
    assert 'class="console-sidebar"' in page.text
    for label in ("运行状态", "模型控制", "视频生成", "图像生成",
                  "API Keys", "DSH Web", "OpenCode", "设置"):
        assert f'<span class="nav-label">{label}</span>' in page.text
    assert 'class="nav-sep"' not in page.text
    assert 'action="/logout"' in page.text

    css = client.get("/static/app.css").text
    assert "clip-path: inset(50%)" in css
    assert ".console-sidebar" in css
    # Review Focus #4：窄轨不得在任何断点被隐藏
    assert ".console-sidebar { display: none; }" not in css
    assert ".console-sidebar{display:none}" not in css.replace(" ", "")
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd web && .venv/bin/pytest tests/test_web.py::test_sidebar_is_icon_rail_with_hidden_labels -v`
Expected: FAIL，`AssertionError` 于 `nav-label`

- [ ] **Step 3: 改 `base.html` 侧栏标记**

把 L14-41 的 `<aside class="console-sidebar">…</aside>` 整块替换为：

- `.brand` 结构保留 `brand-mark` 的 `DC` 字面不变，`brand-text` 保留 `brand-name` / `brand-sub` 两个 span。
- 8 条导航的固定形态（**`<a>` 上除 `href`/`class` 外不得有别的属性**）：

```html
<a href="/status" class="nav-link{% if active == 'status' %} is-active{% endif %}"><span class="nav-icon" aria-hidden="true" title="运行状态"><svg viewBox="0 0 24 24"><path d="M4 11.5 12 4l8 7.5v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/></svg></span><span class="nav-label">运行状态</span></a>
```

各条 `title` 与 `nav-label` 文本、`href`、`active` 名依次为：
`/status 运行状态`、`/control 模型控制`、`/generate 视频生成`、`/image 图像生成`、
`/apikeys API Keys`、`/dsh DSH Web`、`/opencode OpenCode`、`/password 设置`。

`<svg viewBox="0 0 24 24">` 内的路径（取自 `dashboard-a.html` L113-119，图像生成自补一个相框图标）：

| 路由 | path |
|---|---|
| `/status` | `<path d="M4 11.5 12 4l8 7.5v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/>` |
| `/control` | `<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 9h8M8 13h5M8 17h3"/>` |
| `/generate` | `<path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7z"/><path d="m18.5 16 .7 2.3 2.3.7-2.3.7-.7 2.3-.7-2.3-2.3-.7 2.3-.7z"/>` |
| `/image` | `<rect x="3" y="5" width="18" height="14" rx="3"/><circle cx="8.5" cy="10" r="1.5"/><path d="m4 17 5-4.5 4 3.5 3-2.5 4 3.5"/>` |
| `/apikeys` | `<circle cx="8" cy="15" r="4"/><path d="m11 12 8-8m-3 3 2 2m-5 1 2 2"/>` |
| `/dsh` | `<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M7 9h10M7 13h6"/>` |
| `/opencode` | `<path d="m8 9-4 3 4 3m8-6 4 3-4 3m-3-9-2 12"/>` |
| `/password` | `<circle cx="12" cy="12" r="3"/><path d="M19 12a7 7 0 0 0-.1-1.2l2-1.5-2-3.4-2.4 1a7 7 0 0 0-2-1.2L14 3h-4l-.5 2.7a7 7 0 0 0-2 1.2l-2.4-1-2 3.4 2 1.5A7 7 0 0 0 5 12c0 .4 0 .8.1 1.2l-2 1.5 2 3.4 2.4-1a7 7 0 0 0 2 1.2L10 21h4l.5-2.7a7 7 0 0 0 2-1.2l2.4 1 2-3.4-2-1.5c.1-.4.1-.8.1-1.2Z"/>` |

- 删除两个 `<span class="nav-sep">`。
- `.userbox` 只保留退出表单，改成轨底图标按钮；用户名移到 Task 3 的操作簇：

```html
<div class="userbox">
  <form method="post" action="/logout" class="logout-form">
    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
    <button class="rail-logout" type="submit" title="退出登录" aria-label="退出登录"><svg viewBox="0 0 24 24"><path d="M10 5H5v14h5m4-4 4-3-4-3m4 3H9"/></svg></button>
  </form>
</div>
```

（`action="/logout"` + `csrf_token` 必须原样保留，退出登录测试锁死。）

- [ ] **Step 4: 改 `app.css` 窄轨样式**

按 mockup `dashboard-a.html` L26-33 的尺寸落地，替换 L74-85、L210-258、L260-278：

```css
.console-sidebar {
  position: sticky; top: 0;
  display: flex; flex-direction: column; align-items: center;
  width: 74px; min-width: 74px; height: 100vh;
  padding: 20px 0 18px;
  overflow-y: auto;
  background: var(--device-green); color: #fff;
}
.brand { flex-direction: column; gap: 8px; margin-bottom: 30px; text-align: center; }
.brand-text { align-items: center; }
.brand-name { font-size: 10px; letter-spacing: 0.04em; text-transform: none; }
.brand-sub { display: none; }
.nav { align-items: center; gap: 14px; margin-top: 0; }
.nav-link { width: 42px; height: 42px; padding: 0; justify-content: center;
            border-radius: 14px; gap: 0; }
.nav-icon { width: auto; }
.nav-icon svg { width: 20px; height: 20px; fill: none;
                stroke: currentColor; stroke-width: 1.8; }
.nav-label { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
             overflow: hidden; clip-path: inset(50%); white-space: nowrap;
             border: 0; }
.userbox { margin-top: auto; padding-top: 0; border-top: 0; align-items: center; }
.rail-logout { display: grid; place-items: center; width: 42px; height: 42px;
               padding: 0; border: 0; border-radius: 14px; background: transparent;
               color: #d5e8e1; cursor: pointer; }
.rail-logout svg { width: 20px; height: 20px; fill: none;
                   stroke: currentColor; stroke-width: 1.8; }
```

同时**删除 `.nav-sep` 规则**（L252-258）。`.nav-link.is-active` 的
`background:#fff;color:var(--device-green)` 已符合参考图，保持不变。
`.console-shell` 需加 `overflow: hidden` 让 sticky 侧栏不溢出圆角外壳。

**不得**出现 `.console-sidebar { display: none }`（Review Focus #4）。

- [ ] **Step 5: 跑测试确认通过**

Run: `cd web && .venv/bin/pytest tests/test_web.py -v`
Expected: PASS（全文件，含既有的 `test_business_style_assets_are_served`、
`test_device_console_branding`、退出登录 CSRF 测试）

- [ ] **Step 6: Commit**

```bash
cd web && git add app/templates/base.html app/static/app.css tests/test_web.py
git commit -m "feat: collapse console sidebar into a 74px icon rail"
```

---

### Task 3: 右上角全局操作簇

**Files:**
- Modify: `web/app/templates/base.html:44-48`（`<main class="page">` 内）
- Modify: `web/app/static/app.css`（`:root` 变量、`.page`、`.page-head`、新增 `.console-actions` / `.avatar` / `.icon-btn`）
- Test: `web/tests/test_web.py`（新增函数）

**Interfaces:**
- Consumes: `username`（`render()` 注入）
- Produces: `{% block head_actions %}{% endblock %}`（子模板可选填，Task 4 会用）、
  CSS 变量 `--actions-w`（Task 4/5 依赖它给 `.page-head` 留位）。

- [ ] **Step 1: 写失败测试**

```python
def test_page_carries_global_action_cluster(client):
    login(client)
    page = client.get("/control")
    assert 'class="console-actions"' in page.text
    assert 'class="avatar"' in page.text
    assert ">AD</span>" in page.text          # username "admin" 的前两字符大写
    assert '<span class="user-name">admin</span>' in page.text

    css = client.get("/static/app.css").text
    assert "--actions-w: 300px" in css        # Review Focus #5：实测簇宽 275-290px
    assert "max-width: 1150px" in css         # 窄桌面收起用户名，避免压到 head-meta
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd web && .venv/bin/pytest tests/test_web.py::test_page_carries_global_action_cluster -v`
Expected: FAIL，`console-actions` 未找到

- [ ] **Step 3: 改 `base.html` 注入操作簇**

在 `<main class="page" id="main">` 内、两个 `{% if %}` 提示之后、`{% block content %}` 之前插入：

```html
<div class="console-actions">
  {% block head_actions %}{% endblock %}
  <span class="user-chip">
    <span class="avatar" aria-hidden="true">{{ username[:2] | upper }}</span>
    <span class="user-name">{{ username }}</span>
  </span>
</div>
```

（`username[:2] | upper` 对 `admin` 产出 `AD`，与参考图一致。）

- [ ] **Step 4: 改 `app.css`**

- `:root` 增加 `--actions-w: 300px;`。
- `.page` 增加 `position: relative;`。
- `.page-head` 的声明改为带 `padding-right: var(--actions-w);`。
- 新增：

```css
.console-actions { position: absolute; top: 34px; right: 32px; z-index: 5;
  display: flex; align-items: center; gap: 10px; }
.user-chip { display: flex; align-items: center; gap: 10px;
  font-size: 13px; font-weight: 600; color: var(--ink); }
.avatar { display: grid; place-items: center; width: 39px; height: 39px;
  border-radius: 50%; background: linear-gradient(145deg, #173f35, #78998d);
  color: #fff; font-size: 12px; font-weight: 700; letter-spacing: .04em; }
.icon-btn { display: grid; place-items: center; width: 39px; height: 39px;
  border: 1px solid var(--line); border-radius: 13px;
  background: rgba(255,255,255,.55); color: var(--ink); cursor: pointer; }
.icon-btn svg { width: 18px; height: 18px; fill: none;
  stroke: currentColor; stroke-width: 1.8; }
```

- 两段媒体查询（Review Focus #5）：

```css
@media (max-width: 1150px) { :root { --actions-w: 190px; } .user-name { display: none; } }
@media (max-width: 900px) {
  .console-actions { position: static; justify-content: flex-end;
                     margin-bottom: 14px; }
  .page-head { padding-right: 0; }
}
```

- [ ] **Step 5: 跑测试确认通过**

Run: `cd web && .venv/bin/pytest tests/test_web.py -v`
Expected: PASS（全文件）

- [ ] **Step 6: Commit**

```bash
cd web && git add app/templates/base.html app/static/app.css tests/test_web.py
git commit -m "feat: add global action cluster with avatar to page header"
```

---

### Task 4: 状态页页头入 `#status-root` + 手动刷新

**Files:**
- Modify: `web/app/templates/status.html`
- Modify: `web/app/templates/_status_body.html:1-14`
- Modify: `web/app/static/status.js`（`refresh()` 定义在 L134-177，初始化在 L200-203）
- Modify: `web/app/static/app.css`（`.greeting` / `.sub`）
- Test: `web/tests/test_status_dashboard.py`（新增函数）

**Interfaces:**
- Consumes: Task 1 的 `payload.greeting` / `payload.attention` / `payload.sync_ago`；
  Task 3 的 `head_actions` 块与 `--actions-w`。
- Produces: `#status-root` 内含 `<section class="page-head">`；`#refresh-now`、`#poll-state`
  在 `#status-root` 之外；`status.js` 暴露手动刷新。

- [ ] **Step 1: 写失败测试**

```python
def test_status_header_lives_inside_status_root_but_actions_do_not(client):
    login(client)
    text = client.get("/status").text
    assert 'id="poll-state"' in text
    assert 'id="refresh-now"' in text
    root_at = text.index('id="status-root"')
    assert text.index('id="poll-state"') < root_at     # Review Focus #1
    assert text.index('id="refresh-now"') < root_at
    assert text.index("<h1>运行状态</h1>") > root_at
    assert "每 5 秒自动刷新" not in text                # 旧 head-meta 已移除

    partial = client.get("/status/partial").text        # Review Focus #3
    assert 'id="poll-state"' not in partial
    assert 'id="refresh-now"' not in partial
    assert "<html" not in partial


def test_status_header_renders_greeting_and_health(client):
    login(client)
    page = client.get("/status")
    assert page.status_code == 200
    assert any(g in page.text for g in ("早上好", "下午好", "晚上好"))
    assert "全部服务正常" in page.text
    assert "个服务需要关注" not in page.text
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd web && .venv/bin/pytest tests/test_status_dashboard.py -k header_lives -v`
Expected: FAIL，`poll-state` 位置断言

- [ ] **Step 3: 改 `status.html`**

内容块只剩 `#status-root`，并新增 `head_actions` 块：

```jinja
{% block head_actions %}
<button class="icon-btn" id="refresh-now" type="button" aria-label="立即刷新"><svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6"/></svg></button>
<span class="live-dot" aria-hidden="true"></span>
<span class="poll-state" id="poll-state" data-state="idle">等待刷新</span>
{% endblock %}
{% block content %}
<div id="status-root">
  {% include "_status_body.html" %}
</div>
{% endblock %}
```

`{% block scripts %}` 不变。

- [ ] **Step 4: 把 `.page-head` 挪进 `_status_body.html` 顶部**

删掉 `_status_body.html` L8-14 的 `.status-intro` 整段，在 `{% set kpi = payload.kpi %}`
之后插入（**`<h1>` 不得带任何属性**）：

```html
<section class="page-head">
  <div>
    <p class="eyebrow">设备服务后台 · 本机部署</p>
    <p class="greeting">{{ payload.greeting }}</p>
    <h1>运行状态</h1>
    <p class="sub">{% if payload.attention %}<b>{{ payload.attention }} 个服务</b>需要关注{% else %}<b class="is-ok">全部服务正常</b>{% endif %} · 最近同步于 {{ payload.sync_ago }}</p>
  </div>
</section>
```

`.status-intro` 删除后 `设备服务后台` 由眉标满足、`设备仪表` 由 `设备仪表盘` 满足。

- [ ] **Step 5: `status.js` 加手动刷新**

在 `refresh()` 定义之后、`schedule()` 之前加，并在文件末尾初始化区调用：

```js
var refreshNow = document.getElementById("refresh-now");
if (refreshNow) {
  refreshNow.addEventListener("click", function () {
    refresh();
    schedule();
  });
}
```

**不得**改动 `refresh()` 内部、5 秒节奏或 `#status-root` 替换逻辑。

- [ ] **Step 6: `app.css` 补页头样式**

`.greeting`（h1 上方一行）与 `.sub`（h1 下方，`b` 默认红）：
`font-size: 15px; font-weight: 600; color: var(--ink); margin: 0 0 6px;`
`.sub { font-size: 14px; color: var(--muted); }`、`.sub b { color: var(--red); }`、
`.sub b.is-ok { color: var(--green-2); }`（零态用绿，Step 4 的 markup 已带 `is-ok`）。

- [ ] **Step 7: 跑测试确认通过**

Run: `cd web && .venv/bin/pytest tests/test_status_dashboard.py tests/test_web.py -v`
Expected: PASS（全文件）

- [ ] **Step 8: Commit**

```bash
cd web && git add app/templates/status.html app/templates/_status_body.html \
  app/static/status.js app/static/app.css tests/test_status_dashboard.py
git commit -m "feat: move status header into the polled root and add manual refresh"
```

---

### Task 5: 状态页两栏重排

**Files:**
- Modify: `web/app/templates/_status_body.html`（整页分组重排）
- Modify: `web/app/static/app.css`（新增 `.status-grid` / `.status-main` / `.status-side` / `.hero-card` / `.kpi-icon`，删除或停用旧的单列堆叠规则）
- Test: `web/tests/test_status_dashboard.py`（新增函数）

**Interfaces:**
- Consumes: Task 4 插好的 `.page-head`（保留在原位，不动）。
- Produces: `.status-grid > .status-main + .status-side` 两栏结构。

- [ ] **Step 1: 写失败测试**

```python
def test_status_page_uses_two_column_layout_with_single_column_left(client):
    login(client)
    text = client.get("/status").text

    # 左栏顺序：KPI → 磁盘空间 → 设备仪表盘 → 核心服务 → 显卡概览
    order = [text.index(s) for s in (
        'class="kpi-row"', "磁盘空间", "设备仪表盘", "核心服务", "显卡概览",
    )]
    assert order == sorted(order)

    # 右栏装资源占用 + 最近活动
    side_at = text.index('class="status-side"')
    assert text.index("资源占用") > side_at
    assert text.index("最近活动") > side_at
    assert 'class="status-main"' in text

    # 宽表拿到整宽：左栏不得退回 mockup 的内嵌并排
    css = client.get("/static/app.css").text
    assert ".left-stack" not in css
    assert ".bottom-grid" not in css
    assert "minmax(0,1fr)310px" in css.replace(" ", "")

    # partial 契约没被重排破坏（Review Focus #3）
    partial = client.get("/status/partial")
    assert "<html" not in partial.text
    assert 'id="status-root"' not in partial.text
    assert "资源占用" in partial.text and "磁盘空间" in partial.text
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd web && .venv/bin/pytest tests/test_status_dashboard.py -k two_column -v`
Expected: FAIL，`status-side` 未找到

- [ ] **Step 3: 重排 `_status_body.html`**

在 Task 4 插入的 `.page-head` 之后，按下列顺序组织（**只动分组与顺序，每个 section 内部的
Jinja 表达式、`id`、`class` 一律原样保留**）：

```html
<div class="status-grid">
  <div class="status-main">
    <div class="kpi-row">…4 张 kpi…</div>
    {% set disk = device.get('disk') or {'available': false, 'note': '设备数据不可用', 'items': []} %}
    <section class="card status-overview">…磁盘空间…</section>
    <section class="card status-section">…设备仪表盘…</section>
    {% set models = payload.models %}
    <section class="status-section">…核心服务…</section>
    <section class="card status-overview">…显卡概览…</section>
  </div>
  <aside class="status-side">
    <section class="status-section hero-card">…资源占用…</section>
    <section class="status-section">…最近活动…</section>
  </aside>
</div>
```

要点：

- `{% set disk %}`（原 L123）与 `{% set models %}`（原 L171）随各自 section 一起上移。
- 原 L1-14 的 `{% set device/cpu/mem/kpi %}` 保持在文件最顶部、`.page-head` 之前。
- `设备仪表盘` 的 `gauge-card` ×4、核心服务的 `data-status-tab=` ×2、
  `磁盘空间` / `显卡概览` 的表格结构与 `field-table` class **原样不动**。
- **左栏不得出现 `.left-stack` 或 `.bottom-grid`**。

- [ ] **Step 4: 给 KPI 加参考图的右上角图标块**

4 张 `.kpi` 各加一个 `<span class="kpi-icon" aria-hidden="true"><svg …/></span>`，
路径取 `dashboard-a.html` L140-143 的四个图标（日历 / 芯片 / 列表 / 任务）。
只加节点，`.kpi-label` / `.kpi-value` / `.kpi-sub` 三个 span 的文本与 Jinja 不动。

- [ ] **Step 5: `app.css` 落地两栏版式**

```css
.status-grid { display: grid; grid-template-columns: minmax(0, 1fr) 310px;
               gap: 18px; align-items: start; }
.status-main { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.status-side { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.kpi-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; }
.hero-card { background: var(--device-green); border: 0; color: #fff;
             box-shadow: 0 18px 38px rgba(20, 91, 72, .2); }
.hero-card .section-title, .hero-card .section-meta { color: #c4ddd4; }
.hero-card .resource-summary-item span { color: #c4ddd4; }
.hero-card .resource-summary-item strong { color: #fff; }
@media (max-width: 1050px) {
  .status-grid { grid-template-columns: 1fr; }
  .status-side { display: grid; grid-template-columns: 1fr 1fr; }
  .kpi-row { grid-template-columns: repeat(2, 1fr); }
}
```

`.status-side` 在 ≤1050px 变两列、`>1050px` 单列堆叠，与参考图一致。
`.hero-card` 需覆盖掉通用 `.status-section` 的白底描边。

- [ ] **Step 6: 跑全量测试**

Run: `cd web && .venv/bin/pytest -q`
Expected: 全绿（既有断言一条不许挂：`gauge-card` ×4、`data-status-tab=` ×2、
`显卡概览`、`磁盘空间`、`NaN`/`undefined`/`None` 检查等）

- [ ] **Step 7: Commit**

```bash
cd web && git add app/templates/_status_body.html app/static/app.css tests/test_status_dashboard.py
git commit -m "feat: regrid status page into reference two-column layout"
```

---

### Task 6: 全量回归与三档浏览器核对

**Files:**
- Modify: 无（只验证；发现问题再回到对应任务修）

**Interfaces:**
- Consumes: Task 1-5 的全部产物。
- Produces: 通过的全量测试 + 三档截图核对结论。

- [ ] **Step 1: 跑全量测试**

Run: `cd web && .venv/bin/pytest -q`
Expected: 全绿

- [ ] **Step 2: 起预览实例**

```bash
cd web && GEN_STUDIO_DATA_DIR=/tmp/opencode/preview-data GEN_STUDIO_PORT=8091 \
  .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8091
```

（生产 8090 的登录密码已被改过，不要用它做核对；预览实例 `admin/admin`。）

- [ ] **Step 3: 1000px 档对照参考图**

浏览器打开 `http://127.0.0.1:8091/status`，视口调到 1000px，逐块核对：
左侧 74px 深绿窄轨（白底高亮当前项、底部退出图标）；
页头眉标 → 问候语 → `运行状态` → 红/绿副标题 → 右上刷新钮与 `AD` 头像；
KPI 2×2 → 磁盘空间 → 设备仪表盘 → 核心服务 → 显卡概览；
右栏深绿「资源占用」+「最近活动」。
确认两张 6 列宽表**没有**横向滚动条。

- [ ] **Step 4: 1440px 档**

视口 1440px：`.status-grid` 应为两栏（右栏 310px），`.kpi-row` 4 列；
`dsh` / `mcode` / `opencode` 三页右上角的 `.head-meta` 与头像**不重叠**
（Review Focus #5）；三页的导航与退出登录都在。

- [ ] **Step 5: 390px 档**

视口 390px：窄轨仍在（收窄到 60px、品牌文字隐藏），8 条导航与退出登录全部可点
（Review Focus #4）；`control` 页的显卡列表与筛选不被截断。

- [ ] **Step 6: 控制台无报错**

检查浏览器 console：无 error、无 CSP 违规（内联 SVG 不应触发）。

- [ ] **Step 7: 收尾**

杀掉 8091 预览实例；确认工作区只剩计划内的改动；按 `AGENTS.md` 保持在 `develop`，
等用户确认后再谈合并 `master`。
