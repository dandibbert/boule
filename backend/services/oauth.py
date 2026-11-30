"""OAuth 2.1 Authorization Server service for Web MCP Agents (RFC 9728 / 8414 / 7591 / PKCE S256)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

from backend.auth import sha256_hex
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
from backend.errors import BouleError, not_found, validation_error
from backend.services.agents import create_agent

ACCESS_TOKEN_TTL_SECONDS = 3600  # 1 hour
REFRESH_TOKEN_TTL_DAYS = 30
AUTH_CODE_TTL_SECONDS = 300  # 5 minutes
ALLOWED_AUTH_METHODS = {"none", "client_secret_post", "client_secret_basic"}


def _validate_redirect_uri(uri: str) -> str:
    uri = (uri or "").strip()
    parsed = urlparse(uri)
    if parsed.scheme == "https" and parsed.netloc:
        return uri
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1"):
        return uri
    raise validation_error(f"Invalid redirect_uri (must use https or localhost http): {uri}")


def _verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    if not code_verifier or len(code_verifier) < 43 or len(code_verifier) > 128:
        return False
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(computed, code_challenge)


def register_oauth_client(
    client_name: str,
    redirect_uris: list[str],
    grant_types: list[str] | None = None,
    response_types: list[str] | None = None,
    token_endpoint_auth_method: str = "none",
    scope: str = "mcp:tools",
) -> dict[str, Any]:
    """RFC 7591 Dynamic Client Registration."""
    if not redirect_uris:
        raise validation_error("redirect_uris must contain at least one valid URI")
    validated_uris = [_validate_redirect_uri(u) for u in redirect_uris]

    auth_method = (token_endpoint_auth_method or "none").strip()
    if auth_method not in ALLOWED_AUTH_METHODS:
        auth_method = "none"

    gtypes = list(dict.fromkeys(grant_types or ["authorization_code", "refresh_token"]))
    rtypes = list(dict.fromkeys(response_types or ["code"]))
    if "authorization_code" not in gtypes or "code" not in rtypes:
        raise validation_error("Client must support authorization_code grant and code response_type")

    client_id = new_id("ocl")
    raw_secret: str | None = None
    secret_hash: str | None = None
    if auth_method != "none":
        raw_secret = new_high_entropy_token("ocs_")
        secret_hash = sha256_hex(raw_secret)

    now = utc_now_iso()
    norm_name = (client_name or "Web MCP Client").strip()[:120]
    norm_scope = (scope or "mcp:tools").strip() or "mcp:tools"

    with write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO oauth_clients (
                client_id, client_secret_hash, client_name, redirect_uris_json,
                grant_types_json, response_types_json, token_endpoint_auth_method, scope, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                client_id,
                secret_hash,
                norm_name,
                json.dumps(validated_uris, ensure_ascii=False),
                json.dumps(gtypes, ensure_ascii=False),
                json.dumps(rtypes, ensure_ascii=False),
                auth_method,
                norm_scope,
                now,
            ),
        )
        record_audit(
            conn,
            "system",
            "oauth",
            "register_oauth_client",
            "oauth_client",
            client_id,
            {"client_name": norm_name, "auth_method": auth_method},
        )

    resp: dict[str, Any] = {
        "client_id": client_id,
        "client_name": norm_name,
        "redirect_uris": validated_uris,
        "grant_types": gtypes,
        "response_types": rtypes,
        "token_endpoint_auth_method": auth_method,
        "scope": norm_scope,
    }
    if raw_secret is not None:
        resp["client_secret"] = raw_secret
        resp["client_secret_expires_at"] = 0
    return resp


def validate_authorize_request(
    client_id: str,
    redirect_uri: str,
    response_type: str,
    code_challenge: str,
    code_challenge_method: str,
    scope: str = "mcp:tools",
    state: str | None = None,
    resource: str | None = None,
) -> dict[str, Any]:
    """Validate incoming OAuth 2.1 authorization request parameters before rendering Owner consent."""
    if response_type != "code":
        raise validation_error("Unsupported response_type; must be 'code'")
    if code_challenge_method != "S256" or not code_challenge or len(code_challenge) < 43:
        raise validation_error("OAuth 2.1 requires PKCE with code_challenge_method=S256")

    with read_connection() as conn:
        client = conn.execute(
            "SELECT * FROM oauth_clients WHERE client_id = ?", (client_id,)
        ).fetchone()
        if client is None:
            raise not_found("Unknown OAuth client_id")

        registered_uris: list[str] = json.loads(client["redirect_uris_json"] or "[]")
        if redirect_uri not in registered_uris:
            raise validation_error("redirect_uri does not match registered URIs for this client")

    parsed = urlparse(redirect_uri)
    return {
        "client_id": client["client_id"],
        "client_name": client["client_name"] or "Web MCP Client",
        "redirect_uri": redirect_uri,
        "redirect_host": parsed.netloc,
        "scope": (scope or client["scope"] or "mcp:tools").strip(),
        "state": state,
        "resource": resource,
        "code_challenge": code_challenge,
        "code_challenge_method": code_challenge_method,
    }


def approve_authorization(
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    code_challenge_method: str,
    scope: str,
    state: str | None,
    resource: str | None,
    agent_id: str | None = None,
    new_agent_name: str | None = None,
) -> dict[str, str]:
    """Owner approves OAuth consent, binding the authorization code to a specific Boule Agent."""
    validated = validate_authorize_request(
        client_id=client_id,
        redirect_uri=redirect_uri,
        response_type="code",
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        scope=scope,
        state=state,
        resource=resource,
    )

    target_agent_id = (agent_id or "").strip() or None
    if target_agent_id is None:
        if not (new_agent_name or "").strip():
            raise validation_error("Select an existing Agent or provide a name to create one")
        created = create_agent(
            name=new_agent_name.strip(),
            description=f"Web Agent authorized via OAuth ({validated['client_name']})",
            harness_info=validated["client_name"],
            runtime_env="cloud",
            issue_initial_token=False,
        )
        target_agent_id = created["id"]

    raw_code = new_high_entropy_token("oac_")
    code_hash = sha256_hex(raw_code)
    now_dt = utc_now()
    now_iso = format_iso(now_dt)
    exp_iso = format_iso(now_dt + timedelta(seconds=AUTH_CODE_TTL_SECONDS))

    with write_transaction() as conn:
        ag = conn.execute(
            "SELECT id, enabled FROM agents WHERE id = ?", (target_agent_id,)
        ).fetchone()
        if ag is None or ag["enabled"] != 1:
            raise validation_error("Selected Agent does not exist or is disabled")

        conn.execute(
            """
            INSERT INTO oauth_authorization_codes (
                code_hash, client_id, agent_id, redirect_uri, scope, resource,
                code_challenge, code_challenge_method, expires_at, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'S256', ?, ?)
            """,
            (
                code_hash,
                client_id,
                target_agent_id,
                redirect_uri,
                validated["scope"],
                resource,
                code_challenge,
                exp_iso,
                now_iso,
            ),
        )
        record_audit(
            conn,
            "owner",
            "owner",
            "oauth_approve",
            "agent",
            target_agent_id,
            {"client_id": client_id, "client_name": validated["client_name"]},
        )

    params: dict[str, str] = {"code": raw_code}
    if state:
        params["state"] = state
    sep = "&" if "?" in redirect_uri else "?"
    return {
        "redirect_to": f"{redirect_uri}{sep}{urlencode(params)}",
        "agent_id": target_agent_id,
    }


def deny_authorization(redirect_uri: str, client_id: str, state: str | None = None) -> dict[str, str]:
    with read_connection() as conn:
        client = conn.execute(
            "SELECT redirect_uris_json FROM oauth_clients WHERE client_id = ?", (client_id,)
        ).fetchone()
        if client is None:
            raise not_found("Unknown OAuth client_id")
        if redirect_uri not in json.loads(client["redirect_uris_json"] or "[]"):
            raise validation_error("Invalid redirect_uri")
    params: dict[str, str] = {"error": "access_denied", "error_description": "Owner denied authorization"}
    if state:
        params["state"] = state
    sep = "&" if "?" in redirect_uri else "?"
    return {"redirect_to": f"{redirect_uri}{sep}{urlencode(params)}"}


def _check_client_secret(client: Any, provided_secret: str | None) -> None:
    if client["token_endpoint_auth_method"] == "none":
        return
    if not provided_secret or not client["client_secret_hash"]:
        raise BouleError("invalid_client", "Client authentication failed", status_code=401)
    if not hmac.compare_digest(sha256_hex(provided_secret), client["client_secret_hash"]):
        raise BouleError("invalid_client", "Client secret mismatch", status_code=401)


def exchange_token(
    grant_type: str,
    client_id: str,
    client_secret: str | None = None,
    code: str | None = None,
    redirect_uri: str | None = None,
    code_verifier: str | None = None,
    refresh_token: str | None = None,
) -> dict[str, Any]:
    """OAuth 2.1 Token Endpoint supporting authorization_code (PKCE S256) and refresh_token rotation."""
    now_dt = utc_now()
    now_iso = format_iso(now_dt)

    with write_transaction() as conn:
        client = conn.execute(
            "SELECT * FROM oauth_clients WHERE client_id = ?", (client_id,)
        ).fetchone()
        if client is None:
            raise BouleError("invalid_client", "Unknown client_id", status_code=401)
        _check_client_secret(client, client_secret)

        if grant_type == "authorization_code":
            if not code or not redirect_uri or not code_verifier:
                raise BouleError("invalid_request", "code, redirect_uri, and code_verifier are required", status_code=400)

            code_hash = sha256_hex(code.strip())
            row = conn.execute(
                "SELECT * FROM oauth_authorization_codes WHERE code_hash = ?",
                (code_hash,),
            ).fetchone()
            if row is None or row["used_at"] is not None:
                raise BouleError("invalid_grant", "Authorization code is invalid or already used", status_code=400)
            if row["client_id"] != client_id or row["redirect_uri"] != redirect_uri:
                raise BouleError("invalid_grant", "Authorization code client or redirect_uri mismatch", status_code=400)
            exp = parse_iso(row["expires_at"])
            if exp is None or exp <= now_dt:
                raise BouleError("invalid_grant", "Authorization code expired", status_code=400)
            if not _verify_pkce_s256(code_verifier, row["code_challenge"]):
                raise BouleError("invalid_grant", "PKCE S256 verification failed", status_code=400)

            ag = conn.execute(
                "SELECT id, enabled FROM agents WHERE id = ?", (row["agent_id"],)
            ).fetchone()
            if ag is None or ag["enabled"] != 1:
                raise BouleError("invalid_grant", "Bound Agent is disabled or missing", status_code=400)

            # Mark code single-use immediately
            conn.execute(
                "UPDATE oauth_authorization_codes SET used_at = ? WHERE code_hash = ?",
                (now_iso, code_hash),
            )
            agent_id = row["agent_id"]
            scope = row["scope"]
            resource = row["resource"]

        elif grant_type == "refresh_token":
            if not refresh_token:
                raise BouleError("invalid_request", "refresh_token is required", status_code=400)
            ref_hash = sha256_hex(refresh_token.strip())
            old_tok = conn.execute(
                "SELECT * FROM oauth_tokens WHERE refresh_token_hash = ?",
                (ref_hash,),
            ).fetchone()
            if old_tok is None or old_tok["revoked_at"] is not None or old_tok["client_id"] != client_id:
                raise BouleError("invalid_grant", "Refresh token is invalid or revoked", status_code=400)
            ref_exp = parse_iso(old_tok["refresh_expires_at"])
            if ref_exp is None or ref_exp <= now_dt:
                raise BouleError("invalid_grant", "Refresh token expired", status_code=400)

            ag = conn.execute(
                "SELECT id, enabled FROM agents WHERE id = ?", (old_tok["agent_id"],)
            ).fetchone()
            if ag is None or ag["enabled"] != 1:
                raise BouleError("invalid_grant", "Bound Agent is disabled", status_code=400)

            # Rotate: revoke old token pair atomically
            conn.execute(
                "UPDATE oauth_tokens SET revoked_at = ? WHERE id = ?",
                (now_iso, old_tok["id"]),
            )
            agent_id = old_tok["agent_id"]
            scope = old_tok["scope"]
            resource = old_tok["resource"]

        else:
            raise BouleError("unsupported_grant_type", f"Unsupported grant_type: {grant_type}", status_code=400)

        # Issue fresh high-entropy access & refresh tokens
        raw_access = new_high_entropy_token("boule_oa_")
        raw_refresh = new_high_entropy_token("boule_or_")
        tok_id = new_id("oat")
        access_exp = format_iso(now_dt + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS))
        refresh_exp = format_iso(now_dt + timedelta(days=REFRESH_TOKEN_TTL_DAYS))

        conn.execute(
            """
            INSERT INTO oauth_tokens (
                id, client_id, agent_id, access_token_hash, access_token_prefix,
                refresh_token_hash, scope, resource, access_expires_at, refresh_expires_at, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tok_id,
                client_id,
                agent_id,
                sha256_hex(raw_access),
                raw_access[:14],
                sha256_hex(raw_refresh),
                scope,
                resource,
                access_exp,
                refresh_exp,
                now_iso,
            ),
        )
        record_audit(
            conn,
            "agent",
            agent_id,
            f"oauth_token_{grant_type}",
            "oauth_token",
            tok_id,
            {"client_id": client_id},
        )

    return {
        "access_token": raw_access,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "refresh_token": raw_refresh,
        "scope": scope,
    }


def revoke_oauth_token_by_value(token: str) -> None:
    """RFC 7009 revocation by raw access_token or refresh_token."""
    if not token:
        return
    h = sha256_hex(token.strip())
    now = utc_now_iso()
    with write_transaction() as conn:
        conn.execute(
            """
            UPDATE oauth_tokens
            SET revoked_at = ?
            WHERE (access_token_hash = ? OR refresh_token_hash = ?) AND revoked_at IS NULL
            """,
            (now, h, h),
        )


def owner_revoke_oauth_token(token_id: str) -> None:
    now = utc_now_iso()
    with write_transaction() as conn:
        cur = conn.execute(
            "UPDATE oauth_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (now, token_id),
        )
        if cur.rowcount == 0:
            raise not_found("OAuth token not found or already revoked")
        record_audit(conn, "owner", "owner", "revoke_oauth_token", "oauth_token", token_id, {})
