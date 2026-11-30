"""Tests for hosted dynamic /skill.md and Agent Self-Enrollment (Device/Pairing Flow)."""

from __future__ import annotations


def test_hosted_skill_md_injects_live_origin(owner_client):
    c = owner_client.client

    r = c.get("/skill.md")
    assert r.status_code == 200
    assert "text/markdown" in r.headers.get("content-type", "")
    assert "http://testserver/mcp" in r.text
    assert "http://testserver/api/agent/enroll" in r.text
    assert "<your-boule-host>" not in r.text

    # Respects reverse-proxy forwarded headers too
    r_proxied = c.get(
        "/api/skill.md",
        headers={
            "x-forwarded-proto": "https",
            "x-forwarded-host": "boule.example.org",
        },
    )
    assert r_proxied.status_code == 200
    assert "https://boule.example.org/mcp" in r_proxied.text
    assert "https://boule.example.org/api/agent/enroll" in r_proxied.text


def test_agent_self_enrollment_full_lifecycle_and_single_delivery(owner_client):
    c = owner_client.client

    # 1. Autonomous Agent submits unauthenticated enrollment request
    enr_res = c.post(
        "/api/agent/enroll",
        json={
            "name": "Hermes-Local",
            "model_info": "Claude-Opus",
            "harness_info": "Hermes CLI",
            "runtime_env": "local",
            "description": "Local server ops and coding agent",
            "specialties": ["ops", "python"],
        },
    )
    assert enr_res.status_code == 201
    enr = enr_res.json()
    device_code = enr["device_code"]
    user_code = enr["user_code"]
    enrollment_id = enr["enrollment_id"]
    assert device_code.startswith("boule_dev_")
    assert enr["verification_url"] == f"http://testserver/approve/{user_code}"
    assert enr["status"] == "pending"

    # 2. Polling before approval returns pending (never a token)
    p1 = c.post("/api/agent/enroll/poll", json={"device_code": device_code})
    assert p1.status_code == 200
    assert p1.json()["status"] == "pending"
    assert "token" not in p1.json()

    # 3. Owner sees it in list and can look up by user_code (even without hyphen)
    lst = owner_client.get("/api/owner/enrollments")
    assert lst.status_code == 200
    assert lst.json()["pending_count"] == 1

    by_code = owner_client.get(f"/api/owner/enrollments/by-code/{user_code.replace('-', '').lower()}")
    assert by_code.status_code == 200
    assert by_code.json()["enrollment"]["proposed_name"] == "Hermes-Local"
    assert by_code.json()["enrollment"]["runtime_env"] == "local"

    # 4. Owner approves and overrides name/runtime_env if desired
    dec = owner_client.post(
        f"/api/owner/enrollments/{enrollment_id}/decision",
        json={
            "decision": "approve",
            "bind_mode": "new",
            "name": "Hermes-Bero",
            "runtime_env": "local",
        },
    )
    assert dec.status_code == 200
    assert dec.json()["enrollment"]["status"] == "approved"
    approved_agent_id = dec.json()["enrollment"]["approved_agent_id"]
    assert approved_agent_id

    # 5. Polling now atomically delivers the one-time Bearer token & MCP config
    p2 = c.post("/api/agent/enroll/poll", json={"device_code": device_code})
    assert p2.status_code == 200
    body = p2.json()
    assert body["status"] == "approved"
    assert body["agent_id"] == approved_agent_id
    assert body["agent_name"] == "Hermes-Bero"
    assert body["runtime_env"] == "local"
    token = body["token"]
    assert token.startswith("boule_ag_")
    assert body["mcp_url"] == "http://testserver/mcp"
    assert body["mcp_config"]["boule"]["headers"]["Authorization"] == f"Bearer {token}"

    # 6. Second poll NEVER leaks the token again (consumed)
    p3 = c.post("/api/agent/enroll/poll", json={"device_code": device_code})
    assert p3.status_code == 200
    assert p3.json()["status"] == "consumed"
    assert "token" not in p3.json()

    # 7. Issued token works against both REST Agent API and MCP endpoint
    tasks_res = c.get("/api/agent/tasks", headers={"Authorization": f"Bearer {token}"})
    assert tasks_res.status_code == 200

    mcp_res = c.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert mcp_res.status_code == 200
    assert "result" in mcp_res.json()


def test_agent_enrollment_deny_and_bind_existing(owner_client):
    c = owner_client.client

    # Create an existing agent first
    ag = owner_client.post(
        "/api/owner/agents",
        json={"name": "Existing-Codex", "runtime_env": "local"},
    ).json()["agent"]

    # Enrollment 1: denied
    r1 = c.post("/api/agent/enroll", json={"name": "Unknown-Bot", "runtime_env": "cloud"}).json()
    dec1 = owner_client.post(
        f"/api/owner/enrollments/{r1['enrollment_id']}/decision",
        json={"decision": "deny"},
    )
    assert dec1.status_code == 200
    assert dec1.json()["enrollment"]["status"] == "denied"

    p_denied = c.post("/api/agent/enroll/poll", json={"device_code": r1["device_code"]}).json()
    assert p_denied["status"] == "denied"
    assert "token" not in p_denied

    # Enrollment 2: bind to existing agent
    r2 = c.post("/api/agent/enroll", json={"name": "Codex-Laptop", "runtime_env": "local"}).json()
    dec2 = owner_client.post(
        f"/api/owner/enrollments/{r2['enrollment_id']}/decision",
        json={"decision": "approve", "bind_mode": "existing", "agent_id": ag["id"]},
    )
    assert dec2.status_code == 200
    p_bound = c.post("/api/agent/enroll/poll", json={"device_code": r2["device_code"]}).json()
    assert p_bound["status"] == "approved"
    assert p_bound["agent_id"] == ag["id"]
    assert p_bound["agent_name"] == "Existing-Codex"
    assert p_bound["token"].startswith("boule_ag_")
