"""Owner Card, Round, Owner Note, Work Item, and Context Grant management endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from backend.auth import OwnerPrincipal
from backend.routers.deps import require_owner, require_owner_csrf
from backend.services.cards import (
    adopt_reply,
    apply_reply_suggestions,
    archive_card,
    create_card,
    create_owner_note,
    delete_card,
    get_card_detail,
    list_cards,
    unarchive_card,
    update_card,
    update_owner_note,
)
from backend.services.grants import batch_create_grants, list_card_grants, revoke_grant
from backend.services.rounds import (
    append_work_item_to_round,
    close_round_early,
    owner_cancel_work_item,
    owner_force_release_work_item,
    reopen_auto_research,
    start_manual_round,
    stop_auto_research,
    update_active_round_limit,
)

router = APIRouter(prefix="/api/owner", tags=["owner-cards"])


class CreateCardPayload(BaseModel):
    title: str = ""
    content: str = ""
    card_type: str = "unclassified"
    execution_mode: str = "research"
    eligible_agent_ids: list[str] = Field(default_factory=list)
    include_owner_context: bool | None = None
    tags: list[str] = Field(default_factory=list)
    priority: str | None = None
    auto_research_enabled: bool = True
    auto_review_limit_override: int | None = None
    force_second_opinion_override: bool | None = None
    attachments: list[str] = Field(default_factory=list)


class UpdateCardPayload(BaseModel):
    title: str | None = None
    content: str | None = None
    card_type: str | None = None
    execution_mode: str | None = None
    eligible_agent_ids: list[str] | None = None
    include_owner_context: bool | None = None
    tags: list[str] | None = None
    priority: str | None = None
    clear_priority: bool = False
    auto_review_limit_override: int | None = None
    clear_auto_review_limit_override: bool = False
    force_second_opinion_override: bool | None = None
    clear_force_second_opinion_override: bool = False
    attachments: list[str] = Field(default_factory=list)


class ConfirmPreemptionPayload(BaseModel):
    confirm_preemption: bool = False


class StartManualRoundPayload(BaseModel):
    mode: str
    participant_agent_ids: list[str]
    shared_reply_ids: list[str] = Field(default_factory=list)
    shared_note_ids: list[str] = Field(default_factory=list)
    instructions: str = ""
    confirm_preemption: bool = False


class ReopenAutoPayload(BaseModel):
    instructions: str = ""
    confirm_preemption: bool = False


class UpdateActiveLimitPayload(BaseModel):
    new_limit: int | None = None
    confirm_preemption: bool = False


class AppendWorkItemPayload(BaseModel):
    agent_id: str


class CreateNotePayload(BaseModel):
    title: str = ""
    content: str = ""
    visibility: str = "private_forever"
    attachments: list[str] = Field(default_factory=list)


class UpdateNotePayload(BaseModel):
    title: str | None = None
    content: str
    attachments: list[str] = Field(default_factory=list)


class AdoptReplyPayload(BaseModel):
    reply_id: str | None = None


class ApplySuggestionsPayload(BaseModel):
    reply_id: str
    apply_title: bool = True
    apply_type: bool = True
    apply_tags: bool = True


class BatchGrantPayload(BaseModel):
    agent_ids: list[str]
    reply_ids: list[str] = Field(default_factory=list)
    round_ids: list[str] = Field(default_factory=list)
    owner_note_ids: list[str] = Field(default_factory=list)
    include_card_revision: bool = True


@router.get("/cards")
def owner_list_cards(
    search: str | None = Query(default=None),
    swimlane: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    card_type: str | None = Query(default=None),
    execution_mode: str | None = Query(default=None),
    include_owner_context: bool | None = Query(default=None),
    include_archived: bool = Query(default=True),
    _owner: OwnerPrincipal = Depends(require_owner),
) -> dict[str, Any]:
    return {
        "cards": list_cards(
            search=search,
            swimlane=swimlane,
            tag=tag,
            card_type=card_type,
            execution_mode=execution_mode,
            include_owner_context=include_owner_context,
            include_archived=include_archived,
        )
    }


@router.post("/cards")
def owner_create_card(
    payload: CreateCardPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    card = create_card(
        content=payload.content,
        title=payload.title,
        card_type=payload.card_type,
        execution_mode=payload.execution_mode,
        eligible_agent_ids=payload.eligible_agent_ids,
        include_owner_context=payload.include_owner_context,
        tags=payload.tags,
        priority=payload.priority,
        auto_research_enabled=payload.auto_research_enabled,
        auto_review_limit_override=payload.auto_review_limit_override,
        force_second_opinion_override=payload.force_second_opinion_override,
        attachments=payload.attachments,
    )
    return {"card": card}


@router.get("/cards/{card_id}")
def owner_get_card(
    card_id: str,
    _owner: OwnerPrincipal = Depends(require_owner),
) -> dict[str, Any]:
    return {"card": get_card_detail(card_id)}


@router.patch("/cards/{card_id}")
def owner_update_card(
    card_id: str,
    payload: UpdateCardPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    priority_arg: Any = "__UNSET__"
    if payload.clear_priority:
        priority_arg = None
    elif payload.priority is not None:
        priority_arg = payload.priority

    limit_arg: Any = "__UNSET__"
    if payload.clear_auto_review_limit_override:
        limit_arg = None
    elif payload.auto_review_limit_override is not None:
        limit_arg = payload.auto_review_limit_override

    force_arg: Any = "__UNSET__"
    if payload.clear_force_second_opinion_override:
        force_arg = None
    elif payload.force_second_opinion_override is not None:
        force_arg = payload.force_second_opinion_override

    update_card(
        card_id=card_id,
        title=payload.title,
        content=payload.content,
        card_type=payload.card_type,
        execution_mode=payload.execution_mode,
        eligible_agent_ids=payload.eligible_agent_ids,
        include_owner_context=payload.include_owner_context,
        tags=payload.tags,
        priority=priority_arg,
        auto_review_limit_override=limit_arg,
        force_second_opinion_override=force_arg,
        attachments=payload.attachments,
    )
    return {"card": get_card_detail(card_id)}


@router.post("/cards/{card_id}/archive")
def owner_archive_card(
    card_id: str,
    payload: ConfirmPreemptionPayload = ConfirmPreemptionPayload(),
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    card = archive_card(card_id, confirm_preemption=payload.confirm_preemption)
    return {"card": card}


@router.post("/cards/{card_id}/unarchive")
def owner_unarchive_card(
    card_id: str,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    card = unarchive_card(card_id)
    return {"card": card}


@router.delete("/cards/{card_id}")
def owner_delete_card(
    card_id: str,
    confirm_preemption: bool = Query(default=False),
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    delete_card(card_id, confirm_preemption=confirm_preemption)
    return {"ok": True}


@router.post("/cards/{card_id}/adopt")
def owner_adopt_reply(
    card_id: str,
    payload: AdoptReplyPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return {"card": adopt_reply(card_id, payload.reply_id)}


@router.post("/cards/{card_id}/apply-suggestions")
def owner_apply_suggestions(
    card_id: str,
    payload: ApplySuggestionsPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return {
        "card": apply_reply_suggestions(
            card_id,
            payload.reply_id,
            apply_title=payload.apply_title,
            apply_type=payload.apply_type,
            apply_tags=payload.apply_tags,
        )
    }


@router.post("/cards/{card_id}/notes")
def owner_create_note(
    card_id: str,
    payload: CreateNotePayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    note = create_owner_note(
        card_id=card_id,
        content=payload.content,
        visibility=payload.visibility,
        title=payload.title,
        attachments=payload.attachments,
    )
    return {"note": note}


@router.put("/notes/{note_id}")
def owner_edit_note(
    note_id: str,
    payload: UpdateNotePayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    note = update_owner_note(
        note_id=note_id,
        content=payload.content,
        title=payload.title,
        attachments=payload.attachments,
    )
    return {"note": note}


@router.post("/cards/{card_id}/rounds/manual")
def owner_start_manual_round(
    card_id: str,
    payload: StartManualRoundPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    res = start_manual_round(
        card_id=card_id,
        mode=payload.mode,
        participant_agent_ids=payload.participant_agent_ids,
        shared_reply_ids=payload.shared_reply_ids,
        shared_note_ids=payload.shared_note_ids,
        instructions=payload.instructions,
        confirm_preemption=payload.confirm_preemption,
    )
    return {"round": res, "card": get_card_detail(card_id)}


@router.post("/cards/{card_id}/auto-research/reopen")
def owner_reopen_auto(
    card_id: str,
    payload: ReopenAutoPayload = ReopenAutoPayload(),
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    res = reopen_auto_research(
        card_id=card_id,
        instructions=payload.instructions,
        confirm_preemption=payload.confirm_preemption,
    )
    return {"round": res, "card": get_card_detail(card_id)}


@router.post("/cards/{card_id}/auto-research/stop")
def owner_stop_auto(
    card_id: str,
    payload: ConfirmPreemptionPayload = ConfirmPreemptionPayload(),
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    res = stop_auto_research(card_id, confirm_preemption=payload.confirm_preemption)
    return {**res, "card": get_card_detail(card_id)}


@router.patch("/cards/{card_id}/auto-research/active-limit")
def owner_update_active_limit(
    card_id: str,
    payload: UpdateActiveLimitPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    res = update_active_round_limit(
        card_id,
        new_limit=payload.new_limit,
        confirm_preemption=payload.confirm_preemption,
    )
    return {**res, "card": get_card_detail(card_id)}


@router.post("/rounds/{round_id}/close")
def owner_close_round(
    round_id: str,
    payload: ConfirmPreemptionPayload = ConfirmPreemptionPayload(),
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return close_round_early(round_id, confirm_preemption=payload.confirm_preemption)


@router.post("/rounds/{round_id}/work-items")
def owner_append_work_item(
    round_id: str,
    payload: AppendWorkItemPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return append_work_item_to_round(round_id, payload.agent_id)


@router.post("/work-items/{work_item_id}/force-release")
def owner_force_release(
    work_item_id: str,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return owner_force_release_work_item(work_item_id)


@router.post("/work-items/{work_item_id}/cancel")
def owner_cancel_wi(
    work_item_id: str,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return owner_cancel_work_item(work_item_id)


@router.get("/cards/{card_id}/grants")
def owner_list_grants(
    card_id: str,
    _owner: OwnerPrincipal = Depends(require_owner),
) -> dict[str, Any]:
    return {"grants": list_card_grants(card_id)}


@router.post("/cards/{card_id}/grants")
def owner_batch_grant(
    card_id: str,
    payload: BatchGrantPayload,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return batch_create_grants(
        card_id=card_id,
        agent_ids=payload.agent_ids,
        reply_ids=payload.reply_ids,
        round_ids=payload.round_ids,
        owner_note_ids=payload.owner_note_ids,
        include_card_revision=payload.include_card_revision,
    )


@router.post("/grants/{grant_id}/revoke")
def owner_revoke_grant(
    grant_id: str,
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return revoke_grant(grant_id)
