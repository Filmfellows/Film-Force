"""Printable HTML / PDF-ready Daily Call Sheet generator."""
from __future__ import annotations

import html
from typing import Any

_DEFAULT_CALL_TIMES = {
    "day": ("07:00 AM", "07:30 AM", "06:30 PM"),
    "magic": ("05:00 AM", "05:30 AM", "07:30 AM"),
    "night": ("05:00 PM", "05:30 PM", "04:00 AM"),
}


def render_callsheet_html(project: dict[str, Any], day_number: int) -> str:
    """Render a self-contained printable daily call sheet (Print -> Save as PDF)."""
    sched = project.get("schedule") or {}
    days = sched.get("days") or []
    day = next((d for d in days if int(d["day"]) == int(day_number)), None)
    if day is None:
        raise KeyError(f"Shoot day {day_number} not found.")

    script = project.get("script") or {}
    scenes_by_num = {s["number"]: s for s in script.get("scenes", [])}
    bds_by_num = {b["scene_number"]: b for b in project.get("breakdowns", [])}
    sls_by_num = {sl["scene_number"]: sl for sl in project.get("shotlists", [])}

    e = html.escape
    light = str(day.get("light", "day")).lower()
    crew_call, shoot_call, est_wrap = _DEFAULT_CALL_TIMES.get(light, _DEFAULT_CALL_TIMES["day"])

    parts = day.get("parts") or [
        {"scene_number": n, "part": 1, "total_parts": 1, "minutes": None}
        for n in day.get("scenes", [])
    ]

    scene_rows = []
    safety_alerts: list[str] = []
    sfx_items: list[str] = []
    props_items: list[str] = []
    cast_seen: list[str] = list(day.get("cast", []))

    for p in parts:
        sc_num = p["scene_number"]
        sc = scenes_by_num.get(sc_num, {})
        bd = bds_by_num.get(sc_num, {})
        sl = sls_by_num.get(sc_num, {})
        label = f"Sc {sc_num}"
        if p.get("total_parts", 1) > 1:
            label += f" (pt {p['part']}/{p['total_parts']})"
        est_min = f"{p['minutes']} min" if p.get("minutes") else "-"
        n_shots = len(sl.get("shots", []))
        approval = str(sl.get("approval_status", "pending")).replace("_", " ").upper()
        scene_rows.append(
            f"<tr>"
            f"<td><strong>{e(label)}</strong></td>"
            f"<td>{e(sc.get('heading', ''))}</td>"
            f"<td>{e(', '.join(bd.get('cast') or sc.get('characters') or []))}</td>"
            f"<td>{n_shots}</td>"
            f"<td>{e(est_min)}</td>"
            f"<td><span class='badge badge-{e(str(sl.get('approval_status', 'pending')))}'>{e(approval)}</span></td>"
            f"</tr>"
        )
        for s in bd.get("safety_notes", []):
            if s not in safety_alerts:
                safety_alerts.append(f"Sc {sc_num}: {s}")
        for x in bd.get("sfx", []):
            if x not in sfx_items:
                sfx_items.append(x)
        for x in bd.get("props", []):
            if x not in props_items:
                props_items.append(x)

    cast_rows = "".join(
        f"<tr><td><strong>{e(name)}</strong></td><td>{e(crew_call)}</td><td>TBD</td><td>On Set</td></tr>"
        for name in (cast_seen or ["None"])
    )
    safety_html = (
        "<ul>" + "".join(f"<li>{e(s)}</li>" for s in safety_alerts) + "</ul>"
        if safety_alerts
        else "<p>Standard on-set safety protocols apply. No special hazards flagged.</p>"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Call Sheet Day {day_number} — {e(project.get('title', 'FILM FORCE'))}</title>
  <style>
    :root {{ --navy:#112340; --gold:#C9A842; --ink:#172133; --muted:#56657D; --line:#D5DCE6; --bg:#F5F7FA; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif; background:var(--bg); color:var(--ink); padding:24px; }}
    .sheet {{ max-width:900px; margin:0 auto; background:#FFFFFF; border:1px solid var(--line); border-radius:12px; padding:28px 32px; }}
    .top {{ display:flex; justify-content:space-between; align-items:flex-start; border-bottom:3px solid var(--navy); padding-bottom:16px; gap:16px; flex-wrap:wrap; }}
    .brand {{ font-size:0.78rem; letter-spacing:0.14em; text-transform:uppercase; color:var(--gold); font-weight:700; }}
    h1 {{ margin:4px 0 2px; font-size:1.75rem; color:var(--navy); }}
    .sub {{ font-size:0.88rem; color:var(--muted); }}
    .day-box {{ text-align:right; background:var(--navy); color:#FFF; padding:12px 18px; border-radius:10px; }}
    .day-box .num {{ font-size:1.4rem; font-weight:800; color:#E8CC6D; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin:18px 0; }}
    .stat {{ border:1px solid var(--line); border-radius:8px; padding:10px 12px; background:#FAFBFD; }}
    .stat .lbl {{ font-size:0.68rem; text-transform:uppercase; letter-spacing:0.08em; color:var(--muted); font-weight:700; }}
    .stat .val {{ font-size:1rem; font-weight:700; margin-top:4px; color:var(--navy); }}
    h2 {{ font-size:0.88rem; text-transform:uppercase; letter-spacing:0.08em; color:var(--navy); border-bottom:1px solid var(--line); padding-bottom:6px; margin:22px 0 10px; }}
    table {{ width:100%; border-collapse:collapse; font-size:0.85rem; }}
    th, td {{ border-bottom:1px solid var(--line); padding:8px 10px; text-align:left; vertical-align:top; }}
    th {{ background:#EEF2F7; font-size:0.72rem; text-transform:uppercase; letter-spacing:0.05em; color:var(--muted); }}
    .safety {{ background:#FDF2F2; border:1px solid #F2C6C6; border-left:4px solid #C0392B; border-radius:8px; padding:10px 14px; font-size:0.85rem; }}
    .safety ul {{ margin:4px 0 0; padding-left:18px; }}
    .badge {{ font-size:0.7rem; font-weight:700; padding:2px 7px; border-radius:999px; background:#EEF2F7; }}
    .badge-approved {{ background:#E3F5EE; color:#1E7C5B; }}
    .badge-revision_requested {{ background:#FBEAEA; color:#B33A3A; }}
    .print-bar {{ max-width:900px; margin:0 auto 14px; display:flex; justify-content:flex-end; gap:8px; }}
    .print-btn {{ background:var(--navy); color:#FFF; border:0; padding:9px 16px; border-radius:999px; font-weight:600; cursor:pointer; }}
    .foot {{ margin-top:24px; font-size:0.75rem; color:var(--muted); display:flex; justify-content:space-between; border-top:1px solid var(--line); padding-top:10px; }}
    @media print {{ body {{ background:#FFF; padding:0; }} .sheet {{ border:0; padding:0; }} .print-bar {{ display:none; }} }}
  </style>
</head>
<body>
  <div class="print-bar">
    <button class="print-btn" onclick="window.print()">Print / Save as PDF</button>
  </div>
  <div class="sheet">
    <div class="top">
      <div>
        <div class="brand">Fellow Films • Film Force Production</div>
        <h1>{e(project.get('title', 'Untitled'))}</h1>
        <div class="sub">Locations: {e(' → '.join(day.get('locations', [])) or '-')} • Company Moves: {int(day.get('company_moves', 0))}</div>
      </div>
      <div class="day-box">
        <div class="num">DAY {day_number} of {len(days)}</div>
        <div style="font-size:0.8rem; opacity:0.9;">{e(light.upper())} SHOOT</div>
      </div>
    </div>

    <div class="grid">
      <div class="stat"><div class="lbl">General Crew Call</div><div class="val">{e(crew_call)}</div></div>
      <div class="stat"><div class="lbl">Shooting Call</div><div class="val">{e(shoot_call)}</div></div>
      <div class="stat"><div class="lbl">Est. Wrap</div><div class="val">{e(est_wrap)}</div></div>
      <div class="stat"><div class="lbl">Scheduled Hours</div><div class="val">{day.get('shoot_minutes', 0) / 60:.1f} h</div></div>
    </div>

    <h2>Shoot Schedule</h2>
    <table>
      <thead><tr><th>Unit</th><th>Scene Heading</th><th>Cast</th><th>Shots</th><th>Est.</th><th>Director Sign-Off</th></tr></thead>
      <tbody>{''.join(scene_rows)}</tbody>
    </table>

    <h2>Cast Call</h2>
    <table>
      <thead><tr><th>Character</th><th>Call Time</th><th>HMU / Wardrobe</th><th>Status</th></tr></thead>
      <tbody>{cast_rows}</tbody>
    </table>

    <h2>Department Notes</h2>
    <p style="font-size:0.85rem;margin:6px 0;"><strong>SFX:</strong> {e(', '.join(sfx_items) or 'None')} &nbsp;|&nbsp; <strong>Props:</strong> {e(', '.join(props_items) or 'See breakdown')}</p>

    <h2>Safety &amp; Hazards</h2>
    <div class="safety">{safety_html}</div>

    <div class="foot">
      <span>Generated by FILM FORCE v0.3.0 — Verify call times &amp; permits before distribution.</span>
      <span>1st AD / Director Sign-Off: ______________________</span>
    </div>
  </div>
</body>
</html>
"""
