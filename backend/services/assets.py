"""Attachment staging, 7-day TTL touch, formal binding, E3 reuse provenance, and cleanup (§11, E3)."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from backend.config import get_config
from backend.database import (
    add_days_iso,
    new_id,
    parse_iso,
    read_connection,
    record_audit,
    utc_now,
    utc_now_iso,
    write_transaction,
)
from backend.errors import asset_expired, forbidden, not_found, validation_error
from backend.permissions import can_agent_read_asset, can_agent_read_entity
from backend.services.settings_svc import get_setting_conn

ALLOWED_MIME_TYPES: set[str] = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/gif",
    "image/webp",
    "image/avif",
    "image/svg+xml",  # Served strictly as attachment download, NEVER inline (§11.7)
    "application/pdf",
    "text/plain",
    "text/markdown",
    "text/csv",
    "application/json",
    "application/zip",
    "application/octet-stream",
}

INLINE_SAFE_MIME_TYPES: set[str] = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/gif",
    "image/webp",
    "image/avif",
}

# Match both /api/assets/ast_... and boule-asset://ast_...
_ASSET_REF_RE = re.compile(r"(?:/api/assets/|boule-asset://)(ast_[0-9a-f]{32})")


def extract_asset_ids_from_markdown(markdown: str) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _ASSET_REF_RE.finditer(markdown or ""):
        aid = match.group(1)
        if aid not in seen:
            seen.add(aid)
            ordered.append(aid)
    return ordered


def _sanitize_filename(name: str) -> str:
    base = Path(name or "file").name
    base = re.sub(r"[\x00-\x1f/\\<>:\"|?*]", "_", base).strip()
    return base[:200] or "file"


def upload_temp_asset(
    data: bytes,
    original_filename: str,
    mime_type: str,
    uploader_type: str,
    uploader_id: str,
    max_override_bytes: int | None = None,
) -> dict[str, Any]:
    """Store uploaded bytes in local assets dir as a staged temp asset with 7-day TTL (§11.1–11.3)."""
    cfg = get_config()
    cfg.ensure_dirs()
    norm_mime = (mime_type or "application/octet-stream").split(";")[0].strip().lower()
    if norm_mime == "image/jpg":
        norm_mime = "image/jpeg"
    if norm_mime not in ALLOWED_MIME_TYPES:
        raise validation_error(f"Unsupported MIME type: {norm_mime}")

    size = len(data)
    if size == 0:
        raise validation_error("Empty file upload is not allowed")

    with read_connection() as conn:
        configured_max = int(get_setting_conn(conn, "max_attachment_bytes"))
        ttl_days = int(get_setting_conn(conn, "temp_attachment_ttl_days"))
        used_row = conn.execute(
            "SELECT COALESCE(SUM(size_bytes), 0) AS total FROM assets WHERE status != 'deleted'"
        ).fetchone()
        used_bytes = int(used_row["total"] or 0)

    effective_max = min(configured_max, cfg.max_upload_bytes)
    if max_override_bytes is not None:
        effective_max = min(effective_max, max_override_bytes)
    if size > effective_max:
        raise validation_error(f"File exceeds maximum size limit ({effective_max} bytes)")
    if used_bytes + size > cfg.max_total_storage_bytes:
        raise validation_error("Total storage quota exceeded")

    asset_id = new_id("ast")
    storage_name = f"{asset_id}.bin"
    dest_path = (cfg.assets_dir / storage_name).resolve()
    # Path traversal defense (§11.7)
    if dest_path.parent != cfg.assets_dir.resolve():
        raise validation_error("Invalid storage path")

    tmp_path = cfg.assets_dir / f".{asset_id}.tmp"
    digest = hashlib.sha256(data).hexdigest()
    now_dt = utc_now()
    now_iso = utc_now_iso()
    expires_iso = add_days_iso(now_dt, ttl_days)
    safe_name = _sanitize_filename(original_filename)

    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, dest_path)
        os.chmod(dest_path, 0o600)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    try:
        with write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO assets (
                    id, original_filename, mime_type, size_bytes, storage_path, sha256,
                    uploader_type, uploader_id, status, created_at, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'temp', ?, ?)
                """,
                (
                    asset_id,
                    safe_name,
                    norm_mime,
                    size,
                    storage_name,
                    digest,
                    uploader_type,
                    uploader_id,
                    now_iso,
                    expires_iso,
                ),
            )
            record_audit(
                conn,
                uploader_type,
                uploader_id,
                "upload_temp_asset",
                "asset",
                asset_id,
                {"size_bytes": size, "mime_type": norm_mime},
            )
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise

    # Never expose sha256 or storage_path (§11.1)
    return {
        "asset_id": asset_id,
        "filename": safe_name,
        "mime_type": norm_mime,
        "size_bytes": size,
        "status": "temp",
        "expires_at": expires_iso,
        "url": f"/api/assets/{asset_id}",
        "markdown": (
            f"![{safe_name}](/api/assets/{asset_id})"
            if norm_mime in INLINE_SAFE_MIME_TYPES
            else f"[{safe_name}](/api/assets/{asset_id})"
        ),
    }


