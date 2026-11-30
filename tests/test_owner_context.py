"""Tests for Owner Baseline Context Profile and per-card include_owner_context toggle."""

from __future__ import annotations


def test_owner_context_per_card_toggle_and_default_inheritance(owner_client):
    c = owner_client.client

    # 1. Configure Owner baseline context profile (default OFF first)
    profile_text = (
        "GitHub: https://github.com/dandibbert\n"
        "主要 Fork: boule, openclaw-fork\n"
        "部署环境: Bero (Linux VPS, systemd)"
    )
    s_res = owner_client.patch(
        "/api/owner/settings",
        json={
            "owner_context_profile": profile_text,
            "default_include_owner_context": False,
        },
    )
    assert s_res.status_code == 200
    assert s_res.json()["settings"]["owner_context_profile"] == profile_text
    assert s_res.json()["settings"]["default_include_owner_context"] is False

    # Create an agent to inspect tasks
    ag = owner_client.post(
        "/api/owner/agents",
        json={"name": "Local-Reviewer", "runtime_env": "local"},
    ).json()["agent"]
    ag_headers = {"Authorization": f"Bearer {ag['issued_token']['token']}"}

    # 2. Card A omits include_owner_context -> inherits False (privacy-clean)
    card_a = owner_client.post(
        "/api/owner/cards",
        json={"title": "Public research", "content": "Compare SQLite vs DuckDB"},
    ).json()["card"]
    assert card_a["include_owner_context"] is False

    # 3. Card B explicitly opts IN to include_owner_context=True
    card_b = owner_client.post(
        "/api/owner/cards",
        json={
            "title": "Check my forks",
            "content": "看看现在的 fork 里面有没有距离上游更新并且功能有必要补齐的",
            "include_owner_context": True,
        },
    ).json()["card"]
    assert card_b["include_owner_context"] is True

    # 4. list_available_tasks exposes boolean flag ONLY, never raw profile text
    lst = c.get("/api/agent/tasks", headers=ag_headers).json()["tasks"]
    by_card = {t["card_id"]: t for t in lst}
    assert by_card[card_a["id"]]["has_owner_context"] is False
    assert by_card[card_b["id"]]["has_owner_context"] is True
    assert "dandibbert" not in str(lst)

    # 5. get_task on Card A has NO owner_context leaked
    t_a = c.get(f"/api/agent/tasks/{by_card[card_a['id']]['work_item_id']}", headers=ag_headers).json()
    assert t_a["owner_context"] is None
    assert "dandibbert" not in t_a["instructions"]

    # 6. get_task and claim_task on Card B inject owner_context into both field & instructions
    wi_b = by_card[card_b["id"]]["work_item_id"]
    t_b = c.get(f"/api/agent/tasks/{wi_b}", headers=ag_headers).json()
    assert t_b["owner_context"] == profile_text
    assert "dandibbert" in t_b["instructions"]
    assert t_b["card"]["include_owner_context"] is True

    claimed_b = c.post(f"/api/agent/tasks/{wi_b}/claim", headers=ag_headers).json()
    assert claimed_b["owner_context"] == profile_text
    assert "openclaw-fork" in claimed_b["instructions"]

    # 7. Flipping Card A ON dynamically via PATCH immediately exposes owner_context
    upd_a = owner_client.patch(
        f"/api/owner/cards/{card_a['id']}",
        json={"include_owner_context": True},
    )
    assert upd_a.status_code == 200
    assert upd_a.json()["card"]["include_owner_context"] is True

    t_a_after = c.get(f"/api/agent/tasks/{by_card[card_a['id']]['work_item_id']}", headers=ag_headers).json()
    assert t_a_after["owner_context"] == profile_text
    assert "dandibbert" in t_a_after["instructions"]

    # 8. Flipping global default_include_owner_context=True makes new cards opt-in by default,
    #    while explicit include_owner_context=False still overrides it per card.
    owner_client.patch(
        "/api/owner/settings",
        json={"default_include_owner_context": True},
    )
    card_c = owner_client.post(
        "/api/owner/cards",
        json={"content": "Default-on card"},
    ).json()["card"]
    assert card_c["include_owner_context"] is True

    card_d = owner_client.post(
        "/api/owner/cards",
        json={"content": "Explicit opt-out card", "include_owner_context": False},
    ).json()["card"]
    assert card_d["include_owner_context"] is False
