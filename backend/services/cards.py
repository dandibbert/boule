"""Card CRUD, revisions, owner notes (§4.6, §10.4), dynamic swimlanes (§5.3 + Errata E1), and Owner actions."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from backend.database import (
    new_id,
    read_connection,
    record_audit,
    utc_now,
    utc_now_iso,
    write_transaction,
)
from backend.errors import forbidden, not_found, validation_error
from backend.permissions import is_lease_active, is_lease_soft_expired
from backend.services.assets import bind_owner_assets_in_tx, extract_asset_ids_from_markdown
from backend.services.rounds import (
    cancel_active_round_in_tx,
    create_auto_round_in_tx,
    inspect_active_round_preemption,
    resolve_effective_auto_config,
)
from backend.services.settings_svc import get_setting_conn

VALID_CARD_TYPES = {"unclassified", "question", "requirement", "idea"}
VALID_PRIORITIES = {None, "low", "medium", "high", "critical"}


def compute_card_swimlane_and_badges(
    conn: sqlite3.Connection,
    card: sqlite3.Row,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Dynamically compute swimlane & Owner progress badges strictly per §5.3 + Errata E1.

    NEVER relies on background sync jobs; authoritative server UTC computation.
    """
    now = now or utc_now()
    card_id = card["id"]

    active_round = conn.execute(
        "SELECT * FROM rounds WHERE card_id = ? AND status = 'active' LIMIT 1",
        (card_id,),
    ).fetchone()

    total_formal_replies = int(
        conn.execute(
            "SELECT COUNT(*) AS c FROM replies WHERE card_id = ?", (card_id,)
        ).fetchone()["c"]
    )

    active_researchers: list[dict[str, Any]] = []
    active_lease_count = 0
    soft_expired_count = 0
    round_completed_wi = 0
    round_total_wi = 0
    earliest_lease_expires_at: str | None = None

    if active_round is not None:
        wis = conn.execute(
            """
            SELECT wi.*, a.name AS claimed_agent_name, aa.name AS assigned_agent_name
            FROM work_items wi
            LEFT JOIN agents a ON a.id = wi.claimed_by_agent_id
            LEFT JOIN agents aa ON aa.id = wi.assigned_agent_id
            WHERE wi.round_id = ?
            ORDER BY wi.created_at ASC
            """,
            (active_round["id"],),
        ).fetchall()
        for w in wis:
            if w["status"] != "cancelled":
                round_total_wi += 1
            if w["status"] == "completed":
                round_completed_wi += 1
            if is_lease_active(w, now):
                active_lease_count += 1
                active_researchers.append(
                    {
                        "agent_id": w["claimed_by_agent_id"],
                        "agent_name": w["claimed_agent_name"],
                        "work_item_id": w["id"],
                        "lease_expires_at": w["lease_expires_at"],
                    }
                )
                if earliest_lease_expires_at is None or (
                    w["lease_expires_at"] and w["lease_expires_at"] < earliest_lease_expires_at
                ):
                    earliest_lease_expires_at = w["lease_expires_at"]
            elif is_lease_soft_expired(w, now):
                soft_expired_count += 1

    # §5.3 + Errata E1 priority order:
    auto_research_paused_hint = False
    if card["archived"] == 1:
        swimlane = "archived"
    elif active_round is not None and active_round["is_auto"] == 0:
        swimlane = "reviewing"
    elif active_round is not None and active_round["is_auto"] == 1:
        if int(active_round["valid_reply_count"]) > 0:
            swimlane = "waiting_second_opinion"
        elif active_lease_count > 0:
            swimlane = "researching"
        else:
            swimlane = "pending"
    else:
        # E1 Replacement of §5.3 rules 6 & 7:
        # Must NOT judge completion merely by whether historical Rounds exist!
        if total_formal_replies == 0:
            swimlane = "pending"
            if card["auto_research_enabled"] == 0:
                auto_research_paused_hint = True
        else:
            swimlane = "resolved_pending_review"

    return {
        "swimlane": swimlane,
        "auto_research_paused_hint": auto_research_paused_hint,
        "total_reply_count": total_formal_replies,
        "active_round": (
            {
                "id": active_round["id"],
                "round_num": active_round["round_num"],
                "is_auto": bool(active_round["is_auto"]),
                "mode": active_round["mode"],
                "valid_reply_count": int(active_round["valid_reply_count"]),
                "effective_auto_review_limit": active_round["effective_auto_review_limit"],
                "effective_force_second_opinion": bool(active_round["effective_force_second_opinion"]),
                "completed_work_items": round_completed_wi,
                "total_work_items": round_total_wi,
            }
            if active_round
            else None
        ),
        "badges": {
            "active_researchers": active_researchers,
            "active_lease_count": active_lease_count,
            "soft_expired_count": soft_expired_count,
            "reply_count": total_formal_replies,
            "review_progress": (
                f"{round_completed_wi}/{round_total_wi}"
                if active_round and active_round["is_auto"] == 0
                else None
            ),
            "earliest_lease_expires_at": earliest_lease_expires_at,
        },
    }


