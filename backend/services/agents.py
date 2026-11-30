"""Agent management, token lifecycle, and disable hard-invalidation (§3.2, §3.4, E2)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.auth import generate_agent_token_material
from backend.database import (
    new_id,
    read_connection,
    record_audit,
    utc_now,
    utc_now_iso,
    write_transaction,
)
from backend.errors import not_found, validation_error
from backend.permissions import is_lease_active


def _serialize_agent(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    now = utc_now()
    wis = conn.execute(
        """
        SELECT id, card_id, round_id, kind, status, lease_id, lease_expires_at
        FROM work_items
        WHERE claimed_by_agent_id = ? AND status = 'claimed'
        """,
        (row["id"],),
    ).fetchall()
    active_claims = [
        {
            "work_item_id": w["id"],
            "card_id": w["card_id"],
            "round_id": w["round_id"],
            "kind": w["kind"],
            "lease_expires_at": w["lease_expires_at"],
        }
        for w in wis
        if is_lease_active(w, now)
    ]

    creds = conn.execute(
        """
        SELECT id, token_prefix, label, created_at, revoked_at, last_used_at
        FROM agent_credentials
        WHERE agent_id = ?
        ORDER BY created_at DESC
        """,
        (row["id"],),
    ).fetchall()

    oauth_conns = conn.execute(
        """
        SELECT t.id, t.client_id, c.client_name, t.access_token_prefix,
               t.scope, t.access_expires_at, t.created_at, t.revoked_at, t.last_used_at
        FROM oauth_tokens t
        JOIN oauth_clients c ON c.client_id = t.client_id
        WHERE t.agent_id = ? AND t.revoked_at IS NULL
        ORDER BY t.created_at DESC
        """,
        (row["id"],),
    ).fetchall()

    reply_cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM replies WHERE agent_id = ?", (row["id"],)
    ).fetchone()["c"]

    raw_env = row["runtime_env"] if "runtime_env" in row.keys() else "local"
    raw_atags = json.loads(row["agent_tags_json"] or "[]") if "agent_tags_json" in row.keys() else []
    if not raw_atags and raw_env:
        raw_atags = [raw_env]

    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "model_info": row["model_info"],
        "harness_info": row["harness_info"],
        "runtime_env": raw_env,
        "agent_tags": raw_atags,
        "specialties": json.loads(row["specialties_json"] or "[]"),
        "enabled": bool(row["enabled"]),
        "last_seen_at": row["last_seen_at"],
        "active_claims": active_claims,
        "reply_count": int(reply_cnt),
        "credentials": [dict(c) for c in creds],
        "oauth_tokens": [dict(o) for o in oauth_conns],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _normalize_agent_tags(tags: list[str] | None) -> list[str]:
    return list(
        dict.fromkeys(
            [str(t).strip().lower().replace(" ", "-") for t in (tags or []) if str(t).strip()]
        )
    )[:20]


def list_agents() -> list[dict[str, Any]]:
    with read_connection() as conn:
        rows = conn.execute("SELECT * FROM agents ORDER BY created_at ASC").fetchall()
        return [_serialize_agent(conn, r) for r in rows]


def get_agent(agent_id: str) -> dict[str, Any]:
    with read_connection() as conn:
        row = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if row is None:
            raise not_found("Agent not found")
        return _serialize_agent(conn, row)


def create_agent(
    name: str,
    description: str = "",
    model_info: str = "",
    harness_info: str = "",
    specialties: list[str] | None = None,
    runtime_env: str = "local",
    agent_tags: list[str] | None = None,
    issue_initial_token: bool = True,
) -> dict[str, Any]:
    name = (name or "").strip()
    if not name:
        raise validation_error("Agent name is required")
    if runtime_env not in ("local", "cloud"):
        raise validation_error("runtime_env must be 'local' or 'cloud'")
    norm_atags = _normalize_agent_tags(agent_tags)
    if not norm_atags:
        norm_atags = [runtime_env]
    # Keep legacy runtime_env column consistent with tags when tags specify cloud/local
    eff_env = runtime_env
    if "cloud" in norm_atags and "local" not in norm_atags:
        eff_env = "cloud"
    elif "local" in norm_atags and "cloud" not in norm_atags:
        eff_env = "local"

    agent_id = new_id("agt")
    now = utc_now_iso()
    specs = [s.strip() for s in (specialties or []) if s and s.strip()]
    issued_token: str | None = None
    cred_id: str | None = None

    with write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO agents (
                id, name, description, model_info, harness_info, runtime_env,
                agent_tags_json, specialties_json, enabled, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                agent_id,
                name,
                description.strip(),
                model_info.strip(),
                harness_info.strip(),
                eff_env,
                json.dumps(norm_atags, ensure_ascii=False),
                json.dumps(specs, ensure_ascii=False),
                now,
                now,
            ),
        )
        if issue_initial_token:
            raw_tok, tok_hash, tok_prefix = generate_agent_token_material()
            cred_id = new_id("crd")
            conn.execute(
                """
                INSERT INTO agent_credentials (id, agent_id, token_hash, token_prefix, label, created_at)
                VALUES (?, ?, ?, ?, 'Primary Token', ?)
                """,
                (cred_id, agent_id, tok_hash, tok_prefix, now),
            )
            issued_token = raw_tok
        record_audit(
            conn,
            "owner",
            "owner",
            "create_agent",
            "agent",
            agent_id,
            {"name": name, "runtime_env": eff_env, "agent_tags": norm_atags},
        )
        row = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        result = _serialize_agent(conn, row)

    if issued_token is not None:
        result["issued_token"] = {
            "credential_id": cred_id,
            "token": issued_token,  # Shown ONCE (§3.4)
        }
    return result


def update_agent(
    agent_id: str,
    name: str | None = None,
    description: str | None = None,
    model_info: str | None = None,
    harness_info: str | None = None,
    runtime_env: str | None = None,
    agent_tags: list[str] | None = None,
    specialties: list[str] | None = None,
    enabled: bool | None = None,
) -> dict[str, Any]:
    now = utc_now_iso()
    with write_transaction() as conn:
        row = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if row is None:
            raise not_found("Agent not found")

        new_name = (name.strip() if name is not None else row["name"])
        if not new_name:
            raise validation_error("Agent name cannot be empty")
        new_desc = description.strip() if description is not None else row["description"]
        new_model = model_info.strip() if model_info is not None else row["model_info"]
        new_harness = harness_info.strip() if harness_info is not None else row["harness_info"]

        existing_tags = json.loads(row["agent_tags_json"] or "[]") if "agent_tags_json" in row.keys() else []
        if not existing_tags and row["runtime_env"]:
            existing_tags = [row["runtime_env"]]

        new_env = row["runtime_env"] if runtime_env is None else runtime_env
        if new_env not in ("local", "cloud"):
            raise validation_error("runtime_env must be 'local' or 'cloud'")

        if agent_tags is not None:
            new_tags = _normalize_agent_tags(agent_tags)
            if "cloud" in new_tags and "local" not in new_tags:
                new_env = "cloud"
            elif "local" in new_tags and "cloud" not in new_tags:
                new_env = "local"
        elif runtime_env is not None and runtime_env != row["runtime_env"]:
            # Sync legacy runtime_env toggle into agent_tags cleanly
            filtered = [t for t in existing_tags if t not in ("local", "cloud")]
            new_tags = [runtime_env, *filtered]
        else:
            new_tags = existing_tags

        new_specs = (
            json.dumps([s.strip() for s in specialties if s and s.strip()], ensure_ascii=False)
            if specialties is not None
            else row["specialties_json"]
        )
        new_enabled = row["enabled"] if enabled is None else (1 if enabled else 0)

        conn.execute(
            """
            UPDATE agents
            SET name = ?, description = ?, model_info = ?, harness_info = ?, runtime_env = ?,
                agent_tags_json = ?, specialties_json = ?, enabled = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_name,
                new_desc,
                new_model,
                new_harness,
                new_env,
                json.dumps(new_tags, ensure_ascii=False),
                new_specs,
                new_enabled,
                now,
                agent_id,
            ),
        )

        # §3.4 & Errata E2: Disabling an agent MUST hard-invalidate all its claimed leases!
        # Even if re-enabled later, old lease_ids MUST NEVER regain validity!
        invalidated_count = 0
        if row["enabled"] == 1 and new_enabled == 0:
            cur = conn.execute(
                """
                UPDATE work_items
                SET status = 'available',
                    claimed_by_agent_id = NULL,
                    lease_id = NULL,
                    lease_expires_at = NULL
                WHERE claimed_by_agent_id = ? AND status = 'claimed'
                """,
                (agent_id,),
            )
            invalidated_count = cur.rowcount

        record_audit(
            conn,
            "owner",
            "owner",
            "update_agent",
            "agent",
            agent_id,
            {"enabled": bool(new_enabled), "invalidated_leases": invalidated_count},
        )
        updated = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        return _serialize_agent(conn, updated)


