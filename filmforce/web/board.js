/**
 * FILM FORCE — Minimalist Linear/Jira-style Department Board & Comments UI helpers.
 */

const COLS = [
  { id: "todo", label: "To Do", next: "in_prep", nextLabel: "→ Prep" },
  { id: "in_prep", label: "In Prep", next: "in_review", nextLabel: "→ Review" },
  { id: "in_review", label: "In Review", next: "done", nextLabel: "✓ Done" },
  { id: "done", label: "Done", next: null, nextLabel: "" },
];

const ROLE_LABELS = {
  director: "DIR",
  first_ad: "1AD",
  producer: "PROD",
  dop: "DOP",
  crew: "CREW",
};

export function formatMentions(text, escFn) {
  return escFn(text).replace(
    /@(director|1stad|first_ad|producer|dop|crew)\b/gi,
    '<span class="mention-chip">@$1</span>'
  );
}

export function renderBoardMarkup(project, boardData, { esc, canEdit, filterRole }) {
  const tasks = (boardData && boardData.tasks) || [];
  const activity = (boardData && boardData.activity) || [];
  const filtered = filterRole === "all"
    ? tasks
    : tasks.filter((t) => t.assignee_role === filterRole);

  const colsHtml = COLS.map((col) => {
    const items = filtered.filter((t) => t.status === col.id);
    const cards = items.map((t) => `
      <div class="task-card" data-open-task="${esc(t.id)}">
        <div class="task-top">
          <span><span class="prio-dot prio-${esc(t.priority)}"></span><span class="task-key">${esc(t.issue_key)}</span></span>
          <span>${t.scene_number ? `Sc ${esc(t.scene_number)}` : ""}${t.shoot_day ? ` • D${esc(t.shoot_day)}` : ""}</span>
        </div>
        <div class="task-title">${esc(t.title)}</div>
        <div class="task-foot">
          <div class="tag-row">
            <span class="pill pill-muted">${esc(ROLE_LABELS[t.assignee_role] || t.assignee_role)}</span>
            ${t.comment_count ? `<span class="tag">${esc(t.comment_count)} cmt</span>` : ""}
          </div>
          ${canEdit && col.next ? `<button class="btn btn-secondary btn-sm" style="min-height:28px;padding:0 10px;font-size:0.72rem;" data-move-task="${esc(t.id)}" data-next-status="${esc(col.next)}" type="button">${esc(col.nextLabel)}</button>` : ""}
        </div>
      </div>
    `).join("");

    return `
      <div class="board-col">
        <div class="board-col-head">
          <span>${esc(col.label)}</span>
          <span class="tag mono">${items.length}</span>
        </div>
        ${cards || `<div class="card-sub" style="padding:8px 4px;">Empty</div>`}
      </div>
    `;
  }).join("");

  const actHtml = activity.slice(0, 10).map((a) => `
    <div class="decision-item">
      <span><strong>${esc(a.actor_name)}:</strong> ${esc(a.summary)}</span>
      <span class="mono">${new Date(a.created_at * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</span>
    </div>
  `).join("");

  return `
    <div class="toolbar">
      <div class="chip-row">
        <button class="graph-chip ${filterRole === "all" ? "on" : ""}" data-board-role="all" type="button">All</button>
        <button class="graph-chip ${filterRole === "director" ? "on" : ""}" data-board-role="director" type="button">DIR</button>
        <button class="graph-chip ${filterRole === "first_ad" ? "on" : ""}" data-board-role="first_ad" type="button">1AD</button>
        <button class="graph-chip ${filterRole === "producer" ? "on" : ""}" data-board-role="producer" type="button">PROD</button>
        <button class="graph-chip ${filterRole === "dop" ? "on" : ""}" data-board-role="dop" type="button">DOP</button>
        <button class="graph-chip ${filterRole === "crew" ? "on" : ""}" data-board-role="crew" type="button">CREW</button>
      </div>
      ${canEdit ? `
        <div class="btn-group">
          <button class="btn btn-secondary btn-sm" data-action="seed-board" type="button">Auto-Create from Breakdown</button>
          <button class="btn btn-primary btn-sm" data-action="new-task-toggle" type="button">+ New Task</button>
        </div>
      ` : ""}
    </div>

    <div class="inline-panel" id="newTaskPanel" hidden>
      <form id="newTaskForm" class="inline-form">
        <label class="field" style="min-width:220px;">
          <span>Task title</span>
          <input type="text" id="newTaskTitle" placeholder="Confirm rain tower permit for Sc 1" maxlength="160" required />
        </label>
        <label class="field" style="max-width:140px;min-width:120px;">
          <span>Owner</span>
          <select id="newTaskRole">
            <option value="director">Director</option>
            <option value="first_ad">1st AD</option>
            <option value="producer">Producer</option>
            <option value="dop">DoP</option>
            <option value="crew" selected>Crew</option>
          </select>
        </label>
        <label class="field" style="max-width:130px;min-width:110px;">
          <span>Priority</span>
          <select id="newTaskPrio">
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="normal" selected>Normal</option>
            <option value="low">Low</option>
          </select>
        </label>
        <label class="field" style="max-width:96px;min-width:80px;">
          <span>Scene #</span>
          <input type="number" id="newTaskScene" min="1" placeholder="-" />
        </label>
        <button class="btn btn-primary btn-sm" type="submit">Add</button>
      </form>
    </div>

    <div class="board-grid">${colsHtml}</div>

    <section class="card" style="margin-top:18px;">
      <h3 class="card-title">Recent Activity</h3>
      ${actHtml || `<div class="card-sub">No activity yet — auto-create tasks from Breakdown or add one above.</div>`}
    </section>
  `;
}

