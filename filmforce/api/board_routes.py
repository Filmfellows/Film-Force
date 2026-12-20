"""Linear/Jira-style Department Board, comments, @mentions, and auto-task endpoints."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from filmforce.api.auth_routes import require_perm
from filmforce.db.auth import AuthStore
from filmforce.db.board import BoardStore
from filmforce.db.store import ProjectStore

TaskStatus = Literal["todo", "in_prep", "in_review", "done"]
TaskPriority = Literal["low", "normal", "high", "critical"]
TaskRole = Literal["director", "first_ad", "producer", "dop", "crew"]


class CreateTaskBody(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    description: str = Field(default="", max_length=1000)
    priority: TaskPriority = "normal"
    assignee_role: TaskRole = "crew"
    scene_number: int | None = Field(default=None, ge=1)
    shoot_day: int | None = Field(default=None, ge=1)


class UpdateTaskBody(BaseModel):
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    assignee_role: TaskRole | None = None
    title: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=1000)


class CreateCommentBody(BaseModel):
    body: str = Field(..., min_length=1, max_length=1000)


def build_board_router(
    store: ProjectStore,
    board: BoardStore,
    auth_store: AuthStore,
    auth_required: bool,
) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{project_id}/board", tags=["board"])

    @router.get("")
    def get_board(project_id: str, request: Request) -> dict:
        require_perm(request, auth_store, auth_required, "view_board")
        if not store.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        return board.list_board(project_id)

    @router.post("/tasks", status_code=201)
    def create_task(project_id: str, body: CreateTaskBody, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "edit_board")
        if not store.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        return board.create_task(
            project_id=project_id,
            title=body.title,
            description=body.description,
            priority=body.priority,
            assignee_role=body.assignee_role,
            scene_number=body.scene_number,
            shoot_day=body.shoot_day,
            created_by=user["name"],
            actor_role=user["role"],
        )

    @router.post("/seed")
    def seed_tasks(project_id: str, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "edit_board")
        proj = store.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        created = board.seed_from_project(proj, actor_name=user["name"], actor_role=user["role"])
        data = board.list_board(project_id)
        data["created_count"] = created
        return data

    @router.patch("/tasks/{task_id}")
    def patch_task(project_id: str, task_id: str, body: UpdateTaskBody, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "edit_board")
        updated = board.update_task(
            task_id,
            status=body.status,
            priority=body.priority,
            assignee_role=body.assignee_role,
            title=body.title,
            description=body.description,
            actor_name=user["name"],
            actor_role=user["role"],
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Task not found.")
        return updated

    @router.delete("/tasks/{task_id}")
    def delete_task(project_id: str, task_id: str, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "reschedule")
        if not board.delete_task(task_id, actor_name=user["name"], actor_role=user["role"]):
            raise HTTPException(status_code=404, detail="Task not found.")
        return {"deleted": True}

    @router.post("/tasks/{task_id}/comments", status_code=201)
    def post_comment(project_id: str, task_id: str, body: CreateCommentBody, request: Request) -> dict:
        user = require_perm(request, auth_store, auth_required, "comment")
        try:
            updated = board.add_comment(
                task_id=task_id,
                author_name=user["name"],
                author_role=user["role"],
                body=body.body,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Task not found.")
        return updated

    return router
