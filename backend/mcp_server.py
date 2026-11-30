"""Official MCP Python SDK (v1.30.0) Stateless Streamable HTTP server (§14.1–14.8).

- stateless_http=True, json_response=True
- Per-request Bearer authentication via ASGI wrapper (no in-memory MCP session state)
- Shares the exact same domain state machine as REST API
- Transport security (Allowed Hosts / Allowed Origins) enabled per §14.1
"""

from __future__ import annotations

import base64
import contextvars
import json
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from backend.auth import AgentPrincipal, authenticate_agent_token
from backend.config import get_config
from backend.errors import BouleError, unauthorized, validation_error
from backend.services.assets import upload_temp_asset
from backend.services.work_items import (
    claim_task as svc_claim_task,
    get_content_capabilities as svc_get_content_capabilities,
    get_reply_for_agent as svc_get_reply,
    get_task as svc_get_task,
    list_available_tasks as svc_list_available_tasks,
    list_shared_contexts as svc_list_shared_contexts,
    release_task as svc_release_task,
    renew_lease as svc_renew_lease,
    submit_reply as svc_submit_reply,
)

_current_agent: contextvars.ContextVar[AgentPrincipal | None] = contextvars.ContextVar(
    "boule_mcp_current_agent", default=None
)


def _require_mcp_agent() -> AgentPrincipal:
    agent = _current_agent.get()
    if agent is None:
        raise unauthorized("Agent authentication required")
    return agent


