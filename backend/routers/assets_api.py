"""Authenticated attachment upload, TTL touch, and permission-checked download (§11, E3)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, File, Header, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.routers.deps import require_owner_or_agent
from backend.services.assets import (
    get_asset_for_download,
    touch_temp_assets,
    upload_temp_asset,
)

router = APIRouter(prefix="/api/assets", tags=["assets"])


class TouchAssetsPayload(BaseModel):
    asset_ids: list[str] = Field(default_factory=list)


@router.post("/upload")
async def api_upload_asset(
    request: Request,
    file: UploadFile = File(...),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    actor_type, actor_id = require_owner_or_agent(
        request, authorization=authorization, require_csrf_for_owner=True
    )
    data = await file.read()
    return upload_temp_asset(
        data=data,
        original_filename=file.filename or "attachment",
        mime_type=file.content_type or "application/octet-stream",
        uploader_type=actor_type,
        uploader_id=actor_id,
    )


@router.post("/touch")
def api_touch_assets(
    request: Request,
    payload: TouchAssetsPayload,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    actor_type, actor_id = require_owner_or_agent(
        request, authorization=authorization, require_csrf_for_owner=True
    )
    return touch_temp_assets(payload.asset_ids, actor_type=actor_type, actor_id=actor_id)


@router.get("/{asset_id}")
def api_download_asset(
    asset_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
) -> FileResponse:
    actor_type, actor_id = require_owner_or_agent(
        request, authorization=authorization, require_csrf_for_owner=False
    )
    file_path, filename, mime_type, force_download = get_asset_for_download(
        asset_id, actor_type=actor_type, actor_id=actor_id
    )
    disposition = "attachment" if force_download else "inline"
    encoded_name = quote(filename)
    headers = {
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{encoded_name}",
    }
    if force_download or mime_type == "image/svg+xml":
        # Strictly prevent inline SVG/script execution (§11.7)
        headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return FileResponse(path=file_path, media_type=mime_type, headers=headers)
