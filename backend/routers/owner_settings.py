"""Owner settings, storage stats, asset cleanup, backups, and audit logs router (§16.6)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from backend.auth import OwnerPrincipal
from backend.routers.deps import require_owner, require_owner_csrf
from backend.services.assets import cleanup_expired_and_orphan_assets
from backend.services.settings_svc import (
    create_backup_snapshot,
    get_all_settings,
    get_storage_stats,
    list_audit_logs,
    list_backups,
    update_settings,
)

router = APIRouter(prefix="/api/owner", tags=["owner-settings"])


@router.get("/settings")
def owner_get_settings(_owner: OwnerPrincipal = Depends(require_owner)) -> dict[str, Any]:
    return {
        "settings": get_all_settings(),
        "storage": get_storage_stats(),
        "backups": list_backups(),
    }


@router.patch("/settings")
def owner_update_settings(
    payload: dict[str, Any],
    _owner: OwnerPrincipal = Depends(require_owner_csrf),
) -> dict[str, Any]:
    return {"settings": update_settings(payload)}


@router.post("/maintenance/cleanup-assets")
def owner_cleanup_assets(_owner: OwnerPrincipal = Depends(require_owner_csrf)) -> dict[str, Any]:
    return {"result": cleanup_expired_and_orphan_assets()}


@router.post("/maintenance/backup")
def owner_create_backup(_owner: OwnerPrincipal = Depends(require_owner_csrf)) -> dict[str, Any]:
    return {"backup": create_backup_snapshot(), "backups": list_backups()}


@router.get("/audit-logs")
def owner_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    _owner: OwnerPrincipal = Depends(require_owner),
) -> dict[str, Any]:
    return {"logs": list_audit_logs(limit=limit)}
