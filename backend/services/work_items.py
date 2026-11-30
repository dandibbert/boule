"""Unified Agent research engine shared verbatim by MCP tools and Agent REST API (§9, §14, E2, E3)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from backend.database import (
    add_minutes_iso,
    format_iso,
    new_high_entropy_token,
    new_id,
    parse_iso,
    read_connection,
    record_audit,
    utc_now,
    utc_now_iso,
    write_transaction,
)
from backend.errors import (
    already_submitted,
    claim_limit_reached,
    idempotency_conflict,
    lease_expired,
    lease_replaced,
    not_found,
    validation_error,
    work_item_unavailable,
)
from backend.permissions import (
    agent_already_submitted_in_round,
    can_agent_discover_work_item,
    can_agent_read_card_revision,
    can_agent_read_owner_note,
    can_agent_read_reply,
    can_agent_read_work_item,
    check_work_item_claimability,
    format_reply_for_agent,
    get_entity_attachments_for_agent,
    is_lease_active,
    is_lease_soft_expired,
    resolve_authorized_context_for_round,
    resolve_card_policy_directives,
)
from backend.services.assets import bind_agent_reply_assets_in_tx
from backend.services.settings_svc import get_setting_conn

VALID_REPLY_KINDS = {"solution", "spec", "research", "review", "synthesis"}
VALID_CONFIDENCE = {"high", "need_second_opinion"}
VALID_SUGGESTED_CARD_TYPES = {None, "unclassified", "question", "requirement", "idea"}


def _compute_submit_digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _count_agent_active_auto_claims(
    conn: sqlite3.Connection, agent_id: str, now_dt: Any
) -> int:
    """Count active (NON-soft-expired) free auto-research leases held by this agent (§9.2)."""
    rows = conn.execute(
        """
        SELECT wi.status, wi.lease_id, wi.lease_expires_at
        FROM work_items wi
        JOIN rounds rd ON rd.id = wi.round_id
        WHERE wi.claimed_by_agent_id = ?
          AND wi.status = 'claimed'
          AND wi.kind = 'free'
          AND rd.is_auto = 1
          AND rd.status = 'active'
        """,
        (agent_id,),
    ).fetchall()
    return sum(1 for r in rows if is_lease_active(r, now_dt))


def list_available_tasks(
    agent_id: str,
    tag: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """§14.2: Return lightweight discoverable work items for this agent.

    Never leaks other agents' reply summaries, hidden tasks, or unauthorized assigned items.
    """
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    now = utc_now()
    tag_filter = (tag or "").strip().lower()

    with read_connection() as conn:
        rows = conn.execute(
            """
            SELECT wi.*, rd.id AS _rd_id
            FROM work_items wi
            JOIN rounds rd ON rd.id = wi.round_id
            JOIN cards c ON c.id = wi.card_id
            WHERE c.archived = 0
              AND rd.status = 'active'
              AND wi.status IN ('available', 'claimed')
            ORDER BY CASE WHEN wi.kind = 'assigned' THEN 0 ELSE 1 END, wi.created_at ASC
            """
        ).fetchall()

        eligible: list[dict[str, Any]] = []
        for wi in rows:
            rnd = conn.execute("SELECT * FROM rounds WHERE id = ?", (wi["round_id"],)).fetchone()
            card = conn.execute("SELECT * FROM cards WHERE id = ?", (wi["card_id"],)).fetchone()
            if not rnd or not card:
                continue
            if not can_agent_discover_work_item(conn, wi, rnd, card, agent_id, now):
                continue

            tags = json.loads(card["tags_json"] or "[]")
            if tag_filter and not any(t.lower() == tag_filter for t in tags):
                continue

            rev = conn.execute(
                "SELECT id, content FROM card_revisions WHERE id = ?",
                (rnd["card_revision_id"],),
            ).fetchone()
            content = rev["content"] if rev else ""

            # Count authorized attachments on original revision + authorized context
            rev_att = get_entity_attachments_for_agent(
                conn, "card_revision", rnd["card_revision_id"], agent_id, now
            )
            auth_ctx = resolve_authorized_context_for_round(conn, rnd, agent_id)
            att_count = sum(1 for a in rev_att if a.get("accessible"))
            for rep in auth_ctx["replies"]:
                att_count += sum(1 for a in rep.get("attachments", []) if a.get("accessible"))
            for nt in auth_ctx["owner_notes"]:
                att_count += sum(1 for a in nt.get("attachments", []) if a.get("accessible"))

            _, _, matched_policies = resolve_card_policy_directives(conn, card)
            exec_mode = card["execution_mode"] if "execution_mode" in card.keys() else "research"
            has_owner_ctx = bool(card["include_owner_context"]) if "include_owner_context" in card.keys() else False
            eligible.append(
                {
                    "work_item_id": wi["id"],
                    "card_id": card["id"],
                    "round_id": rnd["id"],
                    "title": card["title"],
                    "card_type": card["card_type"],
                    "execution_mode": exec_mode,
                    "has_owner_context": has_owner_ctx,
                    "priority": card["priority"],
                    "preview": content[:300],
                    "content_length": len(content),
                    "tags": tags,
                    "policy_tags": [p["tag"] for p in matched_policies],
                    "mode": rnd["mode"],
                    "is_assigned": wi["kind"] == "assigned",
                    "authorized_attachment_count": att_count,
                    "round_stage": "second_opinion" if rnd["is_auto"] == 1 and rnd["valid_reply_count"] > 0 else rnd["mode"],
                    "created_at": wi["created_at"],
                }
            )

        total = len(eligible)
        start = (page - 1) * page_size
        end = start + page_size
        return {
            "tasks": eligible[start:end],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


def _build_task_payload(
    conn: sqlite3.Connection,
    wi: sqlite3.Row,
    rnd: sqlite3.Row,
    card: sqlite3.Row,
    agent_id: str,
    now_dt: Any,
    include_lease_id: bool = False,
) -> dict[str, Any]:
    rev = conn.execute(
        "SELECT id, version_num, content, created_at FROM card_revisions WHERE id = ?",
        (rnd["card_revision_id"],),
    ).fetchone()
    auth_context = resolve_authorized_context_for_round(conn, rnd, agent_id)
    rev_attachments = get_entity_attachments_for_agent(
        conn, "card_revision", rnd["card_revision_id"], agent_id, now_dt
    )

    # Own historical replies on this card (agent may always read own history, §6.5, §7.2)
    own_replies = [
        format_reply_for_agent(conn, r, agent_id)
        for r in conn.execute(
            """
            SELECT r.*, a.name AS agent_name
            FROM replies r
            JOIN agents a ON a.id = r.agent_id
            WHERE r.card_id = ? AND r.agent_id = ?
            ORDER BY r.created_at ASC
            """,
            (card["id"], agent_id),
        ).fetchall()
    ]

    exec_mode = card["execution_mode"] if "execution_mode" in card.keys() else "research"
    _, _, matched_policies = resolve_card_policy_directives(conn, card)

    include_owner_ctx = bool(card["include_owner_context"]) if "include_owner_context" in card.keys() else False
    owner_context_text: str | None = None
    if include_owner_ctx:
        raw_profile = str(get_setting_conn(conn, "owner_context_profile") or "").strip()
        if raw_profile:
            owner_context_text = raw_profile

    # Auto-inject matched policy directives and optional Owner baseline context directly into instructions
    instruction_parts: list[str] = []
    if rnd["instructions"]:
        instruction_parts.append(rnd["instructions"])
    if exec_mode == "task" and not any(p["tag"] == "code-task" for p in matched_policies):
        instruction_parts.append(
            "[执行任务模式] 本卡片为非 Spec 执行类任务，请在授权范围内完成任务并在回复中汇报执行结果与验证情况。"
        )
    policy_lines = [p["directive"] for p in matched_policies if p.get("directive")]
    if policy_lines:
        instruction_parts.append("\n".join(policy_lines))
    if owner_context_text:
        instruction_parts.append(f"[Owner 基础上下文（本卡片已开启）]\n{owner_context_text}")
    combined_instructions = "\n\n".join(instruction_parts)

    payload: dict[str, Any] = {
        "work_item_id": wi["id"],
        "card_id": card["id"],
        "round_id": rnd["id"],
        "round_num": rnd["round_num"],
        "is_auto": bool(rnd["is_auto"]),
        "mode": rnd["mode"],
        "execution_mode": exec_mode,
        "is_assigned": wi["kind"] == "assigned",
        "work_item_status": wi["status"],
        "card": {
            "id": card["id"],
            "title": card["title"],
            "card_type": card["card_type"],
            "execution_mode": exec_mode,
            "include_owner_context": include_owner_ctx,
            "tags": json.loads(card["tags_json"] or "[]"),
            "priority": card["priority"],
            "revision_id": rev["id"] if rev else None,
            "version_num": rev["version_num"] if rev else 1,
            "content": rev["content"] if rev else "",
            "attachments": rev_attachments,
        },
        "instructions": combined_instructions,
        "owner_context": owner_context_text,
        "policy_directives": matched_policies,
        "authorized_context": auth_context,
        "own_historical_replies": own_replies,
        "stage_metadata": {
            "valid_reply_count": int(rnd["valid_reply_count"]),
            "confidence_required": bool(rnd["is_auto"] == 1),
        },
    }
    if include_lease_id and wi["claimed_by_agent_id"] == agent_id and wi["status"] == "claimed":
        payload["lease_id"] = wi["lease_id"]
        payload["lease_expires_at"] = wi["lease_expires_at"]
    elif wi["claimed_by_agent_id"] == agent_id and wi["status"] == "claimed":
        payload["claimed_by_you"] = True
        payload["lease_expires_at"] = wi["lease_expires_at"]
    return payload


def get_task(agent_id: str, work_item_id: str) -> dict[str, Any]:
    """§14.3: Preview a discoverable task (without creating a lease) or re-read own claimed/completed task."""
    now = utc_now()
    with read_connection() as conn:
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
        if wi is None:
            raise not_found("Task not found")
        rnd = conn.execute("SELECT * FROM rounds WHERE id = ?", (wi["round_id"],)).fetchone()
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (wi["card_id"],)).fetchone()
        if not rnd or not card:
            raise not_found("Task not found")

        if not can_agent_read_work_item(conn, wi, rnd, card, agent_id, now):
            # Consistent NOT_FOUND to avoid leaking hidden/claimed tasks (§7.5, §14.10)
            raise not_found("Task not found")

        return _build_task_payload(conn, wi, rnd, card, agent_id, now, include_lease_id=False)


def claim_task(agent_id: str, work_item_id: str) -> dict[str, Any]:
    """§14.4, §9.1–9.6, E2: Atomically claim (or reclaim soft-expired) work item inside BEGIN IMMEDIATE."""
    now_dt = utc_now()
    now_iso = format_iso(now_dt)

    with write_transaction() as conn:
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
        if wi is None:
            raise not_found("Task not found")
        rnd = conn.execute("SELECT * FROM rounds WHERE id = ?", (wi["round_id"],)).fetchone()
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (wi["card_id"],)).fetchone()
        if not rnd or not card:
            raise not_found("Task not found")

        ok, reason = check_work_item_claimability(conn, wi, rnd, card, agent_id, now_dt)
        if not ok:
            if reason == "NOT_FOUND":
                raise not_found("Task not found")
            if reason == "ALREADY_SUBMITTED":
                raise already_submitted()
            # If claimed by someone else with active lease, check if caller has any right to know
            if wi["kind"] == "assigned" and wi["assigned_agent_id"] != agent_id:
                raise not_found("Task not found")
            raise work_item_unavailable("Work item is currently unavailable or already claimed")

        # §9.2: Single-agent concurrent auto-claim limit (only counts active non-soft-expired auto leases;
        # manual assigned reviews are exempt!)
        if wi["kind"] == "free" and rnd["is_auto"] == 1:
            claim_limit = int(get_setting_conn(conn, "agent_auto_claim_limit"))
            current_active = _count_agent_active_auto_claims(conn, agent_id, now_dt)
            if current_active >= claim_limit:
                raise claim_limit_reached(
                    f"Concurrent auto-claim limit ({claim_limit}) reached; submit or release an active auto task first"
                )

        lease_minutes = int(get_setting_conn(conn, "default_lease_minutes"))
        new_lease = new_high_entropy_token("lse_")
        expires_iso = add_minutes_iso(now_dt, lease_minutes)
        was_reclaim = wi["status"] == "claimed"
        prev_claimer = wi["claimed_by_agent_id"]

        conn.execute(
            """
            UPDATE work_items
            SET status = 'claimed',
                claimed_by_agent_id = ?,
                lease_id = ?,
                lease_expires_at = ?
            WHERE id = ?
            """,
            (agent_id, new_lease, expires_iso, work_item_id),
        )
        record_audit(
            conn,
            "agent",
            agent_id,
            "reclaim_task" if was_reclaim else "claim_task",
            "work_item",
            work_item_id,
            {
                "card_id": card["id"],
                "round_id": rnd["id"],
                "previous_claimer": prev_claimer if was_reclaim else None,
                "lease_expires_at": expires_iso,
            },
        )
        updated_wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
        return _build_task_payload(conn, updated_wi, rnd, card, agent_id, now_dt, include_lease_id=True)


def renew_lease(agent_id: str, work_item_id: str, lease_id: str) -> dict[str, Any]:
    """§9.7 & §14.6: Extend ONLY an unexpired active lease. Soft-expired leases cannot be renewed."""
    now_dt = utc_now()
    with write_transaction() as conn:
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
        if wi is None:
            raise not_found("Task not found")
        rnd = conn.execute("SELECT * FROM rounds WHERE id = ?", (wi["round_id"],)).fetchone()
        if rnd is None or rnd["status"] != "active":
            raise lease_expired("Round is no longer active")

        if wi["status"] != "claimed" or wi["claimed_by_agent_id"] != agent_id:
            if wi["kind"] == "assigned" and wi["assigned_agent_id"] != agent_id:
                raise not_found("Task not found")
            raise lease_replaced("Lease is no longer held by this agent")

        if wi["lease_id"] != lease_id:
            raise lease_replaced("Lease ID has been replaced or invalidated")

        if not is_lease_active(wi, now_dt):
            # §9.7: Soft-expired leases must use grace submission or claim_task again
            raise lease_expired("Lease has already expired; submit via grace window or re-claim task")

        lease_minutes = int(get_setting_conn(conn, "default_lease_minutes"))
        new_exp = add_minutes_iso(now_dt, lease_minutes)
        conn.execute(
            "UPDATE work_items SET lease_expires_at = ? WHERE id = ?",
            (new_exp, work_item_id),
        )
        record_audit(
            conn,
            "agent",
            agent_id,
            "renew_lease",
            "work_item",
            work_item_id,
            {"lease_expires_at": new_exp},
        )
        return {
            "work_item_id": work_item_id,
            "lease_id": lease_id,
            "lease_expires_at": new_exp,
        }


def release_task(
    agent_id: str,
    work_item_id: str,
    lease_id: str,
    reason: str = "",
) -> dict[str, Any]:
    """§9.7, §14.7, Errata E2: Voluntarily release a task — HARD invalidation!

    Sets status='available', claimed_by_agent_id=NULL, lease_id=NULL, lease_expires_at=NULL.
    NEVER implemented by merely tweaking lease_expires_at.
    """
    with write_transaction() as conn:
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
        if wi is None:
            raise not_found("Task not found")

        if wi["status"] != "claimed" or wi["claimed_by_agent_id"] != agent_id:
            if wi["kind"] == "assigned" and wi["assigned_agent_id"] != agent_id:
                raise not_found("Task not found")
            raise lease_replaced("Lease is no longer active or held by this agent")

        if wi["lease_id"] != lease_id:
            raise lease_replaced("Lease ID does not match active lease")

        # E2: Hard invalidation
        conn.execute(
            """
            UPDATE work_items
            SET status = 'available',
                claimed_by_agent_id = NULL,
                lease_id = NULL,
                lease_expires_at = NULL
            WHERE id = ?
            """,
            (work_item_id,),
        )
        record_audit(
            conn,
            "agent",
            agent_id,
            "release_task",
            "work_item",
            work_item_id,
            {"reason": (reason or "").strip()[:300]},
        )
        return {
            "work_item_id": work_item_id,
            "status": "available",
            "released": True,
        }


def submit_reply(
    agent_id: str,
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
    """§9.8, §6.2–6.4, §14.5, E2, E3: Idempotent atomic reply submission."""
    # Step 2 (Step 1 auth already ran at API/MCP layer): validate request format
    if not (idempotency_key or "").strip():
        raise validation_error("idempotency_key is required")
    if kind not in VALID_REPLY_KINDS:
        raise validation_error(f"Invalid reply kind: {kind}. Must be one of {sorted(VALID_REPLY_KINDS)}")
    if not (content or "").strip():
        raise validation_error("Reply content cannot be empty")
    if confidence is not None and confidence not in VALID_CONFIDENCE:
        raise validation_error("confidence must be 'high' or 'need_second_opinion'")
    if suggested_card_type is not None:
        suggested_card_type = str(suggested_card_type).strip().lower() or None
        if suggested_card_type and len(suggested_card_type) > 40:
            raise validation_error(f"Invalid suggested_card_type: {suggested_card_type}")

    norm_uncertainties = [str(u).strip() for u in (uncertainties or []) if str(u).strip()]
    norm_sources = [str(s).strip() for s in (sources or []) if str(s).strip()]
    norm_attachments = list(dict.fromkeys([str(a).strip() for a in (attachments or []) if str(a).strip()]))
    norm_sug_tags = (
        [str(t).strip() for t in suggested_tags if str(t).strip()]
        if suggested_tags is not None
        else None
    )

    digest_payload = {
        "work_item_id": work_item_id,
        "kind": kind,
        "title": (title or "").strip(),
        "content": content,
        "confidence": confidence,
        "uncertainties": norm_uncertainties,
        "sources": norm_sources,
        "attachments": norm_attachments,
        "suggested_card_title": suggested_card_title,
        "suggested_card_type": suggested_card_type,
        "suggested_tags": norm_sug_tags,
    }
    req_digest = _compute_submit_digest(digest_payload)

    now_iso = utc_now_iso()

    with write_transaction() as conn:
        # Step 3–5 (§9.8): Idempotency lookup MUST happen BEFORE work item status / lease expiry checks!
        existing_reply = conn.execute(
            """
            SELECT r.*, a.name AS agent_name
            FROM replies r
            JOIN agents a ON a.id = r.agent_id
            WHERE r.agent_id = ? AND r.work_item_id = ? AND r.idempotency_key = ?
            """,
            (agent_id, work_item_id, idempotency_key.strip()),
        ).fetchone()
        if existing_reply is not None:
            if existing_reply["request_digest"] != req_digest:
                raise idempotency_conflict()
            # Return ONLY what this agent is currently allowed to read (their own reply)
            return {
                "reply": format_reply_for_agent(conn, existing_reply, agent_id),
                "idempotent_replay": True,
                "work_item_status": "completed",
            }

        # Step 6: Validate work item, round, and Lease ID (atomic grace submission vs reclaim!)
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
        if wi is None:
            raise not_found("Task not found")
        rnd = conn.execute("SELECT * FROM rounds WHERE id = ?", (wi["round_id"],)).fetchone()
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (wi["card_id"],)).fetchone()
        if not rnd or not card:
            raise not_found("Task not found")

        if rnd["status"] != "active" or card["archived"] == 1:
            raise lease_expired("Round is no longer active or card is archived")

        # E2: Soft-expired lease (status == 'claimed', lease_id matches, claimed_by_agent_id matches)
        # IS ALLOWED grace submission! Hard-invalidated (available / cancelled / lease_id=NULL / replaced) is REJECTED!
        if wi["status"] == "completed":
            raise lease_replaced("Work item has already been completed")
        if wi["status"] == "cancelled":
            raise lease_expired("Work item has been cancelled")
        if wi["status"] == "available":
            raise lease_replaced("Lease was released or invalidated; work item is no longer claimed by you")
        if wi["status"] != "claimed" or wi["claimed_by_agent_id"] != agent_id or wi["lease_id"] != lease_id:
            if wi["kind"] == "assigned" and wi["assigned_agent_id"] != agent_id:
                raise not_found("Task not found")
            raise lease_replaced("Lease ID has been replaced or does not match current claim")

        # Auto research requires confidence (§4.5, §14.5)
        if rnd["is_auto"] == 1:
            if confidence is None:
                raise validation_error("confidence ('high' or 'need_second_opinion') is required for automatic research rounds")
            if agent_already_submitted_in_round(conn, rnd["id"], agent_id):
                raise already_submitted()

        # Step 7: Save reply, bind/reuse assets (E3), complete work item, and run round transition atomically!
        reply_id = new_id("rep")
        conn.execute(
            """
            INSERT INTO replies (
                id, work_item_id, round_id, card_id, agent_id, title, content, kind,
                confidence, uncertainties_json, sources_json,
                suggested_card_title, suggested_card_type, suggested_tags_json,
                idempotency_key, request_digest, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                reply_id,
                work_item_id,
                rnd["id"],
                card["id"],
                agent_id,
                (title or "").strip(),
                content,
                kind,
                confidence,
                json.dumps(norm_uncertainties, ensure_ascii=False),
                json.dumps(norm_sources, ensure_ascii=False),
                suggested_card_title.strip() if suggested_card_title else None,
                suggested_card_type,
                json.dumps(norm_sug_tags, ensure_ascii=False) if norm_sug_tags is not None else None,
                idempotency_key.strip(),
                req_digest,
                now_iso,
            ),
        )

        # E3: Promote own valid temp assets or record reused persisted asset provenance
        bind_agent_reply_assets_in_tx(
            conn,
            agent_id=agent_id,
            rnd=rnd,
            reply_id=reply_id,
            markdown_content=content,
            explicit_asset_ids=norm_attachments,
        )

        # Complete work item and hard-invalidate lease
        conn.execute(
            """
            UPDATE work_items
            SET status = 'completed',
                lease_id = NULL,
                lease_expires_at = NULL,
                completed_at = ?
            WHERE id = ?
            """,
            (now_iso, work_item_id),
        )

        new_valid_count = int(rnd["valid_reply_count"]) + 1
        conn.execute(
            "UPDATE rounds SET valid_reply_count = ? WHERE id = ?",
            (new_valid_count, rnd["id"]),
        )

        next_work_item_id: str | None = None
        round_ended = False
        end_reason: str | None = None

        if rnd["is_auto"] == 1:
            # §6.3 Auto research transition priority:
            # 1. Reached effective auto_review_limit -> end auto round
            # 2. force_second_opinion enabled AND valid_reply_count == 1 -> continue
            # 3. confidence == 'need_second_opinion' -> continue
            # 4. confidence == 'high' -> end auto round
            eff_limit = rnd["effective_auto_review_limit"]
            eff_force = bool(rnd["effective_force_second_opinion"])

            if eff_limit is not None and new_valid_count >= eff_limit:
                round_ended = True
                end_reason = "auto_review_limit_reached"
            elif eff_force and new_valid_count == 1:
                round_ended = False
            elif confidence == "need_second_opinion":
                round_ended = False
            else:
                round_ended = True
                end_reason = "high_confidence_completed"

            if round_ended:
                conn.execute(
                    """
                    UPDATE rounds
                    SET status = 'completed', end_reason = ?, ended_at = ?
                    WHERE id = ?
                    """,
                    (end_reason, now_iso, rnd["id"]),
                )
            else:
                # §6.4: Atomically create next free work item for second opinion
                next_work_item_id = new_id("wi")
                conn.execute(
                    """
                    INSERT INTO work_items (id, round_id, card_id, kind, assigned_agent_id, status, created_at)
                    VALUES (?, ?, ?, 'free', NULL, 'available', ?)
                    """,
                    (next_work_item_id, rnd["id"], card["id"], now_iso),
                )
        else:
            # Manual review round (§8.3, §8.7):
            # One agent's submission NEVER closes another agent's work item.
            # Close round only when ALL work items are completed or cancelled.
            remaining = conn.execute(
                """
                SELECT COUNT(*) AS c FROM work_items
                WHERE round_id = ? AND status IN ('available', 'claimed')
                """,
                (rnd["id"],),
            ).fetchone()["c"]
            if remaining == 0:
                round_ended = True
                end_reason = "all_work_items_completed"
                conn.execute(
                    """
                    UPDATE rounds
                    SET status = 'completed', end_reason = ?, ended_at = ?
                    WHERE id = ?
                    """,
                    (end_reason, now_iso, rnd["id"]),
                )

        conn.execute("UPDATE cards SET updated_at = ? WHERE id = ?", (now_iso, card["id"]))
        record_audit(
            conn,
            "agent",
            agent_id,
            "submit_reply",
            "reply",
            reply_id,
            {
                "card_id": card["id"],
                "round_id": rnd["id"],
                "work_item_id": work_item_id,
                "round_ended": round_ended,
                "end_reason": end_reason,
                "next_work_item_id": next_work_item_id,
            },
        )

        saved_row = conn.execute(
            """
            SELECT r.*, a.name AS agent_name
            FROM replies r
            JOIN agents a ON a.id = r.agent_id
            WHERE r.id = ?
            """,
            (reply_id,),
        ).fetchone()

        return {
            "reply": format_reply_for_agent(conn, saved_row, agent_id),
            "idempotent_replay": False,
            "work_item_status": "completed",
            "round_ended": round_ended,
            "end_reason": end_reason,
        }


