"""OAuth 2.1 Discovery (RFC 9728 / RFC 8414), Dynamic Client Registration (RFC 7591), Consent, Token, and Revocation endpoints."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.auth import OwnerPrincipal
from backend.config import get_config
from backend.errors import BouleError
from backend.routers.deps import require_owner, require_owner_csrf
from backend.services.oauth import (
    approve_authorization,
    deny_authorization,
    exchange_token,
    owner_revoke_oauth_token,
    register_oauth_client,
    revoke_oauth_token_by_value,
    validate_authorize_request,
)

router = APIRouter(tags=["oauth"])


def resolve_public_origin(request: Request) -> str:
    cfg = get_config()
    if cfg.public_base_url:
        return cfg.public_base_url
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def oauth_protected_resource_metadata(request: Request) -> dict[str, Any]:
    origin = resolve_public_origin(request)
    return {
        "resource": f"{origin}/mcp",
        "authorization_servers": [origin],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["mcp:tools"],
    }


@router.get("/.well-known/oauth-authorization-server")
def oauth_authorization_server_metadata(request: Request) -> dict[str, Any]:
    origin = resolve_public_origin(request)
    return {
        "issuer": origin,
        "authorization_endpoint": f"{origin}/oauth/authorize",
        "token_endpoint": f"{origin}/oauth/token",
        "registration_endpoint": f"{origin}/oauth/register",
        "revocation_endpoint": f"{origin}/oauth/revoke",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
        "scopes_supported": ["mcp:tools"],
    }


class RegisterClientPayload(BaseModel):
    client_name: str = "Web MCP Client"
    redirect_uris: list[str]
    grant_types: list[str] = Field(default_factory=lambda: ["authorization_code", "refresh_token"])
    response_types: list[str] = Field(default_factory=lambda: ["code"])
    token_endpoint_auth_method: str = "none"
    scope: str = "mcp:tools"


@router.post("/oauth/register", status_code=201)
def oauth_register(payload: RegisterClientPayload) -> dict[str, Any]:
    return register_oauth_client(
        client_name=payload.client_name,
        redirect_uris=payload.redirect_uris,
        grant_types=payload.grant_types,
        response_types=payload.response_types,
        token_endpoint_auth_method=payload.token_endpoint_auth_method,
        scope=payload.scope,
    )


@router.get("/api/oauth/authorize-info")
def api_oauth_authorize_info(
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    response_type: str = Query(default="code"),
    code_challenge: str = Query(...),
    code_challenge_method: str = Query(default="S256"),
    scope: str = Query(default="mcp:tools"),
    state: str | None = Query(default=None),
    resource: str | None = Query(default=None),
    _owner: OwnerPrincipal = Depends(require_owner),
) -> dict[str, Any]:
    return validate_authorize_request(
        client_id=client_id,
        redirect_uri=redirect_uri,
        response_type=response_type,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        scope=scope,
        state=state,
        resource=resource,
    )


class ApproveOAuthPayload(BaseModel):
    client_id: str
    redirect_uri: str
    code_challenge: str
    code_challenge_method: str = "S256"
    scope: str = "mcp:tools"
    state: str | None = None
    resource: str | None = None
    decision: str = "approve"  # approve | deny
    agent_id: str | None = None
    new_agent_name: str | None = None


@router.post("/api/oauth/approve")
def api_oauth_approve(
    payload: ApproveOAuthPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, str]:
    if payload.decision == "deny":
        return deny_authorization(
            redirect_uri=payload.redirect_uri,
            client_id=payload.client_id,
            state=payload.state,
        )
    return approve_authorization(
        client_id=payload.client_id,
        redirect_uri=payload.redirect_uri,
        code_challenge=payload.code_challenge,
        code_challenge_method=payload.code_challenge_method,
        scope=payload.scope,
        state=payload.state,
        resource=payload.resource,
        agent_id=payload.agent_id,
        new_agent_name=payload.new_agent_name,
    )


def _extract_basic_auth(request: Request) -> tuple[str | None, str | None]:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("basic "):
        return None, None
    try:
        decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
        if ":" in decoded:
            cid, csec = decoded.split(":", 1)
            return cid, csec
    except Exception:
        pass
    return None, None


@router.post("/oauth/token")
async def oauth_token_endpoint(request: Request) -> JSONResponse:
    """RFC 6749 / OAuth 2.1 Token Endpoint accepting form-urlencoded or JSON."""
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        data = await request.json()
    else:
        form = await request.form()
        data = {k: str(v) for k, v in form.items()}

    basic_id, basic_secret = _extract_basic_auth(request)
    client_id = str(data.get("client_id") or basic_id or "").strip()
    client_secret = data.get("client_secret") or basic_secret

    try:
        result = exchange_token(
            grant_type=str(data.get("grant_type") or ""),
            client_id=client_id,
            client_secret=str(client_secret) if client_secret is not None else None,
            code=str(data.get("code")) if data.get("code") else None,
            redirect_uri=str(data.get("redirect_uri")) if data.get("redirect_uri") else None,
            code_verifier=str(data.get("code_verifier")) if data.get("code_verifier") else None,
            refresh_token=str(data.get("refresh_token")) if data.get("refresh_token") else None,
        )
        return JSONResponse(
            status_code=200,
            content=result,
            headers={"Cache-Control": "private, no-store", "Pragma": "no-cache"},
        )
    except BouleError as exc:
        # Standard OAuth 2.1 error payload format
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.code, "error_description": exc.message},
            headers={"Cache-Control": "private, no-store"},
        )


@router.post("/oauth/revoke")
async def oauth_revoke_endpoint(request: Request) -> JSONResponse:
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        data = await request.json()
    else:
        form = await request.form()
        data = {k: str(v) for k, v in form.items()}
    revoke_oauth_token_by_value(str(data.get("token") or ""))
    return JSONResponse(status_code=200, content={"ok": True}, headers={"Cache-Control": "private, no-store"})


@router.delete("/api/owner/oauth-tokens/{token_id}")
def owner_delete_oauth_token(
    token_id: str,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, bool]:
    owner_revoke_oauth_token(token_id)
    return {"ok": True}
