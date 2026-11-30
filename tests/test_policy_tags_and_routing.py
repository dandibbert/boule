"""Tests for Policy Tags (no-cloud, local-preferred, one-off-cleanup, code-task), auto-injected directives, and directed candidate pools."""

from __future__ import annotations


def test_no_cloud_filters_cloud_agent_and_injects_directives(owner_client):
    # Create 2 local agents + 1 cloud agent
    r_l1 = owner_client.post("/api/owner/agents", json={"name": "Local-Mac", "runtime_env": "local"}).json()["agent"]
    r_l2 = owner_client.post("/api/owner/agents", json={"name": "Local-Linux", "runtime_env": "local"}).json()["agent"]
    r_cl = owner_client.post("/api/owner/agents", json={"name": "Cloud-Web", "runtime_env": "cloud"}).json()["agent"]

    hdr_l1 = {"Authorization": f"Bearer {r_l1['issued_token']['token']}"}
    hdr_l2 = {"Authorization": f"Bearer {r_l2['issued_token']['token']}"}
    hdr_cl = {"Authorization": f"Bearer {r_cl['issued_token']['token']}"}

    # Create non-spec code task with no-cloud + code-task + one-off-cleanup
    card = owner_client.create_card(
        content="Refactor local build script and remove temporary benchmark files afterwards.",
        title="Local Build Script Refactor",
        execution_mode="task",
        tags=["no-cloud", "code-task", "one-off-cleanup"],
    )
    assert card["execution_mode"] == "task"

    # Cloud agent MUST NOT see this task in discovery
    cloud_tasks = owner_client.client.get("/api/agent/tasks", headers=hdr_cl).json()["tasks"]
    assert cloud_tasks == []

    # Both local agents CAN see it and receive policy tags metadata
    l1_tasks = owner_client.client.get("/api/agent/tasks", headers=hdr_l1).json()["tasks"]
    l2_tasks = owner_client.client.get("/api/agent/tasks", headers=hdr_l2).json()["tasks"]
    assert len(l1_tasks) == 1
    assert len(l2_tasks) == 1
    assert l1_tasks[0]["execution_mode"] == "task"
    assert set(l1_tasks[0]["policy_tags"]) == {"no-cloud", "code-task", "one-off-cleanup"}

    wi_id = l1_tasks[0]["work_item_id"]

    # Cloud agent trying direct ID preview/claim MUST get consistent 404 NOT_FOUND
    assert owner_client.client.get(f"/api/agent/tasks/{wi_id}", headers=hdr_cl).status_code == 404
    assert owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_cl).status_code == 404

    # Local-1 claims and receives auto-injected cleanup & execution directives inside instructions!
    claimed = owner_client.client.post(f"/api/agent/tasks/{wi_id}/claim", headers=hdr_l1).json()
    assert claimed["execution_mode"] == "task"
    assert "一次性清理约束" in claimed["instructions"]
    assert "删除本次在本地生成的全部临时脚本" in claimed["instructions"]
    assert "非 Spec 执行任务" in claimed["instructions"]
    assert len(claimed["policy_directives"]) == 3


def test_directed_candidate_pool_and_custom_policy_tag(owner_client):
    r_a = owner_client.post("/api/owner/agents", json={"name": "Local-A", "runtime_env": "local"}).json()["agent"]
    r_b = owner_client.post("/api/owner/agents", json={"name": "Local-B", "runtime_env": "local"}).json()["agent"]
    r_c = owner_client.post("/api/owner/agents", json={"name": "Local-C", "runtime_env": "local"}).json()["agent"]

    hdr_a = {"Authorization": f"Bearer {r_a['issued_token']['token']}"}
    hdr_b = {"Authorization": f"Bearer {r_b['issued_token']['token']}"}
    hdr_c = {"Authorization": f"Bearer {r_c['issued_token']['token']}"}

    # Add a custom policy tag via settings
    cur_settings = owner_client.get("/api/owner/settings").json()["settings"]
    custom_tags = list(cur_settings["policy_tags"]) + [
        {
            "tag": "strict-pytest",
            "label": "必跑单测",
            "description": "修改代码后必须运行 pytest 并贴出输出",
            "exclude_envs": [],
            "directive": "[测试约束] 交付前必须运行 pytest 并附上通过摘要。",
            "tone": "green",
        }
    ]
    upd = owner_client.patch("/api/owner/settings", json={"policy_tags": custom_tags})
    assert upd.status_code == 200

    # Restrict free-claim pool to [Local-A, Local-B] ONLY (first come first served)
    owner_client.create_card(
        content="Fix parser edge case locally.",
        title="Directed Pool Task",
        execution_mode="task",
        eligible_agent_ids=[r_a["id"], r_b["id"]],
        tags=["local-preferred", "strict-pytest"],
    )

    # Local-A and Local-B see it; Local-C does NOT!
    ta = owner_client.client.get("/api/agent/tasks", headers=hdr_a).json()["tasks"]
    tb = owner_client.client.get("/api/agent/tasks", headers=hdr_b).json()["tasks"]
    tc = owner_client.client.get("/api/agent/tasks", headers=hdr_c).json()["tasks"]
    assert len(ta) == 1
    assert len(tb) == 1
    assert tc == []

    # Preview includes custom directive
    prev = owner_client.client.get(f"/api/agent/tasks/{ta[0]['work_item_id']}", headers=hdr_a).json()
    assert "必须运行 pytest" in prev["instructions"]
    assert "优先由本地环境 Agent 处理" in prev["instructions"]
