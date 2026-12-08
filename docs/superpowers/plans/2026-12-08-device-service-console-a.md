# Device Service Console A Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Redesign the existing device service console around the approved Plan A Foundra-inspired light dashboard while preserving every current route, form, link, status update, and model-control workflow.

**Architecture:** Keep the Jinja templates and FastAPI routes unchanged. Change only the shared shell markup/CSS and the status-page composition so the existing status payload, partial refresh, model tabs, gauges, tables, logs, and controls continue to render from the same backend data.

**Tech Stack:** FastAPI, Jinja2 templates, existing `web/app/static/app.css`, existing `web/app/static/status.js`, pytest/TestClient.

**Spec:** `web/design-mockups/dashboard-a.html`

## Global Constraints

- Do not remove or rename existing routes, forms, CSRF fields, model controls, status tabs, gauges, tables, logs, or polling behavior.
- Keep the existing `id="status-root"` wrapper and `/status/partial` fragment contract.
- Preserve existing status text and test-visible selectors: `运行状态`, `运行中的模型`, `GPU 平均利用率`, `内存使用率`, `磁盘最高占用`, `设备仪表盘`, `显卡概览`, `磁盘空间`, `data-status-tab=`, `gauge-card`, `status-root`.
- Preserve the existing brand marker `<span class="brand-mark" aria-hidden="true">DC</span>` and links such as `<a class="brand" href="/status"`.
- Keep accessibility: skip link, semantic headings, labeled navigation, keyboard-visible focus, and responsive layouts.
- No external fonts, images, JavaScript dependencies, or CDN assets.

## Review Focus

- Existing top navigation and logout workflow must remain available on every authenticated page. Test: `test_login_with_default_credentials` and `test_logout_requires_csrf_and_clears_session`.
- Status partial refresh must still replace only `#status-root` content without a document shell. Test: `test_status_partial_is_body_only_and_has_dashboard`.
- Model tabs and gauges must retain their selectors and data-driven rendering. Test: `test_status_page_renders_merged_dashboard`.
- Unavailable GPU, disk, and metric states must remain explicit and never render `NaN` or `undefined`. Test: `test_status_marks_unavailable_gpu` and `test_status_renders_dash_for_partial_gpu_metrics`.
- Responsive layout must not hide or disable existing controls at mobile widths. Test: `test_control_page_lists_gpus_without_preselecting` plus manual browser review at 390px.

---

### Task 1: Preserve the shared shell and switch its visual language

**Files:**
- Modify: `web/app/templates/base.html`
- Modify: `web/app/static/app.css`
- Test: `web/tests/test_web.py`

**Interfaces:**
- Consumes: existing authenticated template context (`username`, `active`, `csrf_token`, `notice`, `error`).
- Produces: shared `.topbar`, `.brand`, `.nav`, `.nav-link`, `.userbox`, `.page`, and `.footer` styles consumed by every existing page.

- [ ] **Step 1: Write the failing shell assertions**

Add assertions to `test_business_style_assets_are_served` or a new test in `web/tests/test_web.py` requiring `class="console-shell"`, `aria-label="主导航"`, the existing brand marker, and the Foundra palette token `--device-green`.

- [ ] **Step 2: Run the shell test and confirm it fails**

Run: `cd web && pytest tests/test_web.py::test_business_style_assets_are_served -q`
Expected: FAIL because `console-shell` or `--device-green` is absent.

- [ ] **Step 3: Update `base.html` shell markup**

Wrap the authenticated page in `.console-shell`, move navigation into the shared sidebar/header structure, keep all existing route links and the logout form, and retain `#main`, alerts, footer, and script block.

- [ ] **Step 4: Update `app.css` with the approved light Foundra palette**

Replace the shared shell colors and spacing with `#e8ede9` background, `#145b48` sidebar/hero green, white cards, muted green-gray text, rounded 20–26px surfaces, and responsive shell rules while retaining existing component selectors.

- [ ] **Step 5: Run shell and regression tests**

Run: `cd web && pytest tests/test_web.py -q`
Expected: PASS.

### Task 2: Compose the status page as the Plan A dashboard

**Files:**
- Modify: `web/app/templates/status.html`
- Modify: `web/app/templates/_status_body.html`
- Modify: `web/app/static/app.css`
- Test: `web/tests/test_status_dashboard.py`, `web/tests/test_device_gauges.py`, `web/tests/test_disk.py`

**Interfaces:**
- Consumes: existing `payload.kpi`, `payload.device`, `payload.gpus`, `payload.models`, `payload.generated_at_local`.
- Produces: existing `#status-root` fragment containing the KPI row, device gauges, overview tables, model tabs, and model panels.

- [ ] **Step 1: Add status composition assertions**

Add tests requiring the Plan A headings `设备服务后台`, `设备总览`, `核心服务`, `资源占用`, and `最近活动`, while retaining the existing status assertions.

- [ ] **Step 2: Run the status tests and confirm they fail**

Run: `cd web && pytest tests/test_status_dashboard.py::test_status_page_renders_merged_dashboard -q`
Expected: FAIL on the new heading assertions.

- [ ] **Step 3: Update `status.html` header**

Keep `<h1>运行状态</h1>` and polling metadata, add the Plan A greeting/context labels, and keep `#status-root` unchanged.

- [ ] **Step 4: Update `_status_body.html` layout only**

Keep all existing KPI values, gauges, tables, tabs, model fields, logs, and unavailable states. Group them into Plan A dashboard sections without changing data expressions or IDs.

- [ ] **Step 5: Add status-specific CSS**

Add light dashboard grid, section-card, resource-bar, and responsive styles to `app.css`; do not introduce a second stylesheet.

- [ ] **Step 6: Run all status regression tests**

Run: `cd web && pytest tests/test_status_dashboard.py tests/test_device_gauges.py tests/test_disk.py -q`
Expected: PASS.

### Task 3: Verify every existing feature remains reachable

**Files:**
- Test: `web/tests/test_web.py`, `web/tests/test_apikeys.py`, `web/tests/test_dsh_page.py`, `web/tests/test_opencode_page.py`

**Interfaces:**
- Consumes: shared shell from Task 1 and status composition from Task 2.
- Produces: no runtime changes; verification only.

- [ ] **Step 1: Run the full web test suite**

Run: `cd web && pytest -q`
Expected: PASS with no authentication, navigation, form, polling, or status regressions.

- [ ] **Step 2: Open the live status page in the in-app browser**

Use browser screenshot at desktop and 390px widths; verify sidebar navigation, logout form, KPI cards, gauges, model tabs, tables, logs, and responsive controls are visible.

- [ ] **Step 3: Review the final diff**

Run: `git diff --check && git status --short`
Expected: no whitespace errors; changes limited to approved templates, CSS, tests, and mockup references.
