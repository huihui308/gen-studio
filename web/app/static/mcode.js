// MiniMax Code page: poll running jobs; reload once a directory finishes adding.
(() => {
  const page = document.querySelector("[data-mcode-page]");
  if (!page) return;

  document.querySelectorAll("form [data-confirm]").forEach((button) => {
    button.addEventListener("click", (event) => {
      if (!window.confirm(button.dataset.confirm)) event.preventDefault();
    });
  });

  const terminal = new Set(["ok", "error"]);
  const seen = new Set();
  document.querySelectorAll("[data-job-id]").forEach((row) => {
    const badge = row.querySelector(".chip");
    if (badge && terminal.has(badge.dataset.state)) seen.add(row.dataset.jobId);
  });

  let reloading = false;

  async function tick() {
    if (reloading) return;
    try {
      const response = await fetch("/api/mcode/state", {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!response.ok) return;
      const data = await response.json();
      const jobs = Array.isArray(data.jobs) ? data.jobs : [];
      const busy = jobs.some((job) => !terminal.has(job.status));
      for (const job of jobs) {
        if (terminal.has(job.status) && !seen.has(job.id)) {
          reloading = true;
          window.location.reload();
          return;
        }
      }
      if (!busy) clearInterval(timer);
    } catch (error) {
      /* 网络抖动时保持静默，下一轮再试 */
    }
  }

  const timer = window.setInterval(tick, 2500);
  tick();
})();
