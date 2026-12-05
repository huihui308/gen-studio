(() => {
  // navigator.clipboard only exists on secure origins (HTTPS or localhost).
  // The console is usually opened as http://<LAN-IP>:8090, so fall back to
  // the legacy execCommand path, then to a prompt as a last resort.
  async function copyText(text) {
    if (window.isSecureContext && navigator.clipboard) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        /* fall through */
      }
    }
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.top = '-1000px';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch {
      ok = false;
    }
    document.body.removeChild(area);
    if (!ok) {
      window.prompt('浏览器未放行剪贴板，请手动复制：', text);
    }
    return ok;
  }

  async function flash(button, ok) {
    const original = button.textContent;
    button.textContent = ok ? '已复制' : '请手动复制';
    setTimeout(() => { button.textContent = original; }, 1500);
  }

  const token = document.getElementById('dsh-token');
  const toggle = document.getElementById('dsh-token-toggle');
  const tokenCopy = document.getElementById('dsh-token-copy');
  let shown = false;

  toggle?.addEventListener('click', () => {
    shown = !shown;
    token.textContent = shown ? token.dataset.token : token.dataset.masked;
    toggle.textContent = shown ? '隐藏' : '显示';
  });

  tokenCopy?.addEventListener('click', async () => {
    await flash(tokenCopy, await copyText(token.dataset.token));
  });

  document.querySelectorAll('[data-copy-url]').forEach((button) => {
    button.addEventListener('click', async () => {
      await flash(button, await copyText(button.dataset.copyUrl));
    });
  });
})();

