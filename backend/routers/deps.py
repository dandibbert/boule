"""FastAPI authentication & CSRF dependencies."""

from __future__ import annotations

from fastapi import Header, Request

from backend.auth import (
    AgentPrincipal,
    CSRF_HEADER_NAME,
    OwnerPrincipal,
    SESSION_COOKIE_NAME,
    authenticate_agent_token,
    authenticate_owner_session,
    verify_csrf,
)
from backend.errors import unauthorized


def require_owner(request: Request) -> OwnerPrincipal:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    return authenticate_owner_session(token)


def require_owner_csrf(request: Request) -> OwnerPrincipal:
    principal = require_owner(request)
    verify_csrf(principal, request.headers.get(CSRF_HEADER_NAME))
    return principal


def require_agent(authorization: str | None = Header(default=None)) -> AgentPrincipal:
    return authenticate_agent_token(authorization)


def require_owner_or_agent(
    request: Request,
    authorization: str | None = Header(default=None),
    require_csrf_for_owner: bool = False,
) -> tuple[str, str]:
    """Authenticate either an Agent (via Bearer token) or Owner (via Session cookie).

    Returns (actor_type, actor_id). Strict isolation: Owner cookie and Agent Bearer never mix.
    """
    if authorization and authorization.strip().lower().startswith("bearer "):
        agent = authenticate_agent_token(authorization)
        return "agent", agent.id

    session_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if session_cookie:
        owner = authenticate_owner_session(session_cookie)
        if require_csrf_for_owner:
            verify_csrf(owner, request.headers.get(CSRF_HEADER_NAME))
        return "owner", owner.username

    raise unauthorized("Authentication required")