def list_shared_contexts(agent_id: str) -> dict[str, Any]:
    """§7.3 & §14.8: List content explicitly granted to this agent by Owner (read-only discovery)."""
    now = utc_now()
    with read_connection() as conn:
        grants = conn.execute(
            """
            SELECT * FROM context_grants
            WHERE agent_id = ? AND revoked_at IS NULL
            ORDER BY granted_at DESC
            """,
            (agent_id,),
        ).fetchall()

        cards_map: dict[str, dict[str, Any]] = {}
        for g in grants:
            cid = g["card_id"]
            if cid not in cards_map:
                c = conn.execute(
                    "SELECT id, title, card_type, tags_json, archived FROM cards WHERE id = ?",
                    (cid,),
                ).fetchone()
                if not c:
                    continue
                cards_map[cid] = {
                    "card_id": c["id"],
                    "title": c["title"],
                    "card_type": c["card_type"],
                    "tags": json.loads(c["tags_json"] or "[]"),
                    "card_revisions": [],
                    "replies": [],
                    "owner_notes": [],
                }
            bucket = cards_map[cid]
            ttype, tid = g["target_type"], g["target_id"]
            if ttype == "card_revision" and can_agent_read_card_revision(conn, agent_id, tid, now):
                if not any(x["id"] == tid for x in bucket["card_revisions"]):
                    rev = conn.execute("SELECT * FROM card_revisions WHERE id = ?", (tid,)).fetchone()
                    if rev:
                        bucket["card_revisions"].append(
                            {
                                "id": rev["id"],
                                "version_num": rev["version_num"],
                                "content": rev["content"],
                                "attachments": get_entity_attachments_for_agent(
                                    conn, "card_revision", rev["id"], agent_id, now
                                ),
                                "created_at": rev["created_at"],
                            }
                        )
            elif ttype == "reply" and can_agent_read_reply(conn, agent_id, tid):
                if not any(x["id"] == tid for x in bucket["replies"]):
                    rep = conn.execute(
                        """
                        SELECT r.*, a.name AS agent_name
                        FROM replies r JOIN agents a ON a.id = r.agent_id
                        WHERE r.id = ?
                        """,
                        (tid,),
                    ).fetchone()
                    if rep:
                        bucket["replies"].append(format_reply_for_agent(conn, rep, agent_id))
            elif ttype == "owner_note" and can_agent_read_owner_note(conn, agent_id, tid):
                if not any(x["id"] == tid for x in bucket["owner_notes"]):
                    note = conn.execute("SELECT * FROM owner_notes WHERE id = ?", (tid,)).fetchone()
                    if note:
                        bucket["owner_notes"].append(
                            {
                                "id": note["id"],
                                "title": note["title"],
                                "version_num": note["version_num"],
                                "content": note["content"],
                                "attachments": get_entity_attachments_for_agent(
                                    conn, "owner_note", note["id"], agent_id, now
                                ),
                                "created_at": note["created_at"],
                            }
                        )

        return {"shared_contexts": list(cards_map.values())}


