"""Tests for §6 auto research limits, §7 blind review & grants/revocation, §8 manual review & Owner preemption."""

from __future__ import annotations


def test_blind_isolation_auto_limit_and_claim_limit(owner_client, clock):
    """§6.2–6.5, §7.2, §9.2, §20.1, §20.2."""
    agent_a_id, hdr_a = owner_client.create_agent("Agent-A")
    agent_b_id, hdr_b = owner_client.create_agent("Agent-B")
    agent_c_id, hdr_c = owner_client.create_agent("Agent-C")

    c1 = owner_client.create_card("Card 1: Compare WAL vs rollback journal")
    c2 = owner_client.create_card("Card 2: Second card for claim limit test")

    # Agent A discovers both cards and claims Card 1
    tasks_a = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"]
    assert len(tasks_a) == 2
    wi1 = next(t["work_item_id"] for t in tasks_a if t["card_id"] == c1["id"])
    wi2 = next(t["work_item_id"] for t in tasks_a if t["card_id"] == c2["id"])

    claim1 = owner_client.client.post(f"/api/agent/tasks/{wi1}/claim", headers=hdr_a)
    assert claim1.status_code == 200

    # §9.2: Default agent_auto_claim_limit = 1 blocks claiming Card 2 while Card 1 is active
    claim2_blocked = owner_client.client.post(f"/api/agent/tasks/{wi2}/claim", headers=hdr_a)
    assert claim2_blocked.status_code == 409
    assert claim2_blocked.json()["error"]["code"] == "CLAIM_LIMIT_REACHED"

    # Agent A submits Card 1 with need_second_opinion -> atomically creates 2nd free work item
    rep_a = owner_client.client.post(
        f"/api/agent/tasks/{wi1}/submit",
        headers=hdr_a,
        json={
            "lease_id": claim1.json()["lease_id"],
            "idempotency_key": "c1-a",
            "kind": "research",
            "title": "Agent A Secret Findings",
            "content": "SECRET_ALPHA_CONCLUSION",
            "confidence": "need_second_opinion",
            "sources": ["https://secret-source.example"],
            "uncertainties": ["Edge case X"],
        },
    ).json()["reply"]

    # Card 1 must now be in 'waiting_second_opinion'
    assert owner_client.get(f"/api/owner/cards/{c1['id']}").json()["card"]["swimlane"] == "waiting_second_opinion"

    # Agent A cannot discover Card 1 again (already submitted in this auto round!)
    tasks_a_after = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"]
    assert all(t["card_id"] != c1["id"] for t in tasks_a_after)

    # Agent B discovers Card 1's second-opinion work item, and CANNOT see Agent A's reply!
    tasks_b = owner_client.client.get("/api/agent/tasks", headers=hdr_b).json()["tasks"]
    wi1_second = next(t["work_item_id"] for t in tasks_b if t["card_id"] == c1["id"])
    preview_b = owner_client.client.get(f"/api/agent/tasks/{wi1_second}", headers=hdr_b).json()
    assert preview_b["authorized_context"]["replies"] == []
    assert "SECRET_ALPHA_CONCLUSION" not in str(preview_b)

    # ID enumeration defense: Agent B querying Agent A's reply directly gets 404
    enum_r = owner_client.client.get(f"/api/agent/replies/{rep_a['id']}", headers=hdr_b)
    assert enum_r.status_code == 404

    # Agent B claims & submits -> reaches auto_review_limit = 2 -> round closes!
    claim_b = owner_client.client.post(f"/api/agent/tasks/{wi1_second}/claim", headers=hdr_b).json()
    sub_b = owner_client.client.post(
        f"/api/agent/tasks/{wi1_second}/submit",
        headers=hdr_b,
        json={
            "lease_id": claim_b["lease_id"],
            "idempotency_key": "c1-b",
            "kind": "research",
            "title": "Agent B Findings",
            "content": "Independent analysis B.",
            "confidence": "need_second_opinion",  # Even if need_second_opinion, cap=2 ends round!
        },
    )
    assert sub_b.status_code == 200
    assert sub_b.json()["round_ended"] is True
    assert sub_b.json()["end_reason"] == "auto_review_limit_reached"

    # Agent C CANNOT discover Card 1 after cap reached
    tasks_c = owner_client.client.get("/api/agent/tasks", headers=hdr_c).json()["tasks"]
    assert all(t["card_id"] != c1["id"] for t in tasks_c)

    # Manual synthesis invite to Agent C bypasses auto_review_limit AND works even if Agent C has auto claims!
    mr = owner_client.post(
        f"/api/owner/cards/{c1['id']}/rounds/manual",
        json={
            "mode": "synthesis",
            "participant_agent_ids": [agent_c_id],
            "shared_reply_ids": [rep_a["id"], sub_b.json()["reply"]["id"]],
            "instructions": "Synthesize both proposals.",
        },
    )
    assert mr.status_code == 200
    wi_c = mr.json()["round"]["work_item_ids"][0]
    claim_c = owner_client.client.post(f"/api/agent/tasks/{wi_c}/claim", headers=hdr_c).json()
    assert len(claim_c["authorized_context"]["replies"]) == 2


