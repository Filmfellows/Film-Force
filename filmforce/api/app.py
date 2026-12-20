"""FastAPI application factory serving the REST API, Auth/RBAC, Board, and Web + Mobile PWA."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from filmforce import __version__
from filmforce.api.auth_routes import build_auth_router, get_current_user, require_perm
from filmforce.api.board_routes import build_board_router
from filmforce.api.schemas import (
    ApprovalRequest,
    ChatRequest,
    ChatResponse,
    DemoCreateRequest,
    HealthResponse,
    JobResponse,
    ProjectDetail,
    ProjectSummary,
    RescheduleRequest,
)
from filmforce.api.security import (
    MAX_UPLOAD_BYTES,
    SecurityHeadersMiddleware,
    SlidingWindowRateLimiter,
    parse_unavailable_spec,
    sanitize_filename,
    validate_upload,
)
from filmforce.api.service import (
    SAMPLE_SCRIPT_PATH,
    enrich_project,
    execute_chief_ad_turn,
    is_ortools_available,
    is_pdf_available,
    provider_configured,
    render_schedule_md,
    render_shotlist_csv,
    reschedule_project_data,
    serialize_unavailable,
    start_pipeline_job,
)
from filmforce.db.auth import AuthStore, has_perm
from filmforce.db.backend import DBBackend
from filmforce.db.board import BoardStore
from filmforce.db.store import ProjectStore
from filmforce.schemas.budget import RateCard
from filmforce.tools.budget.calculator import list_country_presets
from filmforce.tools.exporters.callsheet import render_callsheet_html

WEB_DIR = Path(__file__).resolve().parents[1] / "web"


def create_app(
    *,
    db_path: str | Path | None = None,
    sync_jobs: bool = False,
    rate_limit_per_min: int = 20,
    auth_required: bool | None = None,
) -> FastAPI:
    app = FastAPI(
        title="FILM FORCE API",
        version=__version__,
        description="AI assistant-director team for filmmakers — Profiles, Board, Web & Mobile PWA.",
    )
    app.add_middleware(SecurityHeadersMiddleware)

    if auth_required is None:
        auth_required = os.environ.get("FILMFORCE_AUTH_REQUIRED", "0") == "1"

    db = DBBackend(db_path=db_path)
    store = ProjectStore(db=db)
    auth_store = AuthStore(db=db)
    board_store = BoardStore(db=db)
    limiter = SlidingWindowRateLimiter(max_requests=rate_limit_per_min, window_seconds=60.0)

    app.state.db = db
    app.state.store = store
    app.state.auth_store = auth_store
    app.state.board_store = board_store
    app.state.auth_required = auth_required

    app.include_router(build_auth_router(auth_store, auth_required))
    app.include_router(build_board_router(store, board_store, auth_store, auth_required))

    def _client_key(request: Request) -> str:
        return request.client.host if request.client else "local"

    def _scrub_for_role(proj: dict, user: dict) -> dict:
        """Strip budget/cost/rate fields from API payloads for roles without `view_budget`."""
        if has_perm(user, "view_budget"):
            return proj
        out = dict(proj)
        out["rate_card"] = {}
        out["budget"] = {}
        out["conflicts"] = [c for c in out.get("conflicts", []) if "budget" not in c.lower()]
        return out

    # ---- Health ----------------------------------------------------------
    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            version=__version__,
            db_backend=db.kind,
            auth_required=auth_required,
            ortools_available=is_ortools_available(),
            gemini_configured=provider_configured("gemini"),
            anthropic_configured=provider_configured("anthropic"),
            pdf_available=is_pdf_available(),
        )

    # ---- Projects --------------------------------------------------------
    @app.get("/api/projects", response_model=list[ProjectSummary])
    def list_projects(request: Request) -> list[dict]:
        user = require_perm(request, auth_store, auth_required, "view_projects")
        rows = store.list_projects()
        if not has_perm(user, "view_budget"):
            for r in rows:
                r["estimated_cost_usd"] = 0.0
        return rows

    @app.get("/api/projects/{project_id}", response_model=ProjectDetail)
    def get_project(project_id: str, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "view_projects")
        proj = store.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        return _scrub_for_role(enrich_project(proj), user)

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: str, request: Request) -> dict:
        require_perm(request, auth_store, auth_required, "delete_project")
        if not store.delete_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        board_store.delete_project_data(project_id)
        return {"deleted": True, "id": project_id}

    @app.post("/api/projects/demo", response_model=JobResponse, status_code=202)
    def create_demo_project(body: DemoCreateRequest, request: Request) -> dict:
        require_perm(request, auth_store, auth_required, "upload")
        limiter.check(_client_key(request))
        if not body.offline and not provider_configured(body.provider):
            raise HTTPException(
                status_code=400,
                detail=f"Provider '{body.provider}' has no API key set on the server. "
                       "Use offline mode or set the key in your environment.",
            )
        unavailable = parse_unavailable_spec(body.unavailable)
        raw = SAMPLE_SCRIPT_PATH.read_bytes()
        return start_pipeline_job(
            store,
            raw_bytes=raw,
            filename="the_last_reel.fountain",
            provider=body.provider,
            offline=body.offline,
            style=body.style.strip(),
            unavailable=unavailable,
            split_long_scenes=body.split_long_scenes,
            sync=sync_jobs,
        )

    @app.post("/api/projects", response_model=JobResponse, status_code=202)
    async def upload_project(
        request: Request,
        file: UploadFile = File(...),
        provider: str = Form("gemini"),
        offline: bool = Form(True),
        style: str = Form(""),
        unavailable: str = Form(""),
        split_long_scenes: bool = Form(True),
    ) -> dict:
        require_perm(request, auth_store, auth_required, "upload")
        limiter.check(_client_key(request))
        provider_clean = provider.strip().lower()
        if provider_clean not in ("gemini", "anthropic"):
            raise HTTPException(status_code=400, detail="Provider must be 'gemini' or 'anthropic'.")
        if not offline and not provider_configured(provider_clean):
            raise HTTPException(
                status_code=400,
                detail=f"Provider '{provider_clean}' has no API key set on the server. "
                       "Switch to Offline mode or configure the key in your environment.",
            )
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        safe_name = validate_upload(file.filename or "script.fountain", len(data))
        parsed_unavail = parse_unavailable_spec(unavailable)
        return start_pipeline_job(
            store,
            raw_bytes=data,
            filename=safe_name,
            provider=provider_clean,
            offline=offline,
            style=style.strip()[:500],
            unavailable=parsed_unavail,
            split_long_scenes=split_long_scenes,
            sync=sync_jobs,
        )

    # ---- Jobs ------------------------------------------------------------
    @app.get("/api/jobs/{job_id}", response_model=JobResponse)
    def get_job(job_id: str, request: Request) -> dict:
        require_perm(request, auth_store, auth_required, "view_projects")
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    # ---- Human Approval Gate (Director only) -----------------------------
    @app.patch("/api/projects/{project_id}/shotlists/{scene_number}/approval", response_model=ProjectDetail)
    def set_shotlist_approval(project_id: str, scene_number: int, body: ApprovalRequest, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "approve")
        try:
            updated = store.update_approval(project_id, scene_number, body.status, body.note)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found.")
        board_store.log_activity(
            project_id,
            user["name"],
            user["role"],
            f"Sc {scene_number} shot list → {body.status.replace('_', ' ')}",
        )
        # Jira workflow link: requesting revision auto-creates a fix ticket for DoP
        if body.status == "revision_requested":
            board_store.create_task(
                project_id=project_id,
                title=f"Revise shot list for Sc {scene_number}",
                description=body.note or "Director requested shot coverage revision.",
                priority="high",
                assignee_role="dop",
                scene_number=scene_number,
                created_by=user["name"],
                actor_role=user["role"],
            )
        return _scrub_for_role(enrich_project(updated), user)

    # ---- Instant Reschedule (Director / 1st AD) --------------------------
    @app.post("/api/projects/{project_id}/reschedule", response_model=ProjectDetail)
    def reschedule_project(project_id: str, body: RescheduleRequest, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "reschedule")
        proj = store.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        unavail = parse_unavailable_spec(body.unavailable)
        sched = reschedule_project_data(
            proj,
            unavailable=unavail,
            split_long_scenes=body.split_long_scenes,
            move_minutes=body.move_minutes,
        )
        updated = store.update_schedule(
            project_id,
            schedule=sched,
            unavailable=serialize_unavailable(unavail),
            split_long_scenes=body.split_long_scenes,
        )
        board_store.log_activity(project_id, user["name"], user["role"], "Re-solved shooting schedule")
        return _scrub_for_role(enrich_project(updated), user)  # type: ignore[arg-type]

    # ---- Budget & Rate Card (Director / Producer) ------------------------
    @app.get("/api/budget/presets")
    def get_budget_presets(request: Request) -> list[dict]:
        require_perm(request, auth_store, auth_required, "view_budget")
        return list_country_presets()

    @app.put("/api/projects/{project_id}/budget/rates", response_model=ProjectDetail)
    def update_budget_rates(project_id: str, body: RateCard, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "edit_budget")
        updated = store.update_rate_card(project_id, body.model_dump())
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found.")
        board_store.log_activity(
            project_id, user["name"], user["role"], f"Updated budget rate card ({body.country}/{body.currency})"
        )
        return enrich_project(updated)

    # ---- Printable Daily Call Sheet --------------------------------------
    @app.get("/api/projects/{project_id}/callsheet/{day_number}", response_class=HTMLResponse)
    def get_callsheet(project_id: str, day_number: int, request: Request) -> HTMLResponse:
        require_perm(request, auth_store, auth_required, "view_projects")
        proj = store.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        try:
            html_doc = render_callsheet_html(enrich_project(proj), day_number)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return HTMLResponse(
            content=html_doc,
            headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'",
            },
        )

    # ---- Chief AD Orchestrator Chat --------------------------------------
    @app.post("/api/projects/{project_id}/chat", response_model=ChatResponse)
    def chief_ad_chat(project_id: str, body: ChatRequest, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "use_chief")
        limiter.check(_client_key(request))
        if not body.offline and not provider_configured(body.provider):
            raise HTTPException(
                status_code=400,
                detail=f"Provider '{body.provider}' has no API key set on the server. "
                       "Switch Chief AD to Offline mode or set the API key.",
            )
        try:
            board_data = board_store.list_board(project_id)
            resp = execute_chief_ad_turn(
                store,
                project_id,
                message=body.message,
                offline=body.offline,
                provider=body.provider,
                board_tasks=board_data["tasks"],
            )
            resp["project"] = _scrub_for_role(resp["project"], user)
            return resp
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Project not found.") from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Chief AD ({body.provider}) failed: {exc}",
            ) from exc

    @app.get("/api/projects/{project_id}/decisions")
    def get_decisions(project_id: str, request: Request) -> list[dict]:
        require_perm(request, auth_store, auth_required, "view_projects")
        proj = store.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        return proj.get("decisions", [])

    @app.delete("/api/projects/{project_id}/chat", response_model=ProjectDetail)
    def clear_project_chat(project_id: str, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "use_chief")
        updated = store.clear_chat(project_id)
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found.")
        return _scrub_for_role(enrich_project(updated), user)

    # ---- Exports ---------------------------------------------------------
    @app.get("/api/projects/{project_id}/export/{fmt}")
    def export_project(project_id: str, fmt: str, request: Request) -> Response:
        user = require_perm(request, auth_store, auth_required, "view_projects")
        proj = store.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        slug = sanitize_filename(proj["title"].lower().replace(" ", "_"), "filmforce")
        if fmt == "schedule.md":
            return PlainTextResponse(
                render_schedule_md(proj),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{slug}_schedule.md"'},
            )
        if fmt == "shotlist.csv":
            require_perm(request, auth_store, auth_required, "view_shots")
            return Response(
                render_shotlist_csv(proj),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{slug}_shotlist.csv"'},
            )
        if fmt == "project.json":
            return JSONResponse(
                content=_scrub_for_role(enrich_project(proj), user),
                headers={"Content-Disposition": f'attachment; filename="{slug}_project.json"'},
            )
        raise HTTPException(status_code=400, detail="Unsupported export format. Use schedule.md, shotlist.csv, or project.json.")

    # ---- Web + Mobile PWA static routes ----------------------------------
    @app.get("/manifest.webmanifest")
    def manifest() -> FileResponse:
        return FileResponse(WEB_DIR / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js")
    def service_worker() -> FileResponse:
        return FileResponse(
            WEB_DIR / "sw.js",
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html", media_type="text/html; charset=utf-8")

    # Expose helper for tests or integrations
    app.state.get_current_user = get_current_user
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
    return app


app = create_app()
