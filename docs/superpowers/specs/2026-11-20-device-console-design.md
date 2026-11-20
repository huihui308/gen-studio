# 设备控制台（Device Console）改版设计

- 日期：2026-11-20
- 范围：`web/`（FastAPI + Jinja2，单用户本机控制台）
- 状态：待确认

## 1. 意图与为什么

`web/` 目前叫 **Gen Studio / 生成模型控制台**，首页是「模型控制」：选显卡、启停模型。它实际上已经承担了这台机器的**操作、控制、状态显示**三件事——双 GPU 仪表盘、磁盘、进程、端口、模型健康检查都在，但设备的整体视图藏在第六个导航项「运行状态」里。

目标：把它从「模型控制台」升级为**这台设备的控制台**——打开就能知道机器是否健康、在跑什么、还剩多少资源，再进入具体的模型操作或生成页面。

## 2. 目标 / 非目标

### 目标
- 更名为 **设备控制台**（`APP_NAME`），副标题 **本机 AI 模型运行平台**（`APP_SUBTITLE`）。
- 新增首页 **设备总览 `/overview`**，作为登录后落点和 `/` 的重定向目标。
- 视觉统一为商务风：克制的配色、清晰的层级、更高的信息密度、术语分层。
- 保留全部现有功能与数据口径；不新增推测值。

### 非目标
- 不改后端控制逻辑（启停、互斥、systemd 单元、访问地址）。
- 不改生成页（H3 / Qwen）的表单与 API。
- 不引入前端框架、构建步骤、外部字体或 CDN（CSP 必须保持 `'self'`）。
- 不改仓库名 `gen-studio`、目录名、Python 包名、环境变量前缀 `GEN_STUDIO_*`、cookie 名。
- 不做多用户、权限模型、暗色主题。

### 反目标（做了就算失败）
- 首页需要数秒才能打开（不能把健康探测放到 landing page 的关键路径上）。
- 同一个操作出现两套表单/两处实现（总览页只读 + 深链）。
- 为了「商务」牺牲可读性：更小字号、更低对比、装饰性图表。
- 测不出数时用假数据填充。

## 3. 约束

- 服务端渲染，无前端框架；JS 仅做轮询与交互增强（现有 `status.js` 模式）。
- 严格 CSP：`script-src 'self'; style-src 'self'` —— 所有样式在 `app.css`，无内联 style/script。
- 现有测试覆盖登录、CSRF、互斥、状态采集；改名与首页落点会导致少量断言需要同步更新。
- 本机为 2 × RTX 3080 Ti 12 GB，移动端不是主要场景，但布局需在 768px 以下可用。

## 4. 方案

### 方案 A：只换皮（未采用）
改名 + 调 CSS，首页仍是模型控制。
优点：改动最小。缺点：不满足「设备控制台」的定位——设备状态仍是二级页面，用户打开首页看不到机器健康度。

### 方案 B：设备为中心（采用）
新增「设备总览」作为首页，模型控制降为二级页；统一视觉语言。
优点：与定位一致，首屏回答「这台机器现在怎么样」；设备数据已有采集器，可直接复用。
代价：新增 1 个页面 + 1 个轻量采集路径 + 约 400 行 CSS 调整，测试需同步。

### 方案 C：重做导航为侧边栏 + 多级菜单
优点：更像企业后台。缺点：页面只有 8 个，侧边栏会挤压横向空间，且改动面最大，收益不成比例。不采用。

## 5. 设计

### 5.1 命名与文案

| 位置 | 现值 | 新值 |
|---|---|---|
| `APP_NAME` | Gen Studio | **设备控制台** |
| `APP_SUBTITLE` | 生成模型控制台 | **本机 AI 模型运行平台** |
| `<title>` | `页面 · Gen Studio` | `页面 · 设备控制台` |
| 品牌字样 | `GS` | `DC`（Device Console） |
| favicon | 现有占位 | 沿用（不改图形） |
| `web/serve.sh` 启动提示 | Gen Studio 控制台 | 设备控制台 |
| `web/README.md` 标题 | Gen Studio — 本机生成模型 Web 控制台 | 设备控制台 — 本机 AI 模型运行平台 |
| `app/__init__.py` docstring | Gen Studio web console | Device Console web console |

登录页标题同步使用 `APP_NAME`，不另写死。

### 5.2 导航与信息架构

登录后默认落点：`/overview`。

主导航（从左到右，用细分隔线分成三组）：

```
[设备总览] │ [模型控制] [运行状态] │ [视频生成] [图像生成] │ [API Keys] [DSH Web] [密码设置]
```

