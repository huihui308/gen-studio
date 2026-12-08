# 设备控制台外壳与状态页重排设计（对齐 Plan A 参考图）

日期：2026-12-08 · 分支：`develop` · 状态：待评审

## 意图与原因

用户对照 `web/design-mockups/dashboard-a.html`（下称"参考图"）查看当前已上线的
控制台，反馈"当前 web 页面和参考图还是不一样，尤其是左侧的导航栏"。

上一轮（commit `c7c2930` + `a64de60`）只把配色和"顶栏→侧栏"做了迁移，侧栏仍是
224px 的文字列表，页头仍是"标题 + 一大段 lede"，内容区仍是一条竖排单列。参考图的
形态是：74px 图标窄轨、问候式页头、两栏卡片网格、深绿健康卡。

用户已确认的范围：**整页对齐参考图，但保留真实数据**——参考图里没有后端支撑的模块
（负载折线图、待处理事项、通知铃铛、导航红点）不硬造，用现有的等价真实内容顶上。

## 目标

1. 左侧导航改为参考图的 74px 图标窄轨（当前项白底绿图标、底部退出图标）。
2. 状态页页头改为参考图的"眉标 / 大标题 / 红色副标题 + 右侧圆形操作钮与头像"形态。
3. 状态页内容区改为参考图的两栏卡片网格，每个槽位放**真实的**等价内容。
4. 全部既有测试通过，`/status/partial` 契约不变，路由/表单/CSRF/轮询行为不变。

## 非目标（Non-goals）

- 不新增任何历史时序接口，因此不做折线图。
- 不做待办清单、通知中心、导航红点（没有数据源，画上去就是假的）。
- 不改路由、不改表单、不改 CSRF、不改轮询频率、不改 `/status/partial` 的 body-only 契约。
- 不引入外部字体 / 图片 / JS / CDN（CSP 保持严格）。
- 不改任何测试文件。

## 反目标（Anti-goals）

- 不为了"像参考图"而编造指标、计数或时间。
- 不在任何已认证页面上移除导航或退出登录。
- 不破坏 `#status-root` 只被 `status.js` 整体替换这一机制。

---

## 约束：必须原样保留的测试断言

这些是硬约束，实现时逐条对照。

**外壳（`web/tests/test_web.py`）**

| 位置 | 断言 | 对实现的影响 |
|---|---|---|
| `test_business_style_assets_are_served` L667-672 | `href="/static/app.css"`、`class="console-shell"`、`aria-label="主导航"`、`class="console-sidebar"`、`<span class="brand-mark" aria-hidden="true">DC</span>`、CSS 含 `--device-green` | 侧栏 class 名、主导航 aria-label、DC 品牌块必须留 |
| `test_login...` L82-86（对 `/control`） | `模型控制`、`运行状态`、`设置</span>` 必须出现；`href="/mcode" class="nav-link` 必须**不**出现 | 导航链接**必须保留文字 label 元素**，即使视觉上隐藏；`设置</span>` 要求 label 是紧贴文本结束的 `<span>` |
| `test_device_console_branding` L898-901（对 `/control`） | `设备控制台`、`本机 AI 模型运行平台` 出现，`Gen Studio` 不出现，`brand-mark DC` 出现 | 窄轨放不下副标题时，靠页脚 `<span>{{ app_name }} · {{ app_subtitle }}</span>` 兜底即可 |
| `test_apikeys.py` L77 | `'<a href="/apikeys" class="nav-link is-active">'` **完全字面匹配** | **`href` 与 `class` 之间不能插任何属性，`class="…"` 后必须直接跟 `>`** → 不能给 `<a>` 加 `title`/`aria-label`/`data-*` |
| `test_web.py` L84-85 | 同上，导航文字 | 见"窄轨导航标记" |

**状态页（`web/tests/test_status_dashboard.py`、`test_device_gauges.py`、`test_disk.py`、`test_web.py`）**

