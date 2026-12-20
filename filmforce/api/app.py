"""FastAPI application factory serving the REST API and responsive Web + Mobile PWA."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from filmforce import __version__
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
) -> FastAPI:
    app = FastAPI(
        title="FILM FORCE API",
        version=__version__,
        description="AI assistant-director team for filmmakers — Web & Mobile PWA backend.",
    )
    app.add_middleware(SecurityHeadersMiddleware)

    store = ProjectStore(db_path=db_path)
    limiter = SlidingWindowRateLimiter(max_requests=rate_limit_per_min, window_seconds=60.0)
    app.state.store = store

    def _client_key(request: Request) -> str:
        return request.client.host if request.client else "local"

    # ---- Health ----------------------------------------------------------
    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            version=__version__,
            ortools_available=is_ortools_available(),
            gemini_configured=provider_configured("gemini"),
            anthropic_configured=provider_configured("anthropic"),
            pdf_available=is_pdf_available(),
        )

    # ---- Projects --------------------------------------------------------
    @app.get("/api/projects", response_model=list[ProjectSummary])
    def list_projects() -> list[dict]:
        return store.list_projects()

    @app.get("/api/projects/{project_id}", response_model=ProjectDetail)
    def get_project(project_id: str) -> dict:
        proj = store.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        return enrich_project(proj)

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: str) -> dict:
        if not store.delete_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        return {"deleted": True, "id": project_id}

    @app.post("/api/projects/demo", response_model=JobResponse, status_code=202)
    def create_demo_project(body: DemoCreateRequest, request: Request) -> dict:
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
        # Read capped at MAX_UPLOAD_BYTES + 1 to prevent unbounded memory use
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
    def get_job(job_id: str) -> dict:
        job = store.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    # ---- Human Approval Gate ---------------------------------------------
    @app.patch("/api/projects/{project_id}/shotlists/{scene_number}/approval", response_model=ProjectDetail)
    def set_shotlist_approval(project_id: str, scene_number: int, body: ApprovalRequest) -> dict:
        try:
            updated = store.update_approval(project_id, scene_number, body.status, body.note)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found.")
        return enrich_project(updated)

    # ---- Instant Reschedule (no LLM call) --------------------------------
    @app.post("/api/projects/{project_id}/reschedule", response_model=ProjectDetail)
    def reschedule_project(project_id: str, body: RescheduleRequest) -> dict:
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
        return enrich_project(updated)  # type: ignore[arg-type]

    # ---- Budget & Rate Card ----------------------------------------------
    @app.get("/api/budget/presets")
    def get_budget_presets() -> list[dict]:
        return list_country_presets()

    @app.put("/api/projects/{project_id}/budget/rates", response_model=ProjectDetail)
    def update_budget_rates(project_id: str, body: RateCard) -> dict:
        updated = store.update_rate_card(project_id, body.model_dump())
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found.")
        return enrich_project(updated)

    # ---- Printable Daily Call Sheet (HTML / Print to PDF) ----------------
    @app.get("/api/projects/{project_id}/callsheet/{day_number}", response_class=HTMLResponse)
    def get_callsheet(project_id: str, day_number: int) -> HTMLResponse:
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
        limiter.check(_client_key(request))
        if not body.offline and not provider_configured(body.provider):
            raise HTTPException(
                status_code=400,
                detail=f"Provider '{body.provider}' has no API key set on the server. "
                       "Switch Chief AD to Offline mode or set the API key.",
            )
        try:
            return execute_chief_ad_turn(
                store,
                project_id,
                message=body.message,
                offline=body.offline,
                provider=body.provider,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Project not found.") from exc
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Chief AD ({body.provider}) failed: {exc}",
            ) from exc

    @app.get("/api/projects/{project_id}/decisions")
    def get_decisions(project_id: str) -> list[dict]:
        proj = store.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        return proj.get("decisions", [])

    @app.delete("/api/projects/{project_id}/chat", response_model=ProjectDetail)
    def clear_project_chat(project_id: str) -> dict:
        updated = store.clear_chat(project_id)
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found.")
        return enrich_project(updated)

    # ---- Exports ---------------------------------------------------------
    @app.get("/api/projects/{project_id}/export/{fmt}")
    def export_project(project_id: str, fmt: str) -> Response:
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
            return Response(
                render_shotlist_csv(proj),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{slug}_shotlist.csv"'},
            )
        if fmt == "project.json":
            return JSONResponse(
                content=proj,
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

    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
    return app


app = create_app()
