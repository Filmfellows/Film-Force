import { mountObsidianGraph } from "/static/graph.js";
import { renderBoardMarkup, renderTaskDetailMarkup } from "/static/board.js";

const state = {
  tab: "projects",
  health: null,
  presets: [],
  projects: [],
  activeProject: null,
  pollingTimer: null,
  activeJobId: null,
  jobBusy: false,
  deferredInstall: null,
  graphCtrl: null,
  graphFilters: { film: true, scene: true, character: true, location: true, sfx: true },
  graphLabels: true,
  graphPaused: false,
  chiefMode: null, // "live" | "offline" (auto-picked once health loads)
  chiefBusy: false,
  authRequired: false,
  hasUsers: false,
  user: null,
  roles: [],
  authMode: "login",
  boardData: { tasks: [], activity: [] },
  boardFilterRole: "all",
  activeTaskId: null,
};

const LIGHT_CAPS = { day: 600, magic: 120, night: 600 };
const TAB_TITLES = {
  projects: "Projects",
  graph: "Story Graph",
  board: "Board",
  schedule: "Stripboard Schedule",
  breakdowns: "Scene Breakdowns",
  shots: "Shot Lists & Approvals",
  budget: "Budget & Call Sheets",
  chief: "Chief AD Orchestrator",
  studio: "Studio & Telemetry",
};

function can(perm) {
  if (!state.user) return !state.authRequired;
  return Array.isArray(state.user.permissions) && state.user.permissions.includes(perm);
}

function allowedTab(tab) {
  if (!state.user) return !state.authRequired;
  return Array.isArray(state.user.tabs) && state.user.tabs.includes(tab);
}

function esc(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

/** XSS-safe minimal Markdown formatter for Chief AD replies (escapes HTML first). */
function fmtReply(raw) {
  return esc(raw)
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}

function toast(message, kind = "ok") {
  const stack = document.getElementById("toastStack");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data && data.detail) detail = data.detail;
    } catch {
      /* ignore non-json error */
    }
    if (res.status === 401 && state.authRequired && !url.startsWith("/api/auth/login")) {
      state.user = null;
      showAuthOverlay();
    }
    throw new Error(detail);
  }
  return res.json();
}

function fmtUsd(n) {
  const v = Number(n || 0);
  return `$${v.toFixed(4)}`;
}

