"""Unified permission & blind-review isolation layer (§7, Errata E2 & E3).

Shared by REST API, MCP tools, Web UI, asset download, and search.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from backend.database import parse_iso, utc_now


def is_lease_active(wi: sqlite3.Row | dict[str, Any], now: datetime | None = None) -> bool:
    """True when work item is claimed and its lease has NOT expired."""
    now = now or utc_now()
    if wi["status"] != "claimed" or not wi["lease_id"] or not wi["lease_expires_at"]:
        return False
    exp = parse_iso(wi["lease_expires_at"])
    return exp is not None and exp > now


def is_lease_soft_expired(wi: sqlite3.Row | dict[str, Any], now: datetime | None = None) -> bool:
    """True when work item is physically 'claimed' but lease_expires_at <= now (E2 soft expiry)."""
    now = now or utc_now()
    if wi["status"] != "claimed" or not wi["lease_id"] or not wi["lease_expires_at"]:
        return False
    exp = parse_iso(wi["lease_expires_at"])
    return exp is not None and exp <= now


def agent_already_submitted_in_round(
    conn: sqlite3.Connection, round_id: str, agent_id: str
) -> bool:
    row = conn.execute(
        "SELECT 1 FROM replies WHERE round_id = ? AND agent_id = ? LIMIT 1",
        (round_id, agent_id),
    ).fetchone()
    return row is not None


def resolve_card_policy_directives(
    conn: sqlite3.Connection,
    card: sqlite3.Row | dict[str, Any],
) -> tuple[set[str], set[str], list[dict[str, Any]]]:
    """Match card tags against configured policy_tags in settings.

    Returns (required_agent_tags, excluded_agent_tags, matched_policy_entries).
    """
    raw_tags = json.loads(card["tags_json"] or "[]")
    tag_set = {str(t).strip().lower() for t in raw_tags if str(t).strip()}
    if not tag_set:
        return set(), set(), []

    row = conn.execute("SELECT value_json FROM settings WHERE key = 'policy_tags'").fetchone()
    if row is None:
        return set(), set(), []
    configured = json.loads(row["value_json"] or "[]")
    required_tags: set[str] = set()
    excluded_tags: set[str] = set()
    matched: list[dict[str, Any]] = []
    for entry in configured:
        tkey = str(entry.get("tag") or "").strip().lower()
        if tkey and tkey in tag_set:
            req_list = [str(t).strip().lower() for t in (entry.get("require_agent_tags") or []) if str(t).strip()]
            excl_list = list(
                dict.fromkeys(
                    [str(t).strip().lower() for t in (entry.get("exclude_agent_tags") or []) if str(t).strip()]
                    + [str(e).strip().lower() for e in (entry.get("exclude_envs") or []) if str(e).strip()]
                )
            )
            required_tags.update(req_list)
            excluded_tags.update(excl_list)
            matched.append(
                {
                    "tag": tkey,
                    "label": entry.get("label") or tkey,
                    "directive": entry.get("directive") or "",
                    "require_agent_tags": req_list,
                    "exclude_agent_tags": excl_list,
                    "exclude_envs": [e for e in excl_list if e in ("local", "cloud")],
                }
            )
    return required_tags, excluded_tags, matched


def get_agent_effective_tags(conn: sqlite3.Connection, agent_id: str) -> set[str]:
    """Return the unified lowercase tag set for an Agent: agent_tags ∪ {runtime_env} ∪ specialties."""
    ag_row = conn.execute(
        "SELECT runtime_env, agent_tags_json, specialties_json FROM agents WHERE id = ?",
        (agent_id,),
    ).fetchone()
    if ag_row is None:
        return set()
    tags: set[str] = set()
    raw_atags = json.loads(ag_row["agent_tags_json"] or "[]") if "agent_tags_json" in ag_row.keys() else []
    for t in raw_atags:
        s = str(t).strip().lower()
        if s:
            tags.add(s)
    # Include runtime_env fallback only if agent_tags_json is empty (legacy row before explicit edits)
    if not tags and "runtime_env" in ag_row.keys() and ag_row["runtime_env"]:
        tags.add(str(ag_row["runtime_env"]).strip().lower())
    raw_specs = json.loads(ag_row["specialties_json"] or "[]") if "specialties_json" in ag_row.keys() else []
    for sp in raw_specs:
        s = str(sp).strip().lower()
        if s:
            tags.add(s)
    return tags


def check_work_item_claimability(
    conn: sqlite3.Connection,
    wi: sqlite3.Row,
    rnd: sqlite3.Row,
    card: sqlite3.Row,
    agent_id: str,
    now: datetime | None = None,
) -> tuple[bool, str | None]:
    """Check whether agent_id may discover/claim this work item right now.

    Returns (allowed, reason_code).
    """
    now = now or utc_now()
    if card["archived"] == 1:
        return False, "NOT_FOUND"
    if rnd["status"] != "active":
        return False, "NOT_FOUND"
    if wi["status"] in ("completed", "cancelled"):
        return False, "WORK_ITEM_UNAVAILABLE"

    if wi["kind"] == "assigned":
        if wi["assigned_agent_id"] != agent_id:
            return False, "NOT_FOUND"
    else:
        # Free work item (auto research or directed free-claim pool)
        if card["auto_research_enabled"] != 1:
            return False, "NOT_FOUND"
        eff_limit = rnd["effective_auto_review_limit"]
        if eff_limit is not None and rnd["valid_reply_count"] >= eff_limit:
            return False, "NOT_FOUND"
        # Directed candidate pool: if Owner specified eligible_agent_ids, restrict discovery/claim
        raw_pool = card["eligible_agent_ids_json"] if "eligible_agent_ids_json" in card.keys() else None
        if raw_pool:
            pool_ids = json.loads(raw_pool)
            if pool_ids and agent_id not in pool_ids:
                return False, "NOT_FOUND"
        # Unified Policy Tag routing rules: require_agent_tags (all required) & exclude_agent_tags (none allowed)
        required_tags, excluded_tags, _ = resolve_card_policy_directives(conn, card)
        if required_tags or excluded_tags:
            ag_tags = get_agent_effective_tags(conn, agent_id)
            if required_tags and not required_tags.issubset(ag_tags):
                return False, "NOT_FOUND"
            if excluded_tags and (ag_tags & excluded_tags):
                return False, "NOT_FOUND"
        if agent_already_submitted_in_round(conn, rnd["id"], agent_id):
            return False, "ALREADY_SUBMITTED"

    if wi["status"] == "available":
        return True, None
    if wi["status"] == "claimed":
        if is_lease_soft_expired(wi, now):
            return True, None
        return False, "WORK_ITEM_UNAVAILABLE"
    return False, "WORK_ITEM_UNAVAILABLE"


def can_agent_discover_work_item(
    conn: sqlite3.Connection,
    wi: sqlite3.Row,
    rnd: sqlite3.Row,
    card: sqlite3.Row,
    agent_id: str,
    now: datetime | None = None,
) -> bool:
    """Discoverability (§7.1): true if claimable right now (including soft-expired items)."""
    ok, _ = check_work_item_claimability(conn, wi, rnd, card, agent_id, now)
    return ok


def can_agent_read_work_item(
    conn: sqlite3.Connection,
    wi: sqlite3.Row,
    rnd: sqlite3.Row,
    card: sqlite3.Row,
    agent_id: str,
    now: datetime | None = None,
) -> bool:
    """Readability for get_task (§14.3):
    - Currently discoverable/claimable (preview before claim), OR
    - Currently claimed by this agent (active or soft-expired, while status == 'claimed'), OR
    - Completed by this agent (own reply).
    """
    now = now or utc_now()
    if wi["status"] == "claimed" and wi["claimed_by_agent_id"] == agent_id and rnd["status"] == "active":
        return True
    if wi["status"] == "completed":
        own = conn.execute(
            "SELECT 1 FROM replies WHERE work_item_id = ? AND agent_id = ? LIMIT 1",
            (wi["id"], agent_id),
        ).fetchone()
        if own is not None:
            return True
    ok, _ = check_work_item_claimability(conn, wi, rnd, card, agent_id, now)
    return ok


def has_active_grant(
    conn: sqlite3.Connection,
    agent_id: str,
    target_type: str,
    target_id: str,
) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM context_grants
        WHERE agent_id = ? AND target_type = ? AND target_id = ? AND revoked_at IS NULL
        LIMIT 1
        """,
        (agent_id, target_type, target_id),
    ).fetchone()
    return row is not None


