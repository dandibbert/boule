"""Owner Agent management & credential lifecycle endpoints (§3.2, §3.4, §16.5)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from backend.auth import OwnerPrincipal
from backend.routers.deps import require_owner, require_owner_csrf
from backend.services.agents import (
    create_agent,
    create_agent_credential,
    get_agent,
    list_agents,
    revoke_agent_credential,
    rotate_agent_credential,
    update_agent,
)

router = APIRouter(prefix="/api/owner/agents", tags=["owner-agents"])


class CreateAgentPayload(BaseModel):
    name: str
    description: str = ""
    model_info: str = ""
    harness_info: str = ""
    runtime_env: str = "local"
    agent_tags: list[str] | None = None
    specialties: list[str] = Field(default_factory=list)
    issue_initial_token: bool = True


class UpdateAgentPayload(BaseModel):
    name: str | None = None
    description: str | None = None
    model_info: str | None = None
    harness_info: str | None = None
    runtime_env: str | None = None
    agent_tags: list[str] | None = None
    specialties: list[str] | None = None
    enabled: bool | None = None


class CredentialPayload(BaseModel):
    label: str = "Token"


@router.get("")
def owner_list_agents(_owner: OwnerPrincipal = Depends(require_owner)) -> dict[str, Any]:
    return {"agents": list_agents()}


@router.post("")
def owner_create_agent(
    payload: CreateAgentPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return {"agent": create_agent(**payload.model_dump())}


@router.get("/{agent_id}")
def owner_get_agent(
    agent_id: str,
    _owner: OwnerPrincipal = Depends(require_owner),
) -> dict[str, Any]:
    return {"agent": get_agent(agent_id)}


@router.patch("/{agent_id}")
def owner_update_agent(
    agent_id: str,
    payload: UpdateAgentPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return {"agent": update_agent(agent_id, **payload.model_dump())}


@router.post("/{agent_id}/credentials")
def owner_create_credential(
    agent_id: str,
    payload: CredentialPayload = CredentialPayload(),
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return create_agent_credential(agent_id, label=payload.label)


@router.post("/{agent_id}/credentials/rotate")
def owner_rotate_credential(
    agent_id: str,
    payload: CredentialPayload = CredentialPayload(label="Rotated Token"),
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return rotate_agent_credential(agent_id, label=payload.label)


@router.delete("/{agent_id}/credentials/{credential_id}")
def owner_revoke_credential(
    agent_id: str,
    credential_id: str,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    revoke_agent_credential(agent_id, credential_id)
    return {"ok": True}
