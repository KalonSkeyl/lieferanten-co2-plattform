// Colour scheme: the choice of the toggle in the header is kept in localStorage and set as data-theme
// ("light" or "dark") on <html>. Without a choice the system setting decides (CSS prefers-color-scheme).
// Loaded in <head> without defer so the scheme is set before the first paint. No innerHTML.
// It also sets the class "js" on <html> for the menu layout of app.css.
(function () {
  "use strict";

  var KEY = "co2-theme";
  var root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function stored() {
    try {
      var value = window.localStorage.getItem(KEY);
      return value === "light" || value === "dark" ? value : null;
    } catch (error) {
      return null;
    }
  }

  function save(value) {
    try {
      window.localStorage.setItem(KEY, value);
    } catch (error) {
      // Private mode: the choice then only lasts for this page.
    }
  }

  function isDark() {
    var choice = root.getAttribute("data-theme");
    if (choice === "dark") {
      return true;
    }
    if (choice === "light") {
      return false;
    }
    return media !== null && media.matches;
  }

  // Marks that scripts run, before the first paint: below the desktop width the menu then waits
  // behind its button (nav.js) instead of standing open above the content.
  root.classList.add("js");

  var initial = stored();
  if (initial !== null) {
    root.setAttribute("data-theme", initial);
  }

  function sync(button) {
    button.setAttribute("aria-pressed", isDark() ? "true" : "false");
  }

  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("theme-toggle");
    if (!button) {
      return;
    }
    button.hidden = false;
    sync(button);
    button.addEventListener("click", function () {
      var next = isDark() ? "light" : "dark";
      root.setAttribute("data-theme", next);
      save(next);
      sync(button);
    });
    if (media !== null && media.addEventListener) {
      media.addEventListener("change", function () {
        sync(button);
      });
    }
  });
})();