def can_agent_read_reply(
    conn: sqlite3.Connection,
    agent_id: str,
    reply_id: str,
) -> bool:
    """Agent can read a reply iff they authored it OR hold a live active grant (§7.2, §7.4)."""
    row = conn.execute(
        "SELECT id, agent_id FROM replies WHERE id = ?",
        (reply_id,),
    ).fetchone()
    if row is None:
        return False
    if row["agent_id"] == agent_id:
        return True
    return has_active_grant(conn, agent_id, "reply", reply_id)


def can_agent_read_owner_note(
    conn: sqlite3.Connection,
    agent_id: str,
    note_id: str,
) -> bool:
    """Private forever notes are NEVER readable by agents (§4.6). Grantable notes require live grant."""
    row = conn.execute(
        "SELECT id, visibility FROM owner_notes WHERE id = ?",
        (note_id,),
    ).fetchone()
    if row is None or row["visibility"] != "grantable":
        return False
    return has_active_grant(conn, agent_id, "owner_note", note_id)


def can_agent_read_card_revision(
    conn: sqlite3.Connection,
    agent_id: str,
    revision_id: str,
    now: datetime | None = None,
) -> bool:
    """Agent can read a card revision if:
    1. Live context grant exists for this card_revision, OR
    2. Agent authored a reply in a round referencing this card_revision, OR
    3. Agent can currently read an active work item in a round referencing this card_revision.
    """
    now = now or utc_now()
    if has_active_grant(conn, agent_id, "card_revision", revision_id):
        return True

    own_reply = conn.execute(
        """
        SELECT 1
        FROM replies r
        JOIN rounds rd ON rd.id = r.round_id
        WHERE rd.card_revision_id = ? AND r.agent_id = ?
        LIMIT 1
        """,
        (revision_id, agent_id),
    ).fetchone()
    if own_reply is not None:
        return True

    active_wis = conn.execute(
        """
        SELECT wi.*
        FROM work_items wi
        JOIN rounds rd ON rd.id = wi.round_id
        WHERE rd.card_revision_id = ? AND rd.status = 'active'
          AND wi.status IN ('available', 'claimed')
        """,
        (revision_id,),
    ).fetchall()
    for wi in active_wis:
        rnd = conn.execute("SELECT * FROM rounds WHERE id = ?", (wi["round_id"],)).fetchone()
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (wi["card_id"],)).fetchone()
        if rnd and card and can_agent_read_work_item(conn, wi, rnd, card, agent_id, now):
            return True

    return False


