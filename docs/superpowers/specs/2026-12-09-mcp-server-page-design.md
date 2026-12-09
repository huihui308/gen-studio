# MCP Server 页面设计

- 日期：2026-12-09
- 分支：`develop`
- 范围：`web/` 设备控制台首个 MCP Server 管理页面
- 状态：待确认

## 1. 意图与为什么

设备控制台目前已经集中管理模型、DSH Web、OpenCode 以及生成服务，但没有统一的
MCP Server 入口。`/mnt/sdb1/agent/mcp-server/Math-To-Manim` 当前以手工命令运行：

```text
math-to-manim-mythos serve-mcp \
  --transport streamable-http \
  --host 192.168.171.198 \
  --port 8643
```

这个进程现在能在 `192.168.171.198:8643` 接受 MCP 请求，但控制台既看不到它，也不能
可靠地启动或停止它。仓库里的 `runs/mcp-server.pid` 已经过期，不能作为状态真相。

目标是新增 **MCP Servers** 页面，先接入 Math-To-Manim，并让页面能够：

1. 查看服务是否安装、运行、监听端口、完成 MCP 协议握手。
2. 启动和停止服务。
3. 查看准确的状态说明、进程信息、工具列表和最近日志。
4. 在不重做页面的前提下继续接入更多 MCP Server。

用户已经从三个方案中选择 **方案 B：MCP 目录 + 单服务详情**。

## 2. 目标

- 新增主导航入口 **MCP Servers** 和页面 `/mcp`。
- 页面采用“左侧服务目录、右侧选中服务详情”的结构。
- 当前只有 Math-To-Manim 一个条目，但数据和路由都使用 `server_id`，为后续扩展保留位置。
- Math-To-Manim 由 systemd 用户服务托管，页面读取 systemd、端口和 MCP 协议三层状态。
- 页面提供启动、停止和刷新；没有安装服务时提供明确的安装/接管入口。
- 未登录访问页面和状态 API 时沿用控制台现有鉴权行为。
- 所有写操作使用 POST、登录会话和 CSRF。
- 状态不可得时展示具体原因，不编造 PID、响应时间、工具数或健康状态。

## 3. 非目标

- 本期不提供 MCP 工具调用界面；只展示 `tools/list` 返回的工具名称。
- 本期不提供新增、编辑、删除服务器的网页表单。
- 本期不扫描整个系统自动发现 MCP Server；服务目录由代码内固定的 catalog 定义。
- 本期不管理 stdio MCP；只管理 streamable HTTP。
- 本期不修改 Math-To-Manim 自身的业务代码、工具或 run 目录。
- 本期不增加多用户、角色或独立权限。
- 不引入前端框架、构建步骤、外部字体或 CDN。

## 4. 反目标

- 继续信任 `runs/mcp-server.pid`，把过期 PID 文件当成运行状态。
- 只在端口可连接时就显示“健康”，却不验证 MCP `initialize` 和 `tools/list`。
- 一个服务失败后让整页 500；单服务器错误必须成为该条目的状态。
- 页面为了填满布局伪造工具数、延迟、CPU 占用、请求数或请求趋势。
- 在浏览器里直接拼 `systemctl` 命令或允许任意 action 字符串。
- 每次页面轮询都无限创建 MCP session；探针必须关闭 session 或使用短 TTL 缓存。

## 5. 已考虑方案

### A. 单页控制

新增一个专用 Math-To-Manim 页面，布局类似当前 OpenCode 页。

优点：实现最小，单服务信息最集中。

缺点：用户已明确“先”接入这个 server，说明后续可能增加更多 MCP；到时需要重新组织
导航、服务列表和详情。

### B. MCP 目录 + 单服务详情（采用）

新增 `/mcp`，左侧列出已配置服务，右侧展示选中服务。当前目录只有 Math-To-Manim。

优点：

- 当前页面不会只是“一个服务的大卡片”，而是可继续增长的入口。
- 增加新 server 时主要新增 catalog 项，页面和路由不重构。
- 足够空间容纳三层健康检查、工具列表和日志。

代价：

- 比单服务页多一层 `server_id` 路由和 catalog 抽象。
- 当前一个条目时，目录区域会显得偏空；通过显示真实汇总和后续扩展说明解决。

### C. 内嵌运行状态页

在 `/status` 内增加 MCP 状态条和启动/停止按钮。

优点：不新增导航入口，概览时最快看到。

缺点：状态页已经承担资源、模型和服务健康；继续加入日志、工具列表和操作会让页面职责
混杂，也无法自然扩展到多个 MCP。