- `<h1>运行状态</h1>` 字面串（**h1 不能带任何属性**）。
- 文本出现：`设备服务后台`、`设备仪表`、`核心服务`、`资源占用`、`最近活动`、
  `运行中的模型`、`GPU 平均利用率`、`内存使用率`、`磁盘最高占用`、
  `设备仪表盘`、`磁盘空间`、`显卡概览`。
- `page.text.count('class="gauge-card"') == 4`（单卡场景为 2）。
- `page.text.count("data-status-tab=") == 2`，且
  `data-status-tab="minimax-h3"`、`data-status-tab="qwen-image2.0"` 存在。
- `id="status-root"` 存在；`/static/status.js` 存在；`/static/overview.js` 不存在。
- 页面不含 `NaN`、`undefined`；GPU 部分可用时不含 `None`。
- `<a class="brand" href="/status"` 存在；`设备总览` **不**出现。
- `/status/partial` 不含 `<html`，但含 `运行中的模型`、`运行指标`、`设备仪表盘`、`磁盘空间`。
- 退出登录：`POST /logout` 带 `csrf_token` 的表单必须在每个已认证页面存在。

**约定（不是测试，但同样硬）**

- `/status/partial` 返回 `#status-root` 的 innerHTML 片段，`status.js` 整体替换它，
  并保留已展开的 `<details>`、当前选中的模型标签、`<time>` 本地化。
- `status.js` 在初始化时一次性取出 `#poll-state`，因此 **`#poll-state` 必须留在
  `#status-root` 之外**，否则刷新后会写进已脱离文档的节点。
- `/api/status` 直接返回 `collector.collect()`（`main.py:844`），因此
  **给 `status_payload()` 加字段是安全的**，`collector.collect()` 的键集合不能动。

---

## 候选方案

### A. 只改 CSS
把侧栏、页头、卡片换成参考图的颜色和圆角，模板结构不动。
测试零风险，但现有内容是一条竖排单列，做不出参考图的两栏网格和卡片分区——
最多"颜色像"，版式不会像。

### B. 重排模板结构，锁死的字符串/选择器原样保留 ✅（用户已选）
重写 `status.html` 与 `_status_body.html` 的分组，把真实模块塞进参考图的版式；
侧栏换窄轨；页头换问候式。能真正像参考图，测试守得住。
代价：模板改动多，必须小心 `#status-root` / `/status/partial` 契约。

### C. 直接拿 `dashboard-a.html` 的 HTML 当骨架灌数据
像素最像，但 mockup 里没有表格、标签页、日志、仪表盘这些真实模块，
塞进去等于重写一遍 B，还要冒破坏 `#status-root` 契约的风险。不划算。

**结论：B。**

---

## 已定决策

用户拍板：

1. 路线 **B**（重排模板结构）。
2. 页头大标题**保留 `<h1>运行状态</h1>`**（32px 主视觉），`早上好，设备管理员`
   放在它上面一行当引导语；**不改测试**。

我的判断（可纠正）：

3. **窄轨在小屏不隐藏**。参考图 `@media (max-width:680px)` 直接 `.rail{display:none}`，
   那样手机上就没有导航了，违反计划里"响应式不得隐藏既有控件"的约束。
   改为：小屏把轨收窄到 60px、隐藏品牌文字，但始终可见。
4. **去掉通知铃铛**——没有通知后端，放一个不工作的铃铛是假的。
5. **导航不加红点**。红点需要数据，而 `base.html` 的模板上下文只有
   `app_name/app_subtitle/active/username/csrf_token/notice/error`，没有任何服务状态。
   为红点给所有路由加状态透传属于范围外，留作后续可选项。
6. **问候语做成本地时间驱动**（早上好/下午好/晚上好），由 `status_payload()` 提供，
   不是写死的"早上好"。它不是指标，但也没必要在晚上说错。
