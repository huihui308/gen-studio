# OpenCode 服务页设计

- 日期：2026-12-08
- 范围：`web/` 设备控制台、OpenCode 用户级 systemd 服务
- 状态：已确认，已实现并验证

## 1. 意图与为什么

手机通过 Tailscale 连接本机 OpenCode 时，需要一条手工命令：

```bash
/home/david/.opencode/desktop-ssh/2.3.2/opencode serve \
  --hostname 100.87.176.67 \
  --port 4096
```

这条命令把版本号写死，密码每次重启会变化，也没有开机自启和掉线拉起。

目标是在现有 `deploy-model` 设备控制台里增加一个 **OpenCode Sheet**，统一管理
服务状态、固定密码、升级和重启，并让 systemd 承担开机自启和看门狗职责。

## 2. 目标

- 新增 `/opencode` 页面和主导航入口。
- 页面用两个 Sheet/页签组织内容：
  - **服务**：状态、版本、PID、内存、端口、重启次数、固定密码、启动/停止/重启、
    开机自启。
  - **升级**：当前版本、官方最新版本、检查更新、一键升级、升级日志。
- OpenCode 绑定 `100.87.176.67:4096`，只通过 Tailscale 地址提供手机访问。
- 密码首次生成后持久化，服务重启、控制台重启和机器重启后保持不变。
- 通过 systemd `Restart=always` 自动恢复进程；通过 `enable` 随用户实例启动。
- 升级后自动重启，并用 OpenCode `/api/info` 验证新进程和版本。

## 3. 非目标

- 不把 OpenCode 二进制提交进仓库，也不复制大体积可执行文件。
- 不把版本号写死在启动命令、systemd unit 或页面代码里。
- 不修改 OpenCode Desktop 通过 SSH 管理的 `127.0.0.1:49374` 服务。
- 不向局域网全部网卡开放；不新增公网入口。
- 不引入前端框架或构建步骤。

## 4. 反目标

- 机器重启后还需要人工运行命令。
- 程序退出后依赖手工重启。
- 升级成功但服务仍运行旧版本，或升级失败后把原来正常的服务停掉。
- 页面把密码直接明文铺满界面，或把密码写入 git。
- 新版本目录变化后，systemd 因写死 `desktop-ssh/<version>` 路径而失效。

## 5. 方案选择

### A. 稳定启动器 + 专用 systemd 用户服务（采用）

新增一个仓库内启动脚本，动态解析 OpenCode 二进制，再由 `opencode.service`
长期运行。systemd 负责开机自启、崩溃拉起和统一状态。

优点：

- 版本既能自动发现，也能通过稳定安装路径跟随升级。
- 生命周期和日志由 systemd 管理，页面读取 `systemctl show` 和 journal。
- 不干扰 Desktop SSH 管理的现有服务。

### B. 只使用 OpenCode 自带 background service

通过 `opencode service set` / `opencode service start` 管理。

未采用原因：它会再引入一套服务管理状态；当前用户已有 Desktop SSH 服务，
同一套注册信息容易被另一个服务覆盖，页面也难以准确解释进程归属。

### C. shell + cron 看门狗

未采用原因：恢复延迟高，状态和日志散落，开机自启还需要额外处理。

## 6. 设计

### 6.1 页面与交互

新增导航项 **OpenCode**，位于 **DSH Web** 与 **MiniMax** 之间。

`/opencode` 页面：

1. 页头和当前状态 chip。
2. Sheet 页签：`服务` / `升级`。
3. 服务页签：
   - 运行状态、PID、内存、重启次数、端口、监听地址、当前版本、启动时间。
   - 固定密码：默认掩码，支持显示、复制、重置。
   - 操作：安装服务（unit 缺失时）、启动、停止、重启、启用/取消开机自启。
   - 手机入口：`http://100.87.176.67:4096`，提供打开和复制。
4. 升级页签：
   - 当前版本 → 官方最新版本。
   - `检查更新`、`升级并重启`、处理日志。
   - 无更新时禁用升级按钮。

所有写操作要求登录和 CSRF。页面不把密码写进 JavaScript 源码；服务端仅把
已登录页面的密码放入 DOM 的 data 属性供显示/复制。

### 6.2 配置与密码

使用 `web/data/opencode.env`，权限 `0600`，首次访问时若不存在则生成：

```text
OPENCODE_PASSWORD=<32-byte URL-safe random>
GEN_STUDIO_OPENCODE_HOST=100.87.176.67
GEN_STUDIO_OPENCODE_PORT=4096
```

文档说明该文件不入 git。页面可重置密码；重置后重启服务。

环境变量可覆盖：

