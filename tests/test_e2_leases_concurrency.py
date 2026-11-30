"""Errata E2 (soft vs hard lease invalidation), §9 concurrency races, and §9.8 idempotency tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from backend.database import read_connection


def test_e2_natural_timeout_allows_grace_submission_and_preserves_claimed_row(owner_client, clock):
    """E2 Acceptance Test 1:
    Natural timeout keeps status='claimed' & lease_id and allows grace submission if not reclaimed.
    """
    _, hdr_a = owner_client.create_agent("Agent-A")
    owner_client.create_card("Grace submission test")
    wi_id = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]
    claim = owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_a).json()
    lease_id = claim["lease_id"]

    clock.advance(minutes=45)

    # DB row must still be physically 'claimed' with original lease_id (E2)
    with read_connection() as conn:
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (wi_id,)).fetchone()
        assert wi["status"] == "claimed"
        assert wi["lease_id"] == lease_id

    # renew_lease MUST fail after soft expiry (§9.7)
    renew = owner_client.client.post(
        f"/api/agent/tasks/{wi_id}/renew",
        headers=hdr_a,
        json={"lease_id": lease_id},
    )
    assert renew.status_code == 409
    assert renew.json()["error"]["code"] == "LEASE_EXPIRED"

    # Grace submission MUST succeed when not yet reclaimed
    sub = owner_client.client.post(
        f"/api/agent/tasks/{wi_id}/submit",
        headers=hdr_a,
        json={
            "lease_id": lease_id,
            "idempotency_key": "grace-1",
            "kind": "research",
            "title": "Late but valid",
            "content": "Completed after soft expiry.",
            "confidence": "high",
        },
    )
    assert sub.status_code == 200, sub.text


def test_e2_voluntary_release_hard_invalidates_even_before_reclaim(owner_client):
    """E2 Acceptance Test 2:
    Voluntary release sets status='available', lease_id=NULL and rejects old lease even before anyone reclaims.
    """
    _, hdr_a = owner_client.create_agent("Agent-A")
    owner_client.create_card("Voluntary release test")
    wi_id = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]
    lease_id = owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_a).json()["lease_id"]

    rel = owner_client.client.post(
        f"/api/agent/tasks/{wi_id}/release",
        headers=hdr_a,
        json={"lease_id": lease_id, "reason": "busy"},
    )
    assert rel.status_code == 200

    with read_connection() as conn:
        wi = conn.execute("SELECT * FROM work_items WHERE id = ?", (wi_id,)).fetchone()
        assert wi["status"] == "available"
        assert wi["lease_id"] is None
        assert wi["lease_expires_at"] is None
        assert wi["claimed_by_agent_id"] is None

    # Submitting with old lease MUST fail even though nobody reclaimed it!
    sub = owner_client.client.post(
        f"/api/agent/tasks/{wi_id}/submit",
        headers=hdr_a,
        json={
            "lease_id": lease_id,
            "idempotency_key": "after-release",
            "kind": "research",
            "title": "Stale",
            "content": "Should fail.",
            "confidence": "high",
        },
    )
    assert sub.status_code == 409
    assert sub.json()["error"]["code"] == "LEASE_REPLACED"


def test_e2_owner_force_release_hard_invalidates(owner_client):
    """E2 Acceptance Test 3: Owner force release rejects old lease submission."""
    _, hdr_a = owner_client.create_agent("Agent-A")
    owner_client.create_card("Force release test")
    wi_id = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]
    lease_id = owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_a).json()["lease_id"]

    fr = owner_client.post(f"/api/owner/work-items/{wi_id}/force-release")
    assert fr.status_code == 200

    sub = owner_client.client.post(
        f"/api/agent/tasks/{wi_id}/submit",
        headers=hdr_a,
        json={
            "lease_id": lease_id,
            "idempotency_key": "after-force",
            "kind": "research",
            "title": "Stale",
            "content": "Must fail.",
            "confidence": "high",
        },
    )
    assert sub.status_code == 409
    assert sub.json()["error"]["code"] == "LEASE_REPLACED"


def test_e2_disable_and_reenable_agent_never_restores_old_lease(owner_client):
    """E2 Acceptance Test 4:
    Disabling an agent hard-invalidates its lease; re-enabling the agent MUST NOT restore old lease validity.
    """
    agent_id, hdr_a = owner_client.create_agent("Agent-A")
    owner_client.create_card("Disable re-enable test")
    wi_id = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]
    lease_id = owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_a).json()["lease_id"]

    # Disable agent
    assert owner_client.patch(f"/api/owner/agents/{agent_id}", json={"enabled": False}).status_code == 200
    # Re-enable agent
    assert owner_client.patch(f"/api/owner/agents/{agent_id}", json={"enabled": True}).status_code == 200

    # Old lease MUST remain permanently dead
    sub = owner_client.client.post(
        f"/api/agent/tasks/{wi_id}/submit",
        headers=hdr_a,
        json={
            "lease_id": lease_id,
            "idempotency_key": "after-disable",
            "kind": "research",
            "title": "Zombie",
            "content": "Must never succeed.",
            "confidence": "high",
        },
    )
    assert sub.status_code == 409
    assert sub.json()["error"]["code"] == "LEASE_REPLACED"


def test_concurrency_dual_claim_and_grace_vs_reclaim_race(owner_client, clock):
    """§20.3: Concurrent claim by 2 agents -> exactly 1 succeeds.
    Concurrent grace submission vs reclaim after soft expiry -> exactly 1 succeeds.
    """
    _, hdr_a = owner_client.create_agent("Agent-A")
    _, hdr_b = owner_client.create_agent("Agent-B")
    owner_client.create_card("Concurrent claim race")
    wi_id = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]

    def do_claim(hdrs):
        return owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdrs)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(do_claim, hdr_a)
        f2 = pool.submit(do_claim, hdr_b)
        r1, r2 = f1.result(), f2.result()

    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409]

    winner_hdr = hdr_a if r1.status_code == 200 else hdr_b
    loser_hdr = hdr_b if r1.status_code == 200 else hdr_a
    winner_lease = (r1 if r1.status_code == 200 else r2).json()["lease_id"]

    # Now advance past soft expiry and race grace submission vs reclaim!
    clock.advance(minutes=35)

    def do_grace():
        return owner_client.client.post(
            f"/api/agent/tasks/{wi_id}/submit",
            headers=winner_hdr,
            json={
                "lease_id": winner_lease,
                "idempotency_key": "race-grace",
                "kind": "research",
                "title": "Grace",
                "content": "Grace submission content",
                "confidence": "high",
            },
        )

    def do_reclaim():
        return owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=loser_hdr)

    with ThreadPoolExecutor(max_workers=2) as pool:
        fg = pool.submit(do_grace)
        fr = pool.submit(do_reclaim)
        rg, rr = fg.result(), fr.result()

    # Exactly one must succeed (200); the other fails with 409 (LEASE_REPLACED) or 404 (round closed & hidden)
    assert [rg.status_code, rr.status_code].count(200) == 1
    loser_code = rr.status_code if rg.status_code == 200 else rg.status_code
    assert loser_code in (404, 409)


def test_idempotency_replay_conflict_and_disabled_auth_guard(owner_client):
    """§9.8 & §20.3:
    - Replaying identical submit_reply after completion returns original reply.
    - Same idempotency_key with changed content returns IDEMPOTENCY_CONFLICT.
    - Disabled agent cannot bypass authentication via idempotency replay.
    """
    agent_id, hdr_a = owner_client.create_agent("Agent-A")
    owner_client.create_card("Idempotency test")
    wi_id = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]
    lease_id = owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_a).json()["lease_id"]

    payload = {
        "lease_id": lease_id,
        "idempotency_key": "idem-xyz",
        "kind": "spec",
        "title": "Initial Spec",
        "content": "# Spec\n\nBody text.",
        "confidence": "high",
    }
    first = owner_client.client.post(f"/api/agent/tasks/{wi_id}/submit", headers=hdr_a, json=payload)
    assert first.status_code == 200
    first_reply_id = first.json()["reply"]["id"]

    # Replay after work item is completed & lease cleared -> MUST still succeed with same reply_id!
    replay = owner_client.client.post(f"/api/agent/tasks/{wi_id}/submit", headers=hdr_a, json=payload)
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["reply"]["id"] == first_reply_id

    # Same key with modified body -> IDEMPOTENCY_CONFLICT
    mutated = dict(payload, content="# Spec\n\nTampered text.")
    conflict = owner_client.client.post(f"/api/agent/tasks/{wi_id}/submit", headers=hdr_a, json=mutated)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Disable agent -> idempotency MUST NOT bypass auth
    owner_client.patch(f"/api/owner/agents/{agent_id}", json={"enabled": False})
    blocked = owner_client.client.post(f"/api/agent/tasks/{wi_id}/submit", headers=hdr_a, json=payload)
    assert blocked.status_code == 401