7. **图标从文字符号换成内联 SVG**（取自 `dashboard-a.html` L113-121 的路径），
   20×20、`fill:none; stroke:currentColor; stroke-width:1.8`。内联 SVG 不违反 CSP。
   （评审已确认：没有任何测试断言旧字形 `⌂ ▦ ✦ ◫ ⌘ ▤ </> ⚙`，可放心替换。）
8. **红色副标题只统计 `danger`**，零态显示绿色的「全部服务正常」。
   （用户拍板，详见 §3。）
9. **状态页左栏始终单列**，右栏放「资源占用 + 最近活动」。
   （用户拍板，详见 §4。）

---

## 设计

### 1. 窄轨导航（`base.html` + `app.css`）

尺寸与配色直接取自 `dashboard-a.html` L26-33。

```
.console-sidebar
  width/min-width: 74px;  padding: 20px 0 18px;  background: var(--device-green)
  flex-direction: column; align-items: center;  position: sticky; top: 0; height: 100vh
  overflow-y: auto（矮屏可滚；浏览器原生 tooltip 不受祖先 overflow 裁剪）
```

- **品牌**：保留 `<a class="brand" href="/status" aria-label="{{ app_name }} 首页">`
  与 `<span class="brand-mark" aria-hidden="true">DC</span>`（测试锁死）。
  `.brand` 改为纵向居中，`.brand-mark` 34×34/radius 12 不变；
  `.brand-name` 10px 居中显示（"设备控制台" 5 字在 74px 内放得下）；
  `.brand-sub` 在轨内 `display:none`（副标题由页脚兜底，品牌测试仍过）。
- **导航标记**（关键：`test_apikeys.py` L77 的字面匹配）：

  ```html
  <a href="/apikeys" class="nav-link{% if active == 'apikeys' %} is-active{% endif %}">
    <span class="nav-icon" aria-hidden="true" title="API Keys"><svg …/></span>
    <span class="nav-label">API Keys</span>
  </a>
  ```

  - `<a>` 上**不加任何属性**，`href` 紧跟 `class`，`class="…"` 后直接 `>`。
  - `.nav-link`：42×42、`border-radius:14px`、`padding:0`、`justify-content:center`、
    颜色 `#d5e8e1`；`.is-active`：`background:#fff; color:var(--device-green)`。
  - `.nav-label`：**视觉隐藏**（`position:absolute; width:1px; height:1px;
    clip-path:inset(50%); white-space:nowrap`），但仍提供可访问名称，
    并满足 `设置</span>` / `运行状态` / `模型控制` 三个断言。
  - 悬停提示用 `.nav-icon` 的原生 `title`（浏览器 tooltip 渲染在独立层，
    不被 `overflow` 裁剪；`aria-hidden` 下 AT 忽略它，可访问名称由 `.nav-label` 提供）。
- **删除 `.nav-sep` 分隔符**（参考图没有；无测试依赖）。
- **保留全部 8 个入口**（运行状态 / 模型控制 / 视频生成 / 图像生成 / API Keys /
  DSH Web / OpenCode / 设置）——计划约束要求每个已认证页面都能到达既有路由。
  参考图把两个生成页合并成一个图标，我们不合并。
- **退出登录移到轨底**：`<form method="post" action="/logout" class="logout-form">`
  保留（含 `csrf_token` 隐藏域），按钮改成 42×42 图标钮，`title="退出登录"`。
  `.userbox` 只包这个表单；用户名移出到页头头像簇。

### 2. 全局操作簇（`base.html`）

```html
<main class="page" id="main">
  {% if notice %}…{% endif %}{% if error %}…{% endif %}
  <div class="console-actions">
    {% block head_actions %}{% endblock %}
    <span class="user-chip">
      <span class="avatar" aria-hidden="true">{{ username[:2] | upper }}</span>
      <span class="user-name">{{ username }}</span>
    </span>
  </div>
  {% block content %}{% endblock %}
</main>
```