- `GEN_STUDIO_OPENCODE_ENV_FILE`
- `GEN_STUDIO_OPENCODE_BIN`
- `GEN_STUDIO_OPENCODE_HOST`
- `GEN_STUDIO_OPENCODE_PORT`

### 6.3 二进制发现与升级

启动器 `web/bin/opencode-service.sh` 按以下顺序选择：

1. `GEN_STUDIO_OPENCODE_BIN`，必须可执行且 `--version` 成功。
2. `~/.opencode/bin/opencode`，官方 curl 安装器的稳定路径。
3. `~/.opencode/desktop-ssh/*/opencode`，按版本倒序尝试，使用第一个
   `--version` 成功的文件。

启动器不包含固定版本号。

升级由后台任务执行：

```text
<当前可用 opencode> upgrade --method curl <latest>
```

官方安装器会写入 `~/.opencode/bin/opencode`。升级成功后，启动器优先使用该
稳定路径；随后执行 `systemctl --user restart opencode.service`。

升级不直接重启未安装成功的版本；安装失败时原服务保持运行。升级结束后访问：

```text
GET http://100.87.176.67:4096/api/info
Authorization: Basic base64("opencode:<password>")
```

只有 HTTP 200、版本号和 PID 可读时才判定升级成功。

### 6.4 版本探测

使用 OpenCode 官方更新接口：

```text
https://opencode.ai/update/api/latest/cli/npm
```

读取 JSON 的 `version`。检查接口失败时只显示错误，不禁用现有服务。

### 6.5 systemd 服务

安装到 `~/.config/systemd/user/opencode.service`：

```ini
[Unit]
Description=OpenCode server for Tailscale access
After=network-online.target tailscaled.service
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=simple
WorkingDirectory=/home/david
Environment=HOME=/home/david
EnvironmentFile=/mnt/sdb1/soft/deploy-models/web/data/opencode.env
ExecStart=/mnt/sdb1/soft/deploy-models/web/bin/opencode-service.sh
Restart=always
RestartSec=3
TimeoutStopSec=10
KillMode=mixed

[Install]
WantedBy=default.target
```

安装动作执行：

```text
systemctl --user daemon-reload
systemctl --user enable --now opencode.service
```

本机用户 linger 已开启，因此用户服务可在无交互登录时随系统启动。

### 6.6 后端模块

新增 `web/app/opencode_service.py`：

- 确保 env 文件和固定密码。
- 解析二进制和版本。
- 读取/控制/安装 systemd unit。
- 探测 OpenCode API。
- 通过官方接口检查最新版本。
- 后台执行升级、重启、验证并保留日志。

升级任务同一时间只允许一个；状态保存在进程内，重启控制台后不会谎报任务仍在运行。

### 6.7 受影响文件

```text
web/app/opencode_service.py               新：服务、密码、版本、升级
web/app/main.py                           新路由、API、CSRF
web/app/templates/base.html                导航
web/app/templates/opencode.html            新页面与两个 Sheet
web/app/static/opencode.js                 页签、密码、升级轮询
web/app/static/app.css                     OpenCode 页面样式
web/bin/opencode-service.sh                稳定启动器
web/tests/test_opencode_page.py            页面、鉴权、控制、升级测试
web/README.md                              使用与运维说明
README.md                                  功能清单同步
README.zh-CN.md                            功能清单同步
```

## 7. 验收标准

1. 未登录访问 `/opencode` 和 `/api/opencode/*` 被拒绝。
2. 首次打开服务页会生成固定密码，文件权限为 `0600`；重启控制台后密码不变。
3. 页面能显示 OpenCode 的真实版本、PID、端口和 systemd 状态。
4. 点击“安装并启用”后 unit 被安装、启用并启动；机器重启后服务自动运行。
5. 杀死 OpenCode 主进程后，systemd 在数秒内拉起新进程。
6. 页面能通过官方接口显示当前版本和最新版本；有新版本时升级按钮可用。
7. 点击升级后执行官方 curl 升级流程，成功时自动重启并验证 `/api/info`。
8. 服务绑定 `100.87.176.67:4096`；手机使用用户名 `opencode` 和固定密码可访问。
9. 启动器和页面均不包含写死的 OpenCode 版本号。
10. 现有控制台测试全部通过，新页面与升级路径有自动化测试。

## 8. 实施时决定

- 是否在页面首次访问时自动创建 env 文件，还是仅在点击安装/启动时创建：
  倾向仅执行页面读取时即创建，确保密码在第一次显示前已经固定。
- 密码重置按钮是否要求再次确认：实现时使用浏览器确认框。
- 升级日志保留本次控制台进程内的最近一次任务，不做持久化。