**结论：采用 B。**

## 6. 信息架构与页面

### 6.1 导航

在主导航中新增：

```text
MCP Servers -> /mcp
```

位置放在 **OpenCode** 与 **设置** 之间。`active="mcp"`。

### 6.2 页面结构

```text
MCP Servers
├── 页头
│   ├── 标题与说明
│   ├── 汇总 chip：1 个服务在线 / 需要处理数量
│   └── 刷新
├── 汇总条
│   ├── 已接入
│   ├── 运行中
│   ├── 需要处理
│   └── 最近检查
└── 目录 + 详情
    ├── 左：MCP 服务列表
    │   └── Math-To-Manim
    │       ├── 状态点
    │       ├── endpoint
    │       └── 工具数
    └── 右：选中服务详情
        ├── 状态、说明、启动/停止
        ├── 进程 / 端口 / MCP 三层健康
        ├── PID、endpoint、运行时长、内存、重启次数
        ├── tools/list 工具标签
        └── journalctl 最近日志
```

页面保持当前设备控制台的深绿色窄轨、浅色卡片、细边框和状态 chip 体系。桌面端为
固定宽度目录 + 自适应详情；窄屏时目录变为上方横向/纵向列表。

### 6.3 服务状态

页面显示的顶层状态由后端计算，不允许前端自行推断。当前服务已经是
`math-to-manim-mcp.service`，但它是 **transient systemd user unit**：
`UnitFileState=transient`，`FragmentPath` 位于
`/run/user/1000/systemd/transient/`。因此“已安装”只表示存在
`~/.config/systemd/user/` 下的持久 unit，不能仅凭 `FragmentPath` 非空判定。

状态判定优先级：

1. 当前 unit active（持久或 transient）。
2. 存在持久 unit，但 inactive/failed。
3. 存在匹配命令行的非托管进程。
4. 端口被非匹配进程占用。
5. 全部不存在。

| 状态 | 条件 | 色调 | 操作 |
|---|---|---|---|
| 未安装 | 持久 unit 不存在，且不存在匹配进程 | neutral | 安装服务；若端口出现冲突则禁用并说明 |
| 临时服务运行中 | transient unit active | warn | 可停止；可安装持久 unit 并接管 |
| 手动进程运行中 | 无 unit，但存在匹配的 Math-To-Manim 进程 | warn | 提供安装/接管说明；不直接把它冒充成持久 unit |
| 已停止 | 持久 unit 已安装，`ActiveState=inactive` | neutral | 启动 |
| 启动中/停止中 | systemd SubState 处于过渡集合 | warn | 两个操作均禁用 |
| 运行正常 | unit active（持久或 transient），端口可连，MCP initialize/tools/list 成功 | ok | 停止 |
| 运行但不可用 | unit active，但端口未监听或 MCP 探针失败 | warn/error | 停止 |
| 启动失败 | systemd SubState 为 failed | error | 启动重试；显示 journal 原因 |
| 端口冲突 | 端口被非匹配进程占用 | error | 禁止启动；若 managed unit 仍 active，允许安全停止该 unit；永远不向第三方 PID 发信号 |

启动和停止权限独立计算：

- `can_start`：持久 unit 可用、不是 active/过渡态、端口空闲、无匹配非托管进程。
- `can_stop`：当前 unit active 或处于可停止过渡态。第三方端口冲突不剥夺 managed
  unit 的停止能力。
- `can_install`：持久 unit 未安装，端口空闲，或已通过显式接管流程准备迁移。

### 6.4 三层健康检查

每层必须独立展示：

1. **systemd 进程**
   - `LoadState`、`ActiveState`、`SubState`、`MainPID`、`NRestarts`、`MemoryCurrent`。
2. **TCP 端口**
   - 连接配置中的 `host:port`，默认 `192.168.171.198:8643`。
   - 只有端口可连不代表 MCP 可用。
3. **MCP 协议**
   - 对 `/mcp` 发 `initialize`。
   - 保存响应中的 `Mcp-Session-Id`。
   - 发 `notifications/initialized`。
   - 发 `tools/list`，读取真实工具数。
   - 最后 best-effort 发 `DELETE /mcp` 关闭 session。

当前服务已实测支持上述流程，返回服务器：

```text
name: math_to_manim_mcp
version: 1.1.0
protocolVersion: 2025-06-18
tools: 7
```

### 6.5 启动与停止