def _serialize_card_summary(
    conn: sqlite3.Connection,
    card: sqlite3.Row,
    now: datetime | None = None,
) -> dict[str, Any]:
    rev = conn.execute(
        "SELECT id, version_num, content, created_at FROM card_revisions WHERE id = ?",
        (card["current_revision_id"],),
    ).fetchone()
    content = rev["content"] if rev else ""
    asset_count = int(
        conn.execute(
            "SELECT COUNT(*) AS c FROM asset_references WHERE entity_type = 'card_revision' AND entity_id = ?",
            (card["current_revision_id"],),
        ).fetchone()["c"]
        if card["current_revision_id"]
        else 0
    )
    computed = compute_card_swimlane_and_badges(conn, card, now)
    eligible_ids: list[str] = (
        json.loads(card["eligible_agent_ids_json"])
        if ("eligible_agent_ids_json" in card.keys() and card["eligible_agent_ids_json"])
        else []
    )
    return {
        "id": card["id"],
        "title": card["title"],
        "card_type": card["card_type"],
        "execution_mode": card["execution_mode"] if "execution_mode" in card.keys() else "research",
        "eligible_agent_ids": eligible_ids,
        "include_owner_context": bool(card["include_owner_context"]) if "include_owner_context" in card.keys() else False,
        "tags": json.loads(card["tags_json"] or "[]"),
        "priority": card["priority"],
        "auto_research_enabled": bool(card["auto_research_enabled"]),
        "auto_review_limit_override": card["auto_review_limit_override"],
        "force_second_opinion_override": (
            None
            if card["force_second_opinion_override"] is None
            else bool(card["force_second_opinion_override"])
        ),
        "adopted_reply_id": card["adopted_reply_id"],
        "archived": bool(card["archived"]),
        "archived_at": card["archived_at"],
        "current_revision_id": card["current_revision_id"],
        "current_version_num": rev["version_num"] if rev else 1,
        "content_preview": content[:260],
        "content_length": len(content),
        "attachment_count": asset_count,
        "created_at": card["created_at"],
        "updated_at": card["updated_at"],
        **computed,
    }