function fmtDate(ts) {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function approvalBadge(status) {
  if (status === "approved") return `<span class="pill pill-ok">Approved</span>`;
  if (status === "revision_requested") return `<span class="pill pill-danger">Revision</span>`;
  return `<span class="pill pill-warn">Pending</span>`;
}

function lightPill(light) {
  const kd = (light || "day").toLowerCase();
  const cls = kd === "night" ? "pill-night" : kd === "magic" ? "pill-magic" : "pill-day";
  return `<span class="pill ${cls}">${esc(kd.toUpperCase())}</span>`;
}

function pendingCount() {
  const p = state.activeProject;
  if (!p) return 0;
  return (p.shotlists || []).filter((s) => s.approval_status === "pending").length;
}

function moveNavGlider() {
  const nav = document.getElementById("bottomNav");
  const glider = document.getElementById("navGlider");
  if (!nav || !glider) return;
  const active = nav.querySelector(".tab-btn.active");
  if (!active || getComputedStyle(nav).display === "none") {
    glider.style.opacity = "0";
    return;
  }
  const navRect = nav.getBoundingClientRect();
  const btnRect = active.getBoundingClientRect();
  const x = btnRect.left - navRect.left - 6; // matches left: 6px base offset
  glider.style.width = `${btnRect.width}px`;
  glider.style.transform = `translateX(${x}px)`;
  glider.style.opacity = "1";
}

function updateChrome() {
  if (!allowedTab(state.tab)) {
    state.tab = "projects";
  }
  document.getElementById("pageTitle").textContent = TAB_TITLES[state.tab] || "FILM FORCE";
  const label = document.getElementById("activeProjectLabel");
  if (state.activeProject) {
    const p = state.activeProject;
    const dayCount = p.schedule.days.length;
    const dayWord = dayCount === 1 ? "day" : "days";
    label.textContent = `${p.title} • ${dayCount} ${dayWord} • ${p.offline ? "Offline" : p.provider}`;
  } else {
    label.textContent = "No project selected";
  }

  document.querySelectorAll(".nav-btn, .tab-btn, .mobile-studio-btn").forEach((btn) => {
    const isAllowed = allowedTab(btn.dataset.tab);
    btn.hidden = !isAllowed;
    btn.classList.toggle("active", isAllowed && btn.dataset.tab === state.tab);
  });
  requestAnimationFrame(moveNavGlider);

  const newTopBtn = document.getElementById("newProjectTopBtn");
  if (newTopBtn) newTopBtn.hidden = !can("upload");

  const sProf = document.getElementById("sidebarProfileBtn");
  const tProf = document.getElementById("topbarProfileBtn");
  if (state.user) {
    if (sProf) {
      sProf.hidden = false;
      document.getElementById("sidebarRoleShort").textContent = state.user.role_short || "USR";
      document.getElementById("sidebarUserName").textContent = state.user.name || "User";
      document.getElementById("sidebarRoleLabel").textContent = state.authRequired
        ? state.user.role_label
        : `${state.user.role_label} (Local)`;
    }
    if (tProf) {
      tProf.hidden = false;
      tProf.textContent = state.user.role_short || "USR";
    }
  } else {
    if (sProf) sProf.hidden = true;
    if (tProf) tProf.hidden = true;
  }

  const pend = can("view_shots") ? pendingCount() : 0;
  const badge = document.getElementById("pendingBadge");
  const mDot = document.getElementById("mobilePendingDot");
  if (pend > 0) {
    badge.textContent = String(pend);
    badge.hidden = false;
    mDot.hidden = false;
  } else {
    badge.hidden = true;
    mDot.hidden = true;
  }

  const srv = document.getElementById("serverStatus");
  if (state.health) {
    const solver = state.health.ortools_available ? "CP-SAT" : "Fallback";
    const dbLbl = state.health.db_backend === "postgres" ? "PG" : "SQLite";
    const gem = state.health.gemini_configured ? "Gemini" : "Offline";
    srv.innerHTML = `<span class="dot"></span><span>v${esc(state.health.version)} • ${esc(dbLbl)} • ${esc(solver)} • ${esc(gem)}</span>`;
  } else {
    srv.innerHTML = `<span class="dot err"></span><span>Disconnected</span>`;
  }
}

function renderNoProject() {
  const canUp = can("upload");
  return `
    <div class="empty-state">
      <div class="logo-glass-orb hero">
        <img src="/static/logo.jpg" alt="Fellow Films" />
      </div>
      <h3>${canUp ? "Start a Film Production" : "No Productions Yet"}</h3>
      <p>${
        canUp
          ? `Upload a <code>.fountain</code>, <code>.fdx</code>, or <code>.pdf</code> screenplay — or launch the sample short film <strong>The Last Reel</strong>.`
          : `Ask the Director to upload a screenplay or launch a production workspace.`
      }</p>
      ${canUp ? `
        <div class="btn-group" style="justify-content:center; margin-top:20px;">
          <button class="btn btn-primary" data-action="quick-demo" type="button">Launch Demo: The Last Reel</button>
          <button class="btn btn-secondary" data-action="open-modal" type="button">Upload Script</button>
        </div>
      ` : ""}
    </div>
  `;
}

function duplicateProjectIds() {
  const seen = new Set();
  const dupes = [];
  // state.projects is already sorted newest-first (updated_at DESC)
  for (const p of state.projects) {
    const key = String(p.title || "").trim().toLowerCase();
    if (seen.has(key)) {
      dupes.push(p);
    } else {
      seen.add(key);
    }
  }
  return dupes;
}

function renderProjects() {
  if (!state.projects.length) {
    return renderNoProject();
  }
  const canUpload = can("upload");
  const canDel = can("delete_project");
  const canShots = can("view_shots");
  const canBudget = can("view_budget");
  const dupes = canDel ? duplicateProjectIds() : [];
  const cards = state.projects.map((p) => {
    const isSel = state.activeProject && state.activeProject.id === p.id;
    return `
      <article class="card ${isSel ? "selected" : ""}">
        <div class="card-header">
          <div>
            <h3 class="card-title">${esc(p.title)}</h3>
            <div class="card-sub">${esc(p.source_filename)} • ${esc(fmtDate(p.updated_at))}</div>
          </div>
          <span class="pill ${isSel ? "pill-ok" : "pill-muted"}">${esc(isSel ? "Active" : p.offline ? "Offline" : p.provider)}</span>
        </div>
        <div class="tag-row">
          <span class="tag">${esc(p.scene_count)} scenes</span>
          <span class="tag">${esc(p.total_shots)} shots</span>
          <span class="tag">${esc(p.total_days)} days</span>
          <span class="tag">${esc(p.solver_status)}</span>
        </div>
        <div class="kv-line">
          Approvals: <strong>${esc(p.approved_scenes)}/${esc(p.scene_count)}</strong>
          ${p.revision_scenes ? `• <span style="color:var(--danger)">${esc(p.revision_scenes)} revision</span>` : ""}
          ${canBudget && p.estimated_cost_usd > 0 ? `• Est. <strong>${esc(fmtUsd(p.estimated_cost_usd))}</strong>` : ""}
        </div>
        <div class="btn-group">
          <button class="btn ${isSel ? "btn-secondary" : "btn-primary"} btn-sm" data-action="open-project" data-id="${esc(p.id)}" type="button">${isSel ? "View Schedule" : "Open"}</button>
          <a class="btn btn-secondary btn-sm" href="/api/projects/${esc(p.id)}/export/schedule.md">MD</a>
          ${canShots ? `<a class="btn btn-secondary btn-sm" href="/api/projects/${esc(p.id)}/export/shotlist.csv">CSV</a>` : ""}
          ${canDel ? `<button class="btn btn-danger btn-sm" data-action="delete-project" data-id="${esc(p.id)}" data-title="${esc(p.title)}" type="button">Delete</button>` : ""}
        </div>
      </article>
    `;
  }).join("");
  return `
    <div class="toolbar">
      <div class="kv-line"><strong>${state.projects.length}</strong> production(s)</div>
      <div class="btn-group">
        ${dupes.length ? `<button class="btn btn-warn btn-sm" data-action="clean-dupes" type="button">Clean ${dupes.length} Duplicate(s)</button>` : ""}
        ${canUpload ? `
          <button class="btn btn-secondary btn-sm" data-action="quick-demo" type="button" ${state.jobBusy ? "disabled" : ""}>${state.jobBusy ? "Building..." : "+ Demo"}</button>
          <button class="btn btn-primary btn-sm" data-action="open-modal" type="button" ${state.jobBusy ? "disabled" : ""}>+ Upload Script</button>
        ` : ""}
      </div>
    </div>
    <div class="card-grid">${cards}</div>
  `;
}

function renderSchedule() {
  const p = state.activeProject;
  if (!p) return renderNoProject();
  const heads = Object.fromEntries((p.script.scenes || []).map((s) => [s.number, s.heading]));
  const unavailStr = Object.entries(p.unavailable || {})
    .map(([k, days]) => `${k}:${days.join(",")}`)
    .join("; ");
  const sched = p.schedule;
  const warnings = (sched.warnings || []).map((w) => `<li>${esc(w)}</li>`).join("");

  const daysHtml = (sched.days || []).map((d) => {
    const kd = (d.light || "day").toLowerCase();
    const cap = (LIGHT_CAPS[kd] || 600) + 60 * (d.company_moves || 0);
    const pct = Math.min(100, Math.round((d.shoot_minutes / Math.max(1, cap)) * 100));
    const parts = (d.parts && d.parts.length) ? d.parts : d.scenes.map((n) => ({
      scene_number: n, part: 1, total_parts: 1, minutes: null,
    }));
    const strips = parts.map((pt) => {
      const isSplit = pt.total_parts > 1;
      const badge = isSplit ? `<span class="pill pill-magic">Part ${esc(pt.part)}/${esc(pt.total_parts)}</span>` : "";
      const mins = pt.minutes ? `<span class="kv-line mono">${esc(pt.minutes)}m</span>` : "";
      return `
        <div class="scene-strip">
          <div>
            <strong>Sc ${esc(pt.scene_number)}:</strong> ${esc(heads[pt.scene_number] || "")}
          </div>
          <div class="btn-group" style="align-items:center;">${badge}${mins}</div>
        </div>
      `;
    }).join("");

    return `
      <section class="day-card light-${esc(kd)}">
        <div class="day-meta">
          <span class="day-title">Day ${esc(d.day)}</span>
          ${lightPill(kd)}
          <span class="tag mono">${(d.shoot_minutes / 60).toFixed(1)} h</span>
          <span class="tag">${esc(d.company_moves)} move(s)</span>
          <a class="btn btn-secondary btn-sm" style="margin-left:auto;" target="_blank" rel="noopener"
             href="/api/projects/${esc(p.id)}/callsheet/${esc(d.day)}">Call Sheet</a>
        </div>
        <div class="kv-line">Cast: <strong>${esc((d.cast || []).join(", ") || "None")}</strong></div>
        <div class="kv-line">Locations: <strong>${esc((d.locations || []).join(" → "))}</strong></div>
        ${strips}
        <div class="duration-bar" title="${pct}% of available light window">
          <div class="duration-fill light-${esc(kd)}" style="width:${pct}%"></div>
        </div>
      </section>
    `;
  }).join("");

  return `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Shoot Days</div><div class="kpi-value">${esc(sched.days.length)}</div></div>
      <div class="kpi-card"><div class="kpi-label">Solver Status</div><div class="kpi-value">${esc(sched.status)}</div></div>
      <div class="kpi-card"><div class="kpi-label">Total Scenes</div><div class="kpi-value">${esc(p.script.scenes.length)}</div></div>
      <div class="kpi-card"><div class="kpi-label">Scene Splitting</div><div class="kpi-value">${p.split_long_scenes ? "ON" : "OFF"}</div></div>
    </div>

    ${can("reschedule") ? `
      <div class="inline-panel">
        <form id="rescheduleForm" class="inline-form">
          <label class="field">
            <span>Cast unavailability (instant re-solve, no LLM cost)</span>
            <input type="text" id="reschedUnavail" value="${esc(unavailStr)}" placeholder="MAYA:1,2; MARCUS:4" />
          </label>
          <label class="check-row" style="min-height:42px;">
            <input type="checkbox" id="reschedSplit" ${p.split_long_scenes ? "checked" : ""} />
            <span>Split long scenes</span>
          </label>
          <button class="btn btn-primary" type="submit">Re-Schedule</button>
        </form>
      </div>
    ` : ""}

    <div class="toolbar">
      <div class="kv-line">Color strip: <span class="pill pill-day">DAY</span> <span class="pill pill-magic">MAGIC</span> <span class="pill pill-night">NIGHT</span></div>
      <div class="btn-group">
        <a class="btn btn-secondary btn-sm" href="/api/projects/${esc(p.id)}/export/schedule.md">Export schedule.md</a>
        <a class="btn btn-secondary btn-sm" href="/api/projects/${esc(p.id)}/export/project.json">Export JSON</a>
      </div>
    </div>

    ${warnings ? `<div class="alert-box"><strong>Scheduler Notes</strong><ul style="margin:6px 0 0; padding-left:18px;">${warnings}</ul></div>` : ""}
    <div class="day-list">${daysHtml}</div>
  `;
}

function renderBreakdowns() {
  const p = state.activeProject;
  if (!p) return renderNoProject();
  const scenesByNum = Object.fromEntries((p.script.scenes || []).map((s) => [s.number, s]));
  const cards = (p.breakdowns || []).map((bd) => {
    const sc = scenesByNum[bd.scene_number] || {};
    const listRow = (label, arr) =>
      arr && arr.length ? `<div class="kv-line"><strong>${esc(label)}:</strong> ${esc(arr.join(", "))}</div>` : "";
    const safety = bd.safety_notes && bd.safety_notes.length
      ? `<div class="safety-box"><strong>⚠ Safety:</strong> ${esc(bd.safety_notes.join(" • "))}</div>`
      : "";
    return `
      <article class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Sc ${esc(bd.scene_number)}: ${esc(sc.heading || "")}</h3>
            <div class="card-sub">${esc(sc.page_eighths || 1)}/8 page • ${esc(sc.dialogue_lines || 0)} dialogue lines</div>
          </div>
          <span class="pill ${bd.complexity >= 4 ? "pill-danger" : bd.complexity >= 3 ? "pill-warn" : "pill-muted"}">
            Cx ${esc(bd.complexity)}/5
          </span>
        </div>
        ${safety}
        ${listRow("Cast", bd.cast)}
        ${listRow("Extras", bd.extras)}
        ${listRow("SFX", bd.sfx)}
        ${listRow("VFX", bd.vfx)}
        ${listRow("Props", bd.props)}
        ${listRow("Vehicles", bd.vehicles)}
        ${listRow("Stunts", bd.stunts)}
        ${listRow("Wardrobe", bd.wardrobe)}
        ${listRow("Equipment", bd.special_equipment)}
        ${bd.mood ? `<div class="kv-line"><strong>Mood:</strong> ${esc(bd.mood)}</div>` : ""}
        ${bd.notes ? `<div class="card-sub">${esc(bd.notes)}</div>` : ""}
      </article>
    `;
  }).join("");
  return `<div class="card-grid">${cards}</div>`;
}

function renderShots() {
  const p = state.activeProject;
  if (!p) return renderNoProject();
  const scenesByNum = Object.fromEntries((p.script.scenes || []).map((s) => [s.number, s]));
  const approved = p.shotlists.filter((s) => s.approval_status === "approved").length;
  const totalShots = p.shotlists.reduce((acc, s) => acc + (s.shots || []).length, 0);

  const sections = (p.shotlists || []).map((sl) => {
    const sc = scenesByNum[sl.scene_number] || {};
    const app = (p.approvals || {})[String(sl.scene_number)] || {};
    const rows = (sl.shots || []).map((s) => `
      <tr>
        <td class="mono"><strong>${esc(s.id)}</strong></td>
        <td>${esc(s.size)}</td>
        <td class="mono">${esc(s.lens_mm ? `${s.lens_mm}mm` : "-")}</td>
        <td>${esc(s.angle)} / ${esc(s.movement)}</td>
        <td>${esc(s.subject || "-")}</td>
        <td>${esc(s.description)}</td>
        <td>${esc(s.purpose)}</td>
      </tr>
    `).join("");

    return `
      <section class="card" style="margin-bottom:14px;">
        <div class="card-header">
          <div>
            <h3 class="card-title">Sc ${esc(sl.scene_number)}: ${esc(sc.heading || "")}</h3>
            <div class="card-sub">${esc((sl.shots || []).length)} shot(s) • ${esc(sl.coverage_notes || "")}</div>
          </div>
          ${approvalBadge(sl.approval_status)}
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Shot</th>
                <th>Size</th>
                <th>Lens</th>
                <th>Angle / Move</th>
                <th>Subject</th>
                <th>Description</th>
                <th>Purpose</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
        ${can("approve") ? `
          <div class="approval-bar">
            <input class="approval-note" type="text" id="note-${esc(sl.scene_number)}"
                   value="${esc(app.note || "")}" placeholder="Director note (optional)..." maxlength="1000" />
            <button class="btn btn-ok btn-sm" data-action="approve" data-scene="${esc(sl.scene_number)}" data-status="approved" type="button">Approve</button>
            <button class="btn btn-danger btn-sm" data-action="approve" data-scene="${esc(sl.scene_number)}" data-status="revision_requested" type="button">Request Revision</button>
          </div>
        ` : (app.note ? `<div class="kv-line" style="margin-top:8px;"><strong>Director note:</strong> ${esc(app.note)}</div>` : "")}
      </section>
    `;
  }).join("");

  return `
    <div class="toolbar">
      <div class="kv-line">
        Director Sign-Off: <strong>${approved}/${p.shotlists.length}</strong> scenes approved • <strong>${totalShots}</strong> shots total
      </div>
      <a class="btn btn-secondary btn-sm" href="/api/projects/${esc(p.id)}/export/shotlist.csv">Export shotlist.csv</a>
    </div>
    ${sections}
  `;
}

function fmtMoney(n, cur = "USD") {
  const num = Number(n || 0);
  return `${cur} ${num.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function renderBudget() {
  const p = state.activeProject;
  if (!p) return renderNoProject();
  const b = p.budget || {};
  const rc = p.rate_card || {};
  const cur = b.currency || "USD";
  const activeCountry = rc.country || b.country || "US";
  const presetOpts = (state.presets.length ? state.presets : [{ code: "US", name: "United States", currency: "USD" }])
    .map((pr) => `<option value="${esc(pr.code)}" ${pr.code === activeCountry ? "selected" : ""}>${esc(pr.name)} (${esc(pr.currency)})</option>`)
    .join("");

  const rows = (b.line_items || []).map((it) => `
    <tr>
      <td><span class="pill pill-muted">${esc(it.category)}</span></td>
      <td>${esc(it.label)}</td>
      <td class="mono">${esc(it.quantity)} ${esc(it.unit)}</td>
      <td class="mono">${esc(fmtMoney(it.unit_rate, cur))}</td>
      <td class="mono"><strong>${esc(fmtMoney(it.total, cur))}</strong></td>
    </tr>
  `).join("");

  const callSheetCards = (p.schedule.days || []).map((d) => `
    <div class="scene-strip">
      <div>
        <strong>Day ${esc(d.day)}</strong> ${lightPill(d.light)}
        <span class="kv-line" style="margin-left:8px;">${esc((d.locations || []).join(", "))} • ${esc((d.cast || []).join(", ") || "No cast")}</span>
      </div>
      <a class="btn btn-secondary btn-sm" target="_blank" rel="noopener"
         href="/api/projects/${esc(p.id)}/callsheet/${esc(d.day)}">Open / Print PDF</a>
    </div>
  `).join("");

  const canEdit = can("edit_budget");
  return `
    ${canEdit ? `
      <div class="inline-panel">
        <div class="country-row" style="justify-content:space-between;">
          <div>
            <strong style="font-size:0.9rem;">Production Country &amp; Market Rates</strong>
            <div class="card-sub">Switch country to load realistic baseline crew, cast, equipment &amp; currency rates.</div>
          </div>
          <select class="country-select" id="countryPresetSelect" aria-label="Production country">${presetOpts}</select>
        </div>
      </div>
    ` : ""}

    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Grand Total</div><div class="kpi-value" style="color:${b.over_cap ? "var(--danger)" : "var(--gold)"};">${esc(fmtMoney(b.grand_total, cur))}</div></div>
      <div class="kpi-card"><div class="kpi-label">Subtotal</div><div class="kpi-value">${esc(fmtMoney(b.subtotal, cur))}</div></div>
      <div class="kpi-card"><div class="kpi-label">Contingency</div><div class="kpi-value">${esc(fmtMoney(b.contingency, cur))}</div></div>
      <div class="kpi-card"><div class="kpi-label">Actor-Days</div><div class="kpi-value">${esc(b.actor_days || 0)}</div></div>
    </div>

    ${b.over_cap ? `<div class="safety-box" style="margin-bottom:16px;"><strong>⚠ Over Budget Cap:</strong> Exceeds cap by ${esc(fmtMoney(b.cap_delta, cur))}.</div>` : ""}

    <section class="card" style="margin-bottom:18px;">
      <div class="card-header">
        <div>
          <h3 class="card-title">Itemized Estimate</h3>
          <div class="card-sub">Calculated deterministically from schedule &amp; breakdowns (no LLM math).</div>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Category</th><th>Line Item</th><th>Qty</th><th>Unit Rate</th><th>Total</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
      ${(b.notes || []).length ? `<div class="card-sub">${b.notes.map((n) => `• ${esc(n)}`).join("<br/>")}</div>` : ""}
    </section>

    ${canEdit ? `
      <section class="card" style="margin-bottom:18px;">
        <h3 class="card-title">Editable Rate Card (${esc(cur)})</h3>
        <form id="rateCardForm" class="form-stack">
          <div class="rate-grid">
            <label class="field"><span>Cast / actor-day</span><input type="number" step="10" min="0" id="rcCast" value="${esc(rc.cast_day_rate ?? 600)}" /></label>
            <label class="field"><span>Extra / day</span><input type="number" step="10" min="0" id="rcExtra" value="${esc(rc.extra_day_rate ?? 150)}" /></label>
            <label class="field"><span>Crew / day</span><input type="number" step="50" min="0" id="rcCrew" value="${esc(rc.crew_day_rate ?? 2800)}" /></label>
            <label class="field"><span>Equipment / day</span><input type="number" step="50" min="0" id="rcEquip" value="${esc(rc.equipment_day_rate ?? 1200)}" /></label>
            <label class="field"><span>Location / day</span><input type="number" step="50" min="0" id="rcLoc" value="${esc(rc.location_day_rate ?? 900)}" /></label>
            <label class="field"><span>Move fee</span><input type="number" step="25" min="0" id="rcMove" value="${esc(rc.company_move_fee ?? 350)}" /></label>
            <label class="field"><span>SFX / scene</span><input type="number" step="25" min="0" id="rcSfx" value="${esc(rc.sfx_scene_fee ?? 750)}" /></label>
            <label class="field"><span>Safety / scene</span><input type="number" step="25" min="0" id="rcSafety" value="${esc(rc.stunt_safety_fee ?? 1000)}" /></label>
            <label class="field"><span>Contingency %</span><input type="number" step="1" min="0" max="50" id="rcCont" value="${esc(rc.contingency_pct ?? 10)}" /></label>
            <label class="field"><span>Budget cap (opt.)</span><input type="number" step="500" min="0" id="rcCap" value="${rc.budget_cap != null ? esc(rc.budget_cap) : ""}" placeholder="No cap" /></label>
          </div>
          <div><button class="btn btn-primary btn-sm" type="submit">Update Budget</button></div>
        </form>
      </section>
    ` : ""}

    <section class="card">
      <div class="card-header">
        <div>
          <h3 class="card-title">Daily Call Sheets</h3>
          <div class="card-sub">Open any day to print or save as PDF directly from your browser.</div>
        </div>
      </div>
      ${callSheetCards}
    </section>
  `;
}

function chiefWelcomeText(isLive, geminiReady) {
  if (isLive) {
    return "<strong>Chief AD (Gemini Live)</strong> is ready — a cinema-regulated AI with full context on your script, schedule, budget, and conversation history. Ask anything about filmmaking in any language, brainstorm scenes, rewrite beats, or give production orders.";
  }
  if (geminiReady) {
    return "<strong>Chief AD (Offline AD)</strong> is active (instant rule-based commands &amp; budgeting). Slide back to <strong>✦ Gemini Live</strong> anytime for full conversational cinema AI.";
  }
  return "<strong>Chief AD (Offline mode)</strong> is active because <code>GEMINI_API_KEY</code> is not set on this server. Quick rules &amp; production orders work here — use <strong>https://filmforce-app.onrender.com</strong> (where Gemini is configured) or set <code>GEMINI_API_KEY</code> locally for full cinema Gemini chat.";
}

function moveModeGlider() {
  const wrap = document.querySelector(".mode-switch");
  const glider = document.getElementById("modeGlider");
  if (!wrap || !glider) return;
  const active = wrap.querySelector(".mode-opt.active");
  if (!active) {
    glider.style.opacity = "0";
    return;
  }
  const wr = wrap.getBoundingClientRect();
  const br = active.getBoundingClientRect();
  const x = br.left - wr.left - 3; // matches left: 3px base offset
  glider.style.width = `${br.width}px`;
  glider.style.transform = `translateX(${x}px)`;
  glider.style.opacity = "1";
}

function renderChiefAD() {
  const p = state.activeProject;
  if (!p) return renderNoProject();
  const conflicts = p.conflicts || [];
  const chat = p.chat || [];
  const decisions = (p.decisions || []).slice().reverse().slice(0, 8);
  const geminiReady = Boolean(state.health && state.health.gemini_configured);

  if (!state.chiefMode) {
    state.chiefMode = geminiReady ? "live" : "offline";
  }
  if (state.chiefMode === "live" && !geminiReady) {
    state.chiefMode = "offline";
  }
  const isLive = state.chiefMode === "live";

  const bubbles = chat.length
    ? chat.map((m) => {
        const acts = (m.actions && m.actions.length)
          ? `<div class="bubble-actions">Actions applied:<br/>${m.actions.map((a) => `✓ ${esc(a)}`).join("<br/>")}</div>`
          : "";
        const bodyHtml = m.role === "user" ? esc(m.text) : fmtReply(m.text);
        return `<div class="bubble ${m.role === "user" ? "user" : "assistant"}">${bodyHtml}${acts}</div>`;
      }).join("")
    : `<div class="bubble assistant" id="chiefWelcomeBubble">${chiefWelcomeText(isLive, geminiReady)}</div>`;

  const conflictBox = conflicts.length
    ? `<div class="alert-box"><strong>Active Conflicts &amp; Watchlist (${conflicts.length})</strong><ul style="margin:6px 0 0;padding-left:18px;">${conflicts.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>`
    : `<div class="card" style="border-color:rgba(111,212,180,0.3);margin-bottom:14px;"><div class="kv-line" style="color:var(--ok);"><strong>✓ All clear</strong> — no active conflicts detected.</div></div>`;

  const decRows = decisions.length
    ? decisions.map((d) => `<div class="decision-item"><span>${esc(d.summary)}</span><span class="mono">${esc(fmtDate(d.ts))}</span></div>`).join("")
    : `<div class="card-sub">No Chief AD decisions logged yet.</div>`;

  const thinkingBubble = state.chiefBusy
    ? `<div class="bubble assistant thinking"><span>${isLive ? "Gemini Chief AD is thinking" : "Chief AD is working"}</span><span class="thinking-dots"><i></i><i></i><i></i></span></div>`
    : "";

  return `
    <div class="toolbar">
      <div class="kv-line">
        <span class="pill ${isLive ? "pill-ok" : "pill-warn"}" id="chiefModePill">${isLive ? "✦ Gemini Live • Multi-turn Cinema AI" : geminiReady ? "Offline AD • Rule-based" : "Offline AD • Set GEMINI_API_KEY for Live AI"}</span>
      </div>
      ${chat.length ? `<button class="btn btn-secondary btn-sm" data-action="clear-chat" type="button">Clear Chat</button>` : ""}
    </div>
    ${conflictBox}
    <div class="chat-shell">
      <div class="chat-feed" id="chatFeed">${bubbles}${thinkingBubble}</div>
      <div class="chip-row">
        <button class="chip-btn" data-prompt="Brainstorm fresh creative ideas for this script" type="button">Brainstorm</button>
        <button class="chip-btn" data-prompt="How can we save money on this shoot?" type="button">Save money</button>
        <button class="chip-btn" data-prompt="Suggest visual style, lenses, and lighting" type="button">Visual style</button>
        <button class="chip-btn" data-prompt="Pitch a logline and trailer hook" type="button">Logline &amp; pitch</button>
        <button class="chip-btn" data-prompt="What conflicts need attention?" type="button">Conflicts</button>
        <button class="chip-btn" data-prompt="Switch country to India" type="button">India (INR)</button>
        <button class="chip-btn" data-prompt="Show safety checklist" type="button">Safety</button>
        <button class="chip-btn" data-prompt="Mark Maya unavailable on day 1" type="button">Maya off Day 1</button>
      </div>
      <form id="chiefChatForm" class="chat-composer">
        <input class="chat-input" id="chiefInput" type="text" autocomplete="off" placeholder="Brainstorm ideas, ask about any scene, or give an order..." maxlength="1000" required />
        <div class="mode-switch" role="group" aria-label="Chief AD mode">
          <span class="mode-glider" id="modeGlider" aria-hidden="true"></span>
          <button class="mode-opt ${isLive ? "active" : ""}" data-chief-mode="live" type="button" ${geminiReady ? "" : "disabled title=\"Set GEMINI_API_KEY on server to enable Gemini Live\""}>✦ Gemini Live</button>
          <button class="mode-opt ${!isLive ? "active" : ""}" data-chief-mode="offline" type="button">Offline AD</button>
        </div>
        <button class="btn btn-primary" type="submit" ${state.chiefBusy ? "disabled" : ""}>${state.chiefBusy ? "..." : "Send"}</button>
      </form>
    </div>

    <section class="card" style="margin-top:18px;">
      <h3 class="card-title">Decision Log</h3>
      ${decRows}
    </section>
  `;
}

function renderStudio() {
  const h = state.health;
  const p = state.activeProject;
  const llm = p && p.run_meta ? p.run_meta.llm : null;
  return `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">App Version</div><div class="kpi-value">${esc(h ? h.version : "-")}</div></div>
      <div class="kpi-card"><div class="kpi-label">OR-Tools Solver</div><div class="kpi-value">${h && h.ortools_available ? "Active" : "Fallback"}</div></div>
      <div class="kpi-card"><div class="kpi-label">Gemini Key</div><div class="kpi-value">${h && h.gemini_configured ? "Set" : "Not Set"}</div></div>
      <div class="kpi-card"><div class="kpi-label">PDF Parser</div><div class="kpi-value">${h && h.pdf_available ? "Ready" : "Missing"}</div></div>
    </div>

    <div class="card-grid">
      <article class="card">
        <h3 class="card-title">Mobile & Desktop Install</h3>
        <p class="kv-line">FILM FORCE is packaged as an installable <strong>Progressive Web App (PWA)</strong>. On Android Chrome or iOS Safari, open this URL and tap <strong>Add to Home Screen</strong> for a full-screen mobile app experience with offline app-shell caching.</p>
        <p class="kv-line">Desktop Chrome/Edge users can click <strong>Install App</strong> in the top bar when available.</p>
        <div><button class="btn btn-secondary btn-sm" data-action="replay-intro" type="button">Replay Opening Intro</button></div>
      </article>

      <article class="card">
        <h3 class="card-title">Active Run Telemetry</h3>
        ${llm ? `
          <div class="kv-line">Provider: <strong>${esc(llm.provider)}</strong></div>
          <div class="kv-line">Calls / Retries: <strong>${esc(llm.calls)} / ${esc(llm.retries)}</strong></div>
          <div class="kv-line">Tokens: <strong>${esc(llm.input_tokens)} in / ${esc(llm.output_tokens)} out</strong></div>
          <div class="kv-line">Latency: <strong>${esc(llm.total_latency_ms)} ms</strong></div>
          <div class="kv-line">Est. Cost: <strong>${esc(fmtUsd(llm.estimated_cost_usd))}</strong></div>
        ` : `<p class="kv-line">Active project ran in <strong>Offline heuristic mode</strong> (0 API calls, $0.00 cost). Set <code>GEMINI_API_KEY</code> on the server to enable live AI runs.</p>`}
      </article>

      <article class="card">
        <h3 class="card-title">Security Posture</h3>
        <div class="kv-line">• Database backend: <strong>${esc(h && h.db_backend === "postgres" ? "PostgreSQL (persistent)" : "SQLite (local)")}</strong></div>
        <div class="kv-line">• Team RBAC sign-in: <strong>${h && h.auth_required ? "Enforced" : "Local Director Mode"}</strong></div>
        <div class="kv-line">• Salted scrypt passwords, signed HttpOnly cookies, role-scoped invites.</div>
        <div class="kv-line">• Budget/rate cards stripped server-side for roles without budget access.</div>
        <div class="kv-line">• Strict CSP, upload allowlist (5 MB max), and rate limiting enabled.</div>
      </article>
    </div>
  `;
}

function renderGraphView() {
  const p = state.activeProject;
  if (!p) return renderNoProject();
  const f = state.graphFilters;
  return `
    <div class="graph-workspace">
      <div class="graph-toolbar">
        <div class="chip-row">
          <button class="graph-chip ${f.scene ? "on" : ""}" data-gfilter="scene" type="button"><span class="sw" style="background:#E5C65D"></span>Scenes</button>
          <button class="graph-chip ${f.character ? "on" : ""}" data-gfilter="character" type="button"><span class="sw" style="background:#C9D6EE"></span>Cast</button>
          <button class="graph-chip ${f.location ? "on" : ""}" data-gfilter="location" type="button"><span class="sw sw-hex" style="background:#5AB8B4"></span>Locations</button>
          <button class="graph-chip ${f.sfx ? "on" : ""}" data-gfilter="sfx" type="button"><span class="sw sw-diamond" style="background:#EC8B88"></span>SFX / Vehicles</button>
        </div>
        <div class="btn-group">
          <button class="btn btn-secondary btn-sm" id="gLabelsBtn" type="button">${state.graphLabels ? "Hide Labels" : "Show Labels"}</button>
          <button class="btn btn-secondary btn-sm" id="gPauseBtn" type="button">${state.graphPaused ? "Resume" : "Freeze"}</button>
          <button class="btn btn-secondary btn-sm" id="gRecenterBtn" type="button">Re-center</button>
        </div>
      </div>

      <div class="graph-stage">
        <canvas class="graph-canvas" id="obsidianGraphCanvas" aria-label="Interactive story graph"></canvas>
        <div class="graph-inspector" id="graphInspector" hidden></div>
        <div class="graph-hint">Drag nodes • Scroll to zoom • Hover or tap to illuminate connections</div>
      </div>
    </div>
  `;
}

function mountGraphIfActive() {
  const canvas = document.getElementById("obsidianGraphCanvas");
  const inspector = document.getElementById("graphInspector");
  if (!canvas || !state.activeProject) return;

  state.graphCtrl = mountObsidianGraph(canvas, state.activeProject, {
    filters: { ...state.graphFilters },
    onSelect(node) {
      if (!inspector) return;
      if (!node || !node.meta) {
        inspector.hidden = true;
        inspector.innerHTML = "";
        return;
      }
      const details = (node.meta.details || [])
        .map((line) => `<div class="kv-line">${esc(line)}</div>`)
        .join("");
      const jumpBtn = node.meta.sceneNumber
        ? `<div class="btn-group" style="margin-top:4px;">
             ${can("view_shots") ? `<button class="btn btn-primary btn-sm" data-action="graph-to-shots" type="button">Shot List</button>` : ""}
             ${can("use_chief") ? `<button class="btn btn-secondary btn-sm" data-action="graph-ask-chief" data-scene="${esc(node.meta.sceneNumber)}" type="button">Ask Chief AD</button>` : ""}
           </div>`
        : "";
      inspector.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
          <div>
            <div style="font-weight:600;font-size:0.92rem;color:var(--text);">${esc(node.meta.title)}</div>
            <div class="card-sub">${esc(node.meta.subtitle)}</div>
          </div>
          <button class="icon-btn" id="closeInspectorBtn" type="button" style="width:28px;height:28px;font-size:0.9rem;">✕</button>
        </div>
        ${details}
        ${jumpBtn}
      `;
      inspector.hidden = false;
      const closeBtn = document.getElementById("closeInspectorBtn");
      if (closeBtn) closeBtn.onclick = () => { inspector.hidden = true; };
    },
  });
  state.graphCtrl.setLabels(state.graphLabels);
  state.graphCtrl.setPaused(state.graphPaused);

  document.querySelectorAll("[data-gfilter]").forEach((btn) => {
    btn.onclick = () => {
      const k = btn.dataset.gfilter;
      state.graphFilters[k] = !state.graphFilters[k];
      btn.classList.toggle("on", state.graphFilters[k]);
      state.graphCtrl?.setFilter(k, state.graphFilters[k]);
    };
  });

  const lblBtn = document.getElementById("gLabelsBtn");
  if (lblBtn) {
    lblBtn.onclick = () => {
      state.graphLabels = !state.graphLabels;
      lblBtn.textContent = state.graphLabels ? "Hide Labels" : "Show Labels";
      state.graphCtrl?.setLabels(state.graphLabels);
    };
  }
  const pauseBtn = document.getElementById("gPauseBtn");
  if (pauseBtn) {
    pauseBtn.onclick = () => {
      state.graphPaused = !state.graphPaused;
      pauseBtn.textContent = state.graphPaused ? "Resume" : "Freeze";
      state.graphCtrl?.setPaused(state.graphPaused);
    };
  }
  const recBtn = document.getElementById("gRecenterBtn");
  if (recBtn) recBtn.onclick = () => state.graphCtrl?.recenter();
}

