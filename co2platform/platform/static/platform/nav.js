// Menu drawer of 07 5.1 below the desktop width: the button "Menü" (suppliers: "Konto") opens a
// modal <dialog>. The menu and the account block are moved into it on opening and back to their
// place on closing, so each exists once in the page. The browser handles the focus trap and Esc;
// a click on the scrim closes, the focus returns to the button. Without a <dialog> the class "js"
// set by theme.js is removed again and the menu stays in the page. No innerHTML.
(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("menu-open");
    var drawer = document.getElementById("menu-drawer");
    var body = document.getElementById("menu-body");
    var close = document.getElementById("menu-close");
    if (!button || !drawer || !body || !close) {
      return;
    }
    if (typeof drawer.showModal !== "function") {
      document.documentElement.classList.remove("js");
      return;
    }

    var homes = Array.prototype.map.call(document.querySelectorAll("[data-drawer-part]"), function (node) {
      return { node: node, parent: node.parentNode, next: node.nextSibling };
    });

    function visible(element) {
      return window.getComputedStyle(element).display !== "none";
    }

    button.addEventListener("click", function () {
      homes.forEach(function (home) {
        body.appendChild(home.node);
      });
      drawer.showModal();
      button.setAttribute("aria-expanded", "true");
      var current = body.querySelector(".main-nav [aria-current]");
      if (current) {
        current.focus();
      }
    });

    drawer.addEventListener("close", function () {
      homes.forEach(function (home) {
        home.parent.insertBefore(home.node, home.next);
      });
      button.setAttribute("aria-expanded", "false");
      if (visible(button)) {
        button.focus();
      }
    });

    close.addEventListener("click", function () {
      drawer.close();
    });

    // The scrim is the ::backdrop of the dialog; a click on it reaches the dialog itself.
    drawer.addEventListener("click", function (event) {
      if (event.target === drawer) {
        drawer.close();
      }
    });

    // Widening the window past the desktop width shows the sidebar again.
    window.addEventListener("resize", function () {
      if (drawer.open && !visible(button)) {
        drawer.close();
      }
    });
  });
})();