- 启动：`systemctl --user start math-to-manim-mcp.service`
- 停止：`systemctl --user stop math-to-manim-mcp.service`
- 操作完成后等待有限时间再次采集状态；若超时，返回具体失败信息。
- 停止前不杀死任意监听 8643 的第三方进程。
- 持久 unit 未安装时，页面显示“安装常驻服务”；若当前运行的是 transient unit，
  安装动作需要显式接管，见 7.2。

## 7. 技术设计

### 7.1 服务 catalog

新增 `web/app/mcp_servers.py`，先定义：

```python
@dataclass(frozen=True)
class McpServerSpec:
    server_id: str
    name: str
    unit: str
    workdir: Path
    binary: Path
    host: str
    port: int
    markers: tuple[str, ...]
    env_file: Path
    required_env: tuple[str, ...]
```

当前 catalog：

```python
CATALOG = {
    "math-to-manim": McpServerSpec(
        server_id="math-to-manim",
        name="Math-To-Manim",
        unit="math-to-manim-mcp.service",
        workdir=Path("/mnt/sdb1/agent/mcp-server/Math-To-Manim"),
        binary=Path(
            "/mnt/sdb1/soft/miniconda3/envs/math-to-manim-mcp/"
            "bin/math-to-manim-mythos"
        ),
        host="192.168.171.198",
        port=8643,
        markers=(
            "math-to-manim-mythos",
            "serve-mcp",
            "--transport streamable-http",
            "--port 8643",
        ),
        env_file=Path(
            "/mnt/sdb1/soft/deploy-models/web/data/math-to-manim-mcp.env"
        ),
        required_env=(
            "M2M_COMMAND",
            "M2M_MODEL",
            "M2M_TIMEOUT",
            "M2M_RUNS_DIR",
            "M2M_MCP_HOST",
        ),
    ),
}
MCP_ORDER = ("math-to-manim",)
```

新增 server 时新增 spec 和 order 项；页面不依赖单一全局 `UNIT` / `PORT`。

### 7.2 systemd 用户服务

当前 live unit 已确认注入以下配置：

```text
M2M_COMMAND=fugu-api
M2M_MODEL=mimo-v2.6-flash
M2M_TIMEOUT=900
FUGU_BASE_URL=https://token-plan-cn.xiaomimimo.com/v1
FUGU_API_KEY=<secret>
M2M_RUNS_DIR=/mnt/sdb1/agent/mcp-server/Math-To-Manim/runs
M2M_MCP_HOST=192.168.171.198
```

这些变量决定实际后端，缺少时 MCP 仍可能通过 `initialize/tools/list`，但生成任务会失败。
持久 unit 必须保留它们。密钥不能写入 unit 文件、仓库、日志或 API 响应。

设计持久 unit：

```ini
[Unit]
Description=Math-To-Manim MCP server for gen-studio
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/mnt/sdb1/agent/mcp-server/Math-To-Manim
Environment=HOME=/home/david
EnvironmentFile=/mnt/sdb1/soft/deploy-models/web/data/math-to-manim-mcp.env
ExecStart=/mnt/sdb1/soft/miniconda3/envs/math-to-manim-mcp/bin/math-to-manim-mythos serve-mcp --transport streamable-http --host 192.168.171.198 --port 8643
Restart=on-failure
RestartSec=3
TimeoutStopSec=20
KillMode=mixed

[Install]
WantedBy=default.target
```

安装流程：

1. 准备 `web/data/math-to-manim-mcp.env`，权限 `0600`，目录不入 git。
2. 校验 `required_env`；API backend 还要校验对应的 base URL 和 key 存在，但只返回
   “已配置/缺失”，不回显值。
3. 若 env 文件尚不存在，而当前 transient unit 正在运行，可从
   `systemctl --user show <unit> -p Environment` 提取白名单变量，原子写入 `0600`
   文件。白名单限定为 `M2M_*`、`FUGU_*`、`SAKANA_*`、`SAKAA_*`；密钥不得进入
   日志、页面或 notice。
4. 写入 `~/.config/systemd/user/math-to-manim-mcp.service`。
5. `systemctl --user daemon-reload`。
6. `systemctl --user enable math-to-manim-mcp.service`。
7. 若端口空闲，启动持久 unit。
8. 若 transient unit 正在运行并占用端口，安装流程停在“待接管”：页面明确显示
   “持久服务已安装，当前仍由临时服务运行”，并提供单独的“接管临时服务”确认动作。
   接管动作只允许停止 systemd 管理的 transient unit，重启持久 unit，并验证 MCP 握手；
   不直接 kill 任意 PID。

