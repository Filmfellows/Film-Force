"""Typed request/response schemas for the FILM FORCE HTTP API."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ProviderName = Literal["gemini", "anthropic"]
ApprovalStatus = Literal["pending", "approved", "revision_requested"]


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str
    db_backend: str = "sqlite"
    auth_required: bool = False
    ortools_available: bool
    gemini_configured: bool
    anthropic_configured: bool
    pdf_available: bool


class DemoCreateRequest(BaseModel):
    provider: ProviderName = "gemini"
    offline: bool = True
    style: str = Field(default="handheld, warm tungsten, 35mm grain", max_length=500)
    unavailable: str = Field(default="", max_length=500)
    split_long_scenes: bool = True


class RescheduleRequest(BaseModel):
    unavailable: str = Field(default="", max_length=500)
    split_long_scenes: bool = True
    move_minutes: int = Field(default=60, ge=0, le=240)


class ApprovalRequest(BaseModel):
    status: ApprovalStatus
    note: str = Field(default="", max_length=1000)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    offline: bool = True
    provider: ProviderName = "gemini"


class ChatResponse(BaseModel):
    reply: str
    actions_executed: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    project: ProjectDetail


class JobResponse(BaseModel):
    id: str
    status: str
    stage: str
    progress: int
    message: str
    project_id: str | None = None
    error: str | None = None
    created_at: float
    updated_at: float


class ProjectSummary(BaseModel):
    id: str
    title: str
    author: str
    source_filename: str
    provider: str
    offline: bool
    scene_count: int
    total_shots: int
    total_days: int
    solver_status: str
    approved_scenes: int
    revision_scenes: int
    estimated_cost_usd: float
    created_at: float
    updated_at: float


class ProjectDetail(BaseModel):
    id: str
    title: str
    author: str
    source_filename: str
    provider: str
    offline: bool
    style: str
    split_long_scenes: bool
    unavailable: dict[str, list[int]]
    script: dict[str, Any]
    breakdowns: list[dict[str, Any]]
    shotlists: list[dict[str, Any]]
    schedule: dict[str, Any]
    approvals: dict[str, Any]
    rate_card: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, Any] = Field(default_factory=dict)
    chat: list[dict[str, Any]] = Field(default_factory=list)
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    run_meta: dict[str, Any]
    created_at: float
    updated_at: float
