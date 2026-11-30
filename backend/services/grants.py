"""Dynamic context grants and revocation with cascade work-item cancellation (§7.3, §7.4, §4.6)."""

from __future__ import annotations

import json
from typing import Any

from backend.database import (
    new_id,
    read_connection,
    record_audit,
    utc_now_iso,
    write_transaction,
)
from backend.errors import forbidden, not_found, validation_error


def list_card_grants(card_id: str) -> list[dict[str, Any]]:
    with read_connection() as conn:
        rows = conn.execute(
            """
            SELECT g.*, a.name AS agent_name
            FROM context_grants g
            JOIN agents a ON a.id = g.agent_id
            WHERE g.card_id = ?
            ORDER BY g.granted_at DESC
            """,
            (card_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def batch_create_grants(
    card_id: str,
    agent_ids: list[str],
    reply_ids: list[str] | None = None,
    round_ids: list[str] | None = None,
    owner_note_ids: list[str] | None = None,
    include_card_revision: bool = True,
) -> dict[str, Any]:
    """Batch-grant historical replies, round replies, grantable owner notes, and card revision (§7.3).

    - Read-only grants can exist independently without creating research work items.
    - private_forever notes are STRICTLY rejected (§4.6).
    """
    unique_agents = list(dict.fromkeys([a.strip() for a in agent_ids if a and a.strip()]))
    if not unique_agents:
        raise validation_error("At least one target agent_id is required")

    target_replies = list(dict.fromkeys(reply_ids or []))
    target_rounds = list(dict.fromkeys(round_ids or []))
    target_notes = list(dict.fromkeys(owner_note_ids or []))

    now = utc_now_iso()
    created_grants: list[dict[str, Any]] = []

    with write_transaction() as conn:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise not_found("Card not found")

        for aid in unique_agents:
            ag = conn.execute("SELECT id FROM agents WHERE id = ?", (aid,)).fetchone()
            if ag is None:
                raise validation_error(f"Agent not found: {aid}")

        # Expand round_ids to their existing formal replies on this card (§7.3)
        for rnd_id in target_rounds:
            rnd = conn.execute(
                "SELECT id FROM rounds WHERE id = ? AND card_id = ?", (rnd_id, card_id)
            ).fetchone()
            if rnd is None:
                raise validation_error(f"Round not found on this card: {rnd_id}")
            for r in conn.execute(
                "SELECT id FROM replies WHERE round_id = ?", (rnd_id,)
            ).fetchall():
                if r["id"] not in target_replies:
                    target_replies.append(r["id"])

        # Validate replies
        for rid in target_replies:
            rep = conn.execute(
                "SELECT id FROM replies WHERE id = ? AND card_id = ?", (rid, card_id)
            ).fetchone()
            if rep is None:
                raise validation_error(f"Reply not found on this card: {rid}")

        # Validate notes — ABSOLUTE block on private_forever (§4.6)
        for nid in target_notes:
            note = conn.execute(
                "SELECT id, visibility FROM owner_notes WHERE id = ? AND card_id = ?",
                (nid, card_id),
            ).fetchone()
            if note is None:
                raise validation_error(f"Owner note not found on this card: {nid}")
            if note["visibility"] != "grantable":
                raise forbidden("private_forever owner notes cannot be granted")

        targets: list[tuple[str, str]] = []
        if include_card_revision and card["current_revision_id"]:
            targets.append(("card_revision", card["current_revision_id"]))
        for rid in target_replies:
            targets.append(("reply", rid))
        for nid in target_notes:
            targets.append(("owner_note", nid))

        if not targets:
            raise validation_error("Specify at least one reply, round, owner note, or card revision to grant")

        for aid in unique_agents:
            for ttype, tid in targets:
                existing = conn.execute(
                    """
                    SELECT id FROM context_grants
                    WHERE agent_id = ? AND target_type = ? AND target_id = ? AND revoked_at IS NULL
                    """,
                    (aid, ttype, tid),
                ).fetchone()
                if existing is not None:
                    continue
                gid = new_id("grt")
                conn.execute(
                    """
                    INSERT INTO context_grants (id, card_id, agent_id, target_type, target_id, round_id, granted_at)
                    VALUES (?, ?, ?, ?, ?, NULL, ?)
                    """,
                    (gid, card_id, aid, ttype, tid, now),
                )
                created_grants.append(
                    {
                        "id": gid,
                        "card_id": card_id,
                        "agent_id": aid,
                        "target_type": ttype,
                        "target_id": tid,
                        "granted_at": now,
                    }
                )

        record_audit(
            conn,
            "owner",
            "owner",
            "batch_grant_context",
            "card",
            card_id,
            {"agents": unique_agents, "created_count": len(created_grants)},
        )

    return {"created": created_grants, "created_count": len(created_grants)}


def revoke_grant(grant_id: str) -> dict[str, Any]:
    """Revoke a context grant and cancel dependent incomplete work items + hard-invalidate leases (§7.4)."""
    now = utc_now_iso()
    cancelled_wis: list[str] = []
    closed_rounds: list[str] = []

    with write_transaction() as conn:
        grant = conn.execute(
            "SELECT * FROM context_grants WHERE id = ?", (grant_id,)
        ).fetchone()
        if grant is None:
            raise not_found("Context grant not found")
        if grant["revoked_at"] is not None:
            return {
                "grant_id": grant_id,
                "revoked_at": grant["revoked_at"],
                "cancelled_work_item_ids": [],
                "closed_round_ids": [],
            }

        # Revoke this grant (and any duplicate active grants for same agent+target)
        conn.execute(
            """
            UPDATE context_grants
            SET revoked_at = ?
            WHERE agent_id = ? AND target_type = ? AND target_id = ? AND revoked_at IS NULL
            """,
            (now, grant["agent_id"], grant["target_type"], grant["target_id"]),
        )

        # Find active rounds on this card whose context snapshot depends on the revoked target
        active_rounds = conn.execute(
            "SELECT * FROM rounds WHERE card_id = ? AND status = 'active'",
            (grant["card_id"],),
        ).fetchall()

        for rnd in active_rounds:
            snapshot = json.loads(rnd["context_snapshot_json"] or "{}")
            depends = False
            if grant["target_type"] == "reply" and grant["target_id"] in snapshot.get("reply_ids", []):
                depends = True
            elif grant["target_type"] == "owner_note" and grant["target_id"] in snapshot.get("owner_note_ids", []):
                depends = True
            elif grant["target_type"] == "card_revision" and grant["target_id"] == rnd["card_revision_id"]:
                depends = True

            if not depends:
                continue

            # Cancel incomplete work items for this agent in the dependent round & hard-invalidate leases
            wis = conn.execute(
                """
                SELECT id FROM work_items
                WHERE round_id = ?
                  AND status IN ('available', 'claimed')
                  AND (assigned_agent_id = ? OR claimed_by_agent_id = ?)
                """,
                (rnd["id"], grant["agent_id"], grant["agent_id"]),
            ).fetchall()
            for w in wis:
                conn.execute(
                    """
                    UPDATE work_items
                    SET status = 'cancelled',
                        lease_id = NULL,
                        lease_expires_at = NULL,
                        cancelled_at = ?
                    WHERE id = ?
                    """,
                    (now, w["id"]),
                )
                cancelled_wis.append(w["id"])

            # §7.4: If all work items in this round are now completed or cancelled, close the round
            remaining = conn.execute(
                """
                SELECT COUNT(*) AS c FROM work_items
                WHERE round_id = ? AND status IN ('available', 'claimed')
                """,
                (rnd["id"],),
            ).fetchone()["c"]
            if remaining == 0:
                conn.execute(
                    """
                    UPDATE rounds
                    SET status = 'completed', end_reason = 'context_revoked', ended_at = ?
                    WHERE id = ? AND status = 'active'
                    """,
                    (now, rnd["id"]),
                )
                closed_rounds.append(rnd["id"])

        record_audit(
            conn,
            "owner",
            "owner",
            "revoke_context_grant",
            "context_grant",
            grant_id,
            {
                "agent_id": grant["agent_id"],
                "target_type": grant["target_type"],
                "target_id": grant["target_id"],
                "cancelled_work_items": cancelled_wis,
                "closed_rounds": closed_rounds,
            },
        )

    return {
        "grant_id": grant_id,
        "revoked_at": now,
        "cancelled_work_item_ids": cancelled_wis,
        "closed_round_ids": closed_rounds,
    }