def _run_tool(fn: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except BouleError as exc:
        return exc.to_dict()


def build_mcp_server() -> tuple[FastMCP, Any]:
    """Create configured FastMCP instance and authenticated ASGI endpoint."""
    cfg = get_config()
    transport_sec = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(cfg.allowed_hosts),
        allowed_origins=list(cfg.allowed_origins),
    )
    mcp = FastMCP(
        name="Boule",
        instructions=(
            "Boule (IdeaBoard V1.2.1) — Human-in-control asynchronous AI research board. "
            "Research & drafting proposals only; never modify production code or deploy."
        ),
        stateless_http=True,
        json_response=True,
        streamable_http_path="/mcp",
        transport_security=transport_sec,
    )

    @mcp.tool(
        description="List available research tasks (work items) that this agent may discover and claim. Supports pagination and optional tag filter."
    )
    def list_available_tasks(
        tag: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        agent = _require_mcp_agent()
        return _run_tool(svc_list_available_tasks, agent.id, tag=tag, page=page, page_size=page_size)

    @mcp.tool(
        description="Preview a discoverable task before claiming (creates no lease) or re-read an already claimed/completed task's authorized context."
    )
    def get_task(work_item_id: str) -> dict[str, Any]:
        agent = _require_mcp_agent()
        return _run_tool(svc_get_task, agent.id, work_item_id)

    @mcp.tool(
        description="Atomically claim an available or soft-expired work item. Returns a Lease ID, expiration timestamp, and full authorized context."
    )
    def claim_task(work_item_id: str) -> dict[str, Any]:
        agent = _require_mcp_agent()
        return _run_tool(svc_claim_task, agent.id, work_item_id)

    @mcp.tool(
        description="Submit a formal Markdown reply for a claimed work item. Idempotent by (agent, work_item_id, idempotency_key)."
    )
    def submit_reply(
        work_item_id: str,
        lease_id: str,
        idempotency_key: str,
        kind: str,
        title: str,
        content: str,
        confidence: str | None = None,
        uncertainties: list[str] | None = None,
        sources: list[str] | None = None,
        attachments: list[str] | None = None,
        suggested_card_title: str | None = None,
        suggested_card_type: str | None = None,
        suggested_tags: list[str] | None = None,
    ) -> dict[str, Any]:
        agent = _require_mcp_agent()
        return _run_tool(
            svc_submit_reply,
            agent_id=agent.id,
            work_item_id=work_item_id,
            lease_id=lease_id,
            idempotency_key=idempotency_key,
            kind=kind,
            title=title,
            content=content,
            confidence=confidence,
            uncertainties=uncertainties,
            sources=sources,
            attachments=attachments,
            suggested_card_title=suggested_card_title,
            suggested_card_type=suggested_card_type,
            suggested_tags=suggested_tags,
        )

    @mcp.tool(
        description="Extend an active (non-expired) lease for a claimed work item."
    )
    def renew_lease(work_item_id: str, lease_id: str) -> dict[str, Any]:
        agent = _require_mcp_agent()
        return _run_tool(svc_renew_lease, agent.id, work_item_id, lease_id)

    @mcp.tool(
        description="Voluntarily release a claimed work item and immediately hard-invalidate its lease."
    )
    def release_task(
        work_item_id: str,
        lease_id: str,
        reason: str = "",
    ) -> dict[str, Any]:
        agent = _require_mcp_agent()
        return _run_tool(svc_release_task, agent.id, work_item_id, lease_id, reason=reason)

    @mcp.tool(
        description="List historical replies, owner notes, and card revisions explicitly granted to this agent by the Owner."
    )
    def list_shared_contexts() -> dict[str, Any]:
        agent = _require_mcp_agent()
        return _run_tool(svc_list_shared_contexts, agent.id)

    @mcp.tool(
        description="Read a specific reply authored by this agent or explicitly granted by the Owner."
    )
    def get_reply(reply_id: str) -> dict[str, Any]:
        agent = _require_mcp_agent()
        return _run_tool(svc_get_reply, agent.id, reply_id)

    @mcp.tool(
        description="Query supported Markdown extensions (GFM, Mermaid, KaTeX) and GenUI v1 declarative schemas."
    )
    def get_content_capabilities() -> dict[str, Any]:
        _require_mcp_agent()
        return svc_get_content_capabilities()

    @mcp.tool(
        description="Upload a small temporary attachment (base64-encoded) to the staging pool. For larger files use POST /api/assets/upload."
    )
    def upload_attachment(
        filename: str,
        mime_type: str,
        content_base64: str,
    ) -> dict[str, Any]:
        agent = _require_mcp_agent()
        try:
            raw = base64.b64decode(content_base64, validate=True)
        except Exception:
            return validation_error("Invalid base64 content").to_dict()
        return _run_tool(
            upload_temp_asset,
            data=raw,
            original_filename=filename,
            mime_type=mime_type,
            uploader_type="agent",
            uploader_id=agent.id,
            max_override_bytes=get_config().mcp_max_upload_bytes,
        )

    # Trigger lazy creation of _session_manager and underlying Starlette app
    starlette_mcp_app = mcp.streamable_http_app()

    class AuthenticatedMCPASGI:
        """Per-request Bearer authentication + private no-store headers around Stateless Streamable HTTP MCP."""

        async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
            if scope["type"] != "http":
                await starlette_mcp_app(scope, receive, send)
                return

            # Normalize /mcp/ -> /mcp so both paths match without 307 redirects
            if scope.get("path") == "/mcp/":
                scope = dict(scope)
                scope["path"] = "/mcp"

            headers_dict = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in scope.get("headers", [])
            }
            auth_header = headers_dict.get("authorization")
            try:
                agent = authenticate_agent_token(auth_header)
            except BouleError as exc:
                cfg_now = get_config()
                if cfg_now.public_base_url:
                    origin = cfg_now.public_base_url
                else:
                    proto = headers_dict.get("x-forwarded-proto") or scope.get("scheme", "http")
                    host = headers_dict.get("x-forwarded-host") or headers_dict.get("host") or "localhost"
                    origin = f"{proto}://{host}".rstrip("/")
                www_auth = f'Bearer resource_metadata="{origin}/.well-known/oauth-protected-resource"'
                body = json.dumps(exc.to_dict()).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": exc.status_code,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"cache-control", b"private, no-store"),
                            (b"www-authenticate", www_auth.encode("latin-1")),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return

            async def send_with_no_store(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start":
                    raw_headers = list(message.get("headers", []))
                    raw_headers = [
                        (k, v)
                        for (k, v) in raw_headers
                        if k.lower() != b"cache-control"
                    ]
                    raw_headers.append((b"cache-control", b"private, no-store"))
                    message = {**message, "headers": raw_headers}
                await send(message)

            tok = _current_agent.set(agent)
            try:
                await starlette_mcp_app(scope, receive, send_with_no_store)
            finally:
                _current_agent.reset(tok)

    return mcp, AuthenticatedMCPASGI()
