/**
 * FILM FORCE — Obsidian-style interactive force-directed story & production graph.
 * Zero external dependencies. High-DPI HTML5 Canvas with mouse/touch drag, pan, zoom,
 * hover-neighborhood illumination, category filters, and clean lifecycle teardown.
 */

const NODE_COLORS = {
  film: "#DFC05B",
  day: "#E5C65D",
  magic: "#E29578",
  night: "#7CA4EC",
  character: "#C9D6EE",
  location: "#5AB8B4",
  sfx: "#EC8B88",
};

function lightClass(tod) {
  const t = String(tod || "").toUpperCase();
  if (t.includes("NIGHT")) return "night";
  if (["DAWN", "DUSK", "SUNSET", "SUNRISE", "MAGIC"].some((w) => t.includes(w))) return "magic";
  return "day";
}

export function buildProjectGraph(project) {
  const nodes = [];
  const edges = [];
  const nodeMap = new Map();

  function addNode(n) {
    if (!nodeMap.has(n.id)) {
      nodeMap.set(n.id, n);
      nodes.push(n);
    }
    return nodeMap.get(n.id);
  }

  function addEdge(sourceId, targetId, kind = "link") {
    edges.push({ source: sourceId, target: targetId, kind });
  }

  const title = project.title || "FILM";
  const scenes = (project.script && project.script.scenes) || [];
  const breakdowns = new Map(((project.breakdowns) || []).map((b) => [b.scene_number, b]));
  const shotlists = new Map(((project.shotlists) || []).map((s) => [s.scene_number, s]));
  const dayByScene = new Map();
  for (const d of (project.schedule && project.schedule.days) || []) {
    for (const scNum of d.scenes || []) {
      const prev = dayByScene.get(scNum) || [];
      prev.push(d.day);
      dayByScene.set(scNum, prev);
    }
  }

  // Central film node
  addNode({
    id: "film:root",
    kind: "film",
    label: title,
    radius: 17,
    color: NODE_COLORS.film,
    x: 0,
    y: 0,
    vx: 0,
    vy: 0,
    fixed: false,
    meta: {
      title,
      subtitle: `${scenes.length} scenes • ${((project.schedule && project.schedule.days) || []).length} shoot days`,
      details: [
        `Status: ${(project.schedule && project.schedule.status) || "-"}`,
        `Budget: ${(project.budget && project.budget.currency) || "USD"} ${Number((project.budget && project.budget.grand_total) || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
        `Style: ${project.style || "Unspecified"}`,
      ],
    },
  });

  // Ring seed positions so graph unfolds gracefully immediately
  const sceneCount = Math.max(1, scenes.length);
  scenes.forEach((sc, idx) => {
    const angle = (idx / sceneCount) * Math.PI * 2 - Math.PI / 2;
    const dist = 128;
    const kd = lightClass(sc.time_of_day);
    const bd = breakdowns.get(sc.number) || {};
    const sl = shotlists.get(sc.number) || {};
    const cx = Number(bd.complexity || 1);
    const scDays = dayByScene.get(sc.number) || [];
    const scId = `sc:${sc.number}`;

    addNode({
      id: scId,
      kind: "scene",
      light: kd,
      sceneNumber: sc.number,
      label: `Sc ${sc.number}`,
      sublabel: sc.location || "",
      radius: 8.5 + cx * 1.35,
      color: NODE_COLORS[kd],
      x: Math.cos(angle) * dist,
      y: Math.sin(angle) * dist,
      vx: 0,
      vy: 0,
      meta: {
        title: `Sc ${sc.number}: ${sc.heading}`,
        subtitle: `${kd.toUpperCase()} • Complexity ${cx}/5 • ${scDays.length ? `Day ${scDays.join(", ")}` : "Unscheduled"}`,
        details: [
          `Shots: ${(sl.shots || []).length} (${String(sl.approval_status || "pending").replace("_", " ")})`,
          `Cast: ${(bd.cast && bd.cast.length ? bd.cast : sc.characters || []).join(", ") || "Silent / Visual"}`,
          bd.sfx && bd.sfx.length ? `SFX: ${bd.sfx.join(", ")}` : null,
          bd.safety_notes && bd.safety_notes.length ? `Safety: ${bd.safety_notes.join(" • ")}` : null,
        ].filter(Boolean),
        sceneNumber: sc.number,
      },
    });
    addEdge("film:root", scId, "core");

    // Location node
    const locName = (sc.location || "").trim();
    if (locName) {
      const locId = `loc:${locName.toLowerCase()}`;
      if (!nodeMap.has(locId)) {
        const a = angle + 0.25;
        addNode({
          id: locId,
          kind: "location",
          label: locName,
          radius: 7.5,
          color: NODE_COLORS.location,
          x: Math.cos(a) * 218,
          y: Math.sin(a) * 218,
          vx: 0,
          vy: 0,
          meta: {
            title: locName,
            subtitle: "Location Hub",
            details: [],
          },
        });
      }
      const ln = nodeMap.get(locId);
      ln.meta.details.push(`Sc ${sc.number} (${kd.toUpperCase()})`);
      ln.radius = Math.min(13, 6.5 + ln.meta.details.length * 1.4);
      addEdge(scId, locId, "location");
    }

    // Character nodes
    const chars = Array.from(new Set([...(sc.characters || []), ...(bd.cast || [])].map((c) => c.trim().toUpperCase()).filter(Boolean)));
    chars.forEach((ch, ci) => {
      const chId = `char:${ch}`;
      if (!nodeMap.has(chId)) {
        const a = angle - 0.35 + ci * 0.18;
        addNode({
          id: chId,
          kind: "character",
          label: ch,
          radius: 7,
          color: NODE_COLORS.character,
          x: Math.cos(a) * 238,
          y: Math.sin(a) * 238,
          vx: 0,
          vy: 0,
          meta: {
            title: ch,
            subtitle: "Cast Character",
            details: [],
          },
        });
      }
      const cn = nodeMap.get(chId);
      cn.meta.details.push(`Appears in Sc ${sc.number}`);
      cn.radius = Math.min(13.5, 6 + cn.meta.details.length * 1.0);
      addEdge(scId, chId, "cast");
    });

    // SFX / Hazard nodes
    const hazards = [...new Set([...(bd.sfx || []), ...(bd.vehicles || []), ...(bd.stunts || [])].map((x) => x.trim().toLowerCase()).filter(Boolean))];
    hazards.forEach((hz, hi) => {
      const hzId = `sfx:${hz}`;
      if (!nodeMap.has(hzId)) {
        const a = angle + 0.42 + hi * 0.16;
        addNode({
          id: hzId,
          kind: "sfx",
          label: hz,
          radius: 5.8,
          color: NODE_COLORS.sfx,
          x: Math.cos(a) * 268,
          y: Math.sin(a) * 268,
          vx: 0,
          vy: 0,
          meta: {
            title: hz.toUpperCase(),
            subtitle: "SFX / Vehicle / Safety Element",
            details: [],
          },
        });
      }
      nodeMap.get(hzId).meta.details.push(`Required in Sc ${sc.number}`);
      addEdge(scId, hzId, "sfx");
    });
  });

  return { nodes, edges };
}

export function mountObsidianGraph(canvas, project, { onSelect, filters = null } = {}) {
  const ctx = canvas.getContext("2d");
  const { nodes, edges } = buildProjectGraph(project);

  // Build adjacency map for instant Obsidian-style neighbor highlighting
  const adj = new Map();
  for (const n of nodes) adj.set(n.id, new Set([n.id]));
  for (const e of edges) {
    adj.get(e.source)?.add(e.target);
    adj.get(e.target)?.add(e.source);
  }

  const state = {
    width: 800,
    height: 520,
    dpr: Math.min(window.devicePixelRatio || 1, 2),
    panX: 0,
    panY: 0,
    zoom: 1,
    hoveredId: null,
    selectedId: null,
    draggingNode: null,
    panning: false,
    lastX: 0,
    lastY: 0,
    moved: false,
    showLabels: true,
    paused: false,
    filters: filters || { film: true, scene: true, character: true, location: true, sfx: true },
    rafId: 0,
    disposed: false,
    tick: 0,
  };

  function visible(n) {
    return Boolean(state.filters[n.kind] ?? true);
  }

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    state.width = Math.max(260, Math.floor(rect.width));
    state.height = Math.max(320, Math.floor(rect.height));
    state.dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = state.width * state.dpr;
    canvas.height = state.height * state.dpr;
    canvas.style.width = `${state.width}px`;
    canvas.style.height = `${state.height}px`;
  }

  function worldToScreen(x, y) {
    return {
      sx: state.width / 2 + state.panX + x * state.zoom,
      sy: state.height / 2 + state.panY + y * state.zoom,
    };
  }

  function screenToWorld(sx, sy) {
    return {
      wx: (sx - state.width / 2 - state.panX) / state.zoom,
      wy: (sy - state.height / 2 - state.panY) / state.zoom,
    };
  }

  function pickNode(sx, sy) {
    const { wx, wy } = screenToWorld(sx, sy);
    let best = null;
    let bestDist = Infinity;
    for (const n of nodes) {
      if (!visible(n)) continue;
      const dx = n.x - wx;
      const dy = n.y - wy;
      const dist = Math.hypot(dx, dy);
      const hitR = n.radius + 9 / state.zoom;
      if (dist <= hitR && dist < bestDist) {
        best = n;
        bestDist = dist;
      }
    }
    return best;
  }

  function stepPhysics() {
    const visNodes = nodes.filter(visible);
    const nLen = visNodes.length;
    const nodeById = new Map(nodes.map((n) => [n.id, n]));

    // Repulsion between visible nodes
    for (let i = 0; i < nLen; i++) {
      const a = visNodes[i];
      for (let j = i + 1; j < nLen; j++) {
        const b = visNodes[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 1) {
          dx = (Math.random() - 0.5) * 2;
          dy = (Math.random() - 0.5) * 2;
          d2 = 4;
        }
        const dist = Math.sqrt(d2);
        const force = 2200 / d2;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        a.vx -= fx;
        a.vy -= fy;
        b.vx += fx;
        b.vy += fy;
      }
    }

    // Spring attraction along edges
    for (const e of edges) {
      const a = nodeById.get(e.source);
      const b = nodeById.get(e.target);
      if (!a || !b || !visible(a) || !visible(b)) continue;
      const target = e.kind === "core" ? 116 : e.kind === "location" ? 102 : e.kind === "cast" ? 114 : 88;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.max(1, Math.hypot(dx, dy));
      const k = (dist - target) * 0.022;
      const fx = (dx / dist) * k;
      const fy = (dy / dist) * k;
      a.vx += fx;
      a.vy += fy;
      b.vx -= fx;
      b.vy -= fy;
    }

      // Gentle centering gravity + damping
    for (const n of visNodes) {
      if (state.draggingNode === n) {
        n.vx = 0;
        n.vy = 0;
        continue;
      }
      if (!Number.isFinite(n.x) || !Number.isFinite(n.y)) { n.x = 0; n.y = 0; }
      if (!Number.isFinite(n.vx) || !Number.isFinite(n.vy)) { n.vx = 0; n.vy = 0; }
      const g = n.kind === "film" ? 0.032 : 0.0045;
      n.vx -= n.x * g;
      n.vy -= n.y * g;
      n.vx *= 0.84;
      n.vy *= 0.84;
      n.x += Math.max(-8, Math.min(8, n.vx));
      n.y += Math.max(-8, Math.min(8, n.vy));
    }
  }

  function draw() {
    ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
    ctx.clearRect(0, 0, state.width, state.height);

    // Subtle Obsidian dot-grid background synced with pan/zoom
    const grid = 28 * Math.max(0.6, Math.min(1.6, state.zoom));
    const ox = ((state.width / 2 + state.panX) % grid + grid) % grid;
    const oy = ((state.height / 2 + state.panY) % grid + grid) % grid;
    ctx.fillStyle = "rgba(155, 184, 232, 0.09)";
    for (let x = ox; x < state.width; x += grid) {
      for (let y = oy; y < state.height; y += grid) {
        ctx.fillRect(x, y, 1.3, 1.3);
      }
    }

    const focusId = state.hoveredId || state.selectedId;
    const focusSet = focusId ? adj.get(focusId) : null;
    const nodeById = new Map(nodes.map((n) => [n.id, n]));

    // Draw edges
    for (const e of edges) {
      const a = nodeById.get(e.source);
      const b = nodeById.get(e.target);
      if (!a || !b || !visible(a) || !visible(b)) continue;
      const p1 = worldToScreen(a.x, a.y);
      const p2 = worldToScreen(b.x, b.y);
      const connected = focusSet && (a.id === focusId || b.id === focusId);

      ctx.beginPath();
      ctx.moveTo(p1.sx, p1.sy);
      ctx.lineTo(p2.sx, p2.sy);
      if (focusSet) {
        if (connected) {
          ctx.strokeStyle = a.id === focusId ? a.color : b.color;
          ctx.globalAlpha = 0.72;
          ctx.lineWidth = 1.65;
        } else {
          ctx.strokeStyle = "rgba(143, 163, 196, 0.25)";
          ctx.globalAlpha = 0.14;
          ctx.lineWidth = 0.9;
        }
      } else {
        ctx.strokeStyle = e.kind === "core" ? "rgba(223, 192, 91, 0.34)" : "rgba(143, 163, 196, 0.28)";
        ctx.globalAlpha = e.kind === "core" ? 0.55 : 0.42;
        ctx.lineWidth = e.kind === "core" ? 1.25 : 0.95;
      }
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    // Draw nodes
    for (const n of nodes) {
      if (!visible(n)) continue;
      const p = worldToScreen(n.x, n.y);
      const r = n.radius * Math.max(0.75, Math.min(1.5, state.zoom));
      const inFocus = !focusSet || focusSet.has(n.id);
      const isActive = n.id === state.hoveredId || n.id === state.selectedId;

      ctx.save();
      ctx.globalAlpha = inFocus ? 1 : 0.18;

      // Ambient obsidian glow halo
      if (isActive || n.kind === "film" || (focusSet && inFocus)) {
        const glowR = isActive ? r * 2.9 : n.kind === "film" ? r * 2.6 : r * 2.0;
        const grad = ctx.createRadialGradient(p.sx, p.sy, r * 0.2, p.sx, p.sy, glowR);
        grad.addColorStop(0, n.color);
        grad.addColorStop(1, "rgba(0,0,0,0)");
        ctx.globalAlpha = isActive ? 0.42 : n.kind === "film" ? 0.28 : 0.18;
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, glowR, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = inFocus ? 1 : 0.18;
      }

      // Node geometry by category (subtle visual semantics)
      ctx.fillStyle = n.color;
      ctx.beginPath();
      if (n.kind === "sfx") {
        // Diamond for SFX/safety elements
        ctx.moveTo(p.sx, p.sy - r * 1.15);
        ctx.lineTo(p.sx + r * 1.15, p.sy);
        ctx.lineTo(p.sx, p.sy + r * 1.15);
        ctx.lineTo(p.sx - r * 1.15, p.sy);
        ctx.closePath();
      } else if (n.kind === "location") {
        // Hexagon for location hubs
        for (let k = 0; k < 6; k++) {
          const ang = (k * Math.PI) / 3 - Math.PI / 6;
          const hx = p.sx + Math.cos(ang) * r * 1.05;
          const hy = p.sy + Math.sin(ang) * r * 1.05;
          if (k === 0) ctx.moveTo(hx, hy);
          else ctx.lineTo(hx, hy);
        }
        ctx.closePath();
      } else {
        ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2);
      }
      ctx.fill();

      // Liquid-glass inner rim highlight
      ctx.lineWidth = isActive ? 2.2 : 1.1;
      ctx.strokeStyle = isActive ? "#FFFFFF" : "rgba(255, 255, 255, 0.34)";
      ctx.stroke();

      // Labels (always show when hovered/selected, otherwise obey toggle)
      if (state.showLabels || isActive || n.kind === "film" || (focusSet && inFocus)) {
        const fontSize = n.kind === "film" ? 12.5 : isActive ? 12 : 10.5;
        ctx.font = `${n.kind === "film" || isActive ? "600" : "500"} ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        const label = n.label.length > 22 && !isActive ? `${n.label.slice(0, 20)}…` : n.label;
        ctx.fillStyle = "rgba(8, 15, 28, 0.78)";
        ctx.fillText(label, p.sx + 0.5, p.sy + r + 5.5);
        ctx.fillStyle = isActive ? "#FFFFFF" : n.kind === "film" ? "#F4DE8A" : "#D6E1F4";
        ctx.fillText(label, p.sx, p.sy + r + 5);
      }

      ctx.restore();
    }
  }

  function loop() {
    if (state.disposed) return;
    if (!state.paused) {
      stepPhysics();
      state.tick += 1;
    }
    draw();
    state.rafId = requestAnimationFrame(loop);
  }

  function pointerPos(e) {
    const rect = canvas.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }

  function onPointerDown(e) {
    const { x, y } = pointerPos(e);
    canvas.setPointerCapture?.(e.pointerId);
    state.lastX = x;
    state.lastY = y;
    state.moved = false;
    const hit = pickNode(x, y);
    if (hit) {
      state.draggingNode = hit;
      canvas.style.cursor = "grabbing";
    } else {
      state.panning = true;
      canvas.style.cursor = "grabbing";
    }
  }

  function onPointerMove(e) {
    const { x, y } = pointerPos(e);
    const dx = x - state.lastX;
    const dy = y - state.lastY;
    if (Math.hypot(dx, dy) > 2) state.moved = true;
    state.lastX = x;
    state.lastY = y;

    if (state.draggingNode) {
      const { wx, wy } = screenToWorld(x, y);
      state.draggingNode.x = wx;
      state.draggingNode.y = wy;
      return;
    }
    if (state.panning) {
      state.panX += dx;
      state.panY += dy;
      return;
    }
    const hit = pickNode(x, y);
    state.hoveredId = hit ? hit.id : null;
    canvas.style.cursor = hit ? "pointer" : "grab";
  }

  function onPointerUp(e) {
    const { x, y } = pointerPos(e);
    if (!state.moved) {
      const hit = pickNode(x, y);
      state.selectedId = hit ? hit.id : null;
      if (onSelect) onSelect(hit || null);
    }
    state.draggingNode = null;
    state.panning = false;
    canvas.style.cursor = state.hoveredId ? "pointer" : "grab";
  }

  function onWheel(e) {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.1 : 0.91;
    state.zoom = Math.max(0.45, Math.min(2.6, state.zoom * factor));
  }

  const ro = new ResizeObserver(() => resize());
  ro.observe(canvas.parentElement);
  canvas.addEventListener("pointerdown", onPointerDown);
  canvas.addEventListener("pointermove", onPointerMove);
  canvas.addEventListener("pointerup", onPointerUp);
  canvas.addEventListener("pointercancel", onPointerUp);
  canvas.addEventListener("pointerleave", () => { state.hoveredId = null; });
  canvas.addEventListener("wheel", onWheel, { passive: false });

  resize();
  // Pre-warm physics so the constellation opens already balanced
  for (let i = 0; i < 45; i++) stepPhysics();
  loop();

  return {
    setFilter(kind, value) {
      state.filters[kind] = value;
      if (state.selectedId && !visible(nodes.find((n) => n.id === state.selectedId))) {
        state.selectedId = null;
        if (onSelect) onSelect(null);
      }
    },
    setLabels(show) { state.showLabels = show; },
    setPaused(p) { state.paused = p; },
    recenter() {
      state.panX = 0;
      state.panY = 0;
      state.zoom = 1;
    },
    dispose() {
      state.disposed = true;
      cancelAnimationFrame(state.rafId);
      ro.disconnect();
      canvas.removeEventListener("pointerdown", onPointerDown);
      canvas.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("pointerup", onPointerUp);
      canvas.removeEventListener("wheel", onWheel);
    },
  };
}