- `.page { position: relative }`；`.console-actions { position: absolute;
  top: 34px; right: 32px; display:flex; align-items:center; gap:10px; z-index:5 }`
  —— 与 `.page` 的 `padding: 34px 32px` 对齐，因此在任何视口宽度下都和
  `.page-head` 右上角对齐（不依赖 `.console-content` 的居中）。
- **占位宽度实测约 275–290px**（刷新钮 39 + live dot 7 + `#poll-state` ~110 +
  头像 39 + 用户名 ~40 + 间距 ~40），原稿写的 240px 不够，会和
  `dsh.html` / `mcode.html` / `opencode.html` 里 `white-space:nowrap` 的 `.head-meta`
  在 900–1150px 区间相撞。改为：
  ```css
  :root { --actions-w: 300px }
  .page-head { padding-right: var(--actions-w) }
  @media (max-width: 1150px) { :root { --actions-w: 190px } .user-name { display: none } }
  ```
  300px > 290px 实测值，余量 10px；`.head-meta` 因此右边缘落在 300px 处，
  与簇的左边缘（约 290px）之间留 10px 空隙。
- `admin` → 头像 `AD`，与参考图一致。
- `@media (max-width: 900px)`：`.console-actions` 改为静态右对齐行（排在
  `.page-head` 之上），`.page-head { padding-right: 0 }`。
- 有自己 `.head-meta` 的页面（dsh / mcode / opencode）保留原样，它会落在头像簇左侧。

### 3. 状态页页头（`status.html` + `_status_body.html`）

**`.page-head` 整块移进 `_status_body.html`**，也就是移进 `#status-root`。
原因：眉标语义、"需要关注的服务数"、"最近同步于 X 分钟前"都依赖 `payload`，
只有放进 `#status-root` 才会随 5 秒轮询更新，否则首次加载后就变陈旧。
`/status/partial` 会一并返回它，`<h1>运行状态</h1>` 在整页和片段里都在，
`test_status_partial_is_body_only_and_has_dashboard` 不受影响。

```html
<section class="page-head">
  <div>
    <p class="eyebrow">设备服务后台 · 本机部署</p>
    <p class="greeting">{{ payload.greeting }}</p>
    <h1>运行状态</h1>
    <p class="sub"><b>{{ payload.attention }} 个服务</b>需要关注 · 最近同步于 {{ payload.sync_ago }}</p>
  </div>
</section>
```

- `设备服务后台` 由眉标满足，`设备仪表` 由 `设备仪表盘` 满足（子串关系），
  因此原 `.status-intro` 可以删掉。
- 原 `.lede` 那段长说明删除（无测试断言）。
- 状态页的 `status.html` 内容块只剩：
  `<div id="status-root">{% include "_status_body.html" %}</div>`。

**`status.html` 新增 `head_actions` 块**（在 `#status-root` 之外，静态）：

```html
{% block head_actions %}
  <button class="icon-btn" id="refresh-now" type="button" aria-label="立即刷新">svg</button>
  <span class="live-dot" aria-hidden="true"></span>
  <span class="poll-state" id="poll-state" data-state="idle">等待刷新</span>
{% endblock %}
```

`#poll-state` 必须留在 `#status-root` 之外（见约束）。`status.js` 增加约 6 行：
`document.getElementById("refresh-now")` 上绑 click → 调既有 `refresh()`。

**`status_payload()` 增加三个字段**（`main.py`，只被 `/status` 与 `/status/partial`
使用；`/api/status` 直接调 `collector.collect()`，不受影响）：

| 字段 | 来源 | 说明 |
|---|---|---|
| `greeting` | 服务器本地小时 | `早上好/下午好/晚上好，设备管理员` |
| `attention` | `payload["models"]` 中 `state.tone == "danger"` 的数量 | **只算 danger**，见下 |
| `sync_ago` | `generated_at` 与当前时刻之差 | `刚刚` / `N 分钟前` / `N 小时前` |

