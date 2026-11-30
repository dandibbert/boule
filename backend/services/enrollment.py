"""Agent Self-Enrollment (Device / Pairing Flow) and dynamic SKILL.md rendering.

Security invariants:
- No raw Agent Bearer token is ever persisted in SQLite. When the Owner approves an
  enrollment, we only record `approved_agent_id` and `status = 'approved'`.
- When the polling Agent presents its secret `device_code`, we atomically transition
  `approved -> consumed` inside a write transaction and mint the credential on the fly,
  storing only its SHA-256 hash in `agent_credentials` and returning the raw token ONCE.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from typing import Any

from backend.auth import generate_agent_token_material, sha256_hex
from backend.database import (
    format_iso,
    new_id,
    parse_iso,
    record_audit,
    utc_now,
    utc_now_iso,
    write_transaction,
)
from backend.errors import BouleError, not_found, validation_error


def conflict(message: str) -> BouleError:
    return BouleError("CONFLICT", message, status_code=409)

ENROLLMENT_TTL_SECONDS = 900  # 15 minutes
POST_APPROVAL_PICKUP_SECONDS = 300  # At least 5 minutes to pick up after Owner approves
POLL_INTERVAL_SECONDS = 3
MAX_GLOBAL_PENDING = 25
RATE_LIMIT_WINDOW_SECONDS = 600
RATE_LIMIT_MAX_PER_IP = 20

# Unambiguous uppercase alphanumeric alphabet (no 0/O/1/I/L)
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_ip_request_times: dict[str, list[float]] = defaultdict(list)

_SKILL_FILE_PATH = Path(__file__).resolve().parent.parent.parent / "SKILL.md"


def _check_enroll_rate_limit(client_ip: str) -> None:
    now_ts = time.monotonic()
    bucket = _ip_request_times[client_ip or "unknown"]
    cutoff = now_ts - RATE_LIMIT_WINDOW_SECONDS
    while bucket and bucket[0] < cutoff:
        bucket.pop(0)
    if len(bucket) >= RATE_LIMIT_MAX_PER_IP:
        raise BouleError(
            status_code=429,
            code="RATE_LIMITED",
            message="Too many enrollment requests from this IP. Please wait a few minutes.",
        )
    bucket.append(now_ts)


def _generate_user_code() -> str:
    left = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(4))
    right = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(4))
    return f"{left}-{right}"


def _normalize_user_code(raw: str) -> str:
    cleaned = "".join(ch for ch in (raw or "").upper() if ch.isalnum())
    if len(cleaned) == 8:
        return f"{cleaned[:4]}-{cleaned[4:]}"
    return (raw or "").strip().upper()


def _expire_stale_enrollments(conn: sqlite3.Connection) -> None:
    now_iso = utc_now_iso()
    conn.execute(
        """
        UPDATE agent_enrollments
        SET status = 'expired'
        WHERE status IN ('pending', 'approved') AND expires_at <= ?
        """,
        (now_iso,),
    )


def _serialize_enrollment(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    approved_agent_name = None
    if row["approved_agent_id"]:
        ag = conn.execute(
            "SELECT name FROM agents WHERE id = ?", (row["approved_agent_id"],)
        ).fetchone()
        if ag is not None:
            approved_agent_name = ag["name"]
    return {
        "id": row["id"],
        "user_code": row["user_code"],
        "proposed_name": row["proposed_name"],
        "description": row["description"],
        "model_info": row["model_info"],
        "harness_info": row["harness_info"],
        "runtime_env": row["runtime_env"],
        "specialties": json.loads(row["specialties_json"] or "[]"),
        "client_ip": row["client_ip"],
        "status": row["status"],
        "approved_agent_id": row["approved_agent_id"],
        "approved_agent_name": approved_agent_name,
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "decided_at": row["decided_at"],
        "consumed_at": row["consumed_at"],
    }


def create_enrollment(
    *,
    name: str,
    description: str = "",
    model_info: str = "",
    harness_info: str = "",
    runtime_env: str = "local",
    specialties: list[str] | None = None,
    client_ip: str = "",
    origin: str = "",
) -> dict[str, Any]:
    _check_enroll_rate_limit(client_ip)

    clean_name = (name or "").strip()
    if not clean_name:
        raise validation_error("name is required")
    if len(clean_name) > 80:
        raise validation_error("name must be 80 characters or fewer")
    if runtime_env not in ("local", "cloud"):
        raise validation_error("runtime_env must be 'local' or 'cloud'")

    clean_desc = (description or "").strip()[:400]
    clean_model = (model_info or "").strip()[:120]
    clean_harness = (harness_info or "").strip()[:120]
    clean_specs = [
        str(s).strip()[:40]
        for s in (specialties or [])
        if str(s).strip()
    ][:12]

    now = utc_now()
    now_iso = format_iso(now)
    expires_iso = format_iso(now + timedelta(seconds=ENROLLMENT_TTL_SECONDS))
    enrollment_id = new_id("enr")
    device_code = f"boule_dev_{secrets.token_urlsafe(32)}"
    device_code_hash = sha256_hex(device_code)

    with write_transaction() as conn:
        _expire_stale_enrollments(conn)
        pending_count = conn.execute(
            "SELECT COUNT(*) AS c FROM agent_enrollments WHERE status = 'pending'"
        ).fetchone()["c"]
        if pending_count >= MAX_GLOBAL_PENDING:
            raise BouleError(
                status_code=429,
                code="TOO_MANY_PENDING_ENROLLMENTS",
                message="Too many pending enrollment requests. Ask the Owner to review or wait for expiry.",
            )

        # Ensure unique user_code
        user_code = _generate_user_code()
        for _ in range(10):
            exists = conn.execute(
                "SELECT 1 FROM agent_enrollments WHERE user_code = ?", (user_code,)
            ).fetchone()
            if exists is None:
                break
            user_code = _generate_user_code()

        conn.execute(
            """
            INSERT INTO agent_enrollments (
                id, device_code_hash, user_code, proposed_name, description,
                model_info, harness_info, runtime_env, specialties_json,
                client_ip, status, created_at, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                enrollment_id,
                device_code_hash,
                user_code,
                clean_name,
                clean_desc,
                clean_model,
                clean_harness,
                runtime_env,
                json.dumps(clean_specs, ensure_ascii=False),
                (client_ip or "")[:64],
                now_iso,
                expires_iso,
            ),
        )

    base = origin.rstrip("/")
    verification_url = f"{base}/approve/{user_code}" if base else f"/approve/{user_code}"
    poll_url = f"{base}/api/agent/enroll/poll" if base else "/api/agent/enroll/poll"

    return {
        "enrollment_id": enrollment_id,
        "user_code": user_code,
        "device_code": device_code,
        "verification_url": verification_url,
        "poll_url": poll_url,
        "status": "pending",
        "expires_at": expires_iso,
        "expires_in": ENROLLMENT_TTL_SECONDS,
        "poll_interval_seconds": POLL_INTERVAL_SECONDS,
        "next_step": (
            f"Send {verification_url} (code {user_code}) to the Owner for approval, "
            f"then poll POST {poll_url} with {{\"device_code\": \"...\"}} every {POLL_INTERVAL_SECONDS}s."
        ),
    }