/* DSH 版本升级：查询 npm latest、后台安装并轮询日志。 */
(() => {
  "use strict";

  const root = document.getElementById("dsh-upgrade");
  if (!root) {
    return;
  }

  const currentEl = document.getElementById("dsh-upgrade-current");
  const latestEl = document.getElementById("dsh-upgrade-latest");
  const chip = document.getElementById("dsh-upgrade-chip");
  const checkBtn = document.getElementById("dsh-upgrade-check");
  const startBtn = document.getElementById("dsh-upgrade-start");
  const logEl = document.getElementById("dsh-upgrade-log");
  const csrf = document.getElementById("dsh-upgrade-csrf");

  let latest = null;
  let checking = false;
  let busy = false;
  let timer = null;

  function setChip(text, state) {
    chip.textContent = text;
    if (state) {
      chip.setAttribute("data-state", state);
    } else {
      chip.removeAttribute("data-state");
    }
  }

  function setBusy(value) {
    busy = value;
    checkBtn.disabled = value || checking;
    startBtn.disabled = value || !latest;
  }

  function showLog(text) {
    logEl.hidden = !text;
    logEl.textContent = text || "";
    logEl.scrollTop = logEl.scrollHeight;
  }

  function applyVersion(info) {
    if (info.current) {
      currentEl.textContent = info.current;
    }
    latest = info.latest || null;
    latestEl.textContent = latest || "未知";
    if (info.error) {
      setChip("检查失败", "error");
      latestEl.textContent = "检查失败";
      startBtn.disabled = true;
      startBtn.textContent = "升级 DSH";
      return;
    }
    if (!latest) {
      setChip("未检查", "");
      startBtn.disabled = true;
      return;
    }
    if (info.updateAvailable) {
      setChip("有新版本", "warn");
      startBtn.textContent = "升级到 " + latest;
      startBtn.disabled = busy;
    } else {
      setChip("已是最新版本", "ok");
      startBtn.textContent = "升级 DSH";
      startBtn.disabled = true;
    }
  }

  async function checkVersion() {
    if (checking || busy) {
      return;
    }
    checking = true;
    checkBtn.disabled = true;
    setChip("检查中…", "");
    try {
      const response = await fetch("/api/dsh/version", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "HTTP " + response.status);
      }
      applyVersion(data);
    } catch (error) {
      setChip("检查失败", "error");
      latestEl.textContent = "检查失败";
      startBtn.disabled = true;
      showLog(String(error && error.message ? error.message : error));
    } finally {
      checking = false;
      checkBtn.disabled = busy;
    }
  }

  async function pollState() {
    try {
      const response = await fetch("/api/dsh/upgrade/state", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) {
        return;
      }
      const state = await response.json();
      showLog(state.log || "");
      if (state.running) {
        setChip("升级中…", "warn");
        startBtn.textContent = "升级中…";
        return;
      }
      stopPolling();
      setBusy(false);
      if (state.current) {
        currentEl.textContent = state.current;
      }
      if (state.error) {
        setChip("升级失败", "error");
        startBtn.textContent = "升级 DSH";
        startBtn.disabled = !latest;
      } else if (state.finished_at) {
        setChip("已升级到 " + (state.current || state.version), "warn");
        latestEl.textContent = state.current || state.version || "未知";
        latest = null;
        startBtn.textContent = "重启后生效";
        startBtn.disabled = true;
      }
    } catch (error) {
      /* 下个周期再试 */
    }
  }

  function stopPolling() {
    if (timer !== null) {
      clearInterval(timer);
      timer = null;
    }
  }

  function startPolling() {
    stopPolling();
    timer = setInterval(pollState, 1200);
  }

  startBtn.addEventListener("click", async () => {
    if (!latest || busy) {
      return;
    }
    if (!window.confirm("确认升级 DSH 到 " + latest + "？安装期间不要关闭页面。")) {
      return;
    }
    setBusy(true);
    setChip("升级中…", "warn");
    startBtn.textContent = "升级中…";
    showLog("");
    const body = new FormData();
    body.append("version", latest);
    body.append("csrf_token", csrf.value);
    try {
      const response = await fetch("/api/dsh/upgrade", { method: "POST", body });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || "HTTP " + response.status);
      }
      showLog(data.log || "");
      startPolling();
    } catch (error) {
      setBusy(false);
      setChip("升级失败", "error");
      startBtn.textContent = "升级 DSH";
      startBtn.disabled = !latest;
      showLog(String(error && error.message ? error.message : error));
    }
  });

  checkBtn.addEventListener("click", checkVersion);

  document.querySelectorAll("button[data-confirm]").forEach((button) => {
    button.addEventListener("click", (event) => {
      if (!window.confirm(button.getAttribute("data-confirm"))) {
        event.preventDefault();
      }
    });
  });

  // 启动/重启后返回的页面仍带着上一个进程的令牌（systemctl 在 dsh 打印新令牌
  // 之前就返回了），三条入口链接因而是死的。轮询 /api/dsh/state，令牌一变就地改写。
  const urlList = document.querySelector("[data-dsh-token]");
  if (urlList && urlList.dataset.dshWatch === "1") {
    const rendered = urlList.dataset.dshToken || "";
    const applyUrls = (urls) => {
      for (const item of urls) {
        const row = urlList.querySelector(`[data-dsh-row="${item.kind}"]`);
        if (!row) continue;
        const link = row.querySelector("a.dsh-url");
        const open = row.querySelector("[data-dsh-open]");
        const copy = row.querySelector("[data-copy-url]");
        if (link) {
          link.href = item.url;
          link.textContent = item.url;
        }
        if (open) open.href = item.url;
        if (copy) copy.dataset.copyUrl = item.url;
      }
    };
    let attempts = 0;
    const timer = window.setInterval(async () => {
      attempts += 1;
      if (attempts > 20) {
        clearInterval(timer);
        return;
      }
      try {
        const response = await fetch("/api/dsh/state", {
          headers: { Accept: "application/json" },
          cache: "no-store",
        });
        if (!response.ok) return;
        const state = await response.json();
        if (!state.token || state.token === rendered) return;
        clearInterval(timer);
        applyUrls(Array.isArray(state.urls) ? state.urls : []);
        urlList.dataset.dshToken = state.token;
      } catch (error) {
        /* 网络抖动时保持静默，下一轮再试 */
      }
    }, 2000);
  }

  checkVersion();
})();