def touch_temp_assets(
    asset_ids: list[str],
    actor_type: str,
    actor_id: str,
) -> dict[str, Any]:
    """Extend TTL of staged temp assets that the caller is authorized to maintain (§11.3)."""
    if not asset_ids:
        return {"touched": [], "expired": [], "persistent": [], "missing": []}

    now_dt = utc_now()
    touched: list[dict[str, str]] = []
    expired: list[str] = []
    persistent: list[str] = []
    missing: list[str] = []

    with write_transaction() as conn:
        ttl_days = int(get_setting_conn(conn, "temp_attachment_ttl_days"))
        new_exp = add_days_iso(now_dt, ttl_days)

        for aid in dict.fromkeys(asset_ids):
            row = conn.execute("SELECT * FROM assets WHERE id = ?", (aid,)).fetchone()
            if row is None or row["status"] == "deleted":
                missing.append(aid)
                continue
            # Caller can only touch assets they uploaded (Owner can touch Owner-uploaded temp assets)
            if actor_type == "agent":
                if row["uploader_type"] != "agent" or row["uploader_id"] != actor_id:
                    missing.append(aid)  # Do not leak other uploaders' assets
                    continue
            elif actor_type == "owner":
                if row["uploader_type"] != "owner":
                    missing.append(aid)
                    continue

            if row["status"] == "persistent":
                persistent.append(aid)
                continue

            exp_dt = parse_iso(row["expires_at"])
            if exp_dt is None or exp_dt <= now_dt:
                expired.append(aid)
                continue

            conn.execute(
                "UPDATE assets SET expires_at = ? WHERE id = ? AND status = 'temp'",
                (new_exp, aid),
            )
            touched.append({"asset_id": aid, "expires_at": new_exp})

    return {
        "touched": touched,
        "expired": expired,
        "persistent": persistent,
        "missing": missing,
    }