**`attention` 的规则（评审发现原稿有事实错误，已修正）**

`main.py` → `status.py:_state_info` 的模型 tone 词表是
`success / warning / danger / neutral`，**没有 `"ok"`**（`"ok"` 属于设备/表盘那套词表）。
原稿写的 `tone != "ok"` 会把**所有**模型都算进去，红色副标题将永远显示 `2 个服务需要关注`。
实际语义：

| tone | 对应状态 | 是否计入 |
|---|---|---|
| `danger` | 进程存活·健康检查失败 / 端口冲突 / 已停止·上次启动失败 | ✅ 计入 |
| `warning` | 启动中 / 启动中（外部进程）/ 运行中（外部进程） | ❌ 每次正常启动都会闪，不算 |
| `neutral` | 已停止 | ❌ 两模型共用一块 GPU（`test_mutex.py`），正常就有一个是停的，算了就是永久假警报 |
| `success` | 运行中 | ❌ |

零态文案（`attention == 0`）：副标题不出现红色数字，改为
`<b>全部服务正常</b> · 最近同步于 {{ sync_ago }}`，`b` 用成功色（绿色）；
`attention > 0` 时才用红色，文案为 `{{ attention }} 个服务需要关注 · 最近同步于 {{ sync_ago }}`。
即 `.sub b` 的颜色由 `attention` 是否为 0 决定（`0 → 绿`，`>0 → 红`）。

`collector.collect()` 的键集合保持不变（`test_collect_includes_device_kpi` 锁死）。

### 4. 状态页内容区映射（`_status_body.html`）

版式取 `dashboard-a.html` L45 的外层两栏：
`grid-template-columns: minmax(0,1fr) 310px; gap:18px`，
`≤1050px` 时塌成单列（与 mockup 的 media query 一致，也正是参考图截图的形态）。

**左栏始终单列**（用户拍板）——不复制 mockup 的 `.left-stack`（`1fr/1.65fr`）与
`.bottom-grid`（`1.5fr/1fr`）内嵌并排。原因：那两个窄槽分别只有约 370px，
而 `磁盘空间` 与 `显卡概览` 都是 6 列宽表（挂载点 `/mnt/sdb1/soft/deploy-models`、
型号 `NVIDIA GeForce RTX 3080 Ti`），装不下。左栏单列后两张表都拿到整宽（约 974px），
一个字都不用滚。

| 参考图槽位 | 放进去的真实内容 | 保留的锁死项 |
|---|---|---|
| 2×2 KPI 卡（右上圆角图标块） | `.kpi-row` 四张：运行中的模型 / GPU 平均利用率 / 内存使用率 / 磁盘最高占用 | 四个 label 文本、值与 sub 的 Jinja 表达式原样 |
| 存储占用大卡 | **磁盘空间**表 | 标题必须仍是 `磁盘空间`（测试锁死），视觉做成参考图的"存储占用"大卡 |
| 服务负载趋势折线图 | **设备仪表盘**（CPU / 内存 / GPU 表盘） | `gauge-card` ×4、标题 `设备仪表盘` |
| 核心服务列表 | 既有核心服务标签页 + 模型面板 | `data-status-tab=` ×2、`status-root`、面板结构与所有字段表/日志不动 |
| 待处理事项（列表） | **显卡概览**表 | 标题 `显卡概览` |
| 深绿「设备健康状态」卡（右栏） | **资源占用**（设备健康 / 模型服务数 / 采样时间） | 标题 `资源占用`；视觉做成 `--device-green` 深绿卡 + 白色按钮 |
| 最近活动（列表，右栏） | 既有最近活动 | 标题与三行内容 |

**左栏顺序**（`磁盘空间` 在前，与 mockup `.left-stack` 及参考图截图一致）：

