"""Global settings, storage usage, audit logs, and online SQLite backup service."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from backend.config import get_config
from backend.database import (
    backup_sqlite_database,
    read_connection,
    record_audit,
    utc_now,
    utc_now_iso,
    write_transaction,
)
from backend.errors import validation_error
from backend.migrations.runner import DEFAULT_SETTINGS

PUBLIC_SETTING_KEYS = tuple(DEFAULT_SETTINGS.keys())


def _normalize_policy_tag_item(item: dict[str, Any]) -> dict[str, Any]:
    tag_key = str(item.get("tag") or "").strip().lower()
    label = str(item.get("label") or "").strip() or tag_key
    raw_excl_envs = [str(e).strip().lower() for e in (item.get("exclude_envs") or []) if str(e).strip()]
    raw_excl_tags = [str(t).strip().lower() for t in (item.get("exclude_agent_tags") or []) if str(t).strip()]
    # Merge legacy exclude_envs into exclude_agent_tags seamlessly
    excl_tags = list(dict.fromkeys([*raw_excl_tags, *raw_excl_envs]))
    req_tags = list(
        dict.fromkeys(
            [str(t).strip().lower() for t in (item.get("require_agent_tags") or []) if str(t).strip()]
        )
    )
    tone = str(item.get("tone") or "blue")
    if tone not in ("blue", "gold", "orange", "danger", "violet", "green"):
        tone = "blue"
    auto_exec = item.get("auto_execution_mode")
    if auto_exec not in (None, "", "research", "task"):
        auto_exec = None
    if auto_exec == "":
        auto_exec = None
    return {
        "tag": tag_key,
        "label": label,
        "description": str(item.get("description") or "").strip(),
        "require_agent_tags": req_tags,
        "exclude_agent_tags": excl_tags,
        "exclude_envs": [e for e in excl_tags if e in ("local", "cloud")],
        "directive": str(item.get("directive") or "").strip(),
        "auto_execution_mode": auto_exec,
        "auto_include_owner_context": bool(item.get("auto_include_owner_context", False)),
        "tone": tone,
    }


def get_setting_conn(conn: sqlite3.Connection, key: str) -> Any:
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    val = DEFAULT_SETTINGS.get(key) if row is None else json.loads(row["value_json"])
    if key == "policy_tags" and isinstance(val, list):
        return [_normalize_policy_tag_item(item) for item in val if isinstance(item, dict)]
    return val


def get_all_settings() -> dict[str, Any]:
    with read_connection() as conn:
        return {k: get_setting_conn(conn, k) for k in PUBLIC_SETTING_KEYS}


def update_settings(updates: dict[str, Any]) -> dict[str, Any]:
    with write_transaction() as conn:
        current = {k: get_setting_conn(conn, k) for k in PUBLIC_SETTING_KEYS}

        new_limit = updates.get("auto_review_limit", current["auto_review_limit"])
        new_force = updates.get("force_second_opinion", current["force_second_opinion"])

        if "auto_review_limit" in updates:
            if new_limit is not None:
                if not isinstance(new_limit, int) or isinstance(new_limit, bool) or new_limit < 1:
                    raise validation_error("auto_review_limit must be a positive integer or null")

        if "force_second_opinion" in updates:
            if not isinstance(new_force, bool):
                raise validation_error("force_second_opinion must be a boolean")

        # §6.3 invariant: force_second_opinion cannot be enabled when limit < 2
        if new_force and new_limit is not None and new_limit < 2:
            raise validation_error(
                "force_second_opinion cannot be enabled when auto_review_limit is less than 2"
            )

        if "default_lease_minutes" in updates:
            v = updates["default_lease_minutes"]
            if not isinstance(v, int) or isinstance(v, bool) or v < 1 or v > 1440:
                raise validation_error("default_lease_minutes must be between 1 and 1440")

        if "agent_auto_claim_limit" in updates:
            v = updates["agent_auto_claim_limit"]
            if not isinstance(v, int) or isinstance(v, bool) or v < 1 or v > 50:
                raise validation_error("agent_auto_claim_limit must be between 1 and 50")

        if "max_attachment_bytes" in updates:
            v = updates["max_attachment_bytes"]
            cfg_max = get_config().max_upload_bytes
            if not isinstance(v, int) or isinstance(v, bool) or v < 1024 or v > cfg_max:
                raise validation_error(
                    f"max_attachment_bytes must be between 1024 and {cfg_max}"
                )

        if "temp_attachment_ttl_days" in updates:
            v = updates["temp_attachment_ttl_days"]
            if not isinstance(v, int) or isinstance(v, bool) or v < 1 or v > 90:
                raise validation_error("temp_attachment_ttl_days must be between 1 and 90")

        if "reading_theme" in updates:
            if updates["reading_theme"] not in ("dark", "light"):
                raise validation_error("reading_theme must be 'dark' or 'light'")

        if "export_prefs" in updates:
            ep = updates["export_prefs"]
            if not isinstance(ep, dict):
                raise validation_error("export_prefs must be an object")

        if "agent_tag_presets" in updates:
            presets = updates["agent_tag_presets"]
            if not isinstance(presets, list):
                raise validation_error("agent_tag_presets must be a list")
            cleaned_presets: list[dict[str, Any]] = []
            seen_atags: set[str] = set()
            for item in presets:
                if not isinstance(item, dict):
                    raise validation_error("Each agent_tag_preset entry must be an object")
                tag_key = str(item.get("tag") or "").strip().lower().replace(" ", "-")
                label = str(item.get("label") or "").strip()
                if not tag_key or not label:
                    raise validation_error("Each agent_tag_preset requires non-empty 'tag' and 'label'")
                if tag_key in seen_atags:
                    raise validation_error(f"Duplicate agent_tag_preset: {tag_key}")
                seen_atags.add(tag_key)
                tone = str(item.get("tone") or "blue")
                if tone not in ("blue", "gold", "orange", "danger", "violet", "green"):
                    tone = "blue"
                cleaned_presets.append(
                    {
                        "tag": tag_key[:40],
                        "label": label[:40],
                        "description": str(item.get("description") or "").strip()[:200],
                        "tone": tone,
                    }
                )
            updates = {**updates, "agent_tag_presets": cleaned_presets}

        if "card_types" in updates:
            ctypes = updates["card_types"]
            if not isinstance(ctypes, list) or len(ctypes) == 0:
                raise validation_error("card_types must be a non-empty list")
            cleaned_ctypes: list[dict[str, Any]] = []
            seen_ckeys: set[str] = set()
            for item in ctypes:
                if not isinstance(item, dict):
                    raise validation_error("Each card_type entry must be an object")
                ckey = str(item.get("key") or "").strip().lower().replace(" ", "_")
                label = str(item.get("label") or "").strip()
                if not ckey or not label:
                    raise validation_error("Each card_type requires non-empty 'key' and 'label'")
                if ckey in seen_ckeys:
                    raise validation_error(f"Duplicate card_type key: {ckey}")
                seen_ckeys.add(ckey)
                tone = str(item.get("tone") or "blue")
                if tone not in ("blue", "gold", "orange", "danger", "violet", "green"):
                    tone = "blue"
                cleaned_ctypes.append({"key": ckey[:40], "label": label[:40], "tone": tone})
            updates = {**updates, "card_types": cleaned_ctypes}

        if "policy_tags" in updates:
            ptags = updates["policy_tags"]
            if not isinstance(ptags, list):
                raise validation_error("policy_tags must be a list")
            cleaned_ptags: list[dict[str, Any]] = []
            seen_tags: set[str] = set()
            for item in ptags:
                if not isinstance(item, dict):
                    raise validation_error("Each policy_tag entry must be an object")
                tag_key = str(item.get("tag") or "").strip().lower().replace(" ", "-")
                label = str(item.get("label") or "").strip()
                if not tag_key or not label:
                    raise validation_error("Each policy_tag requires non-empty 'tag' and 'label'")
                if tag_key in seen_tags:
                    raise validation_error(f"Duplicate policy_tag: {tag_key}")
                seen_tags.add(tag_key)
                norm_item = _normalize_policy_tag_item({**item, "tag": tag_key, "label": label})
                cleaned_ptags.append(norm_item)
            updates = {**updates, "policy_tags": cleaned_ptags}

        if "owner_context_profile" in updates:
            prof = updates["owner_context_profile"]
            if not isinstance(prof, str):
                raise validation_error("owner_context_profile must be a string")
            if len(prof) > 16000:
                raise validation_error("owner_context_profile must be 16000 characters or fewer")
            updates = {**updates, "owner_context_profile": prof.strip()}

        if "default_include_owner_context" in updates:
            v = updates["default_include_owner_context"]
            if not isinstance(v, bool):
                raise validation_error("default_include_owner_context must be a boolean")

        now = utc_now_iso()
        changed: dict[str, Any] = {}
        for k, v in updates.items():
            if k not in PUBLIC_SETTING_KEYS:
                continue
            conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (k, json.dumps(v, ensure_ascii=False), now),
            )
            changed[k] = v

        record_audit(conn, "owner", "owner", "update_settings", "settings", "global", changed)
        return {k: get_setting_conn(conn, k) for k in PUBLIC_SETTING_KEYS}


def get_storage_stats() -> dict[str, Any]:
    cfg = get_config()
    db_size = cfg.db_path.stat().st_size if cfg.db_path.exists() else 0
    wal_path = Path(str(cfg.db_path) + "-wal")
    if wal_path.exists():
        db_size += wal_path.stat().st_size

    with read_connection() as conn:
        row = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN status = 'persistent' THEN size_bytes ELSE 0 END), 0) AS persistent_bytes,
                COALESCE(SUM(CASE WHEN status = 'temp' THEN size_bytes ELSE 0 END), 0) AS temp_bytes,
                SUM(CASE WHEN status = 'persistent' THEN 1 ELSE 0 END) AS persistent_count,
                SUM(CASE WHEN status = 'temp' THEN 1 ELSE 0 END) AS temp_count
            FROM assets
            WHERE status != 'deleted'
            """
        ).fetchone()

    persistent_bytes = int(row["persistent_bytes"] or 0)
    temp_bytes = int(row["temp_bytes"] or 0)
    return {
        "db_bytes": db_size,
        "persistent_asset_bytes": persistent_bytes,
        "temp_asset_bytes": temp_bytes,
        "total_asset_bytes": persistent_bytes + temp_bytes,
        "persistent_asset_count": int(row["persistent_count"] or 0),
        "temp_asset_count": int(row["temp_count"] or 0),
        "max_total_storage_bytes": cfg.max_total_storage_bytes,
    }


