"""Owner authentication, session management, and iOS Shortcut quick-capture endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field

from backend.auth import (
    OwnerPrincipal,
    SESSION_COOKIE_NAME,
    authenticate_owner_password,
    authenticate_shortcut_token,
    create_shortcut_token,
    is_owner_initialized,
    list_shortcut_tokens,
    revoke_owner_session,
    revoke_shortcut_token,
    setup_owner,
)
from backend.config import get_config
from backend.routers.deps import require_owner, require_owner_csrf
from backend.services.cards import create_card

router = APIRouter(tags=["auth"])


class SetupPayload(BaseModel):
    username: str = Field(default="archon", max_length=64)
    password: str = Field(min_length=8, max_length=256)


class LoginPayload(BaseModel):
    username: str
    password: str


class ShortcutTokenCreatePayload(BaseModel):
    label: str = Field(default="iOS Shortcut", max_length=80)


class ShortcutCardPayload(BaseModel):
    title: str = ""
    content: str = ""
    card_type: str = "unclassified"
    tags: list[str] = Field(default_factory=list)
    priority: str | None = None
    auto_research_enabled: bool = True


def _should_set_secure_cookie(request: Request) -> bool:
    cfg = get_config()
    if cfg.secure_cookies:
        return True
    proto = request.headers.get("x-forwarded-proto", "").lower()
    return proto == "https" or request.url.scheme == "https"


def _set_session_cookie(request: Request, response: Response, raw_token: str) -> None:
    cfg = get_config()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        secure=_should_set_secure_cookie(request),
        samesite="lax",
        max_age=cfg.session_ttl_hours * 3600,
        path="/",
    )


@router.get("/api/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    initialized = is_owner_initialized()
    authenticated = False
    username: str | None = None
    csrf_token: str | None = None
    if initialized and request.cookies.get(SESSION_COOKIE_NAME):
        try:
            owner = require_owner(request)
            authenticated = True
            username = owner.username
            csrf_token = owner.csrf_token
        except Exception:
            pass
    return {
        "initialized": initialized,
        "authenticated": authenticated,
        "username": username,
        "csrf_token": csrf_token,
    }


@router.post("/api/auth/setup")
def auth_setup(payload: SetupPayload, request: Request, response: Response) -> dict[str, Any]:
    setup_owner(payload.username, payload.password)
    raw_token, principal = authenticate_owner_password(payload.username, payload.password)
    _set_session_cookie(request, response, raw_token)
    return {
        "authenticated": True,
        "username": principal.username,
        "csrf_token": principal.csrf_token,
    }


@router.post("/api/auth/login")
def auth_login(payload: LoginPayload, request: Request, response: Response) -> dict[str, Any]:
    raw_token, principal = authenticate_owner_password(payload.username, payload.password)
    _set_session_cookie(request, response, raw_token)
    return {
        "authenticated": True,
        "username": principal.username,
        "csrf_token": principal.csrf_token,
    }


@router.post("/api/auth/logout")
def auth_logout(
    request: Request,
    response: Response,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    revoke_owner_session(request.cookies.get(SESSION_COOKIE_NAME))
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/api/auth/me")
def auth_me(owner: OwnerPrincipal = Depends(require_owner)) -> dict[str, Any]:
    return {
        "username": owner.username,
        "csrf_token": owner.csrf_token,
    }


@router.get("/api/owner/shortcut-tokens")
def owner_list_shortcut_tokens(_owner: OwnerPrincipal = Depends(require_owner)) -> dict[str, Any]:
    return {"tokens": list_shortcut_tokens()}


@router.post("/api/owner/shortcut-tokens")
def owner_create_shortcut_token(
    payload: ShortcutTokenCreatePayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return create_shortcut_token(payload.label)


@router.delete("/api/owner/shortcut-tokens/{token_id}")
def owner_revoke_shortcut_token(
    token_id: str,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    revoke_shortcut_token(token_id)
    return {"ok": True}


@router.post("/api/shortcuts/inbox")
def shortcut_capture_inbox(
    payload: ShortcutCardPayload,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Quick card creation via dedicated Owner Shortcut Bearer token (iOS Shortcuts, §5.1, §14.9)."""
    authenticate_shortcut_token(authorization)
    card = create_card(
        content=payload.content,
        title=payload.title,
        card_type=payload.card_type,
        tags=payload.tags,
        priority=payload.priority,
        auto_research_enabled=payload.auto_research_enabled,
    )
    return {"card": card}