def bind_owner_assets_in_tx(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: str,
    markdown_content: str,
    explicit_asset_ids: list[str] | None = None,
) -> list[str]:
    """Bind Owner-submitted assets inside an active BEGIN IMMEDIATE transaction (§11.4)."""
    now_dt = utc_now()
    now_iso = utc_now_iso()
    all_ids = list(
        dict.fromkeys(
            list(explicit_asset_ids or []) + extract_asset_ids_from_markdown(markdown_content)
        )
    )
    for aid in all_ids:
        row = conn.execute(
            "SELECT * FROM assets WHERE id = ? AND status != 'deleted'", (aid,)
        ).fetchone()
        if row is None:
            raise asset_expired(f"Referenced asset {aid} does not exist or has expired")
        if row["status"] == "temp":
            if row["uploader_type"] != "owner":
                raise forbidden("Cannot attach another user's temporary asset")
            exp_dt = parse_iso(row["expires_at"])
            if exp_dt is None or exp_dt <= now_dt:
                raise asset_expired(f"Temporary asset {aid} has expired; re-upload or remove reference")
            conn.execute(
                "UPDATE assets SET status = 'persistent', expires_at = NULL WHERE id = ?",
                (aid,),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO asset_references (
                    id, asset_id, entity_type, entity_id, reference_kind,
                    source_entity_type, source_entity_id, created_at
                )
                VALUES (?, ?, ?, ?, 'direct', NULL, NULL, ?)
                """,
                (new_id("aref"), aid, entity_type, entity_id, now_iso),
            )
        else:
            # Already persistent (e.g. edited card revision reusing previous revision's asset)
            orig = conn.execute(
                """
                SELECT entity_type, entity_id, reference_kind, source_entity_type, source_entity_id
                FROM asset_references
                WHERE asset_id = ?
                ORDER BY CASE WHEN reference_kind = 'direct' THEN 0 ELSE 1 END, created_at ASC
                LIMIT 1
                """,
                (aid,),
            ).fetchone()
            if orig is None:
                ref_kind = "direct"
                src_type = None
                src_id = None
            elif entity_type == "card_revision" and orig["entity_type"] == "card_revision":
                # New revision of the same card keeps direct ownership of its own requirement asset
                ref_kind = "direct"
                src_type = None
                src_id = None
            else:
                ref_kind = "reused"
                src_type = (
                    orig["source_entity_type"]
                    if orig["reference_kind"] == "reused"
                    else orig["entity_type"]
                )
                src_id = (
                    orig["source_entity_id"]
                    if orig["reference_kind"] == "reused"
                    else orig["entity_id"]
                )
            conn.execute(
                """
                INSERT OR IGNORE INTO asset_references (
                    id, asset_id, entity_type, entity_id, reference_kind,
                    source_entity_type, source_entity_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (new_id("aref"), aid, entity_type, entity_id, ref_kind, src_type, src_id, now_iso),
            )
    return all_ids


def bind_agent_reply_assets_in_tx(
    conn: sqlite3.Connection,
    agent_id: str,
    rnd: sqlite3.Row,
    reply_id: str,
    markdown_content: str,
    explicit_asset_ids: list[str] | None = None,
) -> list[str]:
    """Bind assets for an Agent reply inside BEGIN IMMEDIATE, strictly enforcing Errata E3!

    1. Temp asset promotion: ONLY agent's own valid (non-expired) temp asset.
    2. Persisted asset reuse: ONLY persistent assets already referenced by the current round's
       authorized original card revision or authorized historical context (replies/grantable notes).
       Preserves original source provenance, does not copy file or alter uploader, and never
       expands permissions.
    """
    import json

    now_dt = utc_now()
    now_iso = utc_now_iso()
    all_ids = list(
        dict.fromkeys(
            list(explicit_asset_ids or []) + extract_asset_ids_from_markdown(markdown_content)
        )
    )
    if not all_ids:
        return []

    # Build the set of entities authorized in the current round for reuse
    snapshot = json.loads(rnd["context_snapshot_json"] or "{}")
    allowed_source_entities: list[tuple[str, str]] = [
        ("card_revision", rnd["card_revision_id"]),
    ]
    for rid in snapshot.get("reply_ids", []):
        if can_agent_read_entity(conn, agent_id, "reply", rid, now_dt):
            allowed_source_entities.append(("reply", rid))
    for nid in snapshot.get("owner_note_ids", []):
        if can_agent_read_entity(conn, agent_id, "owner_note", nid, now_dt):
            allowed_source_entities.append(("owner_note", nid))
    # Also allow reusing assets from this agent's own historical replies on the same card
    own_replies = conn.execute(
        "SELECT id FROM replies WHERE card_id = ? AND agent_id = ?",
        (rnd["card_id"], agent_id),
    ).fetchall()
    for r in own_replies:
        pair = ("reply", r["id"])
        if pair not in allowed_source_entities:
            allowed_source_entities.append(pair)

    for aid in all_ids:
        asset = conn.execute(
            "SELECT * FROM assets WHERE id = ? AND status != 'deleted'", (aid,)
        ).fetchone()
        if asset is None:
            raise asset_expired(f"Asset {aid} is missing, expired, or unavailable")

        if asset["status"] == "temp":
            # E3: Temp asset promotion — strictly own & unexpired
            if asset["uploader_type"] != "agent" or asset["uploader_id"] != agent_id:
                raise not_found(f"Asset {aid} is not accessible")
            exp_dt = parse_iso(asset["expires_at"])
            if exp_dt is None or exp_dt <= now_dt:
                raise asset_expired(f"Temporary asset {aid} has expired")
            conn.execute(
                "UPDATE assets SET status = 'persistent', expires_at = NULL WHERE id = ?",
                (aid,),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO asset_references (
                    id, asset_id, entity_type, entity_id, reference_kind,
                    source_entity_type, source_entity_id, created_at
                )
                VALUES (?, ?, 'reply', ?, 'direct', NULL, NULL, ?)
                """,
                (new_id("aref"), aid, reply_id, now_iso),
            )
        else:
            # E3: Persisted asset reuse — find an authorized reference in this round's context
            chosen_source: tuple[str, str] | None = None
            refs = conn.execute(
                "SELECT * FROM asset_references WHERE asset_id = ? ORDER BY created_at ASC",
                (aid,),
            ).fetchall()
            for ref in refs:
                ref_pair = (ref["entity_type"], ref["entity_id"])
                if ref_pair not in allowed_source_entities:
                    continue
                if ref["reference_kind"] == "direct":
                    chosen_source = ref_pair
                    break
                elif ref["reference_kind"] == "reused":
                    # Trace to ultimate original source AND verify live access to that original source
                    src_type = ref["source_entity_type"]
                    src_id = ref["source_entity_id"]
                    if src_type and src_id and can_agent_read_entity(
                        conn, agent_id, src_type, src_id, now_dt
                    ):
                        chosen_source = (src_type, src_id)
                        break

            if chosen_source is None:
                # Never leak existence of unauthorized assets from other replies/cards
                raise not_found(f"Asset {aid} is not accessible in this round's authorized context")

            conn.execute(
                """
                INSERT OR IGNORE INTO asset_references (
                    id, asset_id, entity_type, entity_id, reference_kind,
                    source_entity_type, source_entity_id, created_at
                )
                VALUES (?, ?, 'reply', ?, 'reused', ?, ?, ?)
                """,
                (
                    new_id("aref"),
                    aid,
                    reply_id,
                    chosen_source[0],
                    chosen_source[1],
                    now_iso,
                ),
            )

    return all_ids


def get_asset_for_download(
    asset_id: str,
    actor_type: str,
    actor_id: str,
) -> tuple[Path, str, str, bool]:
    """Authorize and locate an asset file on disk.

    Returns (file_path, original_filename, mime_type, force_attachment_download).
    """
    cfg = get_config()
    now_dt = utc_now()
    with read_connection() as conn:
        asset = conn.execute(
            "SELECT * FROM assets WHERE id = ? AND status != 'deleted'",
            (asset_id,),
        ).fetchone()
        if asset is None:
            raise not_found("Asset not found")

        if actor_type == "agent":
            if not can_agent_read_asset(conn, actor_id, asset_id, now_dt):
                raise not_found("Asset not found")
        elif actor_type == "owner":
            # Owner can read all non-deleted assets, except expired temp assets return expired
            if asset["status"] == "temp":
                exp = parse_iso(asset["expires_at"])
                if exp is not None and exp <= now_dt:
                    raise asset_expired("Temporary asset has expired")
        else:
            raise not_found("Asset not found")

        file_path = (cfg.assets_dir / asset["storage_path"]).resolve()
        if file_path.parent != cfg.assets_dir.resolve() or not file_path.exists():
            raise not_found("Asset file missing on disk")

        # SVG and non-image files MUST be served as attachment downloads (§11.7)
        force_download = asset["mime_type"] not in INLINE_SAFE_MIME_TYPES
        return file_path, asset["original_filename"], asset["mime_type"], force_download


def cleanup_expired_and_orphan_assets() -> dict[str, int]:
    """Race-safe TTL cleanup + orphan file GC (§11.5).

    1. Re-check expires_at and asset_references inside BEGIN IMMEDIATE.
    2. Mark eligible temp assets as deleted.
    3. After COMMIT, unlink physical files.
    4. Remove orphaned temp/bin files older than 1 hour not in assets table.
    """
    cfg = get_config()
    now_iso = utc_now_iso()
    files_to_delete: list[Path] = []
    known_storage_names: set[str] = set()

    with write_transaction() as conn:
        expired_rows = conn.execute(
            """
            SELECT a.id, a.storage_path
            FROM assets a
            WHERE a.status = 'temp'
              AND a.expires_at IS NOT NULL
              AND a.expires_at <= ?
              AND NOT EXISTS (
                  SELECT 1 FROM asset_references ar WHERE ar.asset_id = a.id
              )
            """,
            (now_iso,),
        ).fetchall()

        for row in expired_rows:
            conn.execute(
                "UPDATE assets SET status = 'deleted', deleted_at = ? WHERE id = ? AND status = 'temp'",
                (now_iso, row["id"]),
            )
            files_to_delete.append(cfg.assets_dir / row["storage_path"])

        if expired_rows:
            record_audit(
                conn,
                "system",
                "cleanup",
                "cleanup_expired_assets",
                "asset",
                "batch",
                {"count": len(expired_rows)},
            )

        known_rows = conn.execute(
            "SELECT storage_path FROM assets WHERE status != 'deleted'"
        ).fetchall()
        known_storage_names = {r["storage_path"] for r in known_rows}

    deleted_files = 0
    failed_deletes = 0
    for fpath in files_to_delete:
        try:
            if fpath.exists():
                fpath.unlink()
                deleted_files += 1
        except OSError:
            failed_deletes += 1

    orphan_deleted = 0
    cutoff_mtime = time.time() - 3600
    if cfg.assets_dir.exists():
        for entry in cfg.assets_dir.iterdir():
            if not entry.is_file():
                continue
            if entry.name in known_storage_names:
                continue
            try:
                if entry.stat().st_mtime < cutoff_mtime:
                    entry.unlink()
                    orphan_deleted += 1
            except OSError:
                pass

    return {
        "expired_marked": len(files_to_delete),
        "files_deleted": deleted_files,
        "failed_deletes": failed_deletes,
        "orphan_files_deleted": orphan_deleted,
    }
