(function () {
  "use strict";

  const canvas = document.getElementById("topo-canvas");
  const minimap = document.getElementById("topo-minimap");
  if (!canvas || !minimap) return;

  const ctx = canvas.getContext("2d");
  const mctx = minimap.getContext("2d");
  const layersBox = document.getElementById("topo-layers");
  const presetsBox = document.getElementById("topo-presets");
  const searchInput = document.getElementById("topo-search");
  const fitBtn = document.getElementById("topo-fit");
  const resetBtn = document.getElementById("topo-reset-layout");
  const drawer = document.getElementById("topo-drawer");
  const drawerTitle = document.getElementById("topo-drawer-title");
  const drawerBody = document.getElementById("topo-drawer-body");
  const drawerClose = document.getElementById("topo-drawer-close");

  const LAYER_COLORS = {
    compute: "#94a3b8",
    network: "#38bdf8",
    security: "#f87171",
    storage: "#a78bfa",
    ingress: "#34d399",
  };
  const STATUS_COLORS = {
    online: "#34d399",
    degraded: "#fbbf24",
    offline: "#f87171",
    stopped: "#64748b",
  };
  const NODE_W = 148;
  const NODE_H = 52;
  const STORAGE_KEY = "secops_topology_positions_v1";

  let graph = { groups: [], nodes: [], edges: [], layers: [], presets: [] };
  let activeLayers = new Set(["compute", "network", "security", "ingress"]);
  let cam = { x: 400, y: 120, zoom: 0.75 };
  let selected = null;
  let dragMode = null; // "pan" | "node"
  let dragNode = null;
  let dragStart = { x: 0, y: 0, camX: 0, camY: 0, nodeX: 0, nodeY: 0 };
  let pointerMoved = false;
  let highlightId = null;

  function getCsrfToken() {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.floor(rect.width * dpr));
    canvas.height = Math.max(1, Math.floor(rect.height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function worldToScreen(wx, wy) {
    const w = canvas.parentElement.clientWidth;
    const h = canvas.parentElement.clientHeight;
    return { x: (wx - cam.x) * cam.zoom + w / 2, y: (wy - cam.y) * cam.zoom + h / 2 };
  }

  function screenToWorld(sx, sy) {
    const w = canvas.parentElement.clientWidth;
    const h = canvas.parentElement.clientHeight;
    return { x: (sx - w / 2) / cam.zoom + cam.x, y: (sy - h / 2) / cam.zoom + cam.y };
  }

  function isNodeVisible(n) {
    const ls = Array.isArray(n.layers) && n.layers.length ? n.layers : ["compute"];
    return ls.some((l) => activeLayers.has(l));
  }

  function isEdgeVisible(e, nodeMap) {
    if (!activeLayers.has(e.layer)) return false;
    const a = nodeMap.get(e.source);
    const b = nodeMap.get(e.target);
    return Boolean(a && b && isNodeVisible(a) && isNodeVisible(b));
  }

  function fitToScreen() {
    const vis = graph.nodes.filter(isNodeVisible);
    if (!vis.length) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const n of vis) {
      minX = Math.min(minX, n.x - NODE_W);
      maxX = Math.max(maxX, n.x + NODE_W);
      minY = Math.min(minY, n.y - NODE_H);
      maxY = Math.max(maxY, n.y + NODE_H);
    }
    const w = canvas.parentElement.clientWidth;
    const h = canvas.parentElement.clientHeight;
    const bw = Math.max(200, maxX - minX);
    const bh = Math.max(200, maxY - minY);
    cam.x = (minX + maxX) / 2;
    cam.y = (minY + maxY) / 2;
    cam.zoom = Math.max(0.2, Math.min(1.6, Math.min((w - 140) / bw, (h - 180) / bh)));
  }

  function openInspector(item, kind) {
    selected = { item, kind };
    drawer.classList.add("open");
    drawerTitle.textContent = kind === "node" ? item.label : (item.label || "Link");
    drawerBody.innerHTML = "";
    const dl = document.createElement("dl");
    dl.className = "topo-kv";
    const rows = kind === "node"
      ? [
          ["ID", item.id],
          ["Group", item.group || "-"],
          ["Type", item.type || "-"],
          ["Role", item.role || "-"],
          ["Status", item.status || "-"],
          ["Alerts (24h)", String(item.alert_count_24h || 0)],
          ["Layers", (item.layers || []).join(", ")],
        ]
      : [
          ["Source", item.source],
          ["Target", item.target],
          ["Layer", item.layer],
          ["Label", item.label || "-"],
        ];
    if (kind === "node" && item.meta && typeof item.meta === "object") {
      for (const [k, v] of Object.entries(item.meta)) {
        if (v !== null && v !== undefined && v !== "") {
          rows.push([k, typeof v === "object" ? JSON.stringify(v) : String(v)]);
        }
      }
    }
    for (const [k, v] of rows) {
      const dt = document.createElement("dt");
      dt.textContent = k;
      const dd = document.createElement("dd");
      dd.textContent = v;
      dl.appendChild(dt);
      dl.appendChild(dd);
    }
    drawerBody.appendChild(dl);
  }

  function closeInspector() {
    selected = null;
    drawer.classList.remove("open");
  }

  function drawGrid(w, h) {
    const step = 48 * cam.zoom;
    if (step < 12) return;
    const ox = ((-cam.x * cam.zoom + w / 2) % step + step) % step;
    const oy = ((-cam.y * cam.zoom + h / 2) % step + step) % step;
    ctx.fillStyle = "rgba(148, 163, 184, 0.14)";
    for (let x = ox; x < w; x += step) {
      for (let y = oy; y < h; y += step) {
        ctx.fillRect(x, y, 1.5, 1.5);
      }
    }
  }

  function drawRoundedRect(c, x, y, w, h, r) {
    c.beginPath();
    c.moveTo(x + r, y);
    c.lineTo(x + w - r, y);
    c.quadraticCurveTo(x + w, y, x + w, y + r);
    c.lineTo(x + w, y + h - r);
    c.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    c.lineTo(x + r, y + h);
    c.quadraticCurveTo(x, y + h, x, y + h - r);
    c.lineTo(x, y + r);
    c.quadraticCurveTo(x, y, x + r, y);
    c.closePath();
  }

  function render(now) {
    const w = canvas.parentElement.clientWidth;
    const h = canvas.parentElement.clientHeight;
    ctx.clearRect(0, 0, w, h);
    drawGrid(w, h);

    const pulse = (Math.sin(now / 320) + 1) / 2;
    const nodeMap = new Map(graph.nodes.map((n) => [n.id, n]));

    ctx.save();
    ctx.translate(w / 2, h / 2);
    ctx.scale(cam.zoom, cam.zoom);
    ctx.translate(-cam.x, -cam.y);

    // Groups
    for (const g of graph.groups) {
      if (Array.isArray(g.layers) && g.layers.length && !g.layers.some((l) => activeLayers.has(l))) {
        continue;
      }
      drawRoundedRect(ctx, g.x, g.y, g.w, g.h, 14);
      ctx.fillStyle = "rgba(17, 24, 44, 0.42)";
      ctx.fill();
      ctx.strokeStyle = g.color || "#334155";
      ctx.globalAlpha = 0.55;
      ctx.lineWidth = 1.5 / cam.zoom;
      ctx.setLineDash([8, 6]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
      ctx.fillStyle = g.color || "#94a3b8";
      ctx.font = "600 13px system-ui, sans-serif";
      ctx.fillText(g.label, g.x + 14, g.y + 22);
    }

    // Edges
    for (const e of graph.edges) {
      if (!isEdgeVisible(e, nodeMap)) continue;
      const a = nodeMap.get(e.source);
      const b = nodeMap.get(e.target);
      const col = LAYER_COLORS[e.layer] || "#64748b";
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.strokeStyle = col;
      ctx.globalAlpha = selected && selected.kind === "edge" && selected.item.id === e.id ? 1 : 0.6;
      ctx.lineWidth = (selected && selected.kind === "edge" && selected.item.id === e.id ? 3.2 : 1.8) / cam.zoom;
      if (e.layer === "storage") ctx.setLineDash([6, 5]);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;

      if (e.label && cam.zoom >= 0.55) {
        const mx = (a.x + b.x) / 2;
        const my = (a.y + b.y) / 2;
        ctx.font = "500 10px system-ui, sans-serif";
        ctx.fillStyle = "#cbd5e1";
        ctx.textAlign = "center";
        ctx.fillText(e.label, mx, my - 4);
        ctx.textAlign = "left";
      }
    }

    // Nodes
    for (const n of graph.nodes) {
      if (!isNodeVisible(n)) continue;
      const x = n.x - NODE_W / 2;
      const y = n.y - NODE_H / 2;
      const stCol = STATUS_COLORS[n.status] || "#94a3b8";
      const hasAlert = (n.alert_count_24h || 0) > 0 && activeLayers.has("security");

      if (hasAlert) {
        drawRoundedRect(ctx, x - 4, y - 4, NODE_W + 8, NODE_H + 8, 12);
        ctx.strokeStyle = `rgba(248, 113, 113, ${0.25 + pulse * 0.6})`;
        ctx.lineWidth = 3 / cam.zoom;
        ctx.stroke();
      }

      drawRoundedRect(ctx, x, y, NODE_W, NODE_H, 9);
      ctx.fillStyle = highlightId === n.id ? "#1e3a5f" : "#161f38";
      ctx.fill();
      ctx.strokeStyle = selected && selected.kind === "node" && selected.item.id === n.id ? "#38bdf8" : stCol;
      ctx.lineWidth = (selected && selected.kind === "node" && selected.item.id === n.id ? 2.8 : 1.5) / cam.zoom;
      ctx.stroke();

      // Status dot
      ctx.beginPath();
      ctx.arc(x + 14, y + 18, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = stCol;
      ctx.fill();

      // Label
      ctx.fillStyle = "#f1f5f9";
      ctx.font = "600 11.5px system-ui, sans-serif";
      const lbl = (n.label || n.id).slice(0, 18);
      ctx.fillText(lbl, x + 25, y + 22);

      // Subtitle
      ctx.fillStyle = "#94a3b8";
      ctx.font = "400 10px system-ui, sans-serif";
      const sub = n.type === "storage"
        ? "storage"
        : `${n.type || "node"} · ${n.role || "infra"}`;
      ctx.fillText(sub.slice(0, 22), x + 12, y + 39);

      if (hasAlert) {
        ctx.beginPath();
        ctx.arc(x + NODE_W - 10, y + 10, 8, 0, Math.PI * 2);
        ctx.fillStyle = "#ef4444";
        ctx.fill();
        ctx.fillStyle = "#fff";
        ctx.font = "700 9px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(String(n.alert_count_24h), x + NODE_W - 10, y + 13);
        ctx.textAlign = "left";
      }
    }

    ctx.restore();
    renderMinimap();
    requestAnimationFrame(render);
  }

  function renderMinimap() {
    const mw = minimap.width;
    const mh = minimap.height;
    mctx.clearRect(0, 0, mw, mh);
    const vis = graph.nodes.filter(isNodeVisible);
    if (!vis.length) return;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const n of vis) {
      minX = Math.min(minX, n.x - 100);
      maxX = Math.max(maxX, n.x + 100);
      minY = Math.min(minY, n.y - 80);
      maxY = Math.max(maxY, n.y + 80);
    }
    const sx = mw / Math.max(200, maxX - minX);
    const sy = mh / Math.max(200, maxY - minY);
    const s = Math.min(sx, sy);
    const ox = (mw - (maxX - minX) * s) / 2;
    const oy = (mh - (maxY - minY) * s) / 2;

    for (const n of vis) {
      mctx.fillStyle = STATUS_COLORS[n.status] || "#94a3b8";
      mctx.fillRect(ox + (n.x - minX) * s - 2, oy + (n.y - minY) * s - 2, 4, 4);
    }
    const tl = screenToWorld(0, 0);
    const br = screenToWorld(canvas.parentElement.clientWidth, canvas.parentElement.clientHeight);
    mctx.strokeStyle = "#38bdf8";
    mctx.lineWidth = 1;
    mctx.strokeRect(
      ox + (tl.x - minX) * s,
      oy + (tl.y - minY) * s,
      (br.x - tl.x) * s,
      (br.y - tl.y) * s
    );
  }

  function hitTestNode(wx, wy) {
    for (let i = graph.nodes.length - 1; i >= 0; i--) {
      const n = graph.nodes[i];
      if (!isNodeVisible(n)) continue;
      if (wx >= n.x - NODE_W / 2 && wx <= n.x + NODE_W / 2 && wy >= n.y - NODE_H / 2 && wy <= n.y + NODE_H / 2) {
        return n;
      }
    }
    return null;
  }

  function hitTestEdge(wx, wy) {
    const nodeMap = new Map(graph.nodes.map((n) => [n.id, n]));
    for (const e of graph.edges) {
      if (!isEdgeVisible(e, nodeMap)) continue;
      const a = nodeMap.get(e.source);
      const b = nodeMap.get(e.target);
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const lenSq = dx * dx + dy * dy;
      if (!lenSq) continue;
      const t = Math.max(0, Math.min(1, ((wx - a.x) * dx + (wy - a.y) * dy) / lenSq));
      const px = a.x + t * dx;
      const py = a.y + t * dy;
      if (Math.hypot(wx - px, wy - py) < 8 / cam.zoom) return e;
    }
    return null;
  }

  function saveLocalPos(nodeKey, x, y) {
    try {
      const cur = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
      cur[nodeKey] = [x, y];
      localStorage.setItem(STORAGE_KEY, JSON.stringify(cur));
    } catch (_e) { /* ignore */ }
  }

  function persistNodePos(node) {
    saveLocalPos(node.id, Math.round(node.x), Math.round(node.y));
    fetch("/security/api/topology/layout/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
      },
      body: JSON.stringify({ node_key: node.id, x: Math.round(node.x), y: Math.round(node.y) }),
    }).catch(() => {});
  }

  canvas.addEventListener("pointerdown", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const sx = ev.clientX - rect.left;
    const sy = ev.clientY - rect.top;
    const wpt = screenToWorld(sx, sy);
    const node = hitTestNode(wpt.x, wpt.y);
    pointerMoved = false;
    dragStart = { x: sx, y: sy, camX: cam.x, camY: cam.y, nodeX: node ? node.x : 0, nodeY: node ? node.y : 0 };
    if (node) {
      dragMode = "node";
      dragNode = node;
    } else {
      dragMode = "pan";
      dragNode = null;
    }
    canvas.classList.add("dragging");
    canvas.setPointerCapture(ev.pointerId);
  });

  canvas.addEventListener("pointermove", (ev) => {
    if (!dragMode) return;
    const rect = canvas.getBoundingClientRect();
    const sx = ev.clientX - rect.left;
    const sy = ev.clientY - rect.top;
    const dx = sx - dragStart.x;
    const dy = sy - dragStart.y;
    if (Math.hypot(dx, dy) > 4) pointerMoved = true;
    if (dragMode === "pan") {
      cam.x = dragStart.camX - dx / cam.zoom;
      cam.y = dragStart.camY - dy / cam.zoom;
    } else if (dragMode === "node" && dragNode) {
      dragNode.x = dragStart.nodeX + dx / cam.zoom;
      dragNode.y = dragStart.nodeY + dy / cam.zoom;
    }
  });

  canvas.addEventListener("pointerup", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const wpt = screenToWorld(ev.clientX - rect.left, ev.clientY - rect.top);
    if (dragMode === "node" && dragNode && pointerMoved) {
      persistNodePos(dragNode);
    } else if (!pointerMoved) {
      const node = hitTestNode(wpt.x, wpt.y);
      if (node) {
        openInspector(node, "node");
      } else {
        const edge = hitTestEdge(wpt.x, wpt.y);
        if (edge) openInspector(edge, "edge");
        else closeInspector();
      }
    }
    dragMode = null;
    dragNode = null;
    canvas.classList.remove("dragging");
  });

  canvas.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const sx = ev.clientX - rect.left;
    const sy = ev.clientY - rect.top;
    const before = screenToWorld(sx, sy);
    const factor = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
    cam.zoom = Math.max(0.18, Math.min(2.6, cam.zoom * factor));
    const after = screenToWorld(sx, sy);
    cam.x += before.x - after.x;
    cam.y += before.y - after.y;
  }, { passive: false });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "/" && document.activeElement !== searchInput) {
      ev.preventDefault();
      searchInput.focus();
    } else if (ev.key === "Escape") {
      closeInspector();
      searchInput.blur();
    }
  });

  if (searchInput) {
    searchInput.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      const q = searchInput.value.trim().toLowerCase();
      if (!q) return;
      const match = graph.nodes.find((n) => (n.label || "").toLowerCase().includes(q) || (n.id || "").toLowerCase().includes(q));
      if (match) {
        cam.x = match.x;
        cam.y = match.y;
        cam.zoom = Math.max(cam.zoom, 1.0);
        highlightId = match.id;
        openInspector(match, "node");
        setTimeout(() => { if (highlightId === match.id) highlightId = null; }, 2200);
      }
    });
  }

  if (fitBtn) fitBtn.addEventListener("click", fitToScreen);
  if (resetBtn) resetBtn.addEventListener("click", () => { localStorage.removeItem(STORAGE_KEY); loadTopology(); });
  if (drawerClose) drawerClose.addEventListener("click", closeInspector);

  function buildControls() {
    layersBox.innerHTML = "";
    for (const l of graph.layers || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "topo-layer-pill" + (activeLayers.has(l.id) ? " active" : "");
      btn.textContent = l.label;
      btn.addEventListener("click", () => {
        if (activeLayers.has(l.id)) activeLayers.delete(l.id);
        else activeLayers.add(l.id);
        btn.classList.toggle("active");
      });
      layersBox.appendChild(btn);
    }

    presetsBox.innerHTML = "";
    for (const p of graph.presets || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "topo-btn";
      btn.textContent = p.label;
      btn.addEventListener("click", () => {
        cam.x = p.x;
        cam.y = p.y;
        cam.zoom = p.zoom;
      });
      presetsBox.appendChild(btn);
    }
  }

  function loadTopology() {
    fetch("/security/api/topology/")
      .then((r) => r.json())
      .then((data) => {
        graph = data;
        // Overlay localStorage positions only as fallback before server sync
        let local = {};
        try { local = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}"); } catch (_e) { local = {}; }
        for (const n of graph.nodes || []) {
          if (local[n.id]) {
            n.x = local[n.id][0];
            n.y = local[n.id][1];
          }
        }
        buildControls();
        fitToScreen();
      })
      .catch(() => {});
  }

  document.addEventListener("secops:snapshot", loadTopology);
  window.addEventListener("resize", resize);
  resize();
  loadTopology();
  requestAnimationFrame(render);
})();