function render(opts = {}) {
  const skipAnim = Boolean(opts.skipAnim);
  if (state.graphCtrl) {
    state.graphCtrl.dispose();
    state.graphCtrl = null;
  }
  updateChrome();
  const root = document.getElementById("mainContent");
  if (!skipAnim) root.classList.remove("view-enter");
  switch (state.tab) {
    case "projects":
      root.innerHTML = renderProjects();
      break;
    case "graph":
      root.innerHTML = renderGraphView();
      mountGraphIfActive();
      break;
    case "board":
      root.innerHTML = state.activeProject
        ? renderBoardMarkup(state.activeProject, state.boardData, {
            esc,
            canEdit: can("edit_board"),
            filterRole: state.boardFilterRole,
          })
        : renderNoProject();
      break;
    case "schedule":
      root.innerHTML = renderSchedule();
      break;
    case "breakdowns":
      root.innerHTML = renderBreakdowns();
      break;
    case "shots":
      root.innerHTML = renderShots();
      break;
    case "budget":
      root.innerHTML = renderBudget();
      break;
    case "chief":
      root.innerHTML = renderChiefAD();
      break;
    case "studio":
      root.innerHTML = renderStudio();
      break;
    default:
      root.innerHTML = renderProjects();
  }
  if (!skipAnim) {
    // Trigger smooth cross-fade + gentle lift transition on tab switch
    void root.offsetWidth;
    root.classList.add("view-enter");
  }
  bindDynamicForms();
}

