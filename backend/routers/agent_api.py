"""Agent REST API semantically equivalent to MCP tools (§14.9).

Calls the exact same domain functions in backend.services.work_items so there is only ONE state machine.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from backend.auth import AgentPrincipal
from backend.routers.deps import require_agent
from backend.services.work_items import (
    claim_task,
    get_content_capabilities,
    get_reply_for_agent,
    get_task,
    list_available_tasks,
    list_shared_contexts,
    release_task,
    renew_lease,
    submit_reply,
)

router = APIRouter(prefix="/api/agent", tags=["agent"])


class RenewLeasePayload(BaseModel):
    lease_id: str


class ReleaseTaskPayload(BaseModel):
    lease_id: str
    reason: str = ""


class SubmitReplyPayload(BaseModel):
    lease_id: str
    idempotency_key: str
    kind: str
    title: str = ""
    content: str
    confidence: str | None = None
    uncertainties: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    attachments: list[str] = Field(default_factory=list)
    suggested_card_title: str | None = None
    suggested_card_type: str | None = None
    suggested_tags: list[str] | None = None


@router.get("/tasks")
def rest_list_available_tasks(
    tag: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return list_available_tasks(agent.id, tag=tag, page=page, page_size=page_size)


@router.get("/tasks/{work_item_id}")
def rest_get_task(
    work_item_id: str,
    agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return get_task(agent.id, work_item_id)


@router.post("/tasks/{work_item_id}/claim")
def rest_claim_task(
    work_item_id: str,
    agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return claim_task(agent.id, work_item_id)


@router.post("/tasks/{work_item_id}/renew")
def rest_renew_lease(
    work_item_id: str,
    payload: RenewLeasePayload,
    agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return renew_lease(agent.id, work_item_id, payload.lease_id)


@router.post("/tasks/{work_item_id}/release")
def rest_release_task(
    work_item_id: str,
    payload: ReleaseTaskPayload,
    agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return release_task(agent.id, work_item_id, payload.lease_id, reason=payload.reason)


@router.post("/tasks/{work_item_id}/submit")
def rest_submit_reply(
    work_item_id: str,
    payload: SubmitReplyPayload,
    agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return submit_reply(
        agent_id=agent.id,
        work_item_id=work_item_id,
        lease_id=payload.lease_id,
        idempotency_key=payload.idempotency_key,
        kind=payload.kind,
        title=payload.title,
        content=payload.content,
        confidence=payload.confidence,
        uncertainties=payload.uncertainties,
        sources=payload.sources,
        attachments=payload.attachments,
        suggested_card_title=payload.suggested_card_title,
        suggested_card_type=payload.suggested_card_type,
        suggested_tags=payload.suggested_tags,
    )


@router.get("/shared-contexts")
def rest_list_shared_contexts(
    agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return list_shared_contexts(agent.id)


@router.get("/replies/{reply_id}")
def rest_get_reply(
    reply_id: str,
    agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return get_reply_for_agent(agent.id, reply_id)


@router.get("/capabilities")
def rest_get_capabilities(
    _agent: AgentPrincipal = Depends(require_agent),
) -> dict[str, Any]:
    return get_content_capabilities()
