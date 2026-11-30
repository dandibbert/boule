"""Errata E3 (existing asset reuse provenance & live permission enforcement) and §11 asset tests."""

from __future__ import annotations

from backend.services.assets import cleanup_expired_and_orphan_assets

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
SVG_BYTES = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def test_e3_agent_reuses_original_requirement_screenshot_in_spec(owner_client):
    """E3 Acceptance Test 1: Agent can reuse screenshot from original requirement in its Spec."""
    _, hdr_a = owner_client.create_agent("Agent-A")

    up = owner_client.post(
        "/api/assets/upload",
        files={"file": ("diagram.png", PNG_BYTES, "image/png")},
    )
    assert up.status_code == 200
    orig_asset_id = up.json()["asset_id"]

    card = owner_client.create_card(
        content=f"Please analyze this diagram:\n\n![diagram](/api/assets/{orig_asset_id})",
        title="Visual Requirement",
    )

    wi_id = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]
    claim = owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_a).json()

    # Agent A can download the original requirement's screenshot
    dl = owner_client.client.get(f"/api/assets/{orig_asset_id}", headers=hdr_a)
    assert dl.status_code == 200
    assert dl.content == PNG_BYTES
    assert dl.headers["cache-control"] == "private, no-store"

    # Agent A reuses orig_asset_id directly inside its Spec reply without re-uploading
    sub = owner_client.client.post(
        f"/api/agent/tasks/{wi_id}/submit",
        headers=hdr_a,
        json={
            "lease_id": claim["lease_id"],
            "idempotency_key": "spec-reuse",
            "kind": "spec",
            "title": "Architecture Spec",
            "content": f"Referencing original diagram:\n![orig](/api/assets/{orig_asset_id})",
            "confidence": "high",
        },
    )
    assert sub.status_code == 200, sub.text
    att = sub.json()["reply"]["attachments"]
    assert len(att) == 1
    assert att[0]["asset_id"] == orig_asset_id
    assert att[0]["reference_kind"] == "reused"
    assert att[0]["accessible"] is True


def test_e3_cannot_reuse_unauthorized_asset_or_bypass_source_restrictions(owner_client):
    """E3 Acceptance Tests 2, 3, 4:
    - Agent cannot reuse an unauthorized reply's asset.
    - Granting Reply B (which reused Reply A's asset) to Agent C does NOT leak Reply A's asset!
    - Granting Reply A to Agent C allows access; revoking Reply A immediately blocks access via Reply B!
    """
    agent_a_id, hdr_a = owner_client.create_agent("Agent-A")
    agent_b_id, hdr_b = owner_client.create_agent("Agent-B")
    agent_c_id, hdr_c = owner_client.create_agent("Agent-C")

    card = owner_client.create_card(
        "Investigate E3 transitive reuse",
        force_second_opinion_override=True,
    )

    # Agent A uploads its own temp asset and attaches it to Reply A
    up_a = owner_client.client.post(
        "/api/assets/upload",
        headers=hdr_a,
        files={"file": ("secret_a.png", PNG_BYTES, "image/png")},
    )
    assert up_a.status_code == 200
    asset_a = up_a.json()["asset_id"]

    wi_a = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"][0]["work_item_id"]
    claim_a = owner_client.client.post(f"/api/agent/tasks/{wi_a}/claim", headers=hdr_a).json()
    rep_a = owner_client.client.post(
        f"/api/agent/tasks/{wi_a}/submit",
        headers=hdr_a,
        json={
            "lease_id": claim_a["lease_id"],
            "idempotency_key": "rep-a",
            "kind": "research",
            "title": "A Research",
            "content": f"Evidence: ![a](/api/assets/{asset_a})",
            "confidence": "need_second_opinion",
        },
    ).json()["reply"]

    # Blind Agent B tries to reuse Agent A's asset in second opinion -> MUST BE REJECTED!
    wi_b_auto = owner_client.client.get("/api/agent/tasks", headers=hdr_b).json()["tasks"][0]["work_item_id"]
    claim_b_auto = owner_client.client.post(f"/api/agent/tasks/{wi_b_auto}/claim", headers=hdr_b).json()
    bad_reuse = owner_client.client.post(
        f"/api/agent/tasks/{wi_b_auto}/submit",
        headers=hdr_b,
        json={
            "lease_id": claim_b_auto["lease_id"],
            "idempotency_key": "bad-reuse",
            "kind": "research",
            "title": "Sneaky",
            "content": f"Trying to steal: ![a](/api/assets/{asset_a})",
            "confidence": "high",
        },
    )
    assert bad_reuse.status_code == 404

    # Agent B completes blind second opinion cleanly
    owner_client.client.post(
        f"/api/agent/tasks/{wi_b_auto}/submit",
        headers=hdr_b,
        json={
            "lease_id": claim_b_auto["lease_id"],
            "idempotency_key": "clean-b",
            "kind": "research",
            "title": "B Clean",
            "content": "Independent view.",
            "confidence": "high",
        },
    )

    # Owner starts a Review round for Agent B sharing Reply A
    mr = owner_client.post(
        f"/api/owner/cards/{card['id']}/rounds/manual",
        json={
            "mode": "review",
            "participant_agent_ids": [agent_b_id],
            "shared_reply_ids": [rep_a["id"]],
            "instructions": "Review A's findings",
        },
    )
    assert mr.status_code == 200
    wi_b_rev = mr.json()["round"]["work_item_ids"][0]
    claim_b_rev = owner_client.client.post(f"/api/agent/tasks/{wi_b_rev}/claim", headers=hdr_b).json()

    # Now Agent B IS authorized to read Reply A and legally reuses asset_a in Reply B2
    rep_b2 = owner_client.client.post(
        f"/api/agent/tasks/{wi_b_rev}/submit",
        headers=hdr_b,
        json={
            "lease_id": claim_b_rev["lease_id"],
            "idempotency_key": "rev-b2",
            "kind": "review",
            "title": "Review of A",
            "content": f"Annotated figure from A: ![fig](/api/assets/{asset_a})",
        },
    ).json()["reply"]

    # E3 Acceptance Test 3: Owner grants ONLY Reply B2 to Agent C (NOT Reply A!)
    g_b2 = owner_client.post(
        f"/api/owner/cards/{card['id']}/grants",
        json={
            "agent_ids": [agent_c_id],
            "reply_ids": [rep_b2["id"]],
            "include_card_revision": False,
        },
    )
    assert g_b2.status_code == 200

    # Agent C can read Reply B2, BUT asset_a MUST appear inaccessible and download MUST fail!
    c_rep = owner_client.client.get(f"/api/agent/replies/{rep_b2['id']}", headers=hdr_c)
    assert c_rep.status_code == 200
    c_atts = c_rep.json()["attachments"]
    assert len(c_atts) == 1
    assert c_atts[0]["asset_id"] == asset_a
    assert c_atts[0]["accessible"] is False
    assert "url" not in c_atts[0]

    dl_blocked = owner_client.client.get(f"/api/assets/{asset_a}", headers=hdr_c)
    assert dl_blocked.status_code == 404

    # E3 Acceptance Test 4: Now grant Reply A to Agent C -> asset_a becomes accessible;
    # then revoke Reply A -> asset_a MUST become inaccessible again!
    g_a = owner_client.post(
        f"/api/owner/cards/{card['id']}/grants",
        json={
            "agent_ids": [agent_c_id],
            "reply_ids": [rep_a["id"]],
            "include_card_revision": False,
        },
    )
    grant_a_id = g_a.json()["created"][0]["id"]
    assert owner_client.client.get(f"/api/assets/{asset_a}", headers=hdr_c).status_code == 200

    # Revoke Reply A grant
    assert owner_client.post(f"/api/owner/grants/{grant_a_id}/revoke").status_code == 200
    assert owner_client.client.get(f"/api/assets/{asset_a}", headers=hdr_c).status_code == 404