def test_private_forever_notes_and_grant_revocation_cancels_work_item(owner_client):
    """§4.6, §7.3, §7.4: private_forever notes cannot be granted; revoking grant cancels dependent work items."""
    agent_a_id, hdr_a = owner_client.create_agent("Agent-A")
    agent_b_id, hdr_b = owner_client.create_agent("Agent-B")
    card = owner_client.create_card("Security review card", auto_research_enabled=False)

    priv_note = owner_client.post(
        f"/api/owner/cards/{card['id']}/notes",
        json={"title": "Private Audit", "content": "Only for Owner eyes", "visibility": "private_forever"},
    ).json()["note"]
    grant_note = owner_client.post(
        f"/api/owner/cards/{card['id']}/notes",
        json={"title": "Constraints", "content": "Budget <= 50ms p99", "visibility": "grantable"},
    ).json()["note"]

    # Attempting to grant private_forever note via grants OR manual round MUST fail with 403!
    bad_g = owner_client.post(
        f"/api/owner/cards/{card['id']}/grants",
        json={"agent_ids": [agent_a_id], "owner_note_ids": [priv_note["id"]]},
    )
    assert bad_g.status_code == 403

    bad_r = owner_client.post(
        f"/api/owner/cards/{card['id']}/rounds/manual",
        json={
            "mode": "review",
            "participant_agent_ids": [agent_a_id],
            "shared_note_ids": [priv_note["id"]],
        },
    )
    assert bad_r.status_code == 403

    # Read-only grant of grantable note to Agent B -> visible in list_shared_contexts, NOT claimable
    ro = owner_client.post(
        f"/api/owner/cards/{card['id']}/grants",
        json={"agent_ids": [agent_b_id], "owner_note_ids": [grant_note["id"]]},
    )
    assert ro.status_code == 200
    shared_b = owner_client.client.get("/api/agent/shared-contexts", headers=hdr_b).json()["shared_contexts"]
    assert len(shared_b) == 1
    assert shared_b[0]["owner_notes"][0]["id"] == grant_note["id"]
    assert owner_client.client.get("/api/agent/tasks", headers=hdr_b).json()["tasks"] == []

    # Start manual round for Agent A depending on grant_note
    mr = owner_client.post(
        f"/api/owner/cards/{card['id']}/rounds/manual",
        json={
            "mode": "review",
            "participant_agent_ids": [agent_a_id],
            "shared_note_ids": [grant_note["id"]],
        },
    )
    assert mr.status_code == 200
    wi_a = mr.json()["round"]["work_item_ids"][0]
    lease_a = owner_client.client.post(f"/api/agent/tasks/{wi_a}/claim", headers=hdr_a).json()["lease_id"]

    # Revoke grant_note for Agent A -> MUST cancel Agent A's claimed work item, invalidate lease, & close round!
    grants = owner_client.get(f"/api/owner/cards/{card['id']}/grants").json()["grants"]
    note_grant = next(
        g for g in grants if g["agent_id"] == agent_a_id and g["target_type"] == "owner_note" and g["target_id"] == grant_note["id"]
    )
    rev = owner_client.post(f"/api/owner/grants/{note_grant['id']}/revoke")
    assert rev.status_code == 200
    assert wi_a in rev.json()["cancelled_work_item_ids"]
    assert len(rev.json()["closed_round_ids"]) == 1

    # Old lease CANNOT submit!
    sub = owner_client.client.post(
        f"/api/agent/tasks/{wi_a}/submit",
        headers=hdr_a,
        json={
            "lease_id": lease_a,
            "idempotency_key": "after-revoke",
            "kind": "review",
            "title": "Blocked",
            "content": "Should fail.",
        },
    )
    assert sub.status_code == 409


