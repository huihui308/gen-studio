(function () {
  "use strict";

  var STORAGE_KEY = "gen-studio-theme";
  var root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function storedTheme() {
    try {
      var value = window.localStorage.getItem(STORAGE_KEY);
      return value === "dark" || value === "light" ? value : null;
    } catch (err) {
      return null;
    }
  }

  function initialTheme() {
    return storedTheme() || (media && media.matches ? "dark" : "light");
  }

  function applyTheme(theme) {
    var dark = theme === "dark";
    root.setAttribute("data-theme", dark ? "dark" : "light");
    var button = document.getElementById("theme-toggle");
    if (!button) {
      return;
    }
    var label = dark ? "切换至浅色主题" : "切换至深色主题";
    button.setAttribute("aria-pressed", dark ? "true" : "false");
    button.setAttribute("aria-label", label);
    button.setAttribute("title", label);
  }

  applyTheme(initialTheme());

  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("theme-toggle");
    if (!button) {
      return;
    }
    applyTheme(root.getAttribute("data-theme") || "light");
    button.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      try {
        window.localStorage.setItem(STORAGE_KEY, next);
      } catch (err) {
        /* A blocked storage API must not break the toggle. */
      }
      applyTheme(next);
    });
  });
})();
