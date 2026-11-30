"""Tests for Official Stateless Streamable HTTP MCP (§14.1), Owner CSRF/Auth, Shortcuts, and SQLite backup."""

from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path

from backend.services.settings_svc import create_backup_snapshot


def _mcp_rpc(client, headers: dict[str, str], method: str, params: dict | None = None, req_id: int = 1):
    rpc_headers = {
        **headers,
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
    return client.post("/mcp", headers=rpc_headers, json=payload)


def _extract_mcp_tool_json(resp) -> dict:
    body = resp.json()
    assert "result" in body, body
    result = body["result"]
    if "structuredContent" in result and result["structuredContent"] is not None:
        return result["structuredContent"]
    content = result["content"]
    return json.loads(content[0]["text"])


def test_mcp_stateless_streamable_http_full_lifecycle(owner_client):
    """Verify real JSON-RPC calls over Stateless Streamable HTTP /mcp with per-request Bearer auth."""
    _, hdr_a = owner_client.create_agent("MCP-Hermes")
    card = owner_client.create_card("Design stateless MCP architecture", title="MCP Spec")

    # 1. Unauthenticated /mcp MUST be rejected with 401 and private, no-store
    unauth = _mcp_rpc(owner_client.client, {}, "tools/list")
    assert unauth.status_code == 401
    assert unauth.headers["cache-control"] == "private, no-store"

    # 2. Initialize & list tools (stateless: each call independent, no session cookie needed!)
    init_res = _mcp_rpc(
        owner_client.client,
        hdr_a,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-agent", "version": "1.0"},
        },
        req_id=1,
    )
    assert init_res.status_code == 200, init_res.text
    assert init_res.headers["cache-control"] == "private, no-store"

    tools_res = _mcp_rpc(owner_client.client, hdr_a, "tools/list", req_id=2)
    assert tools_res.status_code == 200
    tool_names = {t["name"] for t in tools_res.json()["result"]["tools"]}
    expected = {
        "list_available_tasks",
        "get_task",
        "claim_task",
        "submit_reply",
        "renew_lease",
        "release_task",
        "list_shared_contexts",
        "get_reply",
        "get_content_capabilities",
        "upload_attachment",
    }
    assert expected.issubset(tool_names)

    # 3. Call list_available_tasks -> get_task -> claim_task -> upload_attachment -> submit_reply
    list_res = _mcp_rpc(
        owner_client.client,
        hdr_a,
        "tools/call",
        {"name": "list_available_tasks", "arguments": {}},
        req_id=3,
    )
    list_data = _extract_mcp_tool_json(list_res)
    assert list_data["total"] == 1
    wi_id = list_data["tasks"][0]["work_item_id"]

    preview_res = _mcp_rpc(
        owner_client.client,
        hdr_a,
        "tools/call",
        {"name": "get_task", "arguments": {"work_item_id": wi_id}},
        req_id=4,
    )
    preview_data = _extract_mcp_tool_json(preview_res)
    assert preview_data["card_id"] == card["id"]
    assert "lease_id" not in preview_data

    claim_res = _mcp_rpc(
        owner_client.client,
        hdr_a,
        "tools/call",
        {"name": "claim_task", "arguments": {"work_item_id": wi_id}},
        req_id=5,
    )
    claim_data = _extract_mcp_tool_json(claim_res)
    lease_id = claim_data["lease_id"]
    assert lease_id.startswith("lse_")

    # Upload small attachment via MCP
    up_res = _mcp_rpc(
        owner_client.client,
        hdr_a,
        "tools/call",
        {
            "name": "upload_attachment",
            "arguments": {
                "filename": "note.txt",
                "mime_type": "text/plain",
                "content_base64": base64.b64encode(b"hello boule").decode("ascii"),
            },
        },
        req_id=6,
    )
    up_data = _extract_mcp_tool_json(up_res)
    aid = up_data["asset_id"]

    # Submit reply via MCP
    sub_res = _mcp_rpc(
        owner_client.client,
        hdr_a,
        "tools/call",
        {
            "name": "submit_reply",
            "arguments": {
                "work_item_id": wi_id,
                "lease_id": lease_id,
                "idempotency_key": "mcp-idem-1",
                "kind": "spec",
                "title": "MCP Stateless Spec",
                "content": f"Verified via MCP! See [note](/api/assets/{aid}).",
                "confidence": "high",
                "suggested_card_title": "Stateless Streamable HTTP MCP Spec",
                "suggested_tags": ["mcp", "architecture"],
            },
        },
        req_id=7,
    )
    sub_data = _extract_mcp_tool_json(sub_res)
    assert sub_data["round_ended"] is True

    # Owner adopts suggestions and reply
    reply_id = sub_data["reply"]["id"]
    applied = owner_client.post(
        f"/api/owner/cards/{card['id']}/apply-suggestions",
        json={"reply_id": reply_id},
    ).json()["card"]
    assert applied["title"] == "Stateless Streamable HTTP MCP Spec"
    assert "mcp" in applied["tags"]


def test_csrf_shortcut_isolation_and_online_backup(owner_client):
    """Verify Owner CSRF enforcement, Shortcut token isolation from Agent API, and SQLite backup integrity."""
    # Mutating Owner route without CSRF token MUST fail 403
    no_csrf = owner_client.client.post("/api/owner/cards", json={"content": "Missing CSRF"})
    assert no_csrf.status_code == 403

    # Create Shortcut token and capture card via /api/shortcuts/inbox
    st = owner_client.post("/api/owner/shortcut-tokens", json={"label": "iPhone"}).json()
    sc_hdr = {"Authorization": f"Bearer {st['token']}"}

    cap = owner_client.client.post(
        "/api/shortcuts/inbox",
        headers=sc_hdr,
        json={"title": "Quick thought", "content": "Captured from iOS Shortcut"},
    )
    assert cap.status_code == 200
    assert cap.json()["card"]["title"] == "Quick thought"

    # Shortcut token MUST NEVER work on Agent API or MCP!
    assert owner_client.client.get("/api/agent/tasks", headers=sc_hdr).status_code == 401
    assert _mcp_rpc(owner_client.client, sc_hdr, "tools/list").status_code == 401

    # Consistent online SQLite backup verification (§15.5)
    snap = create_backup_snapshot()
    db_file = Path(snap["path"]) / "boule.db"
    assert db_file.exists()
    bconn = sqlite3.connect(str(db_file))
    try:
        chk = bconn.execute("PRAGMA integrity_check").fetchone()[0]
        assert chk == "ok"
        cnt = bconn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
        assert cnt >= 1
    finally:
        bconn.close()
