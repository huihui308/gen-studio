"use strict";

(function () {
  var refresh = document.getElementById("mcp-refresh");
  if (refresh) {
    refresh.addEventListener("click", function () {
      window.location.reload();
    });
  }

  document.querySelectorAll("button[data-confirm]").forEach(function (button) {
    button.addEventListener("click", function (event) {
      if (!window.confirm(button.getAttribute("data-confirm"))) {
        event.preventDefault();
      }
    });
  });

  var details = document.querySelector("details[data-mcp-logs-url]");
  if (!details) return;
  var output = details.querySelector("[data-mcp-log-output]");
  var loading = false;

  details.addEventListener("toggle", async function () {
    if (!details.open || details.dataset.loaded === "1" || loading) return;
    loading = true;
    output.textContent = "正在读取最近日志…";
    try {
      var response = await fetch(details.dataset.mcpLogsUrl, {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      if (response.status === 401) {
        window.location.assign("/login?next=%2Fmcp");
        return;
      }
      var data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || "HTTP " + response.status);
      }
      var lines = Array.isArray(data.lines) ? data.lines : [];
      output.textContent = lines.length ? lines.join("\n") : "暂无日志。";
      details.dataset.loaded = "1";
    } catch (error) {
      output.textContent = "日志读取失败：" + error.message;
    } finally {
      loading = false;
    }
  });
})();
