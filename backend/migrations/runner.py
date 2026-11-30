"""Versioned SQLite migration runner implementing §15.1, §15.4, and Errata E1–E3."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from backend.database import utc_now_iso, write_transaction

DEFAULT_SETTINGS: dict[str, object] = {
    "auto_review_limit": 2,  # positive int or None (unlimited)
    "force_second_opinion": False,
    "default_lease_minutes": 30,
    "agent_auto_claim_limit": 1,
    "max_attachment_bytes": 25 * 1024 * 1024,
    "temp_attachment_ttl_days": 7,
    "reading_theme": "dark",
    "export_prefs": {
        "theme": "dark",
        "width": 1080,
        "format": "png",
        "include_original": True,
        "show_agent_meta": True,
        "include_sources": True,
        "show_brand": False,
    },
    "policy_tags": [
        {
            "tag": "no-cloud",
            "label": "禁止云端",
            "description": "仅限本地环境 Agent 发现与认领，云端 Agent 不可见",
            "exclude_envs": ["cloud"],
            "directive": "[环境约束] 本任务仅限本地环境 Agent 接收与执行，禁止云端 Agent 认领。",
            "tone": "danger",
        },
        {
            "tag": "local-preferred",
            "label": "本地优先",
            "description": "优先由本地 Agent 接收，云端 Agent 按自身条件自主决定跳过",
            "exclude_envs": [],
            "directive": "[路由偏好] 本任务优先由本地环境 Agent 处理；如果你运行在云端环境且无法访问本地代码库或工具链，请直接跳过。",
            "tone": "blue",
        },
        {
            "tag": "code-task",
            "label": "代码/执行任务",
            "description": "非 Spec 型执行任务（改代码、调试、运行脚本等）",
            "exclude_envs": [],
            "directive": "[非 Spec 执行任务] 本卡片为直接执行类任务，不限于纯调研或 Spec；请在授权范围内完成改动或操作，并在回复中清晰汇报变更文件、验证命令与结果摘要。",
            "tone": "gold",
        },
        {
            "tag": "one-off-cleanup",
            "label": "一次性清理",
            "description": "任务完成后自动提醒 Agent 删除本地生成的临时文件与脚本",
            "exclude_envs": [],
            "directive": "[一次性清理约束] 本任务为一次性执行：完成后务必删除本次在本地生成的全部临时脚本、中间产物、下载缓存与测试文件，不要在本地残留任何文件，仅将最终结果提交到 Boule。",
            "tone": "orange",
        },
        {
            "tag": "no-git-push",
            "label": "仅改本地不推送",
            "description": "允许本地修改与测试，但禁止 push / PR / 部署",
            "exclude_envs": [],
            "directive": "[仓库边界] 允许在本地修改代码并运行测试，但严禁执行 git push、创建 PR 或部署到生产环境，交由 Owner 审阅后决定。",
            "tone": "violet",
        },
    ],
    "owner_context_profile": "",
    "default_include_owner_context": False,
}

MIGRATION_1_SQL = """
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    model_info TEXT NOT NULL DEFAULT '',
    harness_info TEXT NOT NULL DEFAULT '',
    specialties_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    last_seen_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_credentials (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    token_prefix TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    last_used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_agent_credentials_agent_id ON agent_credentials(agent_id);

CREATE TABLE IF NOT EXISTS cards (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    current_revision_id TEXT,
    card_type TEXT NOT NULL DEFAULT 'unclassified'
        CHECK (card_type IN ('unclassified', 'question', 'requirement', 'idea')),
    tags_json TEXT NOT NULL DEFAULT '[]',
    priority TEXT CHECK (priority IS NULL OR priority IN ('low', 'medium', 'high', 'critical')),
    auto_research_enabled INTEGER NOT NULL DEFAULT 1 CHECK (auto_research_enabled IN (0, 1)),
    -- NULL = inherit global; -1 = disabled cap (unlimited); >0 = explicit positive integer
    auto_review_limit_override INTEGER CHECK (auto_review_limit_override IS NULL OR auto_review_limit_override = -1 OR auto_review_limit_override > 0),
    force_second_opinion_override INTEGER CHECK (force_second_opinion_override IS NULL OR force_second_opinion_override IN (0, 1)),
    adopted_reply_id TEXT,
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    archived_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cards_archived ON cards(archived);
CREATE INDEX IF NOT EXISTS idx_cards_updated_at ON cards(updated_at);

CREATE TABLE IF NOT EXISTS card_revisions (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(card_id, version_num)
);
CREATE INDEX IF NOT EXISTS idx_card_revisions_card_id ON card_revisions(card_id);

CREATE TABLE IF NOT EXISTS rounds (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    round_num INTEGER NOT NULL,
    is_auto INTEGER NOT NULL CHECK (is_auto IN (0, 1)),
    mode TEXT NOT NULL CHECK (mode IN ('blind_research', 'competition', 'review', 'synthesis')),
    card_revision_id TEXT NOT NULL REFERENCES card_revisions(id),
    instructions TEXT NOT NULL DEFAULT '',
    context_snapshot_json TEXT NOT NULL DEFAULT '{}',
    participants_json TEXT NOT NULL DEFAULT '[]',
    -- NULL = unlimited; positive int = cap
    effective_auto_review_limit INTEGER CHECK (effective_auto_review_limit IS NULL OR effective_auto_review_limit > 0),
    effective_force_second_opinion INTEGER NOT NULL DEFAULT 0 CHECK (effective_force_second_opinion IN (0, 1)),
    valid_reply_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('active', 'completed', 'cancelled')),
    end_reason TEXT,
    created_at TEXT NOT NULL,
    ended_at TEXT,
    UNIQUE(card_id, round_num)
);
-- Guarantee single active round per card (§4.3, §15.4)
CREATE UNIQUE INDEX IF NOT EXISTS idx_rounds_one_active_per_card
    ON rounds(card_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS idx_rounds_card_id ON rounds(card_id);

CREATE TABLE IF NOT EXISTS work_items (
    id TEXT PRIMARY KEY,
    round_id TEXT NOT NULL REFERENCES rounds(id) ON DELETE CASCADE,
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('free', 'assigned')),
    assigned_agent_id TEXT REFERENCES agents(id),
    status TEXT NOT NULL CHECK (status IN ('available', 'claimed', 'completed', 'cancelled')),
    claimed_by_agent_id TEXT REFERENCES agents(id),
    lease_id TEXT,
    lease_expires_at TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    cancelled_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_work_items_round_id ON work_items(round_id);
CREATE INDEX IF NOT EXISTS idx_work_items_card_id ON work_items(card_id);
CREATE INDEX IF NOT EXISTS idx_work_items_status ON work_items(status);
CREATE INDEX IF NOT EXISTS idx_work_items_claimed_by ON work_items(claimed_by_agent_id, status);
CREATE INDEX IF NOT EXISTS idx_work_items_assigned ON work_items(assigned_agent_id, status);

CREATE TABLE IF NOT EXISTS replies (
    id TEXT PRIMARY KEY,
    work_item_id TEXT NOT NULL UNIQUE REFERENCES work_items(id),
    round_id TEXT NOT NULL REFERENCES rounds(id),
    card_id TEXT NOT NULL REFERENCES cards(id),
    agent_id TEXT NOT NULL REFERENCES agents(id),
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('solution', 'spec', 'research', 'review', 'synthesis')),
    confidence TEXT CHECK (confidence IS NULL OR confidence IN ('high', 'need_second_opinion')),
    uncertainties_json TEXT NOT NULL DEFAULT '[]',
    sources_json TEXT NOT NULL DEFAULT '[]',
    suggested_card_title TEXT,
    suggested_card_type TEXT CHECK (suggested_card_type IS NULL OR suggested_card_type IN ('unclassified', 'question', 'requirement', 'idea')),
    suggested_tags_json TEXT,
    idempotency_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(agent_id, work_item_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_replies_card_id ON replies(card_id);
CREATE INDEX IF NOT EXISTS idx_replies_round_id ON replies(round_id);
CREATE INDEX IF NOT EXISTS idx_replies_agent_id ON replies(agent_id);

CREATE TABLE IF NOT EXISTS owner_notes (
    id TEXT PRIMARY KEY,
    note_group_id TEXT NOT NULL,
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    visibility TEXT NOT NULL CHECK (visibility IN ('grantable', 'private_forever')),
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    is_latest INTEGER NOT NULL DEFAULT 1 CHECK (is_latest IN (0, 1)),
    created_at TEXT NOT NULL,
    UNIQUE(note_group_id, version_num)
);
CREATE INDEX IF NOT EXISTS idx_owner_notes_card_id ON owner_notes(card_id);

CREATE TABLE IF NOT EXISTS context_grants (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL CHECK (target_type IN ('reply', 'owner_note', 'card_revision')),
    target_id TEXT NOT NULL,
    round_id TEXT REFERENCES rounds(id),
    granted_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_context_grants_lookup
    ON context_grants(agent_id, target_type, target_id, revoked_at);
CREATE INDEX IF NOT EXISTS idx_context_grants_card
    ON context_grants(card_id, revoked_at);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    original_filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    storage_path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    uploader_type TEXT NOT NULL CHECK (uploader_type IN ('owner', 'agent')),
    uploader_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('temp', 'persistent', 'deleted')),
    created_at TEXT NOT NULL,
    expires_at TEXT,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_assets_status_expires ON assets(status, expires_at);

CREATE TABLE IF NOT EXISTS asset_references (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL REFERENCES assets(id),
    entity_type TEXT NOT NULL CHECK (entity_type IN ('card_revision', 'reply', 'owner_note')),
    entity_id TEXT NOT NULL,
    reference_kind TEXT NOT NULL DEFAULT 'direct' CHECK (reference_kind IN ('direct', 'reused')),
    source_entity_type TEXT CHECK (source_entity_type IS NULL OR source_entity_type IN ('card_revision', 'reply', 'owner_note')),
    source_entity_id TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(asset_id, entity_type, entity_id)
);
CREATE INDEX IF NOT EXISTS idx_asset_refs_asset ON asset_references(asset_id);
CREATE INDEX IF NOT EXISTS idx_asset_refs_entity ON asset_references(entity_type, entity_id);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    actor_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_created ON audit_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_logs_entity ON audit_logs(entity_type, entity_id);

CREATE TABLE IF NOT EXISTS owner_sessions (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    csrf_token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_owner_sessions_expires ON owner_sessions(expires_at);

CREATE TABLE IF NOT EXISTS shortcut_tokens (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    token_prefix TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    last_used_at TEXT
);
"""

MIGRATION_2_SQL = """
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id TEXT PRIMARY KEY,
    client_secret_hash TEXT,
    client_name TEXT NOT NULL DEFAULT '',
    redirect_uris_json TEXT NOT NULL DEFAULT '[]',
    grant_types_json TEXT NOT NULL DEFAULT '["authorization_code","refresh_token"]',
    response_types_json TEXT NOT NULL DEFAULT '["code"]',
    token_endpoint_auth_method TEXT NOT NULL DEFAULT 'none',
    scope TEXT NOT NULL DEFAULT 'mcp:tools',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS oauth_authorization_codes (
    code_hash TEXT PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES oauth_clients(client_id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    redirect_uri TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'mcp:tools',
    resource TEXT,
    code_challenge TEXT NOT NULL,
    code_challenge_method TEXT NOT NULL CHECK (code_challenge_method = 'S256'),
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_oauth_codes_expires ON oauth_authorization_codes(expires_at);

CREATE TABLE IF NOT EXISTS oauth_tokens (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES oauth_clients(client_id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    access_token_hash TEXT NOT NULL UNIQUE,
    access_token_prefix TEXT NOT NULL,
    refresh_token_hash TEXT UNIQUE,
    scope TEXT NOT NULL DEFAULT 'mcp:tools',
    resource TEXT,
    access_expires_at TEXT NOT NULL,
    refresh_expires_at TEXT,
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    last_used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_oauth_tokens_agent ON oauth_tokens(agent_id, revoked_at);
"""

MIGRATION_3_SQL = """
ALTER TABLE agents ADD COLUMN runtime_env TEXT NOT NULL DEFAULT 'local' CHECK (runtime_env IN ('local', 'cloud'));
ALTER TABLE cards ADD COLUMN execution_mode TEXT NOT NULL DEFAULT 'research' CHECK (execution_mode IN ('research', 'task'));
ALTER TABLE cards ADD COLUMN eligible_agent_ids_json TEXT;
"""

MIGRATION_4_SQL = """
CREATE TABLE IF NOT EXISTS agent_enrollments (
    id TEXT PRIMARY KEY,
    device_code_hash TEXT NOT NULL UNIQUE,
    user_code TEXT NOT NULL UNIQUE,
    proposed_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    model_info TEXT NOT NULL DEFAULT '',
    harness_info TEXT NOT NULL DEFAULT '',
    runtime_env TEXT NOT NULL DEFAULT 'local' CHECK (runtime_env IN ('local', 'cloud')),
    specialties_json TEXT NOT NULL DEFAULT '[]',
    client_ip TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'denied', 'consumed', 'expired')),
    approved_agent_id TEXT REFERENCES agents(id) ON DELETE SET NULL,
    approved_label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT,
    consumed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_enrollments_status_expires ON agent_enrollments(status, expires_at);
"""

MIGRATION_5_SQL = """
ALTER TABLE cards ADD COLUMN include_owner_context INTEGER NOT NULL DEFAULT 0 CHECK (include_owner_context IN (0, 1));
"""

MIGRATIONS: list[tuple[int, str]] = [
    (1, MIGRATION_1_SQL),
    (2, MIGRATION_2_SQL),
    (3, MIGRATION_3_SQL),
    (4, MIGRATION_4_SQL),
    (5, MIGRATION_5_SQL),
]


def _seed_default_settings(conn: sqlite3.Connection) -> None:
    now = utc_now_iso()
    for key, val in DEFAULT_SETTINGS.items():
        conn.execute(
            """
            INSERT OR IGNORE INTO settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            """,
            (key, json.dumps(val, ensure_ascii=False), now),
        )


def run_migrations(db_path: Path | None = None) -> None:
    with write_transaction(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        applied = {
            row["version"]
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for version, sql in MIGRATIONS:
            if version in applied:
                continue
            cleaned_lines = [
                line for line in sql.splitlines() if not line.lstrip().startswith("--")
            ]
            cleaned_sql = "\n".join(cleaned_lines)
            for statement in cleaned_sql.split(";"):
                stmt = statement.strip()
                if stmt:
                    conn.execute(stmt)
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, utc_now_iso()),
            )
        _seed_default_settings(conn)
