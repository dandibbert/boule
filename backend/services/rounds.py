"""Round lifecycle, Owner preemption (§8.6), manual review modes (§8.1–8.7), and auto-research controls (§6.6)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.database import (
    new_id,
    record_audit,
    utc_now,
    utc_now_iso,
    write_transaction,
)
from backend.errors import (
    forbidden,
    not_found,
    preemption_required,
    validation_error,
)
from backend.permissions import is_lease_active
from backend.services.settings_svc import get_setting_conn

VALID_MODES = {"blind_research", "competition", "review", "synthesis"}


def resolve_effective_auto_config(
    conn: sqlite3.Connection,
    card: sqlite3.Row,
) -> tuple[int | None, bool]:
    """Compute (effective_auto_review_limit, effective_force_second_opinion) for a new auto round."""
    global_limit = get_setting_conn(conn, "auto_review_limit")
    global_force = bool(get_setting_conn(conn, "force_second_opinion"))

    override_limit = card["auto_review_limit_override"]
    if override_limit is None:
        eff_limit: int | None = global_limit
    elif override_limit == -1:
        eff_limit = None  # Explicitly unlimited
    else:
        eff_limit = int(override_limit)

    override_force = card["force_second_opinion_override"]
    eff_force = global_force if override_force is None else bool(override_force)

    # §6.3 invariant: force_second_opinion cannot coexist with limit < 2
    if eff_force and eff_limit is not None and eff_limit < 2:
        raise validation_error(
            "force_second_opinion cannot be enabled when effective auto_review_limit is less than 2"
        )
    return eff_limit, eff_force


def inspect_active_round_preemption(
    conn: sqlite3.Connection,
    card_id: str,
) -> dict[str, Any] | None:
    """Return preemption details if card has an active round with incomplete work items."""
    now = utc_now()
    rnd = conn.execute(
        "SELECT * FROM rounds WHERE card_id = ? AND status = 'active'",
        (card_id,),
    ).fetchone()
    if rnd is None:
        return None
    incomplete = conn.execute(
        """
        SELECT wi.*, a.name AS claimed_agent_name
        FROM work_items wi
        LEFT JOIN agents a ON a.id = wi.claimed_by_agent_id
        WHERE wi.round_id = ? AND wi.status IN ('available', 'claimed')
        """,
        (rnd["id"],),
    ).fetchall()
    active_leases = [
        {
            "work_item_id": w["id"],
            "agent_id": w["claimed_by_agent_id"],
            "agent_name": w["claimed_agent_name"],
            "lease_expires_at": w["lease_expires_at"],
        }
        for w in incomplete
        if is_lease_active(w, now)
    ]
    return {
        "active_round_id": rnd["id"],
        "is_auto": bool(rnd["is_auto"]),
        "mode": rnd["mode"],
        "incomplete_work_item_count": len(incomplete),
        "active_lease_count": len(active_leases),
        "active_leases": active_leases,
    }


def cancel_active_round_in_tx(
    conn: sqlite3.Connection,
    card_id: str,
    reason: str,
    confirm_preemption: bool,
    only_if_auto: bool = False,
) -> bool:
    """Atomically cancel active round & hard-invalidate its incomplete work items (§8.6).

    Returns True if an active round was cancelled.
    """
    rnd = conn.execute(
        "SELECT * FROM rounds WHERE card_id = ? AND status = 'active'",
        (card_id,),
    ).fetchone()
    if rnd is None:
        return False
    if only_if_auto and rnd["is_auto"] != 1:
        # §8.6: Stopping auto research must NOT cancel an unrelated manual review round!
        return False

    info = inspect_active_round_preemption(conn, card_id)
    if info and info["incomplete_work_item_count"] > 0 and not confirm_preemption:
        raise preemption_required(
            "Active round has incomplete work items or active agent leases. Confirm preemption to proceed.",
            details=info,
        )

    now = utc_now_iso()
    # E2: Cancel incomplete work items & hard-invalidate leases
    conn.execute(
        """
        UPDATE work_items
        SET status = 'cancelled',
            lease_id = NULL,
            lease_expires_at = NULL,
            cancelled_at = ?
        WHERE round_id = ? AND status IN ('available', 'claimed')
        """,
        (now, rnd["id"]),
    )
    conn.execute(
        """
        UPDATE rounds
        SET status = 'cancelled', end_reason = ?, ended_at = ?
        WHERE id = ?
        """,
        (reason, now, rnd["id"]),
    )
    record_audit(
        conn,
        "owner",
        "owner",
        "cancel_round",
        "round",
        rnd["id"],
        {"card_id": card_id, "reason": reason},
    )
    return True


def _next_round_num(conn: sqlite3.Connection, card_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(round_num), 0) AS m FROM rounds WHERE card_id = ?",
        (card_id,),
    ).fetchone()
    return int(row["m"]) + 1


def create_auto_round_in_tx(
    conn: sqlite3.Connection,
    card: sqlite3.Row,
    instructions: str = "",
) -> dict[str, Any]:
    """Create an active automatic blind_research round + first free work item (§6.1)."""
    eff_limit, eff_force = resolve_effective_auto_config(conn, card)
    now = utc_now_iso()
    round_id = new_id("rnd")
    round_num = _next_round_num(conn, card["id"])
    rev_id = card["current_revision_id"]

    rev_assets = [
        r["asset_id"]
        for r in conn.execute(
            "SELECT asset_id FROM asset_references WHERE entity_type = 'card_revision' AND entity_id = ?",
            (rev_id,),
        ).fetchall()
    ]
    snapshot = {
        "card_revision_id": rev_id,
        "reply_ids": [],
        "owner_note_ids": [],
        "asset_ids": rev_assets,
    }
    conn.execute(
        """
        INSERT INTO rounds (
            id, card_id, round_num, is_auto, mode, card_revision_id,
            instructions, context_snapshot_json, participants_json,
            effective_auto_review_limit, effective_force_second_opinion,
            valid_reply_count, status, created_at
        )
        VALUES (?, ?, ?, 1, 'blind_research', ?, ?, ?, '[]', ?, ?, 0, 'active', ?)
        """,
        (
            round_id,
            card["id"],
            round_num,
            rev_id,
            instructions.strip(),
            json.dumps(snapshot, ensure_ascii=False),
            eff_limit,
            1 if eff_force else 0,
            now,
        ),
    )

    wi_id = new_id("wi")
    conn.execute(
        """
        INSERT INTO work_items (id, round_id, card_id, kind, assigned_agent_id, status, created_at)
        VALUES (?, ?, ?, 'free', NULL, 'available', ?)
        """,
        (wi_id, round_id, card["id"], now),
    )
    record_audit(
        conn,
        "owner",
        "owner",
        "create_auto_round",
        "round",
        round_id,
        {"card_id": card["id"], "work_item_id": wi_id},
    )
    return {"round_id": round_id, "work_item_id": wi_id}


def start_manual_round(
    card_id: str,
    mode: str,
    participant_agent_ids: list[str],
    shared_reply_ids: list[str] | None = None,
    shared_note_ids: list[str] | None = None,
    instructions: str = "",
    confirm_preemption: bool = False,
) -> dict[str, Any]:
    """Owner starts a manual review round (blind_research / competition / review / synthesis, §8.1–8.6)."""
    if mode not in VALID_MODES:
        raise validation_error(f"Invalid review mode: {mode}. Must be one of {sorted(VALID_MODES)}")
    unique_agents = list(dict.fromkeys([a.strip() for a in participant_agent_ids if a and a.strip()]))
    if not unique_agents:
        raise validation_error("At least one participant agent is required")

    reply_ids = list(dict.fromkeys(shared_reply_ids or []))
    note_ids = list(dict.fromkeys(shared_note_ids or []))

    # Blind research mode isolates other agents' replies by definition
    if mode == "blind_research" and reply_ids:
        raise validation_error("blind_research mode cannot attach other agents' historical replies")

    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")
        if card["archived"] == 1:
            raise validation_error("Cannot start a round on an archived card; unarchive first")

        # Validate participants exist and are enabled
        for aid in unique_agents:
            ag = conn.execute("SELECT id, enabled FROM agents WHERE id = ?", (aid,)).fetchone()
            if ag is None:
                raise validation_error(f"Participant agent not found: {aid}")
            if ag["enabled"] != 1:
                raise validation_error(f"Participant agent is disabled: {aid}")

        # Validate shared replies belong to this card
        for rid in reply_ids:
            rep = conn.execute(
                "SELECT id FROM replies WHERE id = ? AND card_id = ?", (rid, card_id)
            ).fetchone()
            if rep is None:
                raise validation_error(f"Shared reply not found on this card: {rid}")

        # Validate shared owner notes belong to this card AND are strictly grantable (§4.6!)
        for nid in note_ids:
            note = conn.execute(
                "SELECT id, visibility FROM owner_notes WHERE id = ? AND card_id = ?",
                (nid, card_id),
            ).fetchone()
            if note is None:
                raise validation_error(f"Shared owner note not found on this card: {nid}")
            if note["visibility"] != "grantable":
                raise forbidden("private_forever owner notes can NEVER be granted to agents")

        # §8.6: Preempt existing active round atomically (no two active rounds may coexist)
        cancel_active_round_in_tx(
            conn,
            card_id,
            reason="preempted_by_manual_round",
            confirm_preemption=confirm_preemption,
            only_if_auto=False,
        )

        round_id = new_id("rnd")
        round_num = _next_round_num(conn, card_id)
        rev_id = card["current_revision_id"]

        # Collect asset IDs referenced by snapshot entities
        asset_ids: list[str] = []
        for etype, eid in (
            [("card_revision", rev_id)]
            + [("reply", rid) for rid in reply_ids]
            + [("owner_note", nid) for nid in note_ids]
        ):
            for row in conn.execute(
                "SELECT asset_id FROM asset_references WHERE entity_type = ? AND entity_id = ?",
                (etype, eid),
            ).fetchall():
                if row["asset_id"] not in asset_ids:
                    asset_ids.append(row["asset_id"])

        snapshot = {
            "card_revision_id": rev_id,
            "reply_ids": reply_ids,
            "owner_note_ids": note_ids,
            "asset_ids": asset_ids,
        }

        conn.execute(
            """
            INSERT INTO rounds (
                id, card_id, round_num, is_auto, mode, card_revision_id,
                instructions, context_snapshot_json, participants_json,
                effective_auto_review_limit, effective_force_second_opinion,
                valid_reply_count, status, created_at
            )
            VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, NULL, 0, 0, 'active', ?)
            """,
            (
                round_id,
                card_id,
                round_num,
                mode,
                rev_id,
                instructions.strip(),
                json.dumps(snapshot, ensure_ascii=False),
                json.dumps(unique_agents, ensure_ascii=False),
                now,
            ),
        )

        # Grant live context permissions for this round's shared context to each participant
        for aid in unique_agents:
            for ttype, tid in (
                [("card_revision", rev_id)]
                + [("reply", rid) for rid in reply_ids]
                + [("owner_note", nid) for nid in note_ids]
            ):
                existing = conn.execute(
                    """
                    SELECT id FROM context_grants
                    WHERE agent_id = ? AND target_type = ? AND target_id = ? AND revoked_at IS NULL
                    """,
                    (aid, ttype, tid),
                ).fetchone()
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO context_grants (id, card_id, agent_id, target_type, target_id, round_id, granted_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (new_id("grt"), card_id, aid, ttype, tid, round_id, now),
                    )

        # Create an independent assigned work item per participant (§8.2)
        work_item_ids: list[str] = []
        for aid in unique_agents:
            wi_id = new_id("wi")
            conn.execute(
                """
                INSERT INTO work_items (id, round_id, card_id, kind, assigned_agent_id, status, created_at)
                VALUES (?, ?, ?, 'assigned', ?, 'available', ?)
                """,
                (wi_id, round_id, card_id, aid, now),
            )
            work_item_ids.append(wi_id)

        conn.execute("UPDATE cards SET updated_at = ? WHERE id = ?", (now, card_id))
        record_audit(
            conn,
            "owner",
            "owner",
            "start_manual_round",
            "round",
            round_id,
            {
                "card_id": card_id,
                "mode": mode,
                "participants": unique_agents,
                "shared_replies": len(reply_ids),
                "shared_notes": len(note_ids),
            },
        )
        return {
            "round_id": round_id,
            "round_num": round_num,
            "mode": mode,
            "work_item_ids": work_item_ids,
        }


def reopen_auto_research(
    card_id: str,
    instructions: str = "",
    confirm_preemption: bool = False,
) -> dict[str, Any]:
    """Re-enable auto research and start a new auto blind_research round (§6.6, §8.6)."""
    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")
        if card["archived"] == 1:
            raise validation_error("Cannot reopen research on an archived card")

        cancel_active_round_in_tx(
            conn,
            card_id,
            reason="preempted_by_reopen_auto",
            confirm_preemption=confirm_preemption,
            only_if_auto=False,
        )
        conn.execute(
            "UPDATE cards SET auto_research_enabled = 1, updated_at = ? WHERE id = ?",
            (now, card_id),
        )
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        res = create_auto_round_in_tx(conn, card, instructions=instructions)
        return res


def stop_auto_research(card_id: str, confirm_preemption: bool = False) -> dict[str, Any]:
    """Stop automatic research on a card without affecting manual review rounds (§6.6, §8.6)."""
    now = utc_now_iso()
    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")

        cancelled = cancel_active_round_in_tx(
            conn,
            card_id,
            reason="auto_research_stopped",
            confirm_preemption=confirm_preemption,
            only_if_auto=True,
        )
        conn.execute(
            "UPDATE cards SET auto_research_enabled = 0, updated_at = ? WHERE id = ?",
            (now, card_id),
        )
        record_audit(
            conn,
            "owner",
            "owner",
            "stop_auto_research",
            "card",
            card_id,
            {"cancelled_auto_round": cancelled},
        )
        return {"card_id": card_id, "auto_research_enabled": False, "cancelled_auto_round": cancelled}


def update_active_round_limit(
    card_id: str,
    new_limit: int | None,
    confirm_preemption: bool = False,
) -> dict[str, Any]:
    """Explicitly update an active auto round's effective limit (§6.6).

    - Lowering limit: keeps existing replies; if valid_reply_count >= new_limit, closes round and cancels incomplete work items.
    - Raising limit: updates active round (does NOT auto-reopen closed rounds).
    """
    if new_limit is not None and (not isinstance(new_limit, int) or isinstance(new_limit, bool) or new_limit < 1):
        raise validation_error("new_limit must be a positive integer or null")

    now = utc_now_iso()
    with write_transaction() as conn:
        rnd = conn.execute(
            "SELECT * FROM rounds WHERE card_id = ? AND status = 'active' AND is_auto = 1",
            (card_id,),
        ).fetchone()
        if rnd is None:
            raise not_found("No active automatic research round on this card")

        if rnd["effective_force_second_opinion"] == 1 and new_limit is not None and new_limit < 2:
            raise validation_error(
                "Cannot lower limit below 2 while force_second_opinion is active on this round"
            )

        closed = False
        if new_limit is not None and rnd["valid_reply_count"] >= new_limit:
            info = inspect_active_round_preemption(conn, card_id)
            if info and info["active_lease_count"] > 0 and not confirm_preemption:
                raise preemption_required(
                    "Lowering limit will close the active round and cancel active agent leases.",
                    details=info,
                )
            conn.execute(
                """
                UPDATE work_items
                SET status = 'cancelled', lease_id = NULL, lease_expires_at = NULL, cancelled_at = ?
                WHERE round_id = ? AND status IN ('available', 'claimed')
                """,
                (now, rnd["id"]),
            )
            conn.execute(
                """
                UPDATE rounds
                SET effective_auto_review_limit = ?, status = 'completed',
                    end_reason = 'limit_lowered_reached', ended_at = ?
                WHERE id = ?
                """,
                (new_limit, now, rnd["id"]),
            )
            closed = True
        else:
            conn.execute(
                "UPDATE rounds SET effective_auto_review_limit = ? WHERE id = ?",
                (new_limit, rnd["id"]),
            )
        record_audit(
            conn,
            "owner",
            "owner",
            "update_active_round_limit",
            "round",
            rnd["id"],
            {"new_limit": new_limit, "closed": closed},
        )
        return {"round_id": rnd["id"], "effective_auto_review_limit": new_limit, "closed": closed}


def close_round_early(round_id: str, confirm_preemption: bool = False) -> dict[str, Any]:
    """Owner closes an active round early (§8.7)."""
    now = utc_now_iso()
    with write_transaction() as conn:
        rnd = conn.execute("SELECT * FROM rounds WHERE id = ?", (round_id,)).fetchone()
        if rnd is None:
            raise not_found("Round not found")
        if rnd["status"] != "active":
            raise validation_error("Round is not active")

        cancel_active_round_in_tx(
            conn,
            rnd["card_id"],
            reason="closed_early_by_owner",
            confirm_preemption=confirm_preemption,
            only_if_auto=False,
        )
        conn.execute("UPDATE cards SET updated_at = ? WHERE id = ?", (now, rnd["card_id"]))
        return {"round_id": round_id, "status": "cancelled"}


def append_work_item_to_round(round_id: str, agent_id: str) -> dict[str, Any]:
    """Owner appends an assigned work item to an active manual round (§8.7)."""
    now = utc_now_iso()
    with write_transaction() as conn:
        rnd = conn.execute("SELECT * FROM rounds WHERE id = ?", (round_id,)).fetchone()
        if rnd is None:
            raise not_found("Round not found")
        if rnd["status"] != "active":
            raise validation_error("Cannot add work items to a closed round")
        if rnd["is_auto"] == 1:
            raise validation_error("Cannot append assigned work items to an automatic round; start a manual round instead")

        ag = conn.execute("SELECT id, enabled FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if ag is None or ag["enabled"] != 1:
            raise validation_error("Agent not found or disabled")

        # Grant the round's snapshot context to the newly added participant
        snapshot = json.loads(rnd["context_snapshot_json"] or "{}")
        for ttype, tid in (
            [("card_revision", rnd["card_revision_id"])]
            + [("reply", rid) for rid in snapshot.get("reply_ids", [])]
            + [("owner_note", nid) for nid in snapshot.get("owner_note_ids", [])]
        ):
            existing = conn.execute(
                """
                SELECT id FROM context_grants
                WHERE agent_id = ? AND target_type = ? AND target_id = ? AND revoked_at IS NULL
                """,
                (agent_id, ttype, tid),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO context_grants (id, card_id, agent_id, target_type, target_id, round_id, granted_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (new_id("grt"), rnd["card_id"], agent_id, ttype, tid, round_id, now),
                )

        participants = json.loads(rnd["participants_json"] or "[]")
        if agent_id not in participants:
            participants.append(agent_id)
            conn.execute(
                "UPDATE rounds SET participants_json = ? WHERE id = ?",
                (json.dumps(participants, ensure_ascii=False), round_id),
            )

        wi_id = new_id("wi")
        conn.execute(
            """
            INSERT INTO work_items (id, round_id, card_id, kind, assigned_agent_id, status, created_at)
            VALUES (?, ?, ?, 'assigned', ?, 'available', ?)
            """,
            (wi_id, round_id, rnd["card_id"], agent_id, now),
        )
        record_audit(
            conn,
            "owner",
            "owner",
            "append_work_item",
            "work_item",
            wi_id,
            {"round_id": round_id, "agent_id": agent_id},
        )
        return {"work_item_id": wi_id, "round_id": round_id, "assigned_agent_id": agent_id}


def owner_force_release_work_item(work_item_id: str) -> dict[str, Any]:
    """Owner forcibly releases a claimed work item — HARD invalidation per E2!"""
    with write_transaction() as conn:
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
        if wi is None:
            raise not_found("Work item not found")
        if wi["status"] != "claimed":
            raise validation_error("Only claimed work items can be force-released")

        # E2: Hard invalidation — clear status, lease_id, lease_expires_at, claimed_by_agent_id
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
            "owner",
            "owner",
            "owner_force_release",
            "work_item",
            work_item_id,
            {"previous_claimer": wi["claimed_by_agent_id"]},
        )
        return {"work_item_id": work_item_id, "status": "available"}


def owner_cancel_work_item(work_item_id: str) -> dict[str, Any]:
    """Owner cancels a work item (hard-invalidating lease) and closes round if no open items remain."""
    now = utc_now_iso()
    with write_transaction() as conn:
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
        if wi is None:
            raise not_found("Work item not found")
        if wi["status"] not in ("available", "claimed"):
            raise validation_error("Work item is already completed or cancelled")

        # E2: Cancel work item & invalidate lease
        conn.execute(
            """
            UPDATE work_items
            SET status = 'cancelled',
                lease_id = NULL,
                lease_expires_at = NULL,
                cancelled_at = ?
            WHERE id = ?
            """,
            (now, work_item_id),
        )

        # If all work items in this round are completed or cancelled, close the round (§8.7)
        remaining = conn.execute(
            """
            SELECT COUNT(*) AS c FROM work_items
            WHERE round_id = ? AND status IN ('available', 'claimed')
            """,
            (wi["round_id"],),
        ).fetchone()["c"]
        round_closed = False
        if remaining == 0:
            conn.execute(
                """
                UPDATE rounds
                SET status = 'completed', end_reason = 'all_work_items_finished', ended_at = ?
                WHERE id = ? AND status = 'active'
                """,
                (now, wi["round_id"]),
            )
            round_closed = True

        record_audit(
            conn,
            "owner",
            "owner",
            "owner_cancel_work_item",
            "work_item",
            work_item_id,
            {"round_closed": round_closed},
        )
        return {"work_item_id": work_item_id, "status": "cancelled", "round_closed": round_closed}