def poll_enrollment(device_code: str, origin: str = "") -> dict[str, Any]:
    raw = (device_code or "").strip()
    if not raw:
        raise validation_error("device_code is required")
    dc_hash = sha256_hex(raw)

    with write_transaction() as conn:
        _expire_stale_enrollments(conn)
        row = conn.execute(
            "SELECT * FROM agent_enrollments WHERE device_code_hash = ?", (dc_hash,)
        ).fetchone()
        if row is None:
            raise not_found("Enrollment request not found")

        status = row["status"]
        if status == "pending":
            return {
                "status": "pending",
                "user_code": row["user_code"],
                "poll_interval_seconds": POLL_INTERVAL_SECONDS,
                "expires_at": row["expires_at"],
            }
        if status == "denied":
            return {"status": "denied", "message": "The Owner denied this authorization request."}
        if status == "expired":
            return {"status": "expired", "message": "This enrollment request has expired. Please start a new one."}
        if status == "consumed":
            return {
                "status": "consumed",
                "message": "Credentials for this enrollment were already delivered once.",
            }

        # status == 'approved': atomically consume and mint one-time credential
        agent_id = row["approved_agent_id"]
        if not agent_id:
            raise conflict("Approved enrollment is missing bound agent")
        agent_row = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if agent_row is None or not agent_row["enabled"]:
            raise conflict("Bound agent is disabled or deleted")

        now_iso = utc_now_iso()
        cur = conn.execute(
            """
            UPDATE agent_enrollments
            SET status = 'consumed', consumed_at = ?
            WHERE id = ? AND status = 'approved'
            """,
            (now_iso, row["id"]),
        )
        if cur.rowcount != 1:
            return {
                "status": "consumed",
                "message": "Credentials for this enrollment were already delivered once.",
            }

        raw_tok, tok_hash, tok_prefix = generate_agent_token_material()
        cred_id = new_id("crd")
        label = row["approved_label"] or f"Enrolled {now_iso[:10]}"
        conn.execute(
            """
            INSERT INTO agent_credentials (id, agent_id, token_hash, token_prefix, label, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (cred_id, agent_id, tok_hash, tok_prefix, label, now_iso),
        )
        record_audit(
            conn,
            "agent",
            agent_id,
            "enrollment_token_claimed",
            "agent_enrollment",
            row["id"],
            {"credential_id": cred_id, "user_code": row["user_code"]},
        )

    base = origin.rstrip("/")
    mcp_url = f"{base}/mcp" if base else "/mcp"
    rest_base_url = f"{base}/api/agent" if base else "/api/agent"

    return {
        "status": "approved",
        "agent_id": agent_id,
        "agent_name": agent_row["name"],
        "runtime_env": agent_row["runtime_env"],
        "token": raw_tok,
        "token_prefix": tok_prefix,
        "mcp_url": mcp_url,
        "rest_base_url": rest_base_url,
        "mcp_config": {
            "boule": {
                "type": "http",
                "url": mcp_url,
                "headers": {
                    "Authorization": f"Bearer {raw_tok}",
                },
            }
        },
        "note": "Store this token securely in your MCP client config. It will not be returned again.",
    }


def list_enrollments(limit: int = 30) -> list[dict[str, Any]]:
    with write_transaction() as conn:
        _expire_stale_enrollments(conn)
        rows = conn.execute(
            """
            SELECT * FROM agent_enrollments
            ORDER BY
                CASE status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END ASC,
                created_at DESC
            LIMIT ?
            """,
            (max(1, min(limit, 100)),),
        ).fetchall()
        return [_serialize_enrollment(conn, r) for r in rows]


def get_enrollment_by_code(user_code: str) -> dict[str, Any]:
    norm = _normalize_user_code(user_code)
    with write_transaction() as conn:
        _expire_stale_enrollments(conn)
        row = conn.execute(
            "SELECT * FROM agent_enrollments WHERE user_code = ?", (norm,)
        ).fetchone()
        if row is None:
            raise not_found("Enrollment request not found")
        return _serialize_enrollment(conn, row)


def decide_enrollment(
    *,
    enrollment_id: str,
    decision: str,
    bind_mode: str = "new",
    agent_id: str | None = None,
    name: str | None = None,
    runtime_env: str | None = None,
    description: str | None = None,
    model_info: str | None = None,
    harness_info: str | None = None,
    specialties: list[str] | None = None,
) -> dict[str, Any]:
    if decision not in ("approve", "deny"):
        raise validation_error("decision must be 'approve' or 'deny'")

    now = utc_now()
    now_iso = format_iso(now)

    with write_transaction() as conn:
        _expire_stale_enrollments(conn)
        row = conn.execute(
            "SELECT * FROM agent_enrollments WHERE id = ?", (enrollment_id,)
        ).fetchone()
        if row is None:
            raise not_found("Enrollment request not found")
        if row["status"] != "pending":
            raise conflict(f"Enrollment request is already {row['status']}")

        if decision == "deny":
            conn.execute(
                """
                UPDATE agent_enrollments
                SET status = 'denied', decided_at = ?
                WHERE id = ?
                """,
                (now_iso, enrollment_id),
            )
            record_audit(
                conn,
                "owner",
                "owner",
                "deny_agent_enrollment",
                "agent_enrollment",
                enrollment_id,
                {"user_code": row["user_code"], "proposed_name": row["proposed_name"]},
            )
            updated = conn.execute(
                "SELECT * FROM agent_enrollments WHERE id = ?", (enrollment_id,)
            ).fetchone()
            return _serialize_enrollment(conn, updated)

        # Approve
        if bind_mode == "existing":
            if not agent_id:
                raise validation_error("agent_id is required when binding to an existing agent")
            ag = conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
            if ag is None:
                raise not_found("Target agent not found")
            if not ag["enabled"]:
                raise validation_error("Cannot bind enrollment to a disabled agent")
            bound_agent_id = ag["id"]
            label = f"Enrolled {row['user_code']}"
        elif bind_mode == "new":
            final_name = (name if name is not None else row["proposed_name"]).strip()
            if not final_name:
                raise validation_error("Agent name is required")
            final_env = runtime_env if runtime_env is not None else row["runtime_env"]
            if final_env not in ("local", "cloud"):
                raise validation_error("runtime_env must be 'local' or 'cloud'")
            final_desc = (description if description is not None else row["description"]).strip()
            final_model = (model_info if model_info is not None else row["model_info"]).strip()
            final_harness = (harness_info if harness_info is not None else row["harness_info"]).strip()
            final_specs = (
                [s.strip() for s in specialties if s and s.strip()]
                if specialties is not None
                else json.loads(row["specialties_json"] or "[]")
            )
            bound_agent_id = new_id("agt")
            conn.execute(
                """
                INSERT INTO agents (
                    id, name, description, model_info, harness_info, runtime_env,
                    agent_tags_json, specialties_json, enabled, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    bound_agent_id,
                    final_name,
                    final_desc,
                    final_model,
                    final_harness,
                    final_env,
                    json.dumps([final_env], ensure_ascii=False),
                    json.dumps(final_specs, ensure_ascii=False),
                    now_iso,
                    now_iso,
                ),
            )
            record_audit(
                conn,
                "owner",
                "owner",
                "create_agent",
                "agent",
                bound_agent_id,
                {"name": final_name, "runtime_env": final_env, "via": "enrollment"},
            )
            label = f"Enrolled {row['user_code']}"
        else:
            raise validation_error("bind_mode must be 'new' or 'existing'")

        # Ensure the polling agent has at least POST_APPROVAL_PICKUP_SECONDS to claim the token
        current_exp = parse_iso(row["expires_at"])
        min_exp = now + timedelta(seconds=POST_APPROVAL_PICKUP_SECONDS)
        new_exp_iso = format_iso(max(current_exp, min_exp))

        conn.execute(
            """
            UPDATE agent_enrollments
            SET status = 'approved',
                approved_agent_id = ?,
                approved_label = ?,
                decided_at = ?,
                expires_at = ?
            WHERE id = ?
            """,
            (bound_agent_id, label, now_iso, new_exp_iso, enrollment_id),
        )
        record_audit(
            conn,
            "owner",
            "owner",
            "approve_agent_enrollment",
            "agent_enrollment",
            enrollment_id,
            {
                "user_code": row["user_code"],
                "agent_id": bound_agent_id,
                "bind_mode": bind_mode,
            },
        )
        updated = conn.execute(
            "SELECT * FROM agent_enrollments WHERE id = ?", (enrollment_id,)
        ).fetchone()
        return _serialize_enrollment(conn, updated)


def render_skill_markdown(origin: str) -> str:
    """Load SKILL.md and inject the live deployment origin so Agents can execute it directly."""
    base = origin.rstrip("/") if origin else "https://<your-boule-host>"
    if _SKILL_FILE_PATH.is_file():
        content = _SKILL_FILE_PATH.read_text(encoding="utf-8")
    else:
        content = (
            "# Boule Agent Skill\n\n"
            f"- MCP Endpoint: `{base}/mcp`\n"
            f"- Self-Enrollment: `POST {base}/api/agent/enroll`\n"
        )
    return content.replace("https://<your-boule-host>", base)
