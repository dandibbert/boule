"""Errata E1 & §5.3 dynamic swimlane boundary tests."""

from __future__ import annotations


def test_e1_stop_auto_research_with_zero_replies_stays_pending(owner_client):
    """E1 Acceptance Test 1:
    New card -> stop auto research with 0 replies -> card remains in 'pending' (NOT resolved_pending_review),
    shows auto_research_paused_hint, and no claimable work item exists.
    """
    _, hdr_a = owner_client.create_agent("Hermes-A")
    card = owner_client.create_card("Research E1 zero reply boundary", title="E1 Zero")
    assert card["swimlane"] == "pending"

    # Stop auto research while no replies exist
    stop_res = owner_client.post(
        f"/api/owner/cards/{card['id']}/auto-research/stop",
        json={"confirm_preemption": True},
    )
    assert stop_res.status_code == 200
    updated = stop_res.json()["card"]
    assert updated["swimlane"] == "pending"
    assert updated["auto_research_paused_hint"] is True
    assert updated["active_round"] is None

    # Must NOT generate any claimable work item for agents
    avail = owner_client.client.get("/api/agent/tasks", headers=hdr_a)
    assert avail.status_code == 200
    assert avail.json()["tasks"] == []


def test_e1_card_with_formal_reply_after_research_ends_enters_resolved_pending_review(owner_client):
    """E1 Acceptance Test 2:
    Card with >=1 formal reply after ending research enters 'resolved_pending_review'.
    """
    _, hdr_a = owner_client.create_agent("Athena-A")
    card = owner_client.create_card("Research E1 completed card", title="E1 Done")

    tasks = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"]
    wi_id = tasks[0]["work_item_id"]

    claim = owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_a).json()
    # While claimed -> researching
    detail_mid = owner_client.get(f"/api/owner/cards/{card['id']}").json()["card"]
    assert detail_mid["swimlane"] == "researching"

    sub = owner_client.client.post(
        f"/api/agent/tasks/{wi_id}/submit",
        headers=hdr_a,
        json={
            "lease_id": claim["lease_id"],
            "idempotency_key": "k1",
            "kind": "research",
            "title": "Findings",
            "content": "Comprehensive findings.",
            "confidence": "high",
        },
    )
    assert sub.status_code == 200

    detail_done = owner_client.get(f"/api/owner/cards/{card['id']}").json()["card"]
    assert detail_done["active_round"] is None
    assert detail_done["total_reply_count"] == 1
    assert detail_done["swimlane"] == "resolved_pending_review"


def test_soft_expired_first_work_item_returns_to_pending_dynamically(owner_client, clock):
    """§5.3 & §20.3: Soft expiry dynamically reverts 'researching' -> 'pending' without any sync job."""
    _, hdr_a = owner_client.create_agent("Apollo-A")
    card = owner_client.create_card("Soft expiry swimlane check")
    wi_id = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]

    owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_a)
    assert owner_client.get(f"/api/owner/cards/{card['id']}").json()["card"]["swimlane"] == "researching"

    # Advance past 30-min lease TTL
    clock.advance(minutes=31)
    detail = owner_client.get(f"/api/owner/cards/{card['id']}").json()["card"]
    assert detail["swimlane"] == "pending"
    assert detail["badges"]["active_lease_count"] == 0
    assert detail["badges"]["soft_expired_count"] == 1