def test_svg_attachment_download_and_temp_ttl_touch_cleanup(owner_client, clock):
    """§11.3, §11.5, §11.7: SVG forced download + sandbox CSP; temp TTL touch & cleanup safety."""
    up_svg = owner_client.post(
        "/api/assets/upload",
        files={"file": ("vector.svg", SVG_BYTES, "image/svg+xml")},
    )
    assert up_svg.status_code == 200
    svg_id = up_svg.json()["asset_id"]

    dl = owner_client.get(f"/api/assets/{svg_id}")
    assert dl.status_code == 200
    assert "attachment" in dl.headers["content-disposition"]
    assert "sandbox" in dl.headers.get("content-security-policy", "")

    # Upload 2 temp PNGs: touch #1 on day 5, leave #2 untouched; attach #3 persistently
    p1 = owner_client.post("/api/assets/upload", files={"file": ("a.png", PNG_BYTES, "image/png")}).json()["asset_id"]
    p2 = owner_client.post("/api/assets/upload", files={"file": ("b.png", PNG_BYTES, "image/png")}).json()["asset_id"]
    p3 = owner_client.post("/api/assets/upload", files={"file": ("c.png", PNG_BYTES, "image/png")}).json()["asset_id"]
    owner_client.create_card(f"Persistent image ![c](/api/assets/{p3})")

    clock.advance(days=5)
    t = owner_client.post("/api/assets/touch", json={"asset_ids": [p1, p3]})
    assert t.status_code == 200
    assert len(t.json()["touched"]) == 1
    assert p3 in t.json()["persistent"]

    # Day 8: p2 expired (not touched), p1 still valid (touched on day 5 -> day 12), p3 persistent
    clock.advance(days=3)
    res = cleanup_expired_and_orphan_assets()
    assert res["expired_marked"] >= 1
    # Session TTL is 7 days (168h), so re-login on day 8
    relogin = owner_client.client.post(
        "/api/auth/login",
        json={"username": "archon", "password": "strong-password-123"},
    )
    assert relogin.status_code == 200
    owner_client.csrf = relogin.json()["csrf_token"]
    assert owner_client.get(f"/api/assets/{p1}").status_code == 200
    assert owner_client.get(f"/api/assets/{p2}").status_code == 404
    assert owner_client.get(f"/api/assets/{p3}").status_code == 200
