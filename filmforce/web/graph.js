/**
 * FILM FORCE — Obsidian-style interactive story & production graph.
 * Centered liquid-glass Fellow Films emblem hub, subtle concentric orbital guides,
 * collision-free layered layout, crisp pill-backed labels, and smooth drag/pan/zoom.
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

const ORBIT_RADII = {
  scene: 120,
  location: 196,
  character: 256,
  sfx: 300,
};

function lightClass(tod) {
  const t = String(tod || "").toUpperCase();
  if (t.includes("NIGHT")) return "night";
  if (["DAWN", "DUSK", "SUNSET", "SUNRISE", "MAGIC"].some((w) => t.includes(w))) return "magic";
  return "day";
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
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

  // Central liquid-glass Fellow Films emblem hub
  addNode({
    id: "film:root",
    kind: "film",
    label: title,
    radius: 30,
    color: NODE_COLORS.film,
    x: 0,
    y: 0,
    vx: 0,
    vy: 0,
    targetRadius: 0,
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

  // Track angle anchors so secondary nodes sit neatly near their linked scenes
  const angleSums = new Map();
  function recordAngle(id, angle) {
    const cur = angleSums.get(id) || { sx: 0, sy: 0 };
    cur.sx += Math.cos(angle);
    cur.sy += Math.sin(angle);
    angleSums.set(id, cur);
  }

  const sceneCount = Math.max(1, scenes.length);
  scenes.forEach((sc, idx) => {
    const angle = (idx / sceneCount) * Math.PI * 2 - Math.PI / 2;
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
      radius: 9.5 + cx * 1.25,
      color: NODE_COLORS[kd],
      x: Math.cos(angle) * ORBIT_RADII.scene,
      y: Math.sin(angle) * ORBIT_RADII.scene,
      vx: 0,
      vy: 0,
      targetRadius: ORBIT_RADII.scene,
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

    // Location hubs (middle orbital ring)
    const locName = (sc.location || "").trim();
    if (locName) {
      const locId = `loc:${locName.toLowerCase()}`;
      if (!nodeMap.has(locId)) {
        addNode({
          id: locId,
          kind: "location",
          label: locName,
          radius: 8.5,
          color: NODE_COLORS.location,
          x: Math.cos(angle) * ORBIT_RADII.location,
          y: Math.sin(angle) * ORBIT_RADII.location,
          vx: 0,
          vy: 0,
          targetRadius: ORBIT_RADII.location,
          meta: { title: locName, subtitle: "Location Hub", details: [] },
        });
      }
      recordAngle(locId, angle);
      const ln = nodeMap.get(locId);
      ln.meta.details.push(`Sc ${sc.number} (${kd.toUpperCase()})`);
      ln.radius = Math.min(13.5, 7.5 + ln.meta.details.length * 1.4);
      addEdge(scId, locId, "location");
    }

    // Character orbs (outer orbital ring)
    const chars = Array.from(
      new Set([...(sc.characters || []), ...(bd.cast || [])].map((c) => c.trim().toUpperCase()).filter(Boolean))
    );
    chars.forEach((ch, ci) => {
      const chId = `char:${ch}`;
      if (!nodeMap.has(chId)) {
        const a = angle + (ci - (chars.length - 1) / 2) * 0.24;
        addNode({
          id: chId,
          kind: "character",
          label: ch,
          radius: 8,
          color: NODE_COLORS.character,
          x: Math.cos(a) * ORBIT_RADII.character,
          y: Math.sin(a) * ORBIT_RADII.character,
          vx: 0,
          vy: 0,
          targetRadius: ORBIT_RADII.character,
          meta: { title: ch, subtitle: "Cast Character", details: [] },
        });
      }
      recordAngle(chId, angle);
      const cn = nodeMap.get(chId);
      cn.meta.details.push(`Appears in Sc ${sc.number}`);
      cn.radius = Math.min(14, 7 + cn.meta.details.length * 1.0);
      addEdge(scId, chId, "cast");
    });

    // SFX / Vehicle / Stunt diamonds (outer ring)
    const hazards = Array.from(
      new Set(
        [...(bd.sfx || []), ...(bd.vehicles || []), ...(bd.stunts || [])]
          .map((x) => x.trim().toLowerCase())
          .filter(Boolean)
      )
    );
    hazards.forEach((hz, hi) => {
      const hzId = `sfx:${hz}`;
      if (!nodeMap.has(hzId)) {
        const a = angle + (hi - (hazards.length - 1) / 2) * 0.16;
        addNode({
          id: hzId,
          kind: "sfx",
          label: hz,
          radius: 6.5,
          color: NODE_COLORS.sfx,
          x: Math.cos(a) * ORBIT_RADII.sfx,
          y: Math.sin(a) * ORBIT_RADII.sfx,
          vx: 0,
          vy: 0,
          targetRadius: ORBIT_RADII.sfx,
          meta: { title: hz.toUpperCase(), subtitle: "SFX / Vehicle / Safety Element", details: [] },
        });
      }
      recordAngle(hzId, angle);
      nodeMap.get(hzId).meta.details.push(`Required in Sc ${sc.number}`);
      addEdge(scId, hzId, "sfx");
    });
  });

  // Evenly distribute every ring cleanly across the full 360° circle (sorted by linked scene angle)
  for (const kind of ["scene", "location", "character", "sfx"]) {
    const group = nodes.filter((n) => n.kind === kind);
    if (!group.length) continue;
    if (kind !== "scene") {
      group.sort((a, b) => {
        const sa = angleSums.get(a.id) || { sx: 1, sy: 0 };
        const sb = angleSums.get(b.id) || { sx: 1, sy: 0 };
        return Math.atan2(sa.sy, sa.sx) - Math.atan2(sb.sy, sb.sx);
      });
    }
    const phase = kind === "scene" ? -Math.PI / 2 : kind === "location" ? -Math.PI / 2 + 0.35 : kind === "character" ? -Math.PI / 2 + 0.1 : -Math.PI / 2 - 0.15;
    const rad = ORBIT_RADII[kind];
    group.forEach((n, i) => {
      const a = (i / group.length) * Math.PI * 2 + phase;
      n.x = Math.cos(a) * rad;
      n.y = Math.sin(a) * rad;
    });
  }

  return { nodes, edges };
}

export function mountObsidianGraph(canvas, project, { onSelect, filters = null } = {}) {
  const ctx = canvas.getContext("2d");
  const { nodes, edges } = buildProjectGraph(project);

  // Load the liquid-glass Fellow Films emblem for the center hub node
  const hubLogo = new Image();
  let hubLogoLoaded = false;
  hubLogo.onload = () => { hubLogoLoaded = true; };
  hubLogo.src = "/static/logo.jpg";

  const adj = new Map();
  for (const n of nodes) adj.set(n.id, new Set([n.id]));
  for (const e of edges) {
    adj.get(e.source)?.add(e.target);
    adj.get(e.target)?.add(e.source);
  }

  const state = {
    width: 800,
    height: 540,
    dpr: Math.min(window.devicePixelRatio || 1, 2),
    panX: 0,
    panY: 0,
    zoom: 0.92,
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
    userDragged: new Set(),
  };

  function visible(n) {
    return Boolean(state.filters[n.kind] ?? true);
  }

  function fitZoom() {
    const minDim = Math.min(state.width, state.height);
    // Keep all 4 concentric rings comfortably visible on desktop and mobile
    return Math.max(0.48, Math.min(0.95, minDim / 740));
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
    if (state.panX === 0 && state.panY === 0) {
      state.zoom = fitZoom();
    }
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
      const dist = Math.hypot(n.x - wx, n.y - wy);
      const hitR = n.radius + 10 / state.zoom;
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

    // Soft collision separation so nodes and labels stay neat and legible
    for (let i = 0; i < nLen; i++) {
      const a = visNodes[i];
      for (let j = i + 1; j < nLen; j++) {
        const b = visNodes[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let dist = Math.hypot(dx, dy);
        if (dist < 0.5) {
          dx = (Math.random() - 0.5) * 2;
          dy = (Math.random() - 0.5) * 2;
          dist = Math.max(0.5, Math.hypot(dx, dy));
        }
        const minGap = a.radius + b.radius + (a.kind === "film" || b.kind === "film" ? 68 : 54);
        if (dist < minGap) {
          const push = (minGap - dist) * 0.095;
          const fx = (dx / dist) * push;
          const fy = (dy / dist) * push;
          if (a.kind !== "film" && state.draggingNode !== a) { a.vx -= fx; a.vy -= fy; }
          if (b.kind !== "film" && state.draggingNode !== b) { b.vx += fx; b.vy += fy; }
        }
      }
    }

    // Gentle attraction keeps connected nodes loosely coupled without collapsing rings
    for (const e of edges) {
      if (e.kind === "core") continue;
      const a = nodeById.get(e.source);
      const b = nodeById.get(e.target);
      if (!a || !b || !visible(a) || !visible(b)) continue;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.max(1, Math.hypot(dx, dy));
      const ideal = e.kind === "location" ? 84 : e.kind === "cast" ? 136 : 180;
      const pull = (dist - ideal) * 0.0008;
      const fx = (dx / dist) * pull;
      const fy = (dy / dist) * pull;
      if (a.kind !== "film" && state.draggingNode !== a) { a.vx += fx; a.vy += fy; }
      if (b.kind !== "film" && state.draggingNode !== b) { b.vx -= fx; b.vy -= fy; }
    }

    // Soft orbital radius anchoring keeps the constellation cleanly layered & aligned
    for (const n of visNodes) {
      if (state.draggingNode === n) {
        n.vx = 0;
        n.vy = 0;
        continue;
      }
      if (!Number.isFinite(n.x) || !Number.isFinite(n.y)) { n.x = 0; n.y = 0; }
      if (!Number.isFinite(n.vx) || !Number.isFinite(n.vy)) { n.vx = 0; n.vy = 0; }

      if (n.kind === "film") {
        n.vx += -n.x * 0.14;
        n.vy += -n.y * 0.14;
      } else if (!state.userDragged.has(n.id) && n.targetRadius > 0) {
        const curR = Math.max(1, Math.hypot(n.x, n.y));
        const rErr = n.targetRadius - curR;
        n.vx += (n.x / curR) * rErr * 0.06;
        n.vy += (n.y / curR) * rErr * 0.06;
      }
      n.vx *= 0.78;
      n.vy *= 0.78;
      n.x += Math.max(-6, Math.min(6, n.vx));
      n.y += Math.max(-6, Math.min(6, n.vy));
    }
  }

  function drawLabelPill(text, sx, sy, { active = false, isFilm = false, fontSize = 10.5 } = {}) {
    ctx.font = `${isFilm || active ? "600" : "500"} ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, sans-serif`;
    const metrics = ctx.measureText(text);
    const padX = isFilm ? 10 : 6;
    const boxW = metrics.width + padX * 2;
    const boxH = fontSize + (isFilm ? 9 : 6);
    const bx = sx - boxW / 2;
    const by = sy;

    drawRoundedRect(ctx, bx, by, boxW, boxH, boxH / 2);
    ctx.fillStyle = isFilm
      ? "rgba(11, 22, 42, 0.92)"
      : active
      ? "rgba(16, 30, 56, 0.94)"
      : "rgba(8, 16, 30, 0.74)";
    ctx.fill();
    ctx.lineWidth = isFilm || active ? 1 : 0.7;
    ctx.strokeStyle = isFilm
      ? "rgba(223, 192, 91, 0.55)"
      : active
      ? "rgba(255, 255, 255, 0.35)"
      : "rgba(255, 255, 255, 0.09)";
    ctx.stroke();

    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = isFilm ? "#F4DC82" : active ? "#FFFFFF" : "#D4E0F5";
    ctx.fillText(text, sx, by + boxH / 2 + 0.4);
  }

  function draw() {
    ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
    ctx.clearRect(0, 0, state.width, state.height);

    // Subtle Obsidian dot-grid synced with pan/zoom
    const grid = 28 * Math.max(0.6, Math.min(1.6, state.zoom));
    const ox = ((state.width / 2 + state.panX) % grid + grid) % grid;
    const oy = ((state.height / 2 + state.panY) % grid + grid) % grid;
    ctx.fillStyle = "rgba(155, 184, 232, 0.085)";
    for (let x = ox; x < state.width; x += grid) {
      for (let y = oy; y < state.height; y += grid) {
        ctx.fillRect(x, y, 1.25, 1.25);
      }
    }

    // Precision concentric orbital guide rings centered on the hub logo
    const center = worldToScreen(0, 0);
    ctx.save();
    for (const [key, rad] of Object.entries(ORBIT_RADII)) {
      if (key === "sfx" && !state.filters.sfx) continue;
      if (key === "character" && !state.filters.character) continue;
      if (key === "location" && !state.filters.location) continue;
      if (key === "scene" && !state.filters.scene) continue;
      const sr = rad * state.zoom;
      ctx.beginPath();
      ctx.arc(center.sx, center.sy, sr, 0, Math.PI * 2);
      ctx.strokeStyle = key === "scene" ? "rgba(223, 192, 91, 0.14)" : "rgba(130, 165, 224, 0.085)";
      ctx.lineWidth = 1;
      ctx.setLineDash(key === "sfx" ? [3, 6] : []);
      ctx.stroke();
    }
    ctx.restore();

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
          ctx.globalAlpha = 0.78;
          ctx.lineWidth = e.kind === "core" ? 1.85 : 1.5;
        } else {
          ctx.strokeStyle = "rgba(143, 163, 196, 0.22)";
          ctx.globalAlpha = 0.1;
          ctx.lineWidth = 0.8;
        }
      } else {
        ctx.strokeStyle = e.kind === "core" ? "rgba(223, 192, 91, 0.34)" : "rgba(143, 163, 196, 0.24)";
        ctx.globalAlpha = e.kind === "core" ? 0.56 : 0.38;
        ctx.lineWidth = e.kind === "core" ? 1.3 : 0.9;
      }
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    // Draw secondary nodes first, then center hub emblem cleanly on top
    const drawOrder = nodes.filter((n) => visible(n) && n.kind !== "film");
    const filmNode = nodes.find((n) => n.kind === "film" && visible(n));
    if (filmNode) drawOrder.push(filmNode);

    for (const n of drawOrder) {
      const p = worldToScreen(n.x, n.y);
      const r = n.radius * Math.max(0.76, Math.min(1.4, state.zoom));
      const inFocus = !focusSet || focusSet.has(n.id);
      const isActive = n.id === state.hoveredId || n.id === state.selectedId;

      ctx.save();
      ctx.globalAlpha = inFocus ? 1 : 0.16;

      if (n.kind === "film") {
        // Soft ambient golden-cobalt aura behind the Fellow Films liquid-glass emblem
        const aura = ctx.createRadialGradient(p.sx, p.sy, r * 0.4, p.sx, p.sy, r * 2.45);
        aura.addColorStop(0, "rgba(223, 192, 91, 0.34)");
        aura.addColorStop(0.55, "rgba(56, 102, 173, 0.22)");
        aura.addColorStop(1, "rgba(0, 0, 0, 0)");
        ctx.fillStyle = aura;
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, r * 2.45, 0, Math.PI * 2);
        ctx.fill();

        // Outer precision gold ring
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, r + 4.5, 0, Math.PI * 2);
        ctx.strokeStyle = isActive ? "rgba(255, 240, 175, 0.95)" : "rgba(223, 192, 91, 0.58)";
        ctx.lineWidth = isActive ? 2 : 1.3;
        ctx.stroke();

        // Clipped liquid-glass Fellow Films emblem inside orb
        ctx.save();
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2);
        ctx.closePath();
        ctx.clip();
        if (hubLogoLoaded) {
          const imgS = r * 2.52;
          ctx.drawImage(hubLogo, p.sx - imgS / 2, p.sy - imgS / 2, imgS, imgS);
        } else {
          ctx.fillStyle = "#1D3760";
          ctx.fillRect(p.sx - r, p.sy - r, r * 2, r * 2);
        }
        // Subtle liquid-glass specular sheen
        const sheen = ctx.createLinearGradient(p.sx - r, p.sy - r, p.sx + r, p.sy + r);
        sheen.addColorStop(0, "rgba(255, 255, 255, 0.34)");
        sheen.addColorStop(0.45, "rgba(255, 255, 255, 0)");
        sheen.addColorStop(1, "rgba(124, 164, 236, 0.16)");
        ctx.fillStyle = sheen;
        ctx.fillRect(p.sx - r, p.sy - r, r * 2, r * 2);
        ctx.restore();

        // Crisp inner glass rim
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2);
        ctx.strokeStyle = "rgba(255, 255, 255, 0.55)";
        ctx.lineWidth = 1.4;
        ctx.stroke();

        drawLabelPill(n.label, p.sx, p.sy + r + 9, { isFilm: true, active: isActive, fontSize: 11.5 });
      } else {
        // Luminous glow halo for active/focused nodes
        if (isActive || (focusSet && inFocus)) {
          const glowR = isActive ? r * 2.8 : r * 2.0;
          const grad = ctx.createRadialGradient(p.sx, p.sy, r * 0.2, p.sx, p.sy, glowR);
          grad.addColorStop(0, n.color);
          grad.addColorStop(1, "rgba(0,0,0,0)");
          ctx.globalAlpha = isActive ? 0.42 : 0.2;
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(p.sx, p.sy, glowR, 0, Math.PI * 2);
          ctx.fill();
          ctx.globalAlpha = inFocus ? 1 : 0.16;
        }

        // Shape taxonomy: diamonds (SFX), hexagons (Locations), circles (Scenes/Cast)
        ctx.fillStyle = n.color;
        ctx.beginPath();
        if (n.kind === "sfx") {
          ctx.moveTo(p.sx, p.sy - r * 1.15);
          ctx.lineTo(p.sx + r * 1.15, p.sy);
          ctx.lineTo(p.sx, p.sy + r * 1.15);
          ctx.lineTo(p.sx - r * 1.15, p.sy);
          ctx.closePath();
        } else if (n.kind === "location") {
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

        ctx.lineWidth = isActive ? 2.2 : 1.1;
        ctx.strokeStyle = isActive ? "#FFFFFF" : "rgba(255, 255, 255, 0.36)";
        ctx.stroke();

        if (state.showLabels || isActive || (focusSet && inFocus)) {
          const text = n.label.length > 20 && !isActive ? `${n.label.slice(0, 18)}…` : n.label;
          drawLabelPill(text, p.sx, p.sy + r + 5, { active: isActive, fontSize: isActive ? 11.5 : 10 });
        }
      }

      ctx.restore();
    }
  }

  function loop() {
    if (state.disposed) return;
    if (!state.paused) stepPhysics();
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
      state.userDragged.add(hit.id);
    } else {
      state.panning = true;
    }
    canvas.style.cursor = "grabbing";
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
    state.zoom = Math.max(0.42, Math.min(2.6, state.zoom * factor));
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
  for (let i = 0; i < 65; i++) stepPhysics();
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
      state.userDragged.clear();
      state.panX = 0;
      state.panY = 0;
      state.zoom = fitZoom();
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