def create_backup_snapshot(dest_dir: Path | None = None) -> dict[str, Any]:
    """Create a consistent backup snapshot (SQLite online backup + assets dir, §15.5)."""
    cfg = get_config()
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    target_dir = (dest_dir or cfg.backups_dir) / f"boule-backup-{stamp}"
    target_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(target_dir, 0o700)

    db_dest = target_dir / "boule.db"
    backup_sqlite_database(cfg.db_path, db_dest)
    os.chmod(db_dest, 0o600)

    assets_dest = target_dir / "assets"
    assets_dest.mkdir(parents=True, exist_ok=True)
    os.chmod(assets_dest, 0o700)

    # Copy all non-deleted files recorded in the backed-up DB for consistency
    copied = 0
    bconn = sqlite3.connect(str(db_dest))
    bconn.row_factory = sqlite3.Row
    try:
        rows = bconn.execute(
            "SELECT storage_path FROM assets WHERE status != 'deleted'"
        ).fetchall()
        for r in rows:
            src_file = cfg.assets_dir / r["storage_path"]
            if src_file.exists():
                dst_file = assets_dest / r["storage_path"]
                shutil.copy2(src_file, dst_file)
                os.chmod(dst_file, 0o600)
                copied += 1
    finally:
        bconn.close()

    with write_transaction() as conn:
        record_audit(
            conn,
            "owner",
            "owner",
            "create_backup",
            "backup",
            target_dir.name,
            {"asset_files_copied": copied},
        )

    return {
        "backup_name": target_dir.name,
        "path": str(target_dir),
        "asset_files_copied": copied,
        "created_at": utc_now_iso(),
    }


def list_backups() -> list[dict[str, Any]]:
    cfg = get_config()
    if not cfg.backups_dir.exists():
        return []
    items: list[dict[str, Any]] = []
    for entry in sorted(cfg.backups_dir.iterdir(), reverse=True):
        if entry.is_dir() and entry.name.startswith("boule-backup-"):
            db_file = entry / "boule.db"
            items.append(
                {
                    "backup_name": entry.name,
                    "db_bytes": db_file.stat().st_size if db_file.exists() else 0,
                    "created_at": entry.name.replace("boule-backup-", ""),
                }
            )
    return items[:20]


def list_audit_logs(limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 500))
    with read_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, actor_type, actor_id, action, entity_type, entity_id, detail_json, created_at
            FROM audit_logs
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "actor_type": r["actor_type"],
                "actor_id": r["actor_id"],
                "action": r["action"],
                "entity_type": r["entity_type"],
                "entity_id": r["entity_id"],
                "detail": json.loads(r["detail_json"] or "{}"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