现有 transient unit 和未来可能出现的非托管进程迁移都必须是显式操作，不在普通页面
加载时偷偷终止。

### 7.3 状态采集

`collect_server(spec)` 返回该服务器的完整状态：

```python
{
    "id": "math-to-manim",
    "name": "Math-To-Manim",
    "installed": bool,
    "managed": bool,
    "unit_kind": "persistent | transient | none",
    "persistent_installed": bool,
    "active": bool,
    "state": str,
    "sub": str,
    "pid": str | None,
    "memory": str | None,
    "restarts": int,
    "since": str | None,
    "host": str,
    "port": int,
    "endpoint": str,
    "port_open": bool,
    "process_matches": bool,
    "port_owner_matches": bool,
    "can_start": bool,
    "can_stop": bool,
    "can_install": bool,
    "can_take_over": bool,
    "env": {
        "configured": bool,
        "missing": list[str],
    },
    "mcp": {
        "ok": bool,
        "server_name": str | None,
        "server_version": str | None,
        "protocol_version": str | None,
        "tools": list[str],
        "latency_ms": int | None,
        "error": str | None,
    },
    "health": {
        "tone": "ok | warn | error | idle",
        "label": str,
        "note": str,
    },
}
```

采集规则：

- unit 状态来自 `systemctl --user show`。
- `UnitFileState=transient` 归为 transient；只有持久 unit 路径算 `installed`。
- 匹配进程使用 `/proc` 的 cmdline，不读取 PID 文件。
- 端口使用 `socket.create_connection((host, port), timeout=0.6)`。
- MCP 探针只在前两层可用时运行，最长约 3 秒。
- 状态采集使用每服务器 short-TTL cache + per-server lock/single-flight，避免并发页面与
  API 请求同时创建多条 MCP session。启动、停止、安装、接管完成后立即失效该缓存。
- 单服务失败返回结构化错误，页面仍能渲染目录和错误详情。

### 7.4 MCP 探针实现

不新增 `mcp` Python 依赖，使用标准库 `urllib.request`：

1. POST `initialize`
   - `Content-Type: application/json`
   - `Accept: application/json, text/event-stream`
   - body 使用 JSON-RPC 2.0 和协议版本 `2025-06-18`
2. 读取 `mcp-session-id` 响应头。
3. 解析 `application/json` 或 SSE `data:` JSON。
4. POST `notifications/initialized`，期望 202。
5. POST `tools/list`，解析工具名称。
6. DELETE session，忽略关闭失败。

解析器只接受结构完整的 JSON-RPC 响应；遇到 HTML、空响应、错误码或格式异常时返回失败
原因。探针不调用任何 MCP 工具。

### 7.5 日志

- 托管后读取 `journalctl --user -u <unit> -o cat --no-pager -n 80`。
- 日志不进入主状态 payload；面板展开时再请求
  `GET /api/mcp/{server_id}/logs`。
- 只展示最后 80 行，不做 HTML 渲染，Jinja 自动转义。
- 未托管或 journal 不可用时显示原因，不回退展示过期 PID 文件。
- 日志读取失败不改变进程/端口/MCP 三项健康结论。

### 7.6 路由与后端边界

新增页面路由：

```text
GET /mcp
GET /api/mcp/state
GET /api/mcp/{server_id}/logs
POST /mcp/{server_id}/action
POST /mcp/{server_id}/install
POST /mcp/{server_id}/takeover
```

规则：

- `server_id` 必须存在于 catalog；未知 ID 返回页面错误或 404，不执行命令。
- `action` 只允许 `start`、`stop`；其他值拒绝。
- 所有 POST 校验会话和 `csrf_token`。
- `/api/mcp/state` 只读且要求登录。
- `/api/mcp/{server_id}/logs` 只读且要求登录，按需加载。
- 页面使用 `run_in_threadpool` 调采集和 systemd，避免阻塞事件循环。

### 7.7 前端

- 新增 `templates/mcp.html`。
- 新增 `static/mcp.js`，仅负责：
  - 在操作失败后显示后端返回错误；
  - 手动刷新状态；
  - 目录条目选择（当前仅一个）；
  - 展开日志时拉取 `/api/mcp/{server_id}/logs`。
- 不引入前端路由；首版目录选择可由 `<a href="/mcp?server=math-to-manim">` 完成。
- 启动/停止继续使用普通表单 POST + 303 重定向，和 OpenCode / DSH 的可靠路径一致。
- 操作后的重定向保留选中服务：`/mcp?server=<server_id>`。

