// Error display of 06 9.3: htmx swaps no 4xx/5xx answer except 409, 422 and 429; this file writes a
// short text into #alert instead and clears #status before each request. textContent only.
(function () {
  "use strict";

  function show(text) {
    var box = document.getElementById("alert");
    if (box) {
      box.textContent = text;
    }
  }

  document.addEventListener("htmx:beforeRequest", function () {
    var status = document.getElementById("status");
    if (status) {
      status.textContent = "";
    }
    show("");
  });

  document.addEventListener("htmx:responseError", function (event) {
    var code = event.detail && event.detail.xhr ? event.detail.xhr.status : 0;
    if (code === 403) {
      show("Für diese Aktion fehlt Ihnen die Berechtigung.");
    } else if (code === 404) {
      show("Diese Seite gibt es nicht oder Sie haben keinen Zugriff darauf.");
    } else {
      show("Die Anfrage ist fehlgeschlagen. Laden Sie die Seite neu.");
    }
  });

  document.addEventListener("htmx:sendError", function () {
    show("Keine Verbindung zum Server. Prüfen Sie die Verbindung und versuchen Sie es erneut.");
  });
})();