- 设备总览 `/overview`（新）
- 模型控制 `/control`
- 运行状态 `/status`
- 视频生成 `/generate`
- 图像生成 `/image`
- API Keys `/apikeys`
- DSH Web `/dsh`
- 密码设置 `/password`

`/`：已登录 → `/overview`；未登录 → `/login`（保持现状）。

页面标题保持「中文功能名 + 一句英文眉标（eyebrow）」，但眉标改为简短中文分类，不再使用「运行编排」这类内部术语。

### 5.3 设备总览页内容

自上而下：

1. **页头**：眉标「DEVICE CONSOLE」/ `设备总览` / 一句说明；右侧实时状态（绿点 + 「每 5 秒刷新」+ 同步状态）。
2. **KPI 条**（4 格，白底细边框）：
   - 运行中的模型：`n / 2`，附当前模型名。口径：n = 归属为本系统或外部进程、且端口已监听的模型数；「启动中」（进程在、端口未监听）不计入 n，在卡片上以「启动中」展示。分母 2 表示本机两个模型槽位（受互斥约束，n 最大为 1）。
   - GPU 平均利用率：`xx%`（不可用时显示「不可用」）
   - 内存使用率：`xx%`，附已用/总量
   - 最高磁盘使用率：`xx%`，附挂载点
3. **设备仪表**：CPU / 内存 / GPU 0 / GPU 1 四个仪表（复用现有 `gauge` 宏，视觉重做见 5.5）。
4. **显卡表**：索引、型号、显存已用/总量、剩余、利用率、温度（复用现有字段，右对齐数字）。
5. **模型卡片**（两列）：每个模型显示状态 pill、厂商、简介、端口与监听状态、所在 GPU、运行时长、当前访问地址；底部一个主按钮「管理」→ `/control#model-<id>`。**总览页不放置启动/停止表单**，避免与模型控制页逻辑分叉。
6. **页脚提示**：互斥约束一行（H3 与 Qwen 只能同时运行一个）。

不可用数据处理：与 `/status` 一致——显示「不可用」+ 原因，不填充 0 或推测值。

### 5.4 数据与接口

- 新增 `StatusCollector.collect_overview()`：
  - 复用 GPU 探测、CPU 后台采样、内存、磁盘；
  - 模型状态来自 `manager.detect()` / `manager.state()` 与访问地址配置，沿用 `/control` 的归属语义（运行中（本系统）/ 运行中（外部进程）/ 启动中 / 端口冲突 / 已停止）；
  - **不做 HTTP 健康探测、不读日志**（这是与 `/status` 的成本分界）；
  - `detect()` 本身会跑 `ss`/`systemctl`/`/proc` 扫描，因此**不承诺「无子进程」**；改为在采集器内加 **3 秒 TTL 缓存**，避免 5 秒轮询与页面切换重复付出成本。**修订（2026-11-20 审查）**：路由是 `async def` 且 `detect()` 取 manager 锁，冷缓存仍可能等待在途的 start/stop；缓存只消除轮询的重复成本，页面本身不做健康探测、不读日志；
  - 预算改为：稳态下页面首字节 < 300 ms（本机实测 detect 约 10–50 ms），首次冷启动或并发启停时允许更慢。
- 新增路由：
  - `GET /overview` → `overview.html`
  - `GET /overview/partial` → `_overview_body.html`（5 秒轮询替换）
- 新增 `app/static/overview.js`：仿 `status.js`，`fetch('/overview/partial')` 替换容器、保留滚动位置、失败显示上次结果。**鉴权处理**：不依赖 401（`/overview/partial` 属于 HTML 路由，会话失效时会被 303 跟到登录页并返回 200），改为检测 `response.redirected && response.url` 指向 `/login` 时整页跳转；后端鉴权行为不变。
- `gauge` 宏从 `_status_body.html` 抽到 `templates/_macros.html`，状态页与总览页共同引用；**宏的标记结构保持原样（保留指针与刻度）**，只通过 CSS 调细轨道、降低刻度对比度，避免破坏 `test_device_gauges.py` 的既有断言。
- `/api/status` 与 `/status` 行为不变。

### 5.5 视觉规范（「更商务」的具体做法）

方向：**信息层级 + 克制配色 + 精确排版**，不靠装饰。