def create_card(
    content: str = "",
    title: str = "",
    card_type: str = "unclassified",
    execution_mode: str = "research",
    eligible_agent_ids: list[str] | None = None,
    include_owner_context: bool | None = None,
    tags: list[str] | None = None,
    priority: str | None = None,
    auto_research_enabled: bool = True,
    auto_review_limit_override: int | None = None,
    force_second_opinion_override: bool | None = None,
    attachments: list[str] | None = None,
) -> dict[str, Any]:
    """Create a card (§4.2: title/type/tags/priority optional; valid content OR attachment required)."""
    content_clean = content or ""
    explicit_attachments = list(dict.fromkeys(attachments or []))
    embedded_assets = extract_asset_ids_from_markdown(content_clean)
    if not content_clean.strip() and not explicit_attachments and not embedded_assets:
        raise validation_error("Card requires non-empty content or at least one attachment")

    clean_type = (card_type or "unclassified").strip().lower()
    if not clean_type or len(clean_type) > 40:
        raise validation_error(f"Invalid card_type: {card_type}")
    card_type = clean_type
    if execution_mode not in ("research", "task"):
        raise validation_error("execution_mode must be 'research' or 'task'")
    if priority not in VALID_PRIORITIES:
        raise validation_error(f"Invalid priority: {priority}")
    if auto_review_limit_override is not None:
        if (
            not isinstance(auto_review_limit_override, int)
            or isinstance(auto_review_limit_override, bool)
            or (auto_review_limit_override != -1 and auto_review_limit_override < 1)
        ):
            raise validation_error("auto_review_limit_override must be null, -1 (unlimited), or >= 1")

    norm_tags = [t.strip() for t in (tags or []) if t and t.strip()]
    norm_pool = list(dict.fromkeys([a.strip() for a in (eligible_agent_ids or []) if a and a.strip()]))
    pool_json = json.dumps(norm_pool, ensure_ascii=False) if norm_pool else None

    card_id = new_id("crd")
    rev_id = new_id("rev")
    now = utc_now_iso()

    with write_transaction() as conn:
        resolved_include_ctx = (
            bool(include_owner_context)
            if include_owner_context is not None
            else bool(get_setting_conn(conn, "default_include_owner_context"))
        )
        conn.execute(
            """
            INSERT INTO cards (
                id, title, current_revision_id, card_type, execution_mode, eligible_agent_ids_json,
                include_owner_context, tags_json, priority, auto_research_enabled, auto_review_limit_override,
                force_second_opinion_override, archived, created_at, updated_at
            )
            VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                card_id,
                (title or "").strip(),
                card_type,
                execution_mode,
                pool_json,
                1 if resolved_include_ctx else 0,
                json.dumps(norm_tags, ensure_ascii=False),
                priority,
                1 if auto_research_enabled else 0,
                auto_review_limit_override,
                None if force_second_opinion_override is None else (1 if force_second_opinion_override else 0),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO card_revisions (id, card_id, version_num, content, created_at)
            VALUES (?, ?, 1, ?, ?)
            """,
            (rev_id, card_id, content_clean, now),
        )
        conn.execute(
            "UPDATE cards SET current_revision_id = ? WHERE id = ?",
            (rev_id, card_id),
        )

        # Validate & bind assets in the same transaction (§11.4)
        bind_owner_assets_in_tx(conn, "card_revision", rev_id, content_clean, explicit_attachments)

        card_row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        # Validate auto config even if disabled, or when starting auto round
        if auto_research_enabled:
            create_auto_round_in_tx(conn, card_row)
        else:
            # Still validate override consistency if both overrides provided
            resolve_effective_auto_config(conn, card_row)

        record_audit(
            conn,
            "owner",
            "owner",
            "create_card",
            "card",
            card_id,
            {"auto_research_enabled": auto_research_enabled},
        )
        card_row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        return _serialize_card_summary(conn, card_row)


