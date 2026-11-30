"""Authentication for Owner (Argon2id + Session + CSRF), Shortcuts, and Agents (Bearer SHA-256)."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from backend.config import get_config
from backend.database import (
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
from backend.errors import forbidden, unauthorized, validation_error

SESSION_COOKIE_NAME = "boule_session"
CSRF_HEADER_NAME = "x-csrf-token"

_ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


@dataclass(frozen=True)
class OwnerPrincipal:
    session_id: str
    username: str
    csrf_token: str


@dataclass(frozen=True)
class AgentPrincipal:
    id: str
    name: str
    credential_id: str


def sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, candidate: str) -> bool:
    try:
        return _ph.verify(password_hash, candidate)
    except VerifyMismatchError:
        return False


def is_owner_initialized() -> bool:
    with read_connection() as conn:
        row = conn.execute(
            "SELECT value_json FROM settings WHERE key = 'owner_account'"
        ).fetchone()
        return row is not None


def ensure_owner_from_env() -> None:
    """If BOULE_OWNER_PASSWORD is set and no owner exists yet, initialize owner account."""
    cfg = get_config()
    if not cfg.owner_password:
        return
    if is_owner_initialized():
        return
    setup_owner(cfg.owner_username, cfg.owner_password)


def setup_owner(username: str, password: str) -> dict[str, str]:
    username = username.strip() or "archon"
    if len(password) < 8:
        raise validation_error("Password must be at least 8 characters")
    pw_hash = hash_password(password)
    now = utc_now_iso()
    with write_transaction() as conn:
        existing = conn.execute(
            "SELECT value_json FROM settings WHERE key = 'owner_account'"
        ).fetchone()
        if existing is not None:
            raise forbidden("Owner account is already initialized")
        payload = {"username": username, "password_hash": pw_hash, "created_at": now}
        conn.execute(
            "INSERT INTO settings (key, value_json, updated_at) VALUES ('owner_account', ?, ?)",
            (json.dumps(payload), now),
        )
        record_audit(conn, "owner", username, "owner_setup", "owner", username, {})
    return {"username": username}


def authenticate_owner_password(username: str, password: str) -> tuple[str, OwnerPrincipal]:
    """Verify Owner credentials and create a new session. Returns (raw_session_token, principal)."""
    with read_connection() as conn:
        row = conn.execute(
            "SELECT value_json FROM settings WHERE key = 'owner_account'"
        ).fetchone()
    if row is None:
        raise unauthorized("Owner account not initialized")
    account = json.loads(row["value_json"])
    if not hmac.compare_digest(account["username"], username.strip()):
        # Run dummy verify to minimize timing differential
        verify_password(account["password_hash"], password)
        raise unauthorized("Invalid username or password")
    if not verify_password(account["password_hash"], password):
        raise unauthorized("Invalid username or password")

    raw_token = new_high_entropy_token("bsess_")
    token_hash = sha256_hex(raw_token)
    csrf_token = secrets.token_urlsafe(32)
    sess_id = new_id("sess")
    now_dt = utc_now()
    expires_iso = format_iso(now_dt + timedelta(hours=get_config().session_ttl_hours))
    now_iso = format_iso(now_dt)

    with write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO owner_sessions (id, token_hash, csrf_token, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (sess_id, token_hash, csrf_token, now_iso, expires_iso),
        )
        record_audit(conn, "owner", account["username"], "owner_login", "session", sess_id, {})

    return raw_token, OwnerPrincipal(
        session_id=sess_id,
        username=account["username"],
        csrf_token=csrf_token,
    )


def authenticate_owner_session(raw_session_token: str | None) -> OwnerPrincipal:
    if not raw_session_token:
        raise unauthorized("Owner session required")
    token_hash = sha256_hex(raw_session_token)
    now = utc_now()
    with read_connection() as conn:
        row = conn.execute(
            """
            SELECT id, csrf_token, expires_at, revoked_at
            FROM owner_sessions
            WHERE token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if row is None or row["revoked_at"] is not None:
            raise unauthorized("Invalid or expired session")
        exp = parse_iso(row["expires_at"])
        if exp is None or exp <= now:
            raise unauthorized("Session expired")
        acct_row = conn.execute(
            "SELECT value_json FROM settings WHERE key = 'owner_account'"
        ).fetchone()
        username = json.loads(acct_row["value_json"])["username"] if acct_row else "archon"
    return OwnerPrincipal(
        session_id=row["id"],
        username=username,
        csrf_token=row["csrf_token"],
    )


def revoke_owner_session(raw_session_token: str | None) -> None:
    if not raw_session_token:
        return
    token_hash = sha256_hex(raw_session_token)
    with write_transaction() as conn:
        conn.execute(
            "UPDATE owner_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
            (utc_now_iso(), token_hash),
        )


def verify_csrf(principal: OwnerPrincipal, header_token: str | None) -> None:
    if not header_token or not hmac.compare_digest(principal.csrf_token, header_token):
        raise forbidden("Missing or invalid CSRF token")


