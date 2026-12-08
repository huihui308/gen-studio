# OpenCode 服务页 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Add a console-managed OpenCode service page with a persistent password, dynamic binary discovery, systemd autostart/watchdog, and probe-upgrade-restart controls.

**Architecture:** A focused backend module owns OpenCode configuration and lifecycle, a shell launcher resolves the newest valid installed binary, and a standard systemd user unit keeps the foreground `opencode serve` process alive. FastAPI routes expose service state and guarded control endpoints; the Jinja page uses two tabs and a small polling script.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, vanilla JavaScript, Bash, systemd user units, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-opencode-service-design.md`

## Global Constraints

- Never hard-code an OpenCode release in the launcher, unit, or page.
- Bind the service to `100.87.176.67:4096`.
- Use username `opencode`; persist exactly one password in `web/data/opencode.env` with mode `0600`.
- Keep `~/.opencode/desktop-ssh/*/opencode` untouched and isolated from the new service.
- Use the official latest endpoint `https://opencode.ai/update/api/latest/cli/npm`.
- Upgrade with the official command shape: `opencode upgrade --method curl <version>`.
- Only restart after a successful install; validate `GET /api/info` with Basic auth.
- Preserve the strict CSP and all existing authentication/CSRF behavior.
- Do not expose OpenCode on every interface.

## Review Focus

1. A Desktop update changes or removes the previous versioned directory; the launcher must still start a valid installed binary.
2. The upgrade probe or download fails; the currently running service must remain usable.
3. The password file is missing, malformed, or unreadable; the page must show an actionable error without inventing credentials.
4. Tailscale or the target address is unavailable; health must report listener/API failure rather than fabricate a healthy PID/version.
5. A forged or stale POST reaches service/upgrade routes; CSRF and action/version validation must reject it before touching systemd or executing a command.

---

### Task 1: Persistent configuration and binary discovery

**Files:**
- Create: `web/app/opencode_service.py`
- Create: `web/tests/test_opencode_service.py`

**Interfaces:**
- Consumes: no application-specific interfaces.
- Produces:
  - `OpencodeConfig` dataclass with `env_file: Path`, `password: str`, `host: str`, `port: int`.
  - `ensure_config(env_file: Path) -> OpencodeConfig`
  - `read_config(env_file: Path) -> OpencodeConfig`
  - `resolve_binary() -> Path | None`
  - `installed_version(binary: Path | None = None) -> str | None`

- [x] **Step 1: Write failing configuration tests**

```python
def test_ensure_config_creates_fixed_0600_password(tmp_path):
    env_file = tmp_path / "opencode.env"
    first = opencode_service.ensure_config(env_file)
    second = opencode_service.ensure_config(env_file)
    assert first.password == second.password
    assert first.host == "100.87.176.67"
    assert first.port == 4096
    assert env_file.stat().st_mode & 0o777 == 0o600
```

- [x] **Step 2: Run the test and verify it fails**

Run: `cd web && .venv/bin/pytest tests/test_opencode_service.py -q`
Expected: FAIL because `app.opencode_service` or `ensure_config` does not exist.

- [x] **Step 3: Implement config parsing and generation**

Parse only `KEY=value` records; accept `OPENCODE_PASSWORD` or
`OPENCODE_SERVER_PASSWORD`; generate `secrets.token_urlsafe(32)` only when no
valid password is present; default host/port from the spec; write atomically and
enforce `0600`.

- [x] **Step 4: Add failing binary-order tests**

```python
def test_resolve_binary_prefers_stable_then_newest_desktop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    stable = home / ".opencode/bin/opencode"
    old = home / ".opencode/desktop-ssh/2.3.2/opencode"
    new = home / ".opencode/desktop-ssh/2.4.5/opencode"
    for path, version in ((old, "2.3.2"), (new, "2.4.5"), (stable, "2.5.0")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\\necho 'opencode v{version}'\\n", encoding="utf-8")
        path.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    assert opencode_service.resolve_binary() == stable
```

Also test an explicit `GEN_STUDIO_OPENCODE_BIN`, invalid executables being
skipped, and newest semver being selected when the stable path is absent.

- [x] **Step 5: Run tests and implement `resolve_binary()`**

Run: `cd web && .venv/bin/pytest tests/test_opencode_service.py -q`
Expected: PASS after implementing the exact order in the spec. Probe each
candidate with `--version`; invalid candidates do not win.

### Task 2: systemd lifecycle, health, and password controls

**Files:**
- Create: `web/bin/opencode-service.sh`
- Modify: `web/app/opencode_service.py`
- Modify: `web/tests/test_opencode_service.py`

**Interfaces:**
- Consumes: `OpencodeConfig`, `resolve_binary()`, `installed_version()`.
- Produces:
  - `install_unit(env_file: Path) -> None`
  - `collect(env_file: Path) -> dict`
  - `control(action: str) -> None`
  - `set_autostart(action: str) -> None`
  - `reset_password(env_file: Path) -> OpencodeConfig`
  - `UNIT = "opencode.service"`
  - `PORT = 4096`

- [x] **Step 1: Write failing launcher tests**

Create temporary fake binaries and execute `web/bin/opencode-service.sh` with a
short fake `opencode` that records `serve --hostname ... --port ...`. Assert the
stable path wins, `OPENCODE_PASSWORD` is inherited, and the process `exec`s the
chosen binary.

- [x] **Step 2: Implement the launcher**

The script must have `set -euo pipefail`, reject a missing password/host/port,
test candidates with `--version`, print the chosen version/path, and finally:

```bash
exec "$selected" serve --hostname "$host" --port "$port"
```

- [x] **Step 3: Write failing unit-install and status tests**

Set unit directory overrides, call `install_unit()`, and assert:

- `Restart=always`
- `RestartSec=3`
- `StartLimitIntervalSec=0`
- `EnvironmentFile=` points to the supplied env file
- `ExecStart=` points to `web/bin/opencode-service.sh`
- no version path appears

Mock `systemctl`, `journalctl`, TCP probe, and API response for `collect()`;
assert a missing unit, stopped unit, active-but-dead port, running healthy unit,
and restart count produce distinct health objects.

- [x] **Step 4: Implement unit installation and lifecycle**

Whitelist `start|stop|restart` and `enable|disable`; write the unit atomically;
run `daemon-reload` after install; never interpolate user input into shell
commands. `collect()` uses `systemctl --user show`, journal only when useful, a
short TCP probe, and authenticated `/api/info`.

- [x] **Step 5: Implement password reset**

Generate a new URL-safe password, atomically rewrite the env file with `0600`,
and restart the unit only if it was active. Add a test proving headers/status
survive and the old password is gone.

### Task 3: Upgrade probe, installer, restart, and rollback behavior

**Files:**
- Modify: `web/app/opencode_service.py`
- Modify: `web/tests/test_opencode_service.py`

**Interfaces:**
- Consumes: `resolve_binary()`, `installed_version()`, `control("restart")`,
  `ensure_config()`.
- Produces:
  - `check_latest() -> dict` with `{"latest": str | None, "error": str | None}`
  - `UpgradeManager.start(version: str, env_file: Path) -> dict`
  - `UpgradeManager.snapshot() -> dict`
  - module singleton `upgrade_manager`

- [x] **Step 1: Write failing update-probe tests**

Mock the official JSON response and assert only a plain semantic version is
accepted. `is_version()` must reject shell syntax, flags, and empty strings.

- [x] **Step 2: Implement `check_latest()`**

Fetch `https://opencode.ai/update/api/latest/cli/npm` with a short timeout, parse
JSON, validate `version`, and return an error object without raising through the
route.

- [x] **Step 3: Write failing upgrade-manager tests**

Use a fake executable that records:

```text
upgrade --method curl 2.4.5
```

Assert one-task concurrency, non-zero exit handling, success logs, restart only
after success, and API revalidation. Add a case where upgrade fails and restart
is never called.

- [x] **Step 4: Implement the background upgrade**

Run the selected binary with a 900-second timeout, capture combined stdout/stderr
into a capped in-memory log, restart the unit after exit code 0, poll `/api/info`
up to 20 seconds, and record `verified_version` or a restart/verification error.

### Task 4: Routes, Sheet page, and navigation

**Files:**
- Modify: `web/app/main.py`
- Modify: `web/app/templates/base.html`
- Create: `web/app/templates/opencode.html`
- Create: `web/app/static/opencode.js`
- Modify: `web/app/static/app.css`
- Create: `web/tests/test_opencode_page.py`

**Interfaces:**
- Consumes: module functions from Tasks 1–3.
- Produces routes:
  - `GET /opencode`
  - `GET /api/opencode/state`
  - `GET /api/opencode/version`
  - `GET /api/opencode/upgrade/state`
  - `POST /opencode/install`
  - `POST /opencode/action`
  - `POST /opencode/autostart`
  - `POST /opencode/password/reset`
  - `POST /api/opencode/upgrade`

- [x] **Step 1: Write failing page and auth tests**

Assert `/opencode` redirects to login, state APIs return 401, and the logged-in
page contains navigation, two tab controls, fixed password data, service
controls, update controls, and the Tailscale URL.

- [x] **Step 2: Add routes and page**

Pass `settings.data_dir / "opencode.env"` to the module. Use Jinja escaping and
render the password only in authenticated response data. Add nav item between
DSH Web and MiniMax.

- [x] **Step 3: Write failing CSRF/action tests**

Assert bogus CSRF never calls control/upgrade/reset. Assert unknown actions and
invalid versions produce redirect/JSON errors. Assert valid forms reach only the
whitelisted module methods.

- [x] **Step 4: Implement guarded routes and client behavior**

The first tab shows service metrics and controls; the second shows version rail,
probe, upgrade, restart status, and capped log. Vanilla JS handles tabs, password
mask/copy, version polling, upgrade-state polling, and authentication redirects.

- [x] **Step 5: Add CSS and run route/page tests**

Reuse status-tab and card tokens. Verify no inline script/style and no CSP
changes. Run:

```bash
cd web && .venv/bin/pytest tests/test_opencode_page.py tests/test_opencode_service.py -q
```

Expected: PASS.

### Task 5: Documentation, installation, and live verification

**Files:**
- Modify: `web/README.md`
- Modify: `README.md`
- Modify: `README.zh-CN.md`

**Interfaces:**
- Consumes: the delivered page and module.
- Produces: operator instructions for `/opencode`, env file, unit behavior,
  password, upgrade, and Tailscale access.

- [x] **Step 1: Update both READMEs**

Document the page, password source and permissions, dynamic version resolution,
official upgrade endpoint, systemd unit, and that Desktop SSH remains separate.

- [x] **Step 2: Run the complete test suite**

Run: `cd web && .venv/bin/pytest -q`
Expected: all tests pass.

- [x] **Step 3: Run syntax and shell checks**

Run:

```bash
cd web
.venv/bin/python -m compileall -q app
bash -n bin/opencode-service.sh
```

Expected: exit 0 with no output.

- [x] **Step 4: Install and start the real unit**

Use the authenticated console action or the same backend functions to install,
enable, and start `opencode.service`; ensure `web/data/opencode.env` is `0600`.

- [x] **Step 5: Prove watchdog behavior**

Read the main PID from `systemctl --user show opencode.service`, send `SIGKILL`
to that process, wait for systemd to restart it, and assert a new PID plus a
healthy authenticated `/api/info`.

- [x] **Step 6: Probe and upgrade end-to-end**

Call the version API, run the UI upgrade for the reported latest version, wait
for completion, and assert:

- `/api/info` returns the new version;
- `systemctl --user is-enabled opencode.service` returns `enabled`;
- `ss` shows `100.87.176.67:4096`;
- the Desktop SSH service on `127.0.0.1:49374` remains alive.

- [x] **Step 7: Commit**

```bash
git add web/app/opencode_service.py web/app/main.py web/app/templates/base.html \
  web/app/templates/opencode.html web/app/static/opencode.js web/app/static/app.css \
  web/bin/opencode-service.sh web/tests/test_opencode_service.py \
  web/tests/test_opencode_page.py web/README.md README.md README.zh-CN.md \
  docs/superpowers/specs/2026-12-08-opencode-service-design.md \
  docs/superpowers/plans/2026-12-08-opencode-service.md
git commit -m "feat(web): manage OpenCode service and upgrades"
```
