"""Hosted dynamic SKILL.md and Agent Self-Enrollment (Device / Pairing Flow) API endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from backend.auth import OwnerPrincipal
from backend.routers.deps import require_owner, require_owner_csrf
from backend.routers.oauth_api import resolve_public_origin
from backend.services.enrollment import (
    create_enrollment,
    decide_enrollment,
    get_enrollment_by_code,
    list_enrollments,
    poll_enrollment,
    render_skill_markdown,
)

router = APIRouter(tags=["enrollment"])


def _extract_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    if request.client:
        return request.client.host
    return ""


@router.get("/skill.md", response_class=PlainTextResponse)
@router.get("/api/skill.md", response_class=PlainTextResponse)
def get_hosted_skill_md(request: Request) -> PlainTextResponse:
    """Publicly hosted SKILL.md with the live deployment origin injected."""
    origin = resolve_public_origin(request)
    body = render_skill_markdown(origin)
    return PlainTextResponse(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Cache-Control": "no-cache"},
    )


class EnrollRequestPayload(BaseModel):
    name: str
    description: str = ""
    model_info: str = ""
    harness_info: str = ""
    runtime_env: str = "local"
    specialties: list[str] = Field(default_factory=list)


@router.post("/api/agent/enroll", status_code=201)
def agent_enroll(payload: EnrollRequestPayload, request: Request) -> dict[str, Any]:
    """Unauthenticated self-enrollment entrypoint for autonomous CLI / Server Agents."""
    origin = resolve_public_origin(request)
    return create_enrollment(
        name=payload.name,
        description=payload.description,
        model_info=payload.model_info,
        harness_info=payload.harness_info,
        runtime_env=payload.runtime_env,
        specialties=payload.specialties,
        client_ip=_extract_client_ip(request),
        origin=origin,
    )


class EnrollPollPayload(BaseModel):
    device_code: str


@router.post("/api/agent/enroll/poll")
def agent_enroll_poll(payload: EnrollPollPayload, request: Request) -> dict[str, Any]:
    """Poll enrollment status; atomically delivers one-time Bearer token & MCP config upon approval."""
    origin = resolve_public_origin(request)
    return poll_enrollment(payload.device_code, origin=origin)


@router.get("/api/owner/enrollments")
def owner_list_enrollments(
    _owner: OwnerPrincipal = Depends(require_owner),
) -> dict[str, Any]:
    items = list_enrollments()
    pending_count = sum(1 for item in items if item["status"] == "pending")
    return {"enrollments": items, "pending_count": pending_count}


@router.get("/api/owner/enrollments/by-code/{user_code}")
def owner_get_enrollment_by_code(
    user_code: str,
    _owner: OwnerPrincipal = Depends(require_owner),
) -> dict[str, Any]:
    return {"enrollment": get_enrollment_by_code(user_code)}


class DecideEnrollmentPayload(BaseModel):
    decision: str  # "approve" | "deny"
    bind_mode: str = "new"  # "new" | "existing"
    agent_id: str | None = None
    name: str | None = None
    runtime_env: str | None = None
    description: str | None = None
    model_info: str | None = None
    harness_info: str | None = None
    specialties: list[str] | None = None


@router.post("/api/owner/enrollments/{enrollment_id}/decision")
def owner_decide_enrollment(
    enrollment_id: str,
    payload: DecideEnrollmentPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    item = decide_enrollment(
        enrollment_id=enrollment_id,
        decision=payload.decision,
        bind_mode=payload.bind_mode,
        agent_id=payload.agent_id,
        name=payload.name,
        runtime_env=payload.runtime_env,
        description=payload.description,
        model_info=payload.model_info,
        harness_info=payload.harness_info,
        specialties=payload.specialties,
    )
    return {"enrollment": item}