1. `.kpi-row`（KPI）
2. `磁盘空间`
3. `设备仪表盘`
4. `核心服务`
5. `显卡概览`

**右栏（310px）**：`资源占用`（深绿 hero）+ `最近活动`（列表）。
选这两张是因为参考图右栏是「深绿健康卡 + 待办清单」，而我们的真实内容里
`资源占用` 是统计块、`最近活动` 是列表——结构上正好一一对应，且都不需要横向滚动。

`.kpis` 沿用 mockup：桌面端 `repeat(4,1fr)`，`≤1050px` 变 `repeat(2,1fr)`
（即参考图截图里的 2×2）。

所有 Jinja 数据表达式、`id`、`class`（`gauge-card` / `status-tab` /
`data-model-panel` / `field-table` 等）一律不改，只改外层分组与新增容器 class。

### 5. 其余页面

control / generate / image / apikeys / dsh / opencode / password / mcode
自动继承窄轨与操作簇。它们的 `.page-head`（eyebrow + h1 + lede）结构保持不动——
`test_apikeys.py` L73 锁死了 lede 文本。仅通过 CSS 让 `.lede` 呈现为参考图
`.sub` 的观感（14px、muted 色）。

### 6. 响应式

| 断点 | 行为 |
|---|---|
| >1050px | 状态页两栏 `1fr / 310px`；`.kpis` 为 `repeat(4,1fr)`；左栏内部始终单列 |
| ≤1050px | 状态页单栏（右栏两张卡并排到下一行）；`.kpis` 变 `repeat(2,1fr)`（参考图截图形态） |
| ≤1150px | `--actions-w` 降到 190px，`.user-name` 隐藏（只剩头像），避免与 `.head-meta` 相撞 |
| ≤900px | `.console-actions` 转静态行；`.page-head` 取消右内边距 |
| ≤680px | 窄轨 74px→60px，隐藏 `.brand-name`；`.page` padding 收到 18px；标题缩到 27px。**轨不隐藏** |

验证：`test_control_page_lists_gpus_without_preselecting` + 390px 手动检查，
导航与退出登录在任何宽度都可达。

---

## 涉及文件

| 文件 | 改动 |
|---|---|
| `web/app/templates/base.html` | 窄轨标记、SVG 图标、`.nav-label`、轨底退出、`.console-actions` + `head_actions` 块 |
| `web/app/templates/status.html` | 内容块只剩 `#status-root`；新增 `head_actions` 块 |
| `web/app/templates/_status_body.html` | 页头入内；按上表重排两栏网格 |
| `web/app/static/app.css` | 窄轨、操作簇、状态页网格、响应式；删除 `.nav-sep` 样式 |
| `web/app/static/status.js` | `#refresh-now` 手动刷新（约 6 行） |
| `web/app/main.py` | `status_payload()` 增加 `greeting` / `attention` / `sync_ago` |
| 测试 | **既有断言一条不改**；只允许新增测试函数 |

## 留给实现者的事项

- 逐条核对上面"约束"表里的字面断言，尤其是 `test_apikeys.py` L77 的
  `<a href="/apikeys" class="nav-link is-active">` 与 `test_web.py` L85 的 `设置</span>`。
- `attention` 只统计 `tone == "danger"`（`warning` / `neutral` 都不算），零态副标题
  换成绿色的「全部服务正常」。别把 `"ok"` 当成模型 tone。
- 左栏**不要**引入 `.left-stack` / `.bottom-grid` 内嵌并排；两张 6 列宽表必须拿到整宽。
- `status.js` 的手动刷新只加监听，不改既有轮询节奏与 `#status-root` 替换逻辑。
- 全量 `cd web && .venv/bin/pytest -q` 通过后，用浏览器在 1440px / 1000px / 390px
  三档对照参考图检查侧栏、页头、两栏塌陷与导航可达性；1000px 档应与用户给的
  参考截图逐块对得上。