def authenticate_agent_token(authorization_header: str | None) -> AgentPrincipal:
    """Authenticate an Agent via static Bearer token (boule_ag_*) or OAuth 2.1 access token (boule_oa_*)."""
    if not authorization_header:
        raise unauthorized("Bearer token required")
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise unauthorized("Malformed Authorization header")
    raw_token = parts[1].strip()
    token_hash = sha256_hex(raw_token)
    now_dt = utc_now()
    now_iso = format_iso(now_dt)

    if raw_token.startswith("boule_ag_"):
        with write_transaction() as conn:
            row = conn.execute(
                """
                SELECT c.id AS credential_id, c.revoked_at, a.id AS agent_id, a.name, a.enabled
                FROM agent_credentials c
                JOIN agents a ON a.id = c.agent_id
                WHERE c.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is None or row["revoked_at"] is not None or row["enabled"] != 1:
                raise unauthorized("Invalid, revoked, or disabled agent credential")
            conn.execute(
                "UPDATE agent_credentials SET last_used_at = ? WHERE id = ?",
                (now_iso, row["credential_id"]),
            )
            conn.execute(
                "UPDATE agents SET last_seen_at = ? WHERE id = ?",
                (now_iso, row["agent_id"]),
            )
            return AgentPrincipal(
                id=row["agent_id"],
                name=row["name"],
                credential_id=row["credential_id"],
            )

    if raw_token.startswith("boule_oa_"):
        with write_transaction() as conn:
            row = conn.execute(
                """
                SELECT t.id AS token_id, t.revoked_at, t.access_expires_at,
                       a.id AS agent_id, a.name, a.enabled
                FROM oauth_tokens t
                JOIN agents a ON a.id = t.agent_id
                WHERE t.access_token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is None or row["revoked_at"] is not None or row["enabled"] != 1:
                raise unauthorized("Invalid, revoked, or disabled OAuth token")
            exp = parse_iso(row["access_expires_at"])
            if exp is None or exp <= now_dt:
                raise unauthorized("OAuth access token expired")
            conn.execute(
                "UPDATE oauth_tokens SET last_used_at = ? WHERE id = ?",
                (now_iso, row["token_id"]),
            )
            conn.execute(
                "UPDATE agents SET last_seen_at = ? WHERE id = ?",
                (now_iso, row["agent_id"]),
            )
            return AgentPrincipal(
                id=row["agent_id"],
                name=row["name"],
                credential_id=row["token_id"],
            )

    # Explicitly reject Owner sessions, Shortcut tokens, or unknown prefixes
    raise unauthorized("Invalid agent credential")


def create_shortcut_token(label: str) -> dict[str, str]:
    """Create a dedicated Owner shortcut capture token (isolated from Agent tokens, §5.1)."""
    raw_token = new_high_entropy_token("boule_sc_")
    token_hash = sha256_hex(raw_token)
    prefix = raw_token[:14]
    tok_id = new_id("sct")
    now = utc_now_iso()
    with write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO shortcut_tokens (id, label, token_hash, token_prefix, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (tok_id, label.strip() or "iOS Shortcut", token_hash, prefix, now),
        )
        record_audit(conn, "owner", "owner", "create_shortcut_token", "shortcut_token", tok_id, {"prefix": prefix})
    return {
        "id": tok_id,
        "label": label.strip() or "iOS Shortcut",
        "token": raw_token,  # Shown once!
        "token_prefix": prefix,
        "created_at": now,
    }


def list_shortcut_tokens() -> list[dict[str, object]]:
    with read_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, label, token_prefix, created_at, revoked_at, last_used_at
            FROM shortcut_tokens
            ORDER BY created_at DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def revoke_shortcut_token(token_id: str) -> None:
    with write_transaction() as conn:
        cur = conn.execute(
            "UPDATE shortcut_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (utc_now_iso(), token_id),
        )
        if cur.rowcount == 0:
            raise unauthorized("Shortcut token not found or already revoked")
        record_audit(conn, "owner", "owner", "revoke_shortcut_token", "shortcut_token", token_id, {})


def authenticate_shortcut_token(authorization_header: str | None) -> str:
    if not authorization_header:
        raise unauthorized("Shortcut Bearer token required")
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise unauthorized("Malformed Authorization header")
    raw_token = parts[1].strip()
    if not raw_token.startswith("boule_sc_"):
        raise unauthorized("Invalid shortcut token")
    token_hash = sha256_hex(raw_token)
    with write_transaction() as conn:
        row = conn.execute(
            "SELECT id, revoked_at FROM shortcut_tokens WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None or row["revoked_at"] is not None:
            raise unauthorized("Invalid or revoked shortcut token")
        conn.execute(
            "UPDATE shortcut_tokens SET last_used_at = ? WHERE id = ?",
            (utc_now_iso(), row["id"]),
        )
        return row["id"]


def generate_agent_token_material() -> tuple[str, str, str]:
    """Returns (raw_token, sha256_hash, display_prefix)."""
    raw = new_high_entropy_token("boule_ag_")
    return raw, sha256_hex(raw), raw[:14]