def test_parallel_competition_and_owner_preemption(owner_client):
    """§8.3, §8.6, §20.3, §20.4: Parallel competition round + Owner preemption confirmation."""
    agent_a_id, hdr_a = owner_client.create_agent("Agent-A")
    agent_b_id, hdr_b = owner_client.create_agent("Agent-B")
    card = owner_client.create_card("Parallel competition test")

    # Agent A claims auto work item -> Owner tries to start manual competition without confirm_preemption -> 409!
    wi_auto = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]
    auto_lease = owner_client.client.post(f"/api/agent/tasks/{wi_auto}/claim", headers=hdr_a).json()["lease_id"]

    blocked = owner_client.post(
        f"/api/owner/cards/{card['id']}/rounds/manual",
        json={
            "mode": "competition",
            "participant_agent_ids": [agent_a_id, agent_b_id],
            "confirm_preemption": False,
        },
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "PREEMPTION_CONFIRMATION_REQUIRED"
    assert blocked.json()["error"]["details"]["active_lease_count"] == 1

    # Confirm preemption -> cancels old auto round & starts manual competition round
    ok = owner_client.post(
        f"/api/owner/cards/{card['id']}/rounds/manual",
        json={
            "mode": "competition",
            "participant_agent_ids": [agent_a_id, agent_b_id],
            "confirm_preemption": True,
        },
    )
    assert ok.status_code == 200
    wi_comp_a, wi_comp_b = ok.json()["round"]["work_item_ids"]

    # Old auto lease MUST fail
    stale = owner_client.client.post(
        f"/api/agent/tasks/{wi_auto}/submit",
        headers=hdr_a,
        json={
            "lease_id": auto_lease,
            "idempotency_key": "stale-preempt",
            "kind": "research",
            "title": "Stale",
            "content": "Stale.",
            "confidence": "high",
        },
    )
    assert stale.status_code == 409

    # Both Agent A and Agent B claim & work in parallel
    ca = owner_client.client.post(f"/api/agent/tasks/{wi_comp_a}/claim", headers=hdr_a).json()
    cb = owner_client.client.post(f"/api/agent/tasks/{wi_comp_b}/claim", headers=hdr_b).json()

    # Agent A submits -> MUST NOT close Agent B's work item or round!
    sa = owner_client.client.post(
        f"/api/agent/tasks/{wi_comp_a}/submit",
        headers=hdr_a,
        json={
            "lease_id": ca["lease_id"],
            "idempotency_key": "comp-a",
            "kind": "solution",
            "title": "Solution A",
            "content": "Sealed A",
        },
    )
    assert sa.status_code == 200
    assert sa.json()["round_ended"] is False

    # Agent B still cannot see A's new reply (sealed within round, §8.3) and can submit cleanly
    rb_task = owner_client.client.get(f"/api/agent/tasks/{wi_comp_b}", headers=hdr_b).json()
    assert "Sealed A" not in str(rb_task)
    sb = owner_client.client.post(
        f"/api/agent/tasks/{wi_comp_b}/submit",
        headers=hdr_b,
        json={
            "lease_id": cb["lease_id"],
            "idempotency_key": "comp-b",
            "kind": "solution",
            "title": "Solution B",
            "content": "Sealed B",
        },
    )
    assert sb.status_code == 200
    assert sb.json()["round_ended"] is True
    assert owner_client.get(f"/api/owner/cards/{card['id']}").json()["card"]["swimlane"] == "resolved_pending_review"