def list_cards(
    search: str | None = None,
    swimlane: str | None = None,
    tag: str | None = None,
    card_type: str | None = None,
    execution_mode: str | None = None,
    include_owner_context: bool | None = None,
    include_archived: bool = True,
) -> list[dict[str, Any]]:
    now = utc_now()
    with read_connection() as conn:
        query = "SELECT * FROM cards"
        params: list[Any] = []
        if not include_archived:
            query += " WHERE archived = 0"
        query += " ORDER BY updated_at DESC"
        rows = conn.execute(query, params).fetchall()

        results: list[dict[str, Any]] = []
        q_lower = (search or "").strip().lower()
        tag_filter = (tag or "").strip().lower()

        for row in rows:
            item = _serialize_card_summary(conn, row, now)
            if swimlane and item["swimlane"] != swimlane:
                continue
            if card_type and item["card_type"] != card_type:
                continue
            if execution_mode and item["execution_mode"] != execution_mode:
                continue
            if include_owner_context is not None and bool(item.get("include_owner_context")) != include_owner_context:
                continue
            if tag_filter and not any(t.lower() == tag_filter for t in item["tags"]):
                continue
            if q_lower:
                # Search title, current revision content, tags, and reply titles/content (Owner view)
                matched = (
                    q_lower in item["title"].lower()
                    or q_lower in item["content_preview"].lower()
                    or any(q_lower in t.lower() for t in item["tags"])
                )
                if not matched:
                    full_rev = conn.execute(
                        "SELECT content FROM card_revisions WHERE id = ?",
                        (row["current_revision_id"],),
                    ).fetchone()
                    if full_rev and q_lower in full_rev["content"].lower():
                        matched = True
                if not matched:
                    rep_hit = conn.execute(
                        "SELECT 1 FROM replies WHERE card_id = ? AND (LOWER(title) LIKE ? OR LOWER(content) LIKE ?) LIMIT 1",
                        (row["id"], f"%{q_lower}%", f"%{q_lower}%"),
                    ).fetchone()
                    if rep_hit:
                        matched = True
                if not matched:
                    continue
            results.append(item)
        return results