## 8. 受影响文件

```text
web/app/mcp_servers.py                  新：catalog、systemd、端口、MCP 探针
web/app/main.py                         页面/API/安装/启停路由
web/app/templates/base.html             MCP Servers 导航
web/app/templates/mcp.html              新页面
web/app/static/mcp.js                   状态刷新和交互增强
web/app/static/app.css                  MCP 页面样式
web/tests/test_mcp_servers.py           新：状态、探针、catalog、命令边界
web/tests/test_mcp_page.py              新：鉴权、CSRF、渲染、操作
web/README.md                           MCP 页面与运维说明
README.md                               功能清单
README.zh-CN.md                         功能清单
```

## 9. 测试

### 9.1 后端单元测试

- catalog 包含 `math-to-manim`，unit、host、port、binary 与工作目录正确。
- `systemctl show` 输出解析。
- `inactive`、`active/running`、`failed`、过渡态分别映射到正确 health。
- persistent、transient、unmanaged 三种托管形态分别映射；`FragmentPath` 非空不等于
  持久安装。
- 端口关闭、第三方占端口、匹配进程存在三种情况分别处理。
- managed unit 与第三方端口 owner 同时存在时，`can_stop` 仍为 true、`can_start` 为 false。
- MCP initialize SSE 响应解析、session header、notifications、tools/list 解析。
- MCP 返回 400、空 body、错误 JSON、超时、HTML 时返回结构化失败。
- DELETE 失败不影响已成功读取的工具列表。
- `start` / `stop` 只接受白名单 action。
- 未安装 unit 时拒绝启动。
- 持久 unit 渲染使用 env 文件，且导入/校验环境变量时不回显密钥。
- transient 接管只停止 systemd transient unit，不 kill 任意端口 PID。
- 并发状态读取只运行一次探针；操作后缓存失效。
- 不读取 `runs/mcp-server.pid` 作为状态来源。

### 9.2 页面测试

- 未登录访问 `/mcp`、`/api/mcp/state`、日志 API 返回现有登录行为。
- 登录后页面包含导航、Math-To-Manim、endpoint、三项健康和工具；日志展开后加载。
- 服务失败时页面仍 200，并显示具体错误。
- 错误 CSRF、未知 server、未知 action 均不调用控制函数。
- start / stop / install / takeover 成功时 303 回 `/mcp?server=math-to-manim` 并显示 notice。
- 页面无外部资源，严格 CSP 不变。

### 9.3 端到端手工验证

1. 当前 transient unit 运行时，页面显示“临时服务运行中”，并允许停止和安装持久服务。
2. 显式接管后，持久 unit active，端口监听，MCP 握手成功，显示真实 7 个工具。
3. 停止后状态变为未运行，端口关闭；启动后恢复健康。
4. 将端口交给一个非 Math-To-Manim 进程时，页面显示端口冲突；若 managed unit 仍 active，
   停止按钮只停止 managed unit，不终止第三方进程。
5. 断开 Math-To-Manim 进程或配置错误端口时，页面显示“运行但 MCP 不可用”。
6. 并发刷新与日志展开不会残留 MCP session。
7. 持久 unit 的真实 backend 环境配置与当前 transient unit 一致，工具调用前置配置不缺项。
8. 390px 宽度无横向溢出。

## 10. 验收标准

1. 主导航存在 **MCP Servers**，登录后 `/mcp` 可用。
2. 页面当前至少显示 Math-To-Manim，且结构支持未来多个 server。
3. 状态来自 systemd + TCP + MCP 协议三层，不来自过期 PID 文件。
4. 持久 unit 已安装且端口空闲时可启动；运行中可停止；操作结果可见且可追踪。
5. 失败状态给出具体原因，不出现假数据或空白页。
6. `/api/mcp/state`、日志 API、安装、接管和启停都要求登录，写操作要求 CSRF。
7. 现有页面和测试不回归；新增测试覆盖探针、状态映射、路由和 UI。
8. 不新增外部运行时依赖或放宽 CSP。
9. 交接持久 unit 时不遗漏后端环境变量；密钥不进入 unit、仓库或响应。

## 11. 留给实现者的决定

- 安装 unit 时自动 `enable`，使持久服务在用户 systemd 实例启动后恢复；页面暂不提供
  开机自启开关。
- env 文件首次创建时自动从当前 transient unit 导入白名单变量；导入失败则安装停止并
  显示缺失项，不回显值。
- 状态缓存 TTL 的具体值：建议 3–5 秒，以实测 session 数量和探针延迟为准。