function bindDynamicForms() {
  const newTaskForm = document.getElementById("newTaskForm");
  if (newTaskForm && state.activeProject) {
    newTaskForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const title = document.getElementById("newTaskTitle").value.trim();
      if (!title) return;
      const sceneRaw = document.getElementById("newTaskScene").value.trim();
      try {
        await apiJson(`/api/projects/${state.activeProject.id}/board/tasks`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title,
            assignee_role: document.getElementById("newTaskRole").value,
            priority: document.getElementById("newTaskPrio").value,
            scene_number: sceneRaw ? Number(sceneRaw) : null,
          }),
        });
        await refreshBoard();
        render();
        toast("Task added to board.", "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  const reschedForm = document.getElementById("rescheduleForm");
  if (reschedForm && state.activeProject) {
    reschedForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const updated = await apiJson(`/api/projects/${state.activeProject.id}/reschedule`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            unavailable: document.getElementById("reschedUnavail").value,
            split_long_scenes: document.getElementById("reschedSplit").checked,
          }),
        });
        state.activeProject = updated;
        await refreshProjects();
        render();
        toast("Schedule updated.", "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  const countrySel = document.getElementById("countryPresetSelect");
  if (countrySel && state.activeProject) {
    countrySel.addEventListener("change", async () => {
      const pr = state.presets.find((x) => x.code === countrySel.value);
      if (!pr) return;
      try {
        state.activeProject = await apiJson(`/api/projects/${state.activeProject.id}/budget/rates`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...pr.rates, budget_cap: null }),
        });
        render();
        toast(`Switched budget rates to ${pr.name} (${pr.currency}).`, "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  const rateForm = document.getElementById("rateCardForm");
  if (rateForm && state.activeProject) {
    rateForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const capVal = document.getElementById("rcCap").value.trim();
      const payload = {
        country: (state.activeProject.rate_card && state.activeProject.rate_card.country) || "US",
        currency: (state.activeProject.rate_card && state.activeProject.rate_card.currency) || "USD",
        cast_day_rate: Number(document.getElementById("rcCast").value || 0),
        extra_day_rate: Number(document.getElementById("rcExtra").value || 0),
        crew_day_rate: Number(document.getElementById("rcCrew").value || 0),
        equipment_day_rate: Number(document.getElementById("rcEquip").value || 0),
        location_day_rate: Number(document.getElementById("rcLoc").value || 0),
        company_move_fee: Number(document.getElementById("rcMove").value || 0),
        sfx_scene_fee: Number(document.getElementById("rcSfx").value || 0),
        stunt_safety_fee: Number(document.getElementById("rcSafety").value || 0),
        contingency_pct: Number(document.getElementById("rcCont").value || 0),
        budget_cap: capVal === "" ? null : Number(capVal),
      };
      try {
        state.activeProject = await apiJson(`/api/projects/${state.activeProject.id}/budget/rates`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        render();
        toast("Budget recalculated.", "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  const chatForm = document.getElementById("chiefChatForm");
  if (chatForm && state.activeProject) {
    const feed = document.getElementById("chatFeed");
    if (feed) feed.scrollTop = feed.scrollHeight;
    requestAnimationFrame(moveModeGlider);
    chatForm.querySelectorAll("[data-chief-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.disabled) return;
        const nextMode = btn.dataset.chiefMode;
        if (nextMode === state.chiefMode) return;
        state.chiefMode = nextMode;
        const isLive = nextMode === "live";
        const geminiReady = Boolean(state.health && state.health.gemini_configured);

        // Smooth in-place glide: zero full DOM wipe, zero scroll jump, draft kept intact
        chatForm.querySelectorAll("[data-chief-mode]").forEach((b) => {
          b.classList.toggle("active", b.dataset.chiefMode === nextMode);
        });
        moveModeGlider();

        const pill = document.getElementById("chiefModePill");
        if (pill) {
          pill.className = `pill ${isLive ? "pill-ok" : "pill-warn"}`;
          pill.textContent = isLive
            ? "✦ Gemini Live • Multi-turn Cinema AI"
            : geminiReady
            ? "Offline AD • Rule-based"
            : "Offline AD • Set GEMINI_API_KEY for Live AI";
        }
        const welcome = document.getElementById("chiefWelcomeBubble");
        if (welcome) {
          welcome.classList.add("fading");
          setTimeout(() => {
            welcome.innerHTML = chiefWelcomeText(isLive, geminiReady);
            welcome.classList.remove("fading");
          }, 180);
        }
      });
    });
    chatForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (state.chiefBusy) return;
      const input = document.getElementById("chiefInput");
      const message = input.value.trim();
      if (!message) return;
      const mode = state.chiefMode || "offline";
      state.chiefBusy = true;
      render();
      try {
        const resp = await apiJson(`/api/projects/${state.activeProject.id}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message,
            offline: mode === "offline",
            provider: "gemini",
          }),
        });
        state.activeProject = resp.project;
        await refreshProjects();
        state.chiefBusy = false;
        render();
        if (resp.actions_executed && resp.actions_executed.length) {
          toast(`Applied ${resp.actions_executed.length} change(s).`, "ok");
        }
      } catch (err) {
        state.chiefBusy = false;
        // Gracefully recover when an open tab holds a stale project ID after server reset
        if (String(err.message || "").toLowerCase().includes("project not found")) {
          state.activeProject = null;
          await refreshProjects();
          render();
          toast("Session synced after server reset — please send your message again.", "err");
          return;
        }
        render();
        const retryInp = document.getElementById("chiefInput");
        if (retryInp) retryInp.value = message;
        toast(err.message, "err");
      }
    });
  }
}

async function refreshHealth() {
  try {
    state.health = await apiJson("/api/health");
  } catch {
    state.health = null;
  }
}

async function refreshBoard() {
  if (!state.activeProject || !can("view_board")) {
    state.boardData = { tasks: [], activity: [] };
    return;
  }
  try {
    state.boardData = await apiJson(`/api/projects/${state.activeProject.id}/board`);
  } catch {
    state.boardData = { tasks: [], activity: [] };
  }
}

async function refreshProjects() {
  state.projects = await apiJson("/api/projects");
  if (!state.activeProject && state.projects.length) {
    state.activeProject = await apiJson(`/api/projects/${state.projects[0].id}`);
    await refreshBoard();
  }
}

async function openProject(projectId, nextTab = "schedule") {
  state.activeProject = await apiJson(`/api/projects/${projectId}`);
  await refreshBoard();
  state.tab = allowedTab(nextTab) ? nextTab : "projects";
  render();
}

function showJobBanner(job) {
  const banner = document.getElementById("jobBanner");
  banner.hidden = false;
  document.getElementById("jobStage").textContent = (job.stage || "working").toUpperCase();
  document.getElementById("jobPct").textContent = `${job.progress || 0}%`;
  document.getElementById("jobProgressFill").style.width = `${job.progress || 0}%`;
  document.getElementById("jobMsg").textContent = job.error || job.message || "";
}

function hideJobBanner() {
  document.getElementById("jobBanner").hidden = true;
}

function pollJob(jobId) {
  if (state.pollingTimer) clearInterval(state.pollingTimer);
  state.activeJobId = jobId;
  state.jobBusy = true;
  if (state.tab === "projects") render({ skipAnim: true });

  const stopPolling = () => {
    if (state.pollingTimer) {
      clearInterval(state.pollingTimer);
      state.pollingTimer = null;
    }
    state.activeJobId = null;
    state.jobBusy = false;
  };

  const tick = async () => {
    if (state.activeJobId !== jobId) return;
    try {
      const job = await apiJson(`/api/jobs/${jobId}`);
      if (state.activeJobId !== jobId) return;
      showJobBanner(job);
      if (job.status === "completed") {
        stopPolling();
        setTimeout(hideJobBanner, 1800);
        await refreshProjects();
        if (job.project_id) {
          state.activeProject = await apiJson(`/api/projects/${job.project_id}`);
          await refreshBoard();
        }
        // Only stay/switch naturally — never yank user off another tab mid-work!
        render({ skipAnim: state.tab !== "projects" });
        toast(job.message || "Production ready!", "ok");
      } else if (job.status === "failed") {
        stopPolling();
        if (state.tab === "projects") render({ skipAnim: true });
        toast(job.error || "Pipeline failed.", "err");
      }
    } catch (err) {
      if (state.activeJobId !== jobId) return;
      stopPolling();
      if (state.tab === "projects") render({ skipAnim: true });
      toast(err.message, "err");
    }
  };
  tick();
  state.pollingTimer = setInterval(tick, 900);
}

async function runDemo(opts = {}) {
  if (state.jobBusy) {
    toast("A production is already building — please wait.", "err");
    return;
  }
  state.jobBusy = true;
  if (state.tab === "projects") render({ skipAnim: true });
  try {
    const job = await apiJson("/api/projects/demo", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        provider: opts.provider || "gemini",
        offline: opts.offline !== undefined ? opts.offline : true,
        style: opts.style || "handheld, warm tungsten, 35mm grain",
        unavailable: opts.unavailable || "",
        split_long_scenes: opts.split_long_scenes !== undefined ? opts.split_long_scenes : true,
      }),
    });
    closeModal();
    pollJob(job.id);
  } catch (err) {
    state.jobBusy = false;
    if (state.tab === "projects") render({ skipAnim: true });
    toast(err.message, "err");
  }
}

function openModal() {
  document.getElementById("createModal").hidden = false;
}

function closeModal() {
  document.getElementById("createModal").hidden = true;
}

function updateAuthFormUI() {
  const isReg = state.authMode === "register";
  const firstUser = !state.hasUsers;
  const sw = document.getElementById("authSwitch");
  if (sw) {
    sw.hidden = firstUser;
    sw.querySelectorAll("[data-auth-mode]").forEach((b) => {
      b.classList.toggle("active", b.dataset.authMode === state.authMode);
    });
  }
  const nameField = document.getElementById("authNameField");
  const nameInput = document.getElementById("authName");
  const invField = document.getElementById("authInviteField");
  const invInput = document.getElementById("authInvite");
  const sub = document.getElementById("authSubtitle");
  const submit = document.getElementById("authSubmitBtn");

  if (firstUser) {
    if (nameField) nameField.hidden = false;
    if (nameInput) nameInput.required = true;
    if (invField) invField.hidden = true;
    if (invInput) invInput.required = false;
    if (sub) sub.textContent = "Create the Studio Owner (Director) account";
    if (submit) submit.textContent = "Create Studio Account";
  } else if (isReg) {
    if (nameField) nameField.hidden = false;
    if (nameInput) nameInput.required = true;
    if (invField) invField.hidden = false;
    if (invInput) invInput.required = true;
    if (sub) sub.textContent = "Join production with your Director invite code";
    if (submit) submit.textContent = "Join Production";
  } else {
    if (nameField) nameField.hidden = true;
    if (nameInput) nameInput.required = false;
    if (invField) invField.hidden = true;
    if (invInput) invInput.required = false;
    if (sub) sub.textContent = "Sign in to your production workspace";
    if (submit) submit.textContent = "Sign In";
  }
}

function showAuthOverlay() {
  const ov = document.getElementById("authOverlay");
  if (!ov) return;
  if (!state.hasUsers) {
    state.authMode = "register";
  }
  updateAuthFormUI();
  ov.hidden = false;
}

function hideAuthOverlay() {
  const ov = document.getElementById("authOverlay");
  if (ov) ov.hidden = true;
}

async function openTeamModal() {
  const modal = document.getElementById("teamModal");
  const body = document.getElementById("teamModalBody");
  if (!modal || !body || !state.user) return;
  const u = state.user;
  const canInv = can("manage_invites");
  body.innerHTML = `
    <div class="invite-row" style="padding:12px;">
      <div style="display:flex;align-items:center;gap:10px;min-width:0;">
        <span class="role-badge">${esc(u.role_short)}</span>
        <div style="min-width:0;">
          <div style="font-weight:600;">${esc(u.name)}</div>
          <div class="card-sub">${esc(u.email)} • ${esc(u.role_label)} (${esc(u.mention)})</div>
        </div>
      </div>
      ${state.authRequired ? `<button class="btn btn-secondary btn-sm" id="logoutBtn" type="button">Sign Out</button>` : `<span class="pill pill-muted">Local Mode</span>`}
    </div>
    ${canInv ? `<div class="card-sub" style="padding:8px 2px;">Loading team &amp; invite codes...</div>` : ""}
  `;
  modal.hidden = false;

  let membersHtml = "";

  if (canInv) {
    try {
      const data = await apiJson("/api/auth/members");
      const users = data.users || [];
      const invites = data.invites || [];
      const userRows = users.length
        ? users.map((m) => `
            <div class="invite-row">
              <div style="min-width:0;">
                <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;">${esc(m.name)}</div>
                <div class="card-sub">${esc(m.email)}</div>
              </div>
              <select class="country-select" data-member-role="${esc(m.id)}" style="min-height:34px;font-size:0.78rem;">
                <option value="director" ${m.role === "director" ? "selected" : ""}>Director</option>
                <option value="first_ad" ${m.role === "first_ad" ? "selected" : ""}>1st AD</option>
                <option value="producer" ${m.role === "producer" ? "selected" : ""}>Line Producer</option>
                <option value="dop" ${m.role === "dop" ? "selected" : ""}>DoP / Camera</option>
                <option value="crew" ${m.role === "crew" ? "selected" : ""}>Crew / Viewer</option>
              </select>
            </div>
          `).join("")
        : `<div class="card-sub">No team accounts created yet (Local Director mode).</div>`;

      const invRows = invites.length
        ? invites.map((inv) => `
            <div class="invite-row">
              <div>
                <span class="task-key">${esc(inv.code)}</span>
                <span class="pill pill-muted" style="margin-left:6px;">${esc(inv.role_label)}</span>
                <span class="card-sub" style="margin-left:6px;">${esc(inv.uses)}/${esc(inv.max_uses)} used</span>
              </div>
              <div class="btn-group">
                <button class="btn btn-secondary btn-sm" style="min-height:30px;padding:0 10px;font-size:0.72rem;" data-copy-invite="${esc(inv.code)}" type="button">Copy</button>
                <button class="btn btn-danger btn-sm" style="min-height:30px;padding:0 10px;font-size:0.72rem;" data-del-invite="${esc(inv.code)}" type="button">✕</button>
              </div>
            </div>
          `).join("")
        : `<div class="card-sub">No active invite codes yet.</div>`;

      membersHtml = `
        <div style="border-top:1px solid var(--rim);padding-top:12px;">
          <div style="font-size:0.84rem;font-weight:600;margin-bottom:8px;">Invite Crew by Role</div>
          <form id="createInviteForm" class="inline-form">
            <select class="country-select" id="inviteRoleSelect" style="flex:1;">
              <option value="first_ad">1st AD (Schedule, Board, Chief AD)</option>
              <option value="producer">Line Producer (Budget, Board, Chief AD)</option>
              <option value="dop">DoP / Camera (Shots, Graph, Board)</option>
              <option value="crew" selected>Crew / Viewer (Board, Schedule, Scenes)</option>
            </select>
            <button class="btn btn-primary btn-sm" type="submit">Generate Code</button>
          </form>
          <div class="form-stack" style="gap:8px;margin-top:10px;">${invRows}</div>
        </div>
        <div style="border-top:1px solid var(--rim);padding-top:12px;">
          <div style="font-size:0.84rem;font-weight:600;margin-bottom:8px;">Production Team (${users.length})</div>
          <div class="form-stack" style="gap:8px;">${userRows}</div>
        </div>
      `;
    } catch (err) {
      membersHtml = `<div class="card-sub" style="color:var(--danger);">${esc(err.message)}</div>`;
    }
  }

  body.innerHTML = `
    <div class="invite-row" style="padding:12px;">
      <div style="display:flex;align-items:center;gap:10px;min-width:0;">
        <span class="role-badge">${esc(u.role_short)}</span>
        <div style="min-width:0;">
          <div style="font-weight:600;">${esc(u.name)}</div>
          <div class="card-sub">${esc(u.email)} • ${esc(u.role_label)} (${esc(u.mention)})</div>
        </div>
      </div>
      ${state.authRequired ? `<button class="btn btn-secondary btn-sm" id="logoutBtn" type="button">Sign Out</button>` : `<span class="pill pill-muted">Local Mode</span>`}
    </div>
    ${membersHtml}
  `;

  const logoutBtn = document.getElementById("logoutBtn");
  if (logoutBtn) {
    logoutBtn.onclick = async () => {
      try {
        await apiJson("/api/auth/logout", { method: "POST" });
      } catch {
        /* ignore */
      }
      state.user = null;
      state.activeProject = null;
      state.projects = [];
      state.boardData = { tasks: [], activity: [] };
      closeTeamModal();
      showAuthOverlay();
      updateChrome();
    };
  }

  const invForm = document.getElementById("createInviteForm");
  if (invForm) {
    invForm.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const inv = await apiJson("/api/auth/invites", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role: document.getElementById("inviteRoleSelect").value }),
        });
        toast(`Invite ${inv.code} created for ${inv.role_label}.`, "ok");
        await openTeamModal();
      } catch (err) {
        toast(err.message, "err");
      }
    };
  }

  body.querySelectorAll("[data-copy-invite]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(btn.dataset.copyInvite);
        toast(`Copied ${btn.dataset.copyInvite}.`, "ok");
      } catch {
        toast(btn.dataset.copyInvite, "ok");
      }
    };
  });

  body.querySelectorAll("[data-del-invite]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await apiJson(`/api/auth/invites/${encodeURIComponent(btn.dataset.delInvite)}`, { method: "DELETE" });
        toast("Invite revoked.", "ok");
        await openTeamModal();
      } catch (err) {
        toast(err.message, "err");
      }
    };
  });

  body.querySelectorAll("[data-member-role]").forEach((sel) => {
    sel.onchange = async () => {
      try {
        const updated = await apiJson(`/api/auth/members/${encodeURIComponent(sel.dataset.memberRole)}/role`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role: sel.value }),
        });
        toast(`${updated.name} is now ${updated.role_label}.`, "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    };
  });
}

function closeTeamModal() {
  const modal = document.getElementById("teamModal");
  if (modal) modal.hidden = true;
}

function openTaskModal(taskId) {
  const task = (state.boardData.tasks || []).find((t) => t.id === taskId);
  if (!task || !state.activeProject) return;
  state.activeTaskId = taskId;
  const modal = document.getElementById("taskModal");
  const titleEl = document.getElementById("taskModalTitle");
  const bodyEl = document.getElementById("taskModalBody");
  if (!modal || !titleEl || !bodyEl) return;

  titleEl.textContent = task.issue_key;
  bodyEl.innerHTML = renderTaskDetailMarkup(task, {
    esc,
    canEdit: can("edit_board"),
    canDelete: can("reschedule"),
    canComment: can("comment"),
  });
  modal.hidden = false;

  const statusSel = document.getElementById("editTaskStatus");
  if (statusSel) {
    statusSel.onchange = async () => {
      try {
        await apiJson(`/api/projects/${state.activeProject.id}/board/tasks/${task.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: statusSel.value }),
        });
        await refreshBoard();
        render();
        openTaskModal(task.id);
      } catch (err) {
        toast(err.message, "err");
      }
    };
  }

  const roleSel = document.getElementById("editTaskRole");
  if (roleSel) {
    roleSel.onchange = async () => {
      try {
        await apiJson(`/api/projects/${state.activeProject.id}/board/tasks/${task.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ assignee_role: roleSel.value }),
        });
        await refreshBoard();
        render({ skipAnim: true });
        toast("Owner role updated.", "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    };
  }

  bodyEl.querySelectorAll("[data-mention]").forEach((btn) => {
    btn.onclick = () => {
      const inp = document.getElementById("taskCommentInput");
      if (!inp) return;
      const prefix = inp.value && !inp.value.endsWith(" ") ? " " : "";
      inp.value += `${prefix}${btn.dataset.mention} `;
      inp.focus();
    };
  });

  const cForm = document.getElementById("taskCommentForm");
  if (cForm) {
    cForm.onsubmit = async (e) => {
      e.preventDefault();
      if (cForm.dataset.busy === "1") return;
      const inp = document.getElementById("taskCommentInput");
      const text = inp.value.trim();
      if (!text) return;
      cForm.dataset.busy = "1";
      try {
        await apiJson(`/api/projects/${state.activeProject.id}/board/tasks/${task.id}/comments`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ body: text }),
        });
        await refreshBoard();
        render({ skipAnim: true });
        openTaskModal(task.id);
        toast("Comment posted.", "ok");
      } catch (err) {
        cForm.dataset.busy = "0";
        toast(err.message, "err");
      }
    };
  }

  const delBtn = document.getElementById("deleteTaskBtn");
  if (delBtn) {
    delBtn.onclick = async () => {
      if (delBtn.disabled) return;
      delBtn.disabled = true;
      try {
        await apiJson(`/api/projects/${state.activeProject.id}/board/tasks/${task.id}`, { method: "DELETE" });
        closeTaskModal();
        await refreshBoard();
        render({ skipAnim: true });
        toast("Task deleted.", "ok");
      } catch (err) {
        delBtn.disabled = false;
        toast(err.message, "err");
      }
    };
  }
}

function closeTaskModal() {
  state.activeTaskId = null;
  const modal = document.getElementById("taskModal");
  if (modal) modal.hidden = true;
}

function spawnRipple(e) {
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const target = e.target.closest(".btn, .chip-btn, .graph-chip, .icon-btn, .mode-opt, .nav-btn, .tab-btn");
  if (!target || target.disabled) return;
  const rect = target.getBoundingClientRect();
  const size = Math.max(rect.width, rect.height) * 1.9;
  const x = (e.clientX || rect.left + rect.width / 2) - rect.left - size / 2;
  const y = (e.clientY || rect.top + rect.height / 2) - rect.top - size / 2;
  const dot = document.createElement("span");
  dot.className = "ff-ripple";
  dot.style.width = `${size}px`;
  dot.style.height = `${size}px`;
  dot.style.left = `${x}px`;
  dot.style.top = `${y}px`;
  target.appendChild(dot);
  const cleanup = () => dot.remove();
  dot.addEventListener("animationend", cleanup, { once: true });
  setTimeout(cleanup, 650); // fallback when parent becomes display:none before animationend
}

function bindEvents() {
  document.addEventListener("pointerdown", spawnRipple);
  document.querySelectorAll(".nav-btn, .tab-btn, .mobile-studio-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const next = btn.dataset.tab;
      if (!allowedTab(next) || next === state.tab) return;
      state.tab = next;
      // Render immediately for snappy transitions; refresh Board in background
      render();
      window.scrollTo({ top: 0, behavior: "smooth" });
      if (next === "board" && state.activeProject) {
        const pid = state.activeProject.id;
        refreshBoard().then(() => {
          if (state.tab === "board" && state.activeProject && state.activeProject.id === pid) {
            render({ skipAnim: true });
          }
        });
      }
    });
  });

  document.getElementById("newProjectTopBtn").addEventListener("click", openModal);
  document.getElementById("closeModalBtn").addEventListener("click", closeModal);
  document.getElementById("createModal").addEventListener("click", (e) => {
    if (e.target.id === "createModal") closeModal();
  });

  const sProf = document.getElementById("sidebarProfileBtn");
  const tProf = document.getElementById("topbarProfileBtn");
  if (sProf) sProf.addEventListener("click", openTeamModal);
  if (tProf) tProf.addEventListener("click", openTeamModal);
  document.getElementById("closeTeamModalBtn").addEventListener("click", closeTeamModal);
  document.getElementById("teamModal").addEventListener("click", (e) => {
    if (e.target.id === "teamModal") closeTeamModal();
  });
  document.getElementById("closeTaskModalBtn").addEventListener("click", closeTaskModal);
  document.getElementById("taskModal").addEventListener("click", (e) => {
    if (e.target.id === "taskModal") closeTaskModal();
  });

  document.getElementById("authSwitch").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-auth-mode]");
    if (!btn) return;
    state.authMode = btn.dataset.authMode;
    updateAuthFormUI();
  });

  document.getElementById("authForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const isReg = !state.hasUsers || state.authMode === "register";
    const payload = {
      email: document.getElementById("authEmail").value.trim(),
      password: document.getElementById("authPassword").value,
    };
    if (isReg) {
      payload.name = document.getElementById("authName").value.trim();
      payload.invite_code = document.getElementById("authInvite").value.trim();
    }
    try {
      const resp = await apiJson(isReg ? "/api/auth/register" : "/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      state.user = resp.user;
      state.hasUsers = true;
      hideAuthOverlay();
      document.getElementById("authPassword").value = "";
      await bootstrapWorkspace();
      toast(`Welcome, ${resp.user.name} (${resp.user.role_label}).`, "ok");
    } catch (err) {
      toast(err.message, "err");
    }
  });

  document.getElementById("loadDemoBtn").addEventListener("click", () => {
    runDemo({
      offline: document.getElementById("modeSelect").value === "offline",
      provider: document.getElementById("providerSelect").value,
      style: document.getElementById("styleInput").value,
      unavailable: document.getElementById("unavailInput").value,
      split_long_scenes: document.getElementById("splitCheck").checked,
    });
  });

  document.getElementById("uploadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (state.jobBusy) {
      toast("A production is already building — please wait.", "err");
      return;
    }
    const fileInput = document.getElementById("scriptFileInput");
    if (!fileInput.files.length) {
      toast("Choose a .fountain, .fdx, or .pdf file (or click Use Sample).", "err");
      return;
    }
    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    fd.append("provider", document.getElementById("providerSelect").value);
    fd.append("offline", document.getElementById("modeSelect").value === "offline" ? "true" : "false");
    fd.append("style", document.getElementById("styleInput").value);
    fd.append("unavailable", document.getElementById("unavailInput").value);
    fd.append("split_long_scenes", document.getElementById("splitCheck").checked ? "true" : "false");
    state.jobBusy = true;
    try {
      const job = await apiJson("/api/projects", { method: "POST", body: fd });
      closeModal();
      fileInput.value = "";
      pollJob(job.id);
    } catch (err) {
      state.jobBusy = false;
      toast(err.message, "err");
    }
  });

  document.getElementById("mainContent").addEventListener("click", async (e) => {
    const moveBtn = e.target.closest("[data-move-task]");
    if (moveBtn && state.activeProject) {
      e.stopPropagation();
      try {
        await apiJson(`/api/projects/${state.activeProject.id}/board/tasks/${moveBtn.dataset.moveTask}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: moveBtn.dataset.nextStatus }),
        });
        await refreshBoard();
        render();
      } catch (err) {
        toast(err.message, "err");
      }
      return;
    }

    const openTaskEl = e.target.closest("[data-open-task]");
    if (openTaskEl) {
      openTaskModal(openTaskEl.dataset.openTask);
      return;
    }

    const roleChip = e.target.closest("[data-board-role]");
    if (roleChip) {
      state.boardFilterRole = roleChip.dataset.boardRole;
      render();
      return;
    }

    const chip = e.target.closest("[data-prompt]");
    if (chip && state.activeProject) {
      const inp = document.getElementById("chiefInput");
      if (inp) {
        inp.value = chip.dataset.prompt;
        inp.focus();
      }
      return;
    }
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const action = btn.dataset.action;
    if (action === "open-modal") {
      openModal();
    } else if (action === "new-task-toggle") {
      const pnl = document.getElementById("newTaskPanel");
      if (pnl) {
        pnl.hidden = !pnl.hidden;
        if (!pnl.hidden) document.getElementById("newTaskTitle")?.focus();
      }
    } else if (action === "seed-board" && state.activeProject) {
      try {
        const res = await apiJson(`/api/projects/${state.activeProject.id}/board/seed`, { method: "POST" });
        state.boardData = { tasks: res.tasks || [], activity: res.activity || [] };
        render();
        toast(
          res.created_count > 0
            ? `Added ${res.created_count} prep task(s) from breakdown.`
            : "Board is already synced with breakdown.",
          "ok"
        );
      } catch (err) {
        toast(err.message, "err");
      }
    } else if (action === "replay-intro") {
      playIntro(true);
    } else if (action === "clear-chat" && state.activeProject) {
      try {
        state.activeProject = await apiJson(`/api/projects/${state.activeProject.id}/chat`, { method: "DELETE" });
        render();
        toast("Chat cleared (Decision Log kept).", "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    } else if (action === "graph-to-shots") {
      state.tab = "shots";
      render();
    } else if (action === "graph-ask-chief") {
      state.tab = "chief";
      render();
      const inp = document.getElementById("chiefInput");
      if (inp) {
        inp.value = `Tell me about scene ${btn.dataset.scene}`;
        inp.focus();
      }
    } else if (action === "quick-demo") {
      runDemo({ offline: true });
    } else if (action === "open-project") {
      await openProject(btn.dataset.id, "schedule");
    } else if (action === "clean-dupes") {
      const dupes = duplicateProjectIds();
      if (!dupes.length) return;
      const ok = window.confirm(
        `Remove ${dupes.length} older duplicate project(s)? The newest copy of each title will be kept.`
      );
      if (!ok) return;
      let removed = 0;
      for (const dp of dupes) {
        try {
          await apiJson(`/api/projects/${dp.id}`, { method: "DELETE" });
          if (state.activeProject && state.activeProject.id === dp.id) {
            state.activeProject = null;
            state.boardData = { tasks: [], activity: [] };
          }
          removed += 1;
        } catch (err) {
          toast(err.message, "err");
        }
      }
      await refreshProjects();
      render();
      toast(`Cleaned ${removed} duplicate project(s).`, "ok");
    } else if (action === "delete-project") {
      const ok = window.confirm(`Delete "${btn.dataset.title}"? This cannot be undone.`);
      if (!ok) return;
      try {
        await apiJson(`/api/projects/${btn.dataset.id}`, { method: "DELETE" });
        if (state.activeProject && state.activeProject.id === btn.dataset.id) {
          state.activeProject = null;
          state.boardData = { tasks: [], activity: [] };
        }
        await refreshProjects();
        render();
        toast("Project deleted.", "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    } else if (action === "approve" && state.activeProject) {
      const scNum = Number(btn.dataset.scene);
      const status = btn.dataset.status;
      const noteEl = document.getElementById(`note-${scNum}`);
      const note = noteEl ? noteEl.value : "";
      try {
        state.activeProject = await apiJson(
          `/api/projects/${state.activeProject.id}/shotlists/${scNum}/approval`,
          {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status, note }),
          }
        );
        await refreshProjects();
        await refreshBoard();
        render();
        toast(
          status === "approved"
            ? `Scene ${scNum} approved.`
            : `Revision requested for Scene ${scNum} — DoP task added to Board.`,
          "ok"
        );
      } catch (err) {
        toast(err.message, "err");
      }
    }
  });

  // Keep gliding bottom nav pill and Chief AD mode glider aligned on resize/orientation change
  window.addEventListener("resize", () => requestAnimationFrame(() => {
    moveNavGlider();
    moveModeGlider();
  }));

  // PWA Install Prompt
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.deferredInstall = e;
    document.getElementById("installBtn").hidden = false;
  });

  document.getElementById("installBtn").addEventListener("click", async () => {
    if (!state.deferredInstall) return;
    state.deferredInstall.prompt();
    await state.deferredInstall.userChoice;
    state.deferredInstall = null;
    document.getElementById("installBtn").hidden = true;
  });
}