def can_agent_read_entity(
    conn: sqlite3.Connection,
    agent_id: str,
    entity_type: str,
    entity_id: str,
    now: datetime | None = None,
) -> bool:
    if entity_type == "reply":
        return can_agent_read_reply(conn, agent_id, entity_id)
    if entity_type == "owner_note":
        return can_agent_read_owner_note(conn, agent_id, entity_id)
    if entity_type == "card_revision":
        return can_agent_read_card_revision(conn, agent_id, entity_id, now)
    return False


def can_agent_read_asset(
    conn: sqlite3.Connection,
    agent_id: str,
    asset_id: str,
    now: datetime | None = None,
) -> bool:
    """Unified asset readability check enforcing §11.6 and Errata E3 source provenance."""
    now = now or utc_now()
    asset = conn.execute(
        "SELECT * FROM assets WHERE id = ? AND status != 'deleted'",
        (asset_id,),
    ).fetchone()
    if asset is None:
        return False

    if asset["status"] == "temp":
        if asset["uploader_type"] != "agent" or asset["uploader_id"] != agent_id:
            return False
        exp = parse_iso(asset["expires_at"])
        return exp is not None and exp > now

    # Persistent asset: check all asset_references
    refs = conn.execute(
        "SELECT * FROM asset_references WHERE asset_id = ?",
        (asset_id,),
    ).fetchall()
    for ref in refs:
        if ref["reference_kind"] == "direct":
            if can_agent_read_entity(conn, agent_id, ref["entity_type"], ref["entity_id"], now):
                return True
        elif ref["reference_kind"] == "reused":
            # E3: Recipient must have live read permission to BOTH the referencing entity
            # AND the original source content. Reused references can NEVER bypass source restrictions!
            if not ref["source_entity_type"] or not ref["source_entity_id"]:
                continue
            if can_agent_read_entity(conn, agent_id, ref["entity_type"], ref["entity_id"], now) and (
                can_agent_read_entity(
                    conn, agent_id, ref["source_entity_type"], ref["source_entity_id"], now
                )
            ):
                return True
    return False


