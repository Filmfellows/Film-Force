"""Authentication, session cookie, role catalog, and invite-code endpoints."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from filmforce.db.auth import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    AuthStore,
    has_perm,
    role_catalog,
    sign_session,
    verify_session,
)

InviteRole = Literal["first_ad", "producer", "dop", "crew"]


class RegisterBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=4, max_length=160)
    password: str = Field(..., min_length=8, max_length=128)
    invite_code: str = Field(default="", max_length=32)


class LoginBody(BaseModel):
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)


class CreateInviteBody(BaseModel):
    role: InviteRole = "crew"
    max_uses: int = Field(default=5, ge=1, le=100)
    ttl_hours: int = Field(default=168, ge=1, le=720)


class UpdateRoleBody(BaseModel):
    role: Literal["director", "first_ad", "producer", "dop", "crew"]


def get_current_user(request: Request, auth_store: AuthStore, auth_required: bool) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE, "")
    payload = verify_session(token)
    if payload:
        user = auth_store.get_user_by_id(payload["uid"])
        if user:
            return user
    if not auth_required:
        # Local test / dev bypass mode returns a virtual Director profile
        return {
            "id": "local-dev",
            "name": "Local Director",
            "email": "local@filmforce.dev",
            "role": "director",
            "role_label": "Director",
            "role_short": "DIR",
            "mention": "@director",
            "tabs": role_catalog()[0]["tabs"],
            "permissions": role_catalog()[0]["permissions"],
        }
    return None


def require_perm(request: Request, auth_store: AuthStore, auth_required: bool, perm: str) -> dict:
    user = get_current_user(request, auth_store, auth_required)
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    if not has_perm(user, perm):
        raise HTTPException(
            status_code=403,
            detail=f"Your profile ({user['role_label']}) does not have permission for this action.",
        )
    return user


def _set_session_cookie(response: Response, request: Request, user: dict) -> None:
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=SESSION_COOKIE,
        value=sign_session(user),
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )


def build_auth_router(auth_store: AuthStore, auth_required: bool) -> APIRouter:
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    @router.get("/me")
    def me(request: Request) -> dict:
        user = get_current_user(request, auth_store, auth_required)
        return {
            "auth_required": auth_required,
            "has_users": auth_store.user_count() > 0,
            "user": user,
            "roles": role_catalog(),
        }

    @router.post("/register")
    def register(body: RegisterBody, request: Request, response: Response) -> dict:
        try:
            user = auth_store.create_user(
                name=body.name,
                email=body.email,
                password=body.password,
                invite_code=body.invite_code,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        _set_session_cookie(response, request, user)
        return {"user": user}

    @router.post("/login")
    def login(body: LoginBody, request: Request, response: Response) -> dict:
        user = auth_store.authenticate(body.email, body.password)
        if not user:
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        _set_session_cookie(response, request, user)
        return {"user": user}

    @router.post("/logout")
    def logout(response: Response) -> dict:
        response.delete_cookie(key=SESSION_COOKIE, path="/")
        return {"logged_out": True}

    @router.get("/members")
    def members(request: Request) -> dict:
        require_perm(request, auth_store, auth_required, "manage_invites")
        return {
            "users": auth_store.list_users(),
            "invites": auth_store.list_invites(),
        }

    @router.post("/invites")
    def create_invite(body: CreateInviteBody, request: Request) -> dict:
        actor = require_perm(request, auth_store, auth_required, "manage_invites")
        return auth_store.create_invite(
            role=body.role,
            created_by=actor["name"],
            max_uses=body.max_uses,
            ttl_hours=body.ttl_hours,
        )

    @router.delete("/invites/{code}")
    def delete_invite(code: str, request: Request) -> dict:
        require_perm(request, auth_store, auth_required, "manage_invites")
        if not auth_store.delete_invite(code):
            raise HTTPException(status_code=404, detail="Invite not found.")
        return {"deleted": True}

    @router.patch("/members/{user_id}/role")
    def change_role(user_id: str, body: UpdateRoleBody, request: Request) -> dict:
        require_perm(request, auth_store, auth_required, "manage_invites")
        updated = auth_store.update_user_role(user_id, body.role)
        if not updated:
            raise HTTPException(status_code=404, detail="User not found.")
        return updated

    return router
