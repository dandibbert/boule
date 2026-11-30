"""Tests for fully customizable Agent tags, Policy Tag routing engine (require/exclude), custom card types, and dynamic filters."""

from __future__ import annotations


def test_custom_agent_tags_and_require_exclude_routing_rules(owner_client):
    c = owner_client.client

    # 1. Owner customizes agent_tag_presets, card_types, and policy_tags in Settings
    cur_settings = owner_client.get("/api/owner/settings").json()["settings"]
    custom_presets = [
        *cur_settings["agent_tag_presets"],
        {"tag": "bero", "label": "Bero 服务器", "description": "部署在 Bero 上的本地节点", "tone": "green"},
        {"tag": "mac-mini", "label": "Mac Mini", "description": "桌面主力机", "tone": "violet"},
    ]
    custom_types = [
        *cur_settings["card_types"],
        {"key": "patrol", "label": "日常巡检", "tone": "orange"},
    ]
    custom_policies = [
        *cur_settings["policy_tags"],
        {
            "tag": "bero-only",
            "label": "仅限 Bero 节点",
            "description": "必须同时具备 local 和 bero 标签，且排除 read-only",
            "require_agent_tags": ["local", "bero"],
            "exclude_agent_tags": ["read-only"],
            "directive": "[Bero 节点限定] 仅在 Bero 服务器上执行。",
            "auto_execution_mode": "task",
            "auto_include_owner_context": True,
            "tone": "green",
        },
    ]

    upd = owner_client.patch(
        "/api/owner/settings",
        json={
            "agent_tag_presets": custom_presets,
            "card_types": custom_types,
            "policy_tags": custom_policies,
        },
    )
    assert upd.status_code == 200
    saved = upd.json()["settings"]
    assert any(p["tag"] == "bero" for p in saved["agent_tag_presets"])
    assert any(t["key"] == "patrol" for t in saved["card_types"])
    bero_rule = next(p for p in saved["policy_tags"] if p["tag"] == "bero-only")
    assert bero_rule["require_agent_tags"] == ["local", "bero"]
    assert bero_rule["exclude_agent_tags"] == ["read-only"]
    assert bero_rule["auto_execution_mode"] == "task"
    assert bero_rule["auto_include_owner_context"] is True

    # 2. Create 4 Agents with different custom tag combinations
    ag_bero = owner_client.post(
        "/api/owner/agents",
        json={"name": "Hermes-Bero", "agent_tags": ["local", "bero", "trusted"]},
    ).json()["agent"]
    ag_bero_ro = owner_client.post(
        "/api/owner/agents",
        json={"name": "Hermes-Bero-RO", "agent_tags": ["local", "bero", "read-only"]},
    ).json()["agent"]
    ag_mac = owner_client.post(
        "/api/owner/agents",
        json={"name": "Codex-Mac", "agent_tags": ["local", "mac-mini"]},
    ).json()["agent"]
    ag_cloud = owner_client.post(
        "/api/owner/agents",
        json={"name": "Claude-Web", "agent_tags": ["cloud"]},
    ).json()["agent"]

    assert ag_bero["agent_tags"] == ["local", "bero", "trusted"]
    assert ag_cloud["runtime_env"] == "cloud"

    # 3. Create a card with custom card_type='patrol' and custom policy tag 'bero-only'
    card_res = owner_client.post(
        "/api/owner/cards",
        json={
            "title": "巡检 Bero 服务与 Fork",
            "content": "检查 systemd 服务状态和 GitHub fork 上游更新",
            "card_type": "patrol",
            "execution_mode": "task",
            "include_owner_context": True,
            "tags": ["bero-only", "ops"],
        },
    )
    assert card_res.status_code == 200
    card = card_res.json()["card"]
    assert card["card_type"] == "patrol"

    # 4. ONLY Hermes-Bero matches require=['local','bero'] AND exclude=['read-only']!
    for ag_obj, should_see in [
        (ag_bero, True),
        (ag_bero_ro, False),
        (ag_mac, False),
        (ag_cloud, False),
    ]:
        h = {"Authorization": f"Bearer {ag_obj['issued_token']['token']}"}
        tasks = c.get("/api/agent/tasks", headers=h).json()["tasks"]
        seen_ids = [t["card_id"] for t in tasks]
        if should_see:
            assert card["id"] in seen_ids
            wi_id = next(t["work_item_id"] for t in tasks if t["card_id"] == card["id"])
            detail = c.get(f"/api/agent/tasks/{wi_id}", headers=h).json()
            assert "[Bero 节点限定]" in detail["instructions"]
        else:
            assert card["id"] not in seen_ids

    # 5. Adding 'bero' tag to Codex-Mac dynamically makes the card immediately visible to it!
    upd_mac = owner_client.patch(
        f"/api/owner/agents/{ag_mac['id']}",
        json={"agent_tags": ["local", "mac-mini", "bero"]},
    )
    assert upd_mac.status_code == 200
    assert "bero" in upd_mac.json()["agent"]["agent_tags"]
    mac_tasks = c.get(
        "/api/agent/tasks",
        headers={"Authorization": f"Bearer {ag_mac['issued_token']['token']}"},
    ).json()["tasks"]
    assert any(t["card_id"] == card["id"] for t in mac_tasks)

    # 6. Dynamic Board filter endpoint supports custom card_type, execution_mode, and include_owner_context
    filtered = owner_client.get(
        "/api/owner/cards",
        params={"card_type": "patrol", "execution_mode": "task", "include_owner_context": "true"},
    ).json()["cards"]
    assert [x["id"] for x in filtered] == [card["id"]]

    filtered_empty = owner_client.get(
        "/api/owner/cards",
        params={"card_type": "patrol", "execution_mode": "research"},
    ).json()["cards"]
    assert filtered_empty == []