def _get_entity_attachments_for_owner(
    conn: sqlite3.Connection, entity_type: str, entity_id: str
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT ar.asset_id, ar.reference_kind, ar.source_entity_type, ar.source_entity_id,
               a.original_filename, a.mime_type, a.size_bytes, a.status, a.uploader_type, a.uploader_id
        FROM asset_references ar
        JOIN assets a ON a.id = ar.asset_id
        WHERE ar.entity_type = ? AND ar.entity_id = ? AND a.status != 'deleted'
        ORDER BY ar.created_at ASC
        """,
        (entity_type, entity_id),
    ).fetchall()
    return [
        {
            "asset_id": r["asset_id"],
            "filename": r["original_filename"],
            "mime_type": r["mime_type"],
            "size_bytes": r["size_bytes"],
            "reference_kind": r["reference_kind"],
            "source_entity_type": r["source_entity_type"],
            "source_entity_id": r["source_entity_id"],
            "url": f"/api/assets/{r['asset_id']}",
        }
        for r in rows
    ]


def get_card_detail(card_id: str) -> dict[str, Any]:
    """Full Owner detail view of a card (§16.2)."""
    now = utc_now()
    with read_connection() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")

        summary = _serialize_card_summary(conn, card, now)

        revisions = [
            {
                "id": r["id"],
                "version_num": r["version_num"],
                "content": r["content"],
                "created_at": r["created_at"],
                "attachments": _get_entity_attachments_for_owner(conn, "card_revision", r["id"]),
            }
            for r in conn.execute(
                "SELECT * FROM card_revisions WHERE card_id = ? ORDER BY version_num DESC",
                (card_id,),
            ).fetchall()
        ]

        notes = [
            {
                "id": n["id"],
                "note_group_id": n["note_group_id"],
                "version_num": n["version_num"],
                "visibility": n["visibility"],
                "title": n["title"],
                "content": n["content"],
                "is_latest": bool(n["is_latest"]),
                "created_at": n["created_at"],
                "attachments": _get_entity_attachments_for_owner(conn, "owner_note", n["id"]),
            }
            for n in conn.execute(
                "SELECT * FROM owner_notes WHERE card_id = ? ORDER BY created_at DESC",
                (card_id,),
            ).fetchall()
        ]

        rounds_out: list[dict[str, Any]] = []
        round_rows = conn.execute(
            "SELECT * FROM rounds WHERE card_id = ? ORDER BY round_num DESC",
            (card_id,),
        ).fetchall()
        for rnd in round_rows:
            wis = conn.execute(
                """
                SELECT wi.*, ca.name AS claimed_agent_name, aa.name AS assigned_agent_name
                FROM work_items wi
                LEFT JOIN agents ca ON ca.id = wi.claimed_by_agent_id
                LEFT JOIN agents aa ON aa.id = wi.assigned_agent_id
                WHERE wi.round_id = ?
                ORDER BY wi.created_at ASC
                """,
                (rnd["id"],),
            ).fetchall()
            wi_list = []
            for w in wis:
                logical_state = w["status"]
                if is_lease_soft_expired(w, now):
                    logical_state = "soft_expired"
                wi_list.append(
                    {
                        "id": w["id"],
                        "kind": w["kind"],
                        "assigned_agent_id": w["assigned_agent_id"],
                        "assigned_agent_name": w["assigned_agent_name"],
                        "status": w["status"],
                        "logical_state": logical_state,
                        "claimed_by_agent_id": w["claimed_by_agent_id"],
                        "claimed_agent_name": w["claimed_agent_name"],
                        "lease_expires_at": w["lease_expires_at"],
                        "created_at": w["created_at"],
                        "completed_at": w["completed_at"],
                        "cancelled_at": w["cancelled_at"],
                    }
                )
            rounds_out.append(
                {
                    "id": rnd["id"],
                    "round_num": rnd["round_num"],
                    "is_auto": bool(rnd["is_auto"]),
                    "mode": rnd["mode"],
                    "card_revision_id": rnd["card_revision_id"],
                    "instructions": rnd["instructions"],
                    "context_snapshot": json.loads(rnd["context_snapshot_json"] or "{}"),
                    "participants": json.loads(rnd["participants_json"] or "[]"),
                    "effective_auto_review_limit": rnd["effective_auto_review_limit"],
                    "effective_force_second_opinion": bool(rnd["effective_force_second_opinion"]),
                    "valid_reply_count": int(rnd["valid_reply_count"]),
                    "status": rnd["status"],
                    "end_reason": rnd["end_reason"],
                    "created_at": rnd["created_at"],
                    "ended_at": rnd["ended_at"],
                    "work_items": wi_list,
                }
            )

        replies_out = [
            {
                "id": r["id"],
                "work_item_id": r["work_item_id"],
                "round_id": r["round_id"],
                "round_num": r["round_num"],
                "round_mode": r["round_mode"],
                "card_id": r["card_id"],
                "agent_id": r["agent_id"],
                "agent_name": r["agent_name"],
                "title": r["title"],
                "content": r["content"],
                "kind": r["kind"],
                "confidence": r["confidence"],
                "uncertainties": json.loads(r["uncertainties_json"] or "[]"),
                "sources": json.loads(r["sources_json"] or "[]"),
                "suggested_card_title": r["suggested_card_title"],
                "suggested_card_type": r["suggested_card_type"],
                "suggested_tags": (
                    json.loads(r["suggested_tags_json"]) if r["suggested_tags_json"] else None
                ),
                "attachments": _get_entity_attachments_for_owner(conn, "reply", r["id"]),
                "created_at": r["created_at"],
            }
            for r in conn.execute(
                """
                SELECT r.*, a.name AS agent_name, rd.round_num, rd.mode AS round_mode
                FROM replies r
                JOIN agents a ON a.id = r.agent_id
                JOIN rounds rd ON rd.id = r.round_id
                WHERE r.card_id = ?
                ORDER BY r.created_at DESC
                """,
                (card_id,),
            ).fetchall()
        ]

        grants_out = [
            dict(g)
            for g in conn.execute(
                """
                SELECT g.*, a.name AS agent_name
                FROM context_grants g
                JOIN agents a ON a.id = g.agent_id
                WHERE g.card_id = ?
                ORDER BY g.granted_at DESC
                """,
                (card_id,),
            ).fetchall()
        ]

        preemption_info = inspect_active_round_preemption(conn, card_id)

        return {
            **summary,
            "current_content": revisions[0]["content"] if revisions else "",
            "revisions": revisions,
            "owner_notes": notes,
            "rounds": rounds_out,
            "replies": replies_out,
            "grants": grants_out,
            "preemption_info": preemption_info,
        }


def update_card(
    card_id: str,
    title: str | None = None,
    content: str | None = None,
    card_type: str | None = None,
    execution_mode: str | None = None,
    eligible_agent_ids: list[str] | None = None,
    include_owner_context: bool | None = None,
    tags: list[str] | None = None,
    priority: str | None = "__UNSET__",
    auto_review_limit_override: int | None = "__UNSET__",  # type: ignore[assignment]
    force_second_opinion_override: bool | None = "__UNSET__",  # type: ignore[assignment]
    attachments: list[str] | None = None,
) -> dict[str, Any]:
    """Update card metadata and/or create a new immutable card_revision (§10.4)."""
    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")

        new_title = card["title"] if title is None else title.strip()
        new_type = card["card_type"] if card_type is None else card_type.strip().lower()
        if not new_type or len(new_type) > 40:
            raise validation_error(f"Invalid card_type: {new_type}")
        new_exec_mode = card["execution_mode"] if execution_mode is None else execution_mode
        if new_exec_mode not in ("research", "task"):
            raise validation_error("execution_mode must be 'research' or 'task'")
        if eligible_agent_ids is None:
            new_pool_json = card["eligible_agent_ids_json"]
        else:
            cleaned_pool = list(dict.fromkeys([a.strip() for a in eligible_agent_ids if a and a.strip()]))
            new_pool_json = json.dumps(cleaned_pool, ensure_ascii=False) if cleaned_pool else None

        new_include_ctx = (
            card["include_owner_context"]
            if include_owner_context is None
            else (1 if include_owner_context else 0)
        )

        new_tags_json = (
            card["tags_json"]
            if tags is None
            else json.dumps([t.strip() for t in tags if t and t.strip()], ensure_ascii=False)
        )
        new_priority = card["priority"] if priority == "__UNSET__" else priority
        if new_priority not in VALID_PRIORITIES:
            raise validation_error(f"Invalid priority: {new_priority}")

        new_limit_ov = (
            card["auto_review_limit_override"]
            if auto_review_limit_override == "__UNSET__"
            else auto_review_limit_override
        )
        if new_limit_ov is not None:
            if (
                not isinstance(new_limit_ov, int)
                or isinstance(new_limit_ov, bool)
                or (new_limit_ov != -1 and new_limit_ov < 1)
            ):
                raise validation_error("auto_review_limit_override must be null, -1, or >= 1")

        new_force_ov = (
            card["force_second_opinion_override"]
            if force_second_opinion_override == "__UNSET__"
            else (None if force_second_opinion_override is None else (1 if force_second_opinion_override else 0))
        )

        new_rev_id = card["current_revision_id"]
        if content is not None:
            cur_rev = conn.execute(
                "SELECT version_num, content FROM card_revisions WHERE id = ?",
                (card["current_revision_id"],),
            ).fetchone()
            next_v = (int(cur_rev["version_num"]) + 1) if cur_rev else 1
            if not content.strip() and not (attachments or extract_asset_ids_from_markdown(content)):
                raise validation_error("Card content cannot be empty without attachments")
            new_rev_id = new_id("rev")
            conn.execute(
                """
                INSERT INTO card_revisions (id, card_id, version_num, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (new_rev_id, card_id, next_v, content, now),
            )
            bind_owner_assets_in_tx(conn, "card_revision", new_rev_id, content, attachments)

        conn.execute(
            """
            UPDATE cards
            SET title = ?, current_revision_id = ?, card_type = ?, execution_mode = ?,
                eligible_agent_ids_json = ?, include_owner_context = ?, tags_json = ?,
                priority = ?, auto_review_limit_override = ?, force_second_opinion_override = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                new_rev_id,
                new_type,
                new_exec_mode,
                new_pool_json,
                new_include_ctx,
                new_tags_json,
                new_priority,
                new_limit_ov,
                new_force_ov,
                now,
                card_id,
            ),
        )
        updated_card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        # Validate override combination against global defaults
        resolve_effective_auto_config(conn, updated_card)
        record_audit(conn, "owner", "owner", "update_card", "card", card_id, {"new_revision": new_rev_id != card["current_revision_id"]})
        return get_card_detail_conn(conn, card_id)


def get_card_detail_conn(conn: sqlite3.Connection, card_id: str) -> dict[str, Any]:
    card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
    if card is None:
        raise not_found("Card not found")
    return _serialize_card_summary(conn, card)


def adopt_reply(card_id: str, reply_id: str | None) -> dict[str, Any]:
    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT id FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")
        if reply_id is not None:
            rep = conn.execute(
                "SELECT id FROM replies WHERE id = ? AND card_id = ?", (reply_id, card_id)
            ).fetchone()
            if rep is None:
                raise not_found("Reply not found on this card")
        conn.execute(
            "UPDATE cards SET adopted_reply_id = ?, updated_at = ? WHERE id = ?",
            (reply_id, now, card_id),
        )
        record_audit(
            conn, "owner", "owner", "adopt_reply", "card", card_id, {"adopted_reply_id": reply_id}
        )
    return get_card_detail(card_id)


def apply_reply_suggestions(
    card_id: str,
    reply_id: str,
    apply_title: bool = True,
    apply_type: bool = True,
    apply_tags: bool = True,
) -> dict[str, Any]:
    """One-click Owner adoption of Agent's suggested card title/type/tags (§14.5, §16.3)."""
    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")
        rep = conn.execute(
            "SELECT * FROM replies WHERE id = ? AND card_id = ?", (reply_id, card_id)
        ).fetchone()
        if rep is None:
            raise not_found("Reply not found on this card")

        new_title = card["title"]
        new_type = card["card_type"]
        new_tags = json.loads(card["tags_json"] or "[]")

        if apply_title and rep["suggested_card_title"]:
            new_title = rep["suggested_card_title"]
        if apply_type and rep["suggested_card_type"]:
            new_type = rep["suggested_card_type"]
        if apply_tags and rep["suggested_tags_json"]:
            suggested = json.loads(rep["suggested_tags_json"])
            for t in suggested:
                if t and t not in new_tags:
                    new_tags.append(t)

        conn.execute(
            "UPDATE cards SET title = ?, card_type = ?, tags_json = ?, updated_at = ? WHERE id = ?",
            (new_title, new_type, json.dumps(new_tags, ensure_ascii=False), now, card_id),
        )
        record_audit(
            conn,
            "owner",
            "owner",
            "apply_reply_suggestions",
            "card",
            card_id,
            {"reply_id": reply_id},
        )
    return get_card_detail(card_id)


def archive_card(card_id: str, confirm_preemption: bool = False) -> dict[str, Any]:
    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")
        if card["archived"] == 1:
            return _serialize_card_summary(conn, card)

        cancel_active_round_in_tx(
            conn,
            card_id,
            reason="card_archived",
            confirm_preemption=confirm_preemption,
            only_if_auto=False,
        )
        conn.execute(
            "UPDATE cards SET archived = 1, archived_at = ?, updated_at = ? WHERE id = ?",
            (now, now, card_id),
        )
        record_audit(conn, "owner", "owner", "archive_card", "card", card_id, {})
        updated = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        return _serialize_card_summary(conn, updated)


def unarchive_card(card_id: str) -> dict[str, Any]:
    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")
        conn.execute(
            "UPDATE cards SET archived = 0, archived_at = NULL, updated_at = ? WHERE id = ?",
            (now, card_id),
        )
        record_audit(conn, "owner", "owner", "unarchive_card", "card", card_id, {})
        updated = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        return _serialize_card_summary(conn, updated)


def delete_card(card_id: str, confirm_preemption: bool = False) -> None:
    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")
        cancel_active_round_in_tx(
            conn,
            card_id,
            reason="card_deleted",
            confirm_preemption=confirm_preemption,
            only_if_auto=False,
        )
        # Clean dependent records safely respecting foreign keys
        conn.execute("DELETE FROM replies WHERE card_id = ?", (card_id,))
        conn.execute("DELETE FROM work_items WHERE card_id = ?", (card_id,))
        conn.execute("DELETE FROM context_grants WHERE card_id = ?", (card_id,))
        conn.execute("DELETE FROM rounds WHERE card_id = ?", (card_id,))
        conn.execute("DELETE FROM owner_notes WHERE card_id = ?", (card_id,))
        conn.execute("DELETE FROM card_revisions WHERE card_id = ?", (card_id,))
        conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        record_audit(conn, "owner", "owner", "delete_card", "card", card_id, {})


def create_owner_note(
    card_id: str,
    content: str,
    visibility: str = "private_forever",
    title: str = "",
    attachments: list[str] | None = None,
) -> dict[str, Any]:
    """Create a grantable or private_forever Owner note (§4.6)."""
    if visibility not in ("grantable", "private_forever"):
        raise validation_error("visibility must be 'grantable' or 'private_forever'")
    if not (content or "").strip() and not (attachments or []):
        raise validation_error("Note content or attachment is required")

    note_id = new_id("not")
    group_id = new_id("ngp")
    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT id FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")
        conn.execute(
            """
            INSERT INTO owner_notes (
                id, note_group_id, card_id, version_num, visibility, title, content, is_latest, created_at
            )
            VALUES (?, ?, ?, 1, ?, ?, ?, 1, ?)
            """,
            (note_id, group_id, card_id, visibility, title.strip(), content, now),
        )
        bind_owner_assets_in_tx(conn, "owner_note", note_id, content, attachments)
        conn.execute("UPDATE cards SET updated_at = ? WHERE id = ?", (now, card_id))
        record_audit(
            conn,
            "owner",
            "owner",
            "create_owner_note",
            "owner_note",
            note_id,
            {"card_id": card_id, "visibility": visibility},
        )
        return {
            "id": note_id,
            "note_group_id": group_id,
            "card_id": card_id,
            "version_num": 1,
            "visibility": visibility,
            "title": title.strip(),
            "content": content,
            "is_latest": True,
            "created_at": now,
        }


def update_owner_note(
    note_id: str,
    content: str,
    title: str | None = None,
    attachments: list[str] | None = None,
) -> dict[str, Any]:
    """Edit an Owner note: creates a new immutable version (§10.4) without changing visibility!

    Per §4.6: private_forever cannot be mutated into grantable; to share externally, create a new grantable note.
    """
    if not (content or "").strip() and not (attachments or []):
        raise validation_error("Note content or attachment is required")
    now = utc_now_iso()
    with write_transaction() as conn:
        old = conn.execute("SELECT * FROM owner_notes WHERE id = ?", (note_id,)).fetchone()
        if old is None:
            raise not_found("Owner note not found")

        max_v = int(
            conn.execute(
                "SELECT MAX(version_num) AS m FROM owner_notes WHERE note_group_id = ?",
                (old["note_group_id"],),
            ).fetchone()["m"]
        )
        conn.execute(
            "UPDATE owner_notes SET is_latest = 0 WHERE note_group_id = ?",
            (old["note_group_id"],),
        )
        new_note_id = new_id("not")
        new_title = old["title"] if title is None else title.strip()
        conn.execute(
            """
            INSERT INTO owner_notes (
                id, note_group_id, card_id, version_num, visibility, title, content, is_latest, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                new_note_id,
                old["note_group_id"],
                old["card_id"],
                max_v + 1,
                old["visibility"],  # Preserve visibility strictly (§4.6)
                new_title,
                content,
                now,
            ),
        )
        bind_owner_assets_in_tx(conn, "owner_note", new_note_id, content, attachments)
        conn.execute("UPDATE cards SET updated_at = ? WHERE id = ?", (now, old["card_id"]))
        record_audit(
            conn,
            "owner",
            "owner",
            "update_owner_note",
            "owner_note",
            new_note_id,
            {"note_group_id": old["note_group_id"], "version_num": max_v + 1},
        )
        return {
            "id": new_note_id,
            "note_group_id": old["note_group_id"],
            "card_id": old["card_id"],
            "version_num": max_v + 1,
            "visibility": old["visibility"],
            "title": new_title,
            "content": content,
            "is_latest": True,
            "created_at": now,
        }