def create_agent_credential(agent_id: str, label: str = "") -> dict[str, Any]:
    now = utc_now_iso()
    raw_tok, tok_hash, tok_prefix = generate_agent_token_material()
    cred_id = new_id("crd")
    with write_transaction() as conn:
        row = conn.execute("SELECT id FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if row is None:
            raise not_found("Agent not found")
        conn.execute(
            """
            INSERT INTO agent_credentials (id, agent_id, token_hash, token_prefix, label, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (cred_id, agent_id, tok_hash, tok_prefix, label.strip() or "Token", now),
        )
        record_audit(
            conn,
            "owner",
            "owner",
            "create_agent_credential",
            "agent",
            agent_id,
            {"credential_id": cred_id, "prefix": tok_prefix},
        )
    return {
        "credential_id": cred_id,
        "agent_id": agent_id,
        "token": raw_tok,  # Shown ONCE (§3.4)
        "token_prefix": tok_prefix,
        "label": label.strip() or "Token",
        "created_at": now,
    }


def rotate_agent_credential(agent_id: str, label: str = "Rotated Token") -> dict[str, Any]:
    """Revoke all existing active credentials for this agent and issue a fresh one."""
    now = utc_now_iso()
    raw_tok, tok_hash, tok_prefix = generate_agent_token_material()
    cred_id = new_id("crd")
    with write_transaction() as conn:
        row = conn.execute("SELECT id FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if row is None:
            raise not_found("Agent not found")
        conn.execute(
            "UPDATE agent_credentials SET revoked_at = ? WHERE agent_id = ? AND revoked_at IS NULL",
            (now, agent_id),
        )
        conn.execute(
            """
            INSERT INTO agent_credentials (id, agent_id, token_hash, token_prefix, label, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (cred_id, agent_id, tok_hash, tok_prefix, label.strip() or "Rotated Token", now),
        )
        record_audit(
            conn,
            "owner",
            "owner",
            "rotate_agent_credential",
            "agent",
            agent_id,
            {"credential_id": cred_id, "prefix": tok_prefix},
        )
    return {
        "credential_id": cred_id,
        "agent_id": agent_id,
        "token": raw_tok,
        "token_prefix": tok_prefix,
        "label": label.strip() or "Rotated Token",
        "created_at": now,
    }


def revoke_agent_credential(agent_id: str, credential_id: str) -> None:
    now = utc_now_iso()
    with write_transaction() as conn:
        cur = conn.execute(
            """
            UPDATE agent_credentials
            SET revoked_at = ?
            WHERE id = ? AND agent_id = ? AND revoked_at IS NULL
            """,
            (now, credential_id, agent_id),
        )
        if cur.rowcount == 0:
            raise not_found("Credential not found or already revoked")
        record_audit(
            conn,
            "owner",
            "owner",
            "revoke_agent_credential",
            "agent",
            agent_id,
            {"credential_id": credential_id},
        )