function playIntro(force = false) {
  const overlay = document.getElementById("introOverlay");
  if (!overlay) return;
  if (!force && sessionStorage.getItem("ff_intro_seen") === "1") return;
  sessionStorage.setItem("ff_intro_seen", "1");

  overlay.classList.remove("leaving");
  overlay.hidden = false;
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    overlay.classList.add("leaving");
    setTimeout(() => {
      overlay.hidden = true;
      overlay.classList.remove("leaving");
    }, 560);
  };
  overlay.onclick = finish;
  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  setTimeout(finish, reduced ? 900 : 1950);
}

async function bootstrapWorkspace() {
  if (can("view_budget")) {
    try {
      state.presets = await apiJson("/api/budget/presets");
    } catch {
      state.presets = [];
    }
  } else {
    state.presets = [];
  }
  try {
    await refreshProjects();
  } catch (err) {
    toast(err.message, "err");
  }
  render();
}

async function init() {
  playIntro(false);
  bindEvents();
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  await refreshHealth();
  try {
    const me = await apiJson("/api/auth/me");
    state.authRequired = Boolean(me.auth_required);
    state.hasUsers = Boolean(me.has_users);
    state.user = me.user || null;
    state.roles = me.roles || [];
  } catch {
    state.authRequired = false;
    state.user = null;
  }

  if (state.authRequired && !state.user) {
    updateChrome();
    showAuthOverlay();
    return;
  }
  hideAuthOverlay();
  await bootstrapWorkspace();
}

init();