export function renderTaskDetailMarkup(task, { esc, canEdit, canDelete, canComment }) {
  const commentsHtml = (task.comments || []).map((c) => `
    <div class="comment-item">
      <div class="comment-meta">
        <span><strong>${esc(c.author_name)}</strong> • ${esc(ROLE_LABELS[c.author_role] || c.author_role)}</span>
        <span class="mono">${new Date(c.created_at * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</span>
      </div>
      <div>${formatMentions(c.body, esc)}</div>
    </div>
  `).join("");

  return `
    <div class="kv-line">
      <span class="task-key">${esc(task.issue_key)}</span>
      ${task.scene_number ? ` • Scene ${esc(task.scene_number)}` : ""}
      ${task.shoot_day ? ` • Day ${esc(task.shoot_day)}` : ""}
    </div>
    <div style="font-size:1.05rem;font-weight:600;">${esc(task.title)}</div>
    ${task.description ? `<div class="kv-line">${esc(task.description)}</div>` : ""}

    ${canEdit ? `
      <div class="form-grid">
        <label class="field">
          <span>Status</span>
          <select id="editTaskStatus">
            ${COLS.map((c) => `<option value="${c.id}" ${task.status === c.id ? "selected" : ""}>${c.label}</option>`).join("")}
          </select>
        </label>
        <label class="field">
          <span>Owner role</span>
          <select id="editTaskRole">
            <option value="director" ${task.assignee_role === "director" ? "selected" : ""}>Director</option>
            <option value="first_ad" ${task.assignee_role === "first_ad" ? "selected" : ""}>1st AD</option>
            <option value="producer" ${task.assignee_role === "producer" ? "selected" : ""}>Line Producer</option>
            <option value="dop" ${task.assignee_role === "dop" ? "selected" : ""}>DoP / Camera</option>
            <option value="crew" ${task.assignee_role === "crew" ? "selected" : ""}>Crew</option>
          </select>
        </label>
      </div>
    ` : ""}

    <div style="border-top:1px solid var(--rim);padding-top:12px;">
      <div style="font-size:0.82rem;font-weight:600;margin-bottom:8px;">Comments (${(task.comments || []).length})</div>
      <div class="form-stack" style="gap:8px;max-height:220px;overflow-y:auto;">
        ${commentsHtml || `<div class="card-sub">No comments yet. Tag a department like <code>@dop</code> or <code>@producer</code>.</div>`}
      </div>
    </div>

    ${canComment ? `
      <form id="taskCommentForm" class="form-stack" style="gap:8px;">
        <div class="chip-row">
          <button class="chip-btn" type="button" data-mention="@director">@director</button>
          <button class="chip-btn" type="button" data-mention="@1stad">@1stad</button>
          <button class="chip-btn" type="button" data-mention="@producer">@producer</button>
          <button class="chip-btn" type="button" data-mention="@dop">@dop</button>
          <button class="chip-btn" type="button" data-mention="@crew">@crew</button>
        </div>
        <div class="chat-composer">
          <input class="chat-input" id="taskCommentInput" type="text" placeholder="Add a comment..." maxlength="1000" required />
          <button class="btn btn-primary btn-sm" type="submit">Post</button>
        </div>
      </form>
    ` : ""}

    ${canDelete ? `<div style="display:flex;justify-content:flex-end;"><button class="btn btn-danger btn-sm" id="deleteTaskBtn" type="button">Delete Task</button></div>` : ""}
  `;
}