def resolve_authorized_context_for_round(
    conn: sqlite3.Connection,
    rnd: sqlite3.Row,
    agent_id: str,
) -> dict[str, Any]:
    """Filter a round's context snapshot through LIVE permissions (§7.4).

    Never leaks unauthorized replies, never leaks private_forever notes,
    and annotates reused attachments with live E3 accessibility!
    """
    snapshot = json.loads(rnd["context_snapshot_json"] or "{}")
    reply_ids: list[str] = snapshot.get("reply_ids", [])
    note_ids: list[str] = snapshot.get("owner_note_ids", [])

    authorized_replies: list[dict[str, Any]] = []
    for rid in reply_ids:
        if not can_agent_read_reply(conn, agent_id, rid):
            continue
        r = conn.execute(
            """
            SELECT r.*, a.name AS agent_name
            FROM replies r
            JOIN agents a ON a.id = r.agent_id
            WHERE r.id = ?
            """,
            (rid,),
        ).fetchone()
        if r:
            authorized_replies.append(format_reply_for_agent(conn, r, agent_id))

    authorized_notes: list[dict[str, Any]] = []
    for nid in note_ids:
        if not can_agent_read_owner_note(conn, agent_id, nid):
            continue
        n = conn.execute("SELECT * FROM owner_notes WHERE id = ?", (nid,)).fetchone()
        if n:
            authorized_notes.append(
                {
                    "id": n["id"],
                    "note_group_id": n["note_group_id"],
                    "version_num": n["version_num"],
                    "title": n["title"],
                    "content": n["content"],
                    "created_at": n["created_at"],
                    "attachments": get_entity_attachments_for_agent(conn, "owner_note", n["id"], agent_id),
                }
            )

    return {
        "replies": authorized_replies,
        "owner_notes": authorized_notes,
    }


def get_entity_attachments_for_agent(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: str,
    agent_id: str,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return attachment descriptors for an entity, marking E3-inaccessible reused assets clearly."""
    now = now or utc_now()
    rows = conn.execute(
        """
        SELECT ar.asset_id, ar.reference_kind, ar.source_entity_type, ar.source_entity_id,
               a.original_filename, a.mime_type, a.size_bytes, a.status
        FROM asset_references ar
        JOIN assets a ON a.id = ar.asset_id
        WHERE ar.entity_type = ? AND ar.entity_id = ? AND a.status != 'deleted'
        ORDER BY ar.created_at ASC
        """,
        (entity_type, entity_id),
    ).fetchall()

    result: list[dict[str, Any]] = []
    for row in rows:
        if row["reference_kind"] == "direct":
            accessible = can_agent_read_entity(conn, agent_id, entity_type, entity_id, now)
        else:
            accessible = (
                bool(row["source_entity_type"])
                and bool(row["source_entity_id"])
                and can_agent_read_entity(conn, agent_id, entity_type, entity_id, now)
                and can_agent_read_entity(
                    conn, agent_id, row["source_entity_type"], row["source_entity_id"], now
                )
            )
        if accessible:
            result.append(
                {
                    "asset_id": row["asset_id"],
                    "filename": row["original_filename"],
                    "mime_type": row["mime_type"],
                    "size_bytes": row["size_bytes"],
                    "reference_kind": row["reference_kind"],
                    "accessible": True,
                    "url": f"/api/assets/{row['asset_id']}",
                }
            )
        else:
            # E3: Unauthorized reused attachments appear as inaccessible and return no content/URL
            result.append(
                {
                    "asset_id": row["asset_id"],
                    "accessible": False,
                    "reason": "SOURCE_UNAUTHORIZED",
                }
            )
    return result


def format_reply_for_agent(
    conn: sqlite3.Connection,
    r: sqlite3.Row,
    agent_id: str,
) -> dict[str, Any]:
    return {
        "id": r["id"],
        "work_item_id": r["work_item_id"],
        "round_id": r["round_id"],
        "card_id": r["card_id"],
        "agent_id": r["agent_id"],
        "agent_name": r["agent_name"] if "agent_name" in r.keys() else None,
        "title": r["title"],
        "content": r["content"],
        "kind": r["kind"],
        "confidence": r["confidence"],
        "uncertainties": json.loads(r["uncertainties_json"] or "[]"),
        "sources": json.loads(r["sources_json"] or "[]"),
        "attachments": get_entity_attachments_for_agent(conn, "reply", r["id"], agent_id),
        "created_at": r["created_at"],
    }
