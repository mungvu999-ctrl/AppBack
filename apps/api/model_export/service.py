"""Nghiệp vụ N62-N64 của xuất GLB phía máy chủ. SQL thuần trên bảng `model_exports`.

N62 theo thứ tự: khoá tư vấn theo dự án → dựng snapshot + dấu vân → dòng sống cùng dấu vân thì trả 200 (cache) →
lượt `queued|running` khác thành `superseded` → ghi `snapshot.json` vào kho, chèn dòng `queued`, `send_task` sau commit
→ 202. Khoá tuần tự hoá mọi N62 của một dự án (cùng hay khác dấu vân): lượt sau thấy dòng của lượt trước, nên luôn chỉ
còn một lượt sống; unique partial `uq_model_exports_fingerprint` chỉ còn là chốt chặn ở DB.

Dòng `done` mà lịch quét đã dọn tệp (`report_summary.pruned`, `jobs.py`) không còn là cache: N62 chuyển nó sang
`superseded` (ra khỏi chỉ mục partial) rồi mở lượt mới, không trả lại một lượt không còn GLB.
"""

import asyncio
import functools
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Final

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from apps.api.core.auth import Principal
from apps.api.model_export import snapshot_source, state
from apps.api.model_export.errors import MODEL_EXPORT_NOT_READY, export_not_found
from apps.api.model_export.schemas import ModelExport
from apps.api.model_export.settings import ModelExportSettings
from packages.core.clock import Clock
from packages.core.ids import is_id, new_id
from packages.db.hooks import on_after_commit
from packages.db.locks import lock_project_scope
from packages.domain.model_export.snapshot import canonical_json
from packages.domain.model_export.version import compiler_version, normalized_bytes
from packages.messaging import send_task
from packages.messaging.payloads.model_export import (
    MODEL_EXPORT_FILES,
    MODEL_EXPORT_SNAPSHOT,
    MODEL_EXPORT_TASK,
    ModelExportPayload,
)
from packages.storage.keys import model_export_object
from packages.storage.port import ObjectStorage, content_disposition

__all__ = ["download_file", "read_latest", "start_export"]

CACHE_CONTROL: Final = "private, max-age=600"
LOCK_SCOPE: Final = "model_export"
GLB_NAME: Final = "model.glb"

_SELECT: Final = (
    "SELECT id, status, quality, fingerprint, snapshot_revisions, report_summary, created_at, started_at, "
    "ended_at, failure_code, glb_bytes FROM model_exports "
)
_LIVE: Final = text(_SELECT + "WHERE project_id = :p AND fingerprint = :fp AND status IN ('queued', 'running', 'done')")
_LATEST: Final = text(
    _SELECT + "WHERE project_id = :p AND status <> 'superseded' ORDER BY created_at DESC, id DESC LIMIT 1"
)
_INSERT: Final = text(
    "INSERT INTO model_exports (id, project_id, created_by, fingerprint, snapshot_sha, snapshot_revisions, "
    "compiler_version, pack_version, status, created_at, updated_at) VALUES (:id, :p, :by, :fp, :sha, "
    "CAST(:revs AS jsonb), :compiler, :pack, 'queued', :now, :now) RETURNING id, status, quality, fingerprint, "
    "snapshot_revisions, report_summary, created_at, started_at, ended_at, failure_code, glb_bytes"
)
"""`RETURNING` trước commit: dựng phản hồi 202 từ chính dòng vừa chèn, không đọc lại sau khi khoá đã nhả (N62 khác
hay worker có thể đã đổi trạng thái dòng)."""
_RETIRE: Final = text(
    "UPDATE model_exports SET status = 'superseded', quality = NULL, updated_at = :now "
    "WHERE id = :id AND status = 'done'"
)
"""Bỏ cả `quality`: CHECK `quality_iff_done` đòi chất lượng khi và chỉ khi `done` (dòng đã dọn không còn tệp)."""
_FILE: Final = text("SELECT status, quality FROM model_exports WHERE id = :id AND project_id = :p")

_ISSUE_RANK: Final = {"critical": 0, "major": 1, "minor": 2}
"""Mức được trả ra `issues`; `info` là ghi chú, không phải thiếu sót, chỉ nằm trong `counts`."""


