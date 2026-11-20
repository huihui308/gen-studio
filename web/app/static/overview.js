/* Device overview: refresh the server-rendered snapshot every 5 seconds.
   The snapshot comes from the same collector as the initial page, so the
   browser never computes or fabricates metrics. */
(function () {
  "use strict";

  var REFRESH_MS = 5000;
  var root = document.getElementById("overview-root");
  var pollState = document.getElementById("overview-state");
  if (!root) {
    return;
  }

  var inFlight = false;
  var timer = null;

  function setPollState(kind, text) {
    if (!pollState) {
      return;
    }
    pollState.setAttribute("data-state", kind);
    pollState.textContent = text;
  }

  function refresh() {
    if (inFlight) {
      return;
    }
    inFlight = true;
    window
      .fetch("/overview/partial", {
        method: "GET",
        credentials: "same-origin",
        headers: { Accept: "text/html" },
        cache: "no-store"
      })
      .then(function (response) {
        /* An expired session on an HTML route is a 303 to /login, which the
           browser follows transparently; response.redirected is the only
           reliable signal (fetch would otherwise hand back the login page). */
        if (response.redirected && /\/login(\?|$)/.test(response.url)) {
          window.location.assign("/login?next=%2Foverview");
          throw new Error("unauthenticated");
        }
        if (!response.ok) {
          throw new Error("HTTP " + response.status);
        }
        return response.text();
      })
      .then(function (html) {
        root.innerHTML = html;
        setPollState("ok", "已同步 " + new Date().toLocaleTimeString("zh-CN", { hour12: false }));
      })
      .catch(function (err) {
        if (err && err.message === "unauthenticated") {
          return;
        }
        setPollState("error", "刷新失败，显示上次结果");
      })
      .then(function () {
        inFlight = false;
      });
  }

  function schedule() {
    if (timer) {
      window.clearTimeout(timer);
    }
    timer = window.setTimeout(function () {
      if (document.hidden) {
        schedule();
        return;
      }
      refresh();
      schedule();
    }, REFRESH_MS);
  }

  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) {
      refresh();
      schedule();
    }
  });

  refresh();
  schedule();
})();
