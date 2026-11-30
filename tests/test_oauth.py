"""Tests for OAuth 2.1 (RFC 9728 / 8414 / 7591 / PKCE S256 / Refresh Rotation) for Web MCP Agents."""

from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlparse


def _make_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return verifier, challenge


def test_oauth_discovery_dcr_pkce_mcp_refresh_and_disable(owner_client):
    c = owner_client.client

    # 1. Unauthenticated /mcp returns 401 with RFC 9728 WWW-Authenticate header
    unauth = c.post(
        "/mcp",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert unauth.status_code == 401
    assert 'resource_metadata="http://testserver/.well-known/oauth-protected-resource"' in unauth.headers.get(
        "www-authenticate", ""
    )

    # 2. RFC 9728 & RFC 8414 discovery documents
    prm = c.get("/.well-known/oauth-protected-resource").json()
    assert prm["resource"] == "http://testserver/mcp"
    assert "http://testserver" in prm["authorization_servers"]

    asm = c.get("/.well-known/oauth-authorization-server").json()
    assert asm["authorization_endpoint"] == "http://testserver/oauth/authorize"
    assert asm["token_endpoint"] == "http://testserver/oauth/token"
    assert asm["registration_endpoint"] == "http://testserver/oauth/register"
    assert "S256" in asm["code_challenge_methods_supported"]

    # 3. RFC 7591 Dynamic Client Registration (blocks invalid URI, accepts https)
    bad_dcr = c.post(
        "/oauth/register",
        json={"client_name": "Evil", "redirect_uris": ["javascript:alert(1)"]},
    )
    assert bad_dcr.status_code == 422

    redirect_uri = "https://claude.ai/api/mcp/auth_callback"
    dcr = c.post(
        "/oauth/register",
        json={
            "client_name": "Claude Web Agent",
            "redirect_uris": [redirect_uri],
            "token_endpoint_auth_method": "none",
        },
    )
    assert dcr.status_code == 201
    client_id = dcr.json()["client_id"]

    # 4. Owner inspects authorize-info & approves creating a new bound Agent
    verifier, challenge = _make_pkce()
    info = owner_client.get(
        "/api/oauth/authorize-info",
        params={
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz123",
        },
    )
    assert info.status_code == 200
    assert info.json()["client_name"] == "Claude Web Agent"

    approve = owner_client.post(
        "/api/oauth/approve",
        json={
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz123",
            "decision": "approve",
            "new_agent_name": "Claude-Web-OAuth",
        },
    )
    assert approve.status_code == 200
    agent_id = approve.json()["agent_id"]
    parsed_cb = urlparse(approve.json()["redirect_to"])
    qs = parse_qs(parsed_cb.query)
    assert qs["state"] == ["xyz123"]
    code = qs["code"][0]

    # 5. Wrong PKCE verifier MUST fail
    bad_tok = c.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": "wrong_verifier_of_sufficient_length_01234567890123456789",
        },
    )
    assert bad_tok.status_code == 400
    assert bad_tok.json()["error"] == "invalid_grant"

    # 6. Correct PKCE verifier issues access & refresh tokens; code becomes single-use
    tok_res = c.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    assert tok_res.status_code == 200, tok_res.text
    tok = tok_res.json()
    access_token = tok["access_token"]
    refresh_token = tok["refresh_token"]
    assert access_token.startswith("boule_oa_")
    assert refresh_token.startswith("boule_or_")

    # Replay of same code MUST fail
    replay = c.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )
    assert replay.status_code == 400

    # 7. Use OAuth access token on BOTH REST /api/agent/tasks AND MCP /mcp!
    owner_client.create_card("OAuth web agent research task", title="OAuth Test")
    oa_hdr = {"Authorization": f"Bearer {access_token}"}

    tasks = c.get("/api/agent/tasks", headers=oa_hdr)
    assert tasks.status_code == 200
    assert tasks.json()["total"] == 1

    mcp_res = c.post(
        "/mcp",
        headers={**oa_hdr, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert mcp_res.status_code == 200
    assert "tools" in mcp_res.json()["result"]

    # 8. Refresh token rotation: old access & refresh revoked, new access works
    ref_res = c.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": refresh_token,
        },
    )
    assert ref_res.status_code == 200
    new_access = ref_res.json()["access_token"]
    assert c.get("/api/agent/tasks", headers=oa_hdr).status_code == 401
    assert c.get("/api/agent/tasks", headers={"Authorization": f"Bearer {new_access}"}).status_code == 200

    # 9. Disabling bound Agent revokes OAuth access token immediately
    owner_client.patch(f"/api/owner/agents/{agent_id}", json={"enabled": False})
    assert c.get("/api/agent/tasks", headers={"Authorization": f"Bearer {new_access}"}).status_code == 401