def get_reply_for_agent(agent_id: str, reply_id: str) -> dict[str, Any]:
    """§14.8 & §7.2: Read an authorized reply (own reply or explicitly granted reply)."""
    with read_connection() as conn:
        if not can_agent_read_reply(conn, agent_id, reply_id):
            raise not_found("Reply not found")
        row = conn.execute(
            """
            SELECT r.*, a.name AS agent_name
            FROM replies r
            JOIN agents a ON a.id = r.agent_id
            WHERE r.id = ?
            """,
            (reply_id,),
        ).fetchone()
        if row is None:
            raise not_found("Reply not found")
        return format_reply_for_agent(conn, row, agent_id)


def get_content_capabilities() -> dict[str, Any]:
    """§14.8 & §12: Declare supported Markdown extensions and Milestone B GenUI schemas."""
    return {
        "markdown": {
            "gfm": True,
            "tables": True,
            "code_blocks": True,
            "mermaid": True,
            "latex_katex": True,
            "internal_asset_url_pattern": "/api/assets/<asset_id>",
        },
        "genui": {
            "fence_language": "genui",
            "version": 1,
            "max_blocks_per_document": 12,
            "max_json_bytes": 16384,
            "components": {
                "metric_grid": {
                    "description": "Compact grid of key numerical metrics",
                    "schema": {
                        "version": 1,
                        "type": "metric_grid",
                        "title": "string (optional)",
                        "items": [
                            {"label": "string", "value": "string|number", "delta": "string (optional)", "tone": "neutral|positive|warning|danger (optional)"}
                        ],
                        "fallback": "string (recommended)",
                    },
                },
                "comparison": {
                    "description": "Structured comparison table across options",
                    "schema": {
                        "version": 1,
                        "type": "comparison",
                        "title": "string (optional)",
                        "columns": ["Option A", "Option B"],
                        "rows": [{"criterion": "string", "values": ["string", "string"]}],
                        "fallback": "string (recommended)",
                    },
                },
                "bar_chart": {
                    "description": "Horizontal/vertical bar comparison chart",
                    "schema": {
                        "version": 1,
                        "type": "bar_chart",
                        "title": "string (optional)",
                        "unit": "string (optional)",
                        "data": [{"label": "string", "value": "number"}],
                        "fallback": "string (recommended)",
                    },
                },
                "callout": {
                    "description": "Highlighted advisory, risk, or recommendation box",
                    "schema": {
                        "version": 1,
                        "type": "callout",
                        "title": "string (optional)",
                        "tone": "info|warning|danger|success",
                        "body": "string",
                        "fallback": "string (recommended)",
                    },
                },
            },
        },
        "research_boundaries": {
            "research_only": True,
            "no_code_execution_or_deployment": True,
            "blind_by_default": True,
        },
    }
