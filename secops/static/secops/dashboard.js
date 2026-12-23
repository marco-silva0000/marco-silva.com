(function () {
  "use strict";

  const statusPill = document.getElementById("soc-ws-status");
  if (!statusPill) return;

  function setStatus(label, ok) {
    statusPill.textContent = label;
    statusPill.style.color = ok ? "#34d399" : "#94a3b8";
  }

  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = proto + "//" + window.location.host + "/ws/security/live/";
  let retryDelay = 3000;

  function connect() {
    let ws;
    try {
      ws = new WebSocket(wsUrl);
    } catch (_e) {
      setStatus("polling", false);
      return;
    }

    ws.onopen = function () {
      retryDelay = 3000;
      setStatus("live ws", true);
    };

    ws.onmessage = function (ev) {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "snapshot") {
          setStatus("updated " + new Date().toLocaleTimeString(), true);
          document.dispatchEvent(new CustomEvent("secops:snapshot", { detail: msg.data }));
        }
      } catch (_e) {
        /* ignore malformed ws message */
      }
    };

    ws.onclose = function (ev) {
      if (ev.code === 4404) {
        setStatus("offline", false);
        return;
      }
      setStatus("reconnecting", false);
      setTimeout(connect, retryDelay);
      retryDelay = Math.min(retryDelay * 1.5, 30000);
    };

    ws.onerror = function () {
      ws.close();
    };
  }

  connect();
})();
