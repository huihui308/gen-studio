(() => {
  "use strict";

  const root = document.querySelector("[data-opencode-root]");
  if (!root) return;

  const tabs = Array.from(document.querySelectorAll("[data-opencode-tab]"));
  const panels = Array.from(document.querySelectorAll("[data-opencode-panel]"));

  function selectTab(name) {
    tabs.forEach((tab) => {
      const selected = tab.dataset.opencodeTab === name;
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.tabIndex = selected ? 0 : -1;
    });
    panels.forEach((panel) => {
      panel.hidden = panel.dataset.opencodePanel !== name;
    });
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => selectTab(tab.dataset.opencodeTab));
    tab.addEventListener("keydown", (event) => {
      let next = null;
      if (event.key === "ArrowRight" || event.key === "ArrowDown") {
        next = tabs[(index + 1) % tabs.length];
      } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
        next = tabs[(index - 1 + tabs.length) % tabs.length];
      } else if (event.key === "Home") {
        next = tabs[0];
      } else if (event.key === "End") {
        next = tabs[tabs.length - 1];
      }
      if (!next) return;
      event.preventDefault();
      selectTab(next.dataset.opencodeTab);
      next.focus();
    });
  });

  async function copyText(text) {
    if (window.isSecureContext && navigator.clipboard) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        /* fall through */
      }
    }
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
    document.body.removeChild(area);
    if (!copied) window.prompt("浏览器未放行剪贴板，请手动复制：", text);
    return copied;
  }

  async function flash(button, ok) {
    const original = button.textContent;
    button.textContent = ok ? "已复制" : "请手动复制";
    setTimeout(() => { button.textContent = original; }, 1500);
  }

  document.querySelectorAll("[data-copy-value]").forEach((button) => {
    button.addEventListener("click", async () => {
      await flash(button, await copyText(button.dataset.copyValue));
    });
  });

  const password = document.getElementById("opencode-password");
  const passwordToggle = document.getElementById("opencode-password-toggle");
  const passwordCopy = document.getElementById("opencode-password-copy");
  let passwordShown = false;
  passwordToggle?.addEventListener("click", () => {
    passwordShown = !passwordShown;
    password.textContent = passwordShown ? password.dataset.password : password.dataset.masked;
    passwordToggle.textContent = passwordShown ? "隐藏" : "显示";
  });
  passwordCopy?.addEventListener("click", async () => {
    await flash(passwordCopy, await copyText(password.dataset.password));
  });

  document.querySelectorAll("button[data-confirm]").forEach((button) => {
    button.addEventListener("click", (event) => {
      if (!window.confirm(button.dataset.confirm)) event.preventDefault();
    });
  });

  const currentEl = document.getElementById("opencode-upgrade-current");
  const latestEl = document.getElementById("opencode-upgrade-latest");
  const chip = document.getElementById("opencode-upgrade-chip");
  const checkButton = document.getElementById("opencode-upgrade-check");
  const upgradeButton = document.getElementById("opencode-upgrade-start");
  const logEl = document.getElementById("opencode-upgrade-log");
  const csrf = document.getElementById("opencode-upgrade-csrf");
  let latest = null;
  let checking = false;
  let upgrading = false;
  let pollTimer = null;

  function setChip(text, state) {
    chip.textContent = text;
    if (state) chip.dataset.state = state;
    else delete chip.dataset.state;
  }

  function showLog(text) {
    logEl.hidden = !text;
    logEl.textContent = text || "";
    logEl.scrollTop = logEl.scrollHeight;
  }

  function applyVersion(info) {
    if (info.current) currentEl.textContent = info.current;
    latest = info.latest || null;
    latestEl.textContent = latest || "未知";
    if (info.error) {
      setChip("检查失败", "error");
      latestEl.textContent = "检查失败";
      upgradeButton.disabled = true;
      showLog(info.error);
      return;
    }
    if (!latest) {
      setChip("未检查", "");
      upgradeButton.disabled = true;
      return;
    }
    if (info.updateAvailable) {
      setChip("有新版本", "warn");
      upgradeButton.textContent = "升级到 " + latest;
      upgradeButton.disabled = upgrading;
    } else {
      setChip("已是最新版本", "ok");
      upgradeButton.textContent = "升级并重启";
      upgradeButton.disabled = true;
    }
  }

  async function checkVersion() {
    if (checking || upgrading) return;
    checking = true;
    checkButton.disabled = true;
    setChip("检查中…", "");
    try {
      const response = await fetch("/api/opencode/version", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
      applyVersion(data);
    } catch (error) {
      setChip("检查失败", "error");
      latestEl.textContent = "检查失败";
      upgradeButton.disabled = true;
      showLog(String(error.message || error));
    } finally {
      checking = false;
      checkButton.disabled = upgrading;
    }
  }

  function stopPolling() {
    if (pollTimer !== null) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  async function pollState() {
    try {
      const response = await fetch("/api/opencode/upgrade/state", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) return;
      const state = await response.json();
      showLog(state.log || "");
      if (state.running) {
        setChip("升级中…", "warn");
        upgradeButton.textContent = "升级中…";
        return;
      }
      stopPolling();
      upgrading = false;
      checkButton.disabled = false;
      if (state.error) {
        setChip("升级失败", "error");
        upgradeButton.textContent = "升级并重启";
        upgradeButton.disabled = !latest;
      } else if (state.finished_at) {
        setChip("已升级到 " + state.verified_version, "ok");
        currentEl.textContent = state.verified_version || state.current || "未知";
        latestEl.textContent = state.verified_version || latest || "未知";
        upgradeButton.disabled = true;
        setTimeout(() => window.location.reload(), 800);
      }
    } catch {
      /* retry on the next interval */
    }
  }

  upgradeButton?.addEventListener("click", async () => {
    if (!latest || upgrading) return;
    if (!window.confirm("确认将 OpenCode 升级到 " + latest + " 并重启服务？")) return;
    upgrading = true;
    checkButton.disabled = true;
    upgradeButton.disabled = true;
    setChip("升级中…", "warn");
    showLog("");
    const body = new FormData();
    body.append("version", latest);
    body.append("csrf_token", csrf.value);
    try {
      const response = await fetch("/api/opencode/upgrade", { method: "POST", body });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "HTTP " + response.status);
      showLog(data.log || "");
      pollTimer = setInterval(pollState, 1200);
    } catch (error) {
      upgrading = false;
      checkButton.disabled = false;
      setChip("升级失败", "error");
      showLog(String(error.message || error));
    }
  });

  checkButton?.addEventListener("click", checkVersion);

  setInterval(async () => {
    if (document.hidden || upgrading) return;
    try {
      const response = await fetch("/api/opencode/state", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) return;
      const state = await response.json();
      const versionChanged = (state.version || "") !== root.dataset.version;
      const activeChanged = (state.active ? "1" : "0") !== root.dataset.active;
      if (versionChanged || activeChanged) window.location.reload();
    } catch {
      /* next interval */
    }
  }, 10000);

  checkVersion();
})();