- 配色：沿用深海军蓝 + 钢蓝 + 哑光金，降低饱和度；金色只用于 1px 分隔线、激活下划线、少量强调，不做大面积渐变。
- 版式：
  - 页面最大宽度 1280px，左右 32px（移动端 16px）。
  - 字号层级固定：眉标 11px/字距 0.12em/大写，H1 22px/600，正文 13.5px，辅助 12px。
  - 数字使用等宽字体 + `font-variant-numeric: tabular-nums`，KPI 主数字 28px/600。
- 顶栏：高度 60px；品牌方块 32px；导航激活态为金色 2px 下划线（不用整块底色）；用户名与退出按钮降为 12px。
- 卡片：`1px solid var(--line)`，圆角 8px，默认阴影极轻；hover 只提升边框色，不做位移。
- 表格：表头 11px/字距/大写灰色；数字列右对齐；斑马纹去掉，改为 hover 行底色 `#f8fafc`。
- 仪表：保留现有指针与刻度结构（测试契约），仅调细弧线、降低刻度对比度；数值字号加大，说明下移。
- 状态 pill：小圆点 + 文本，去掉高饱和底色块（保留浅色底以维持对比度）。
- 术语分层：`/proc`、`nvidia-smi`、`PID`、`systemd 单元` 等保留在状态页的说明与 `<details>` 里；总览页只出现用户能直接理解的名词。
- 移动端（≤768px）：KPI 4→2→1 列；显卡表改为卡片式两列 key/value；模型卡片单列；导航允许横向滚动。

### 5.6 受影响文件

```
web/app/config.py                 名称常量
web/app/main.py                   /overview 路由、/ 重定向、登录默认落点
web/app/status.py                 collect_overview()
web/app/templates/base.html       品牌、导航分组、页脚、标题
web/app/templates/login.html      品牌字样 GS → DC
web/app/templates/overview.html   新
web/app/templates/_overview_body.html  新
web/app/templates/_macros.html    新（gauge 宏，结构不变）
web/app/templates/_status_body.html    改为引用宏
web/app/templates/status.html      文案微调
web/app/static/overview.js        新
web/app/static/app.css            设计令牌 + 总览页 + 全局细化
web/app/static/favicon.svg        不改
web/serve.sh                      启动提示文案
web/README.md                     标题与页面清单
web/app/__init__.py               docstring
web/tests/test_web.py             落点断言
web/tests/test_apikeys.py         导航分组后的 nav-link 断言
web/tests/test_overview.py        新（页面 200、未登录跳转、partial）
web/tests/test_device_gauges.py   不改（宏结构保持）
```

### 5.6.1 视觉改造范围（已确认：方案 1）

- **采用方案 1**：令牌 + 顶栏/页脚 + 总览页 + 状态页做完整重做；`/control`、`/generate`、`/image`、`/apikeys`、`/dsh`、`/password` 继承新令牌与共用组件样式，做针对性的密度/对齐清理与 390px 溢出修复，不做结构重排。
- 未采用方案 2（所有页面逐页重做）：工作量约为方案 1 的 2–3 倍，而这几个页面的现有结构已能满足商务风基线，收益不成比例。

若后续要求逐页重做，`§5.6` 的受影响文件会扩展为全部模板与 `app.css` 各页段落。

### 5.7 验收标准

1. 未登录访问 `/` 重定向 `/login`；`/overview`、`/overview/partial`、`/status/partial` 等文档路由重定向 `/login?next=...`。
2. 登录后落在 `/overview`，页面含「设备总览」「设备控制台」，并在 5 秒内自动刷新；会话失效时轮询能整页跳回登录，而不是把登录页注入容器。
3. 总览页在 GPU 不可用 / 模型未运行时正确显示「不可用 / 未运行」及原因，不出现编造数字；「启动中」与「运行中」区分一致。
4. `/control`、`/status`、生成页、API Keys、DSH、密码页功能保持；`pytest` 在同步更新落点/导航断言后全绿（`test_device_gauges.py` 不改）。
5. 页面无外部资源请求；CSP 无放宽。
6. 全部页面在 1280px 与 390px 宽度下无横向溢出（导航允许滚动）。
7. 总览页稳态首字节 < 300 ms（本机实测），轮询走 3 秒 TTL 缓存。

## 6. 留给实现者的决定

- KPI 第四格选「最高磁盘使用率」还是「磁盘告警数」——按现有数据选前者，若视觉上重复可换。
- 导航分隔线在小屏是否保留（倾向保留但改为更弱颜色）。
- `overview.js` 与 `status.js` 是否抽公共轮询函数——两处逻辑相似但页面结构不同，倾向先各自独立，避免过度抽象。
- 仪表去指针后的具体弧度与字号，在实现时按实际渲染微调。