def _issues(summary: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Gom thiếu sót (`minor|major|critical`) của `report_summary` theo (mức, lý do), nặng trước, nhiều trước."""
    records = (summary or {}).get("records", [])
    grouped = Counter((r.get("severity", ""), r.get("reason", "")) for r in records if r.get("severity") in _ISSUE_RANK)
    ordered = sorted(grouped.items(), key=lambda item: (_ISSUE_RANK[item[0][0]], -item[1], item[0][1]))
    return [{"severity": s, "reason": r, "count": n} for (s, r), n in ordered]


def _wire(row: Row[tuple[object, ...]], current: str) -> ModelExport:
    """Một dòng `model_exports` + dấu vân hiện tại của dự án → `ModelExport`."""
    data = row._asdict()
    summary = data.pop("report_summary")
    return ModelExport.model_validate(
        {
            **data,
            "stale": data["fingerprint"] != current,
            "current_fingerprint": current,
            "snapshot_revisions": [
                {"level_id": r["levelId"], "level_name": r["levelName"], "revision": r["revision"]}
                for r in data["snapshot_revisions"]
            ],
            "counts": (summary or {}).get("counts", {}),
            "issues": _issues(summary),
        }
    )


@functools.cache
def _reader_hash() -> str:
    """Băm `snapshot_source.py` một lần mỗi tiến trình (mã không đổi khi đang chạy; N63 được thăm dò vài giây/lần)."""
    return hashlib.sha256(normalized_bytes(Path(snapshot_source.__file__))).hexdigest()[:8]


def _compiler(settings: ModelExportSettings) -> str:
    """Phiên bản bộ biên dịch: ghim tay qua cấu hình, không thì suy từ mã (đổi mã → cache cũ hết hiệu lực).

    Mã đọc ảnh chụp (`snapshot_source.py`) cũng quyết định đầu ra nên băm cả nó vào: sửa cách đọc document mà dấu vân
    không đổi thì cache trả lại mãi lượt dựng sai.
    """
    if settings.model_export_compiler_version:
        return settings.model_export_compiler_version
    return f"{compiler_version()}.{_reader_hash()}"


def _versions(settings: ModelExportSettings) -> dict[str, Any]:
    """Khối `versions` (bộ biên dịch, gói, lược đồ) theo cấu hình đang chạy."""
    return snapshot_source.versions_of(_compiler(settings), settings.model_export_pack_version)


async def _open_export(
    db: AsyncSession,
    storage: ObjectStorage,
    snap: snapshot_source.Snapshot,
    *,
    project_id: str,
    principal: Principal,
    clock: Clock,
    settings: ModelExportSettings,
) -> Row[tuple[object, ...]]:
    """Ghi `snapshot.json`, chèn dòng `queued`, hẹn `send_task` sau commit rồi `commit`; trả dòng vừa chèn. Hỏng →
    xoá object vừa ghi. `canonical_json` (tới 64 MiB) chạy ở threadpool, không chặn vòng sự kiện."""
    export_id = new_id("mex", clock)
    key = model_export_object(project_id, export_id, MODEL_EXPORT_SNAPSHOT)
    body = await asyncio.to_thread(canonical_json, snap.body)
    await storage.put(key, body, content_type="application/json", max_bytes=settings.model_export_snapshot_max_bytes)
    params = {
        "id": export_id,
        "p": project_id,
        "by": principal.user_id,
        "fp": snap.fingerprint,
        "sha": snap.sha,
        "revs": json.dumps(snap.revisions, ensure_ascii=False),
        "compiler": _compiler(settings),
        "pack": settings.model_export_pack_version,
        "now": clock.now(),
    }
    try:
        row = (await db.execute(_INSERT, params)).one()
        on_after_commit(db, lambda: send_task(MODEL_EXPORT_TASK, ModelExportPayload(export_id=export_id)))
        await db.commit()
    except BaseException:
        await storage.delete(key)
        raise
    return row


async def start_export(
    *,
    db: AsyncSession,
    storage: ObjectStorage,
    project_id: str,
    principal: Principal,
    clock: Clock,
    settings: ModelExportSettings,
) -> tuple[ModelExport, int]:
    """N62 — trả `(lượt, mã HTTP)`: 200 khi đã có lượt sống cùng dấu vân, 202 khi mở lượt mới; tự `commit`.

    Khoá (và kết nối DB) giữ cả lúc ghi snapshot lên kho (≤ 64 MiB): chỉ chặn N62 của cùng dự án, đủ cho một nút bấm;
    tách ghi kho ra ngoài khoá thì hai N62 song song cùng dấu vân sẽ ghi hai snapshot.
    """
    await lock_project_scope(db, LOCK_SCOPE, project_id)
    snap = await snapshot_source.take(db, project_id, _versions(settings))
    existing = (await db.execute(_LIVE, {"p": project_id, "fp": snap.fingerprint})).first()
    if existing is not None and not (existing.report_summary or {}).get("pruned"):
        return _wire(existing, snap.fingerprint), 200
    if existing is not None:
        await db.execute(_RETIRE, {"id": existing.id, "now": clock.now()})
    await state.supersede(db, project_id, clock)
    row = await _open_export(
        db, storage, snap, project_id=project_id, principal=principal, clock=clock, settings=settings
    )
    return _wire(row, snap.fingerprint), 202


async def read_latest(db: AsyncSession, *, project_id: str, settings: ModelExportSettings) -> ModelExport:
    """N63 — lượt mới nhất không `superseded`, kèm `stale`; chưa có → 404 `modelExport`."""
    row = (await db.execute(_LATEST, {"p": project_id})).first()
    if row is None:
        raise export_not_found()
    return _wire(row, await snapshot_source.current_fingerprint(db, project_id, _versions(settings)))


async def download_file(
    db: AsyncSession, storage: ObjectStorage, *, project_id: str, export_id: str, file_name: str
) -> StreamingResponse:
    """N64 — stream một tệp kết quả; lượt dự án khác/id sai mẫu/tên lạ/object đã dọn → 404, chưa sẵn sàng → 409.

    `model.glb` đòi `done` và chất lượng khác `blocked`; `report.json`, `CREDITS.txt` đòi `done`.
    """
    if file_name not in MODEL_EXPORT_FILES or not is_id("mex", export_id):
        raise export_not_found()
    row = (await db.execute(_FILE, {"id": export_id, "p": project_id})).first()
    if row is None:
        raise export_not_found()
    if row.status != "done" or (file_name == GLB_NAME and row.quality == "blocked"):
        raise MODEL_EXPORT_NOT_READY.error()
    key = model_export_object(project_id, export_id, file_name)
    info = await storage.stat(key)
    if info is None:
        raise export_not_found()
    return StreamingResponse(
        storage.open_read(key),
        media_type=info.content_type,
        headers={"Content-Disposition": content_disposition("attachment", file_name), "Cache-Control": CACHE_CONTROL},
    )
