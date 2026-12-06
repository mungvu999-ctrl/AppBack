"""Model trên dây của bộ xuất GLB (camelCase qua `WireModel`)."""

from typing import Literal

from apps.api.core.wire import WireDatetime, WireModel

type ModelExportStatus = Literal["queued", "running", "done", "failed", "superseded"]
type ModelExportQuality = Literal["ready", "degraded", "blocked"]


class SnapshotRevision(WireModel):
    """Revision của một tầng trong snapshot của lượt (tên tầng lúc chụp)."""

    level_id: str
    level_name: str
    revision: int


class ExportIssue(WireModel):
    """Thiếu sót gom theo (mức, lý do) từ `report_summary.records`."""

    severity: Literal["minor", "major", "critical"]
    reason: str
    count: int


class ModelExport(WireModel):
    """Một lượt xuất: N62 trả lượt mới/đã có cùng dấu vân, N63 trả lượt mới nhất không bị thay.

    `quality` chỉ có khi `done`, `failureCode` chỉ khi `failed`; trường `None` vắng hẳn trên dây (W2). `stale` = dấu
    vân hiện tại của dự án khác dấu vân của lượt. Node trong `model.glb` tra theo extras `appId` + `levelId`, không
    theo tên: cùng id ở hai tầng thì Blender thêm hậu tố `.001` vào tên (NO-912).
    """

    id: str
    status: ModelExportStatus
    quality: ModelExportQuality | None = None
    stale: bool
    fingerprint: str
    current_fingerprint: str
    snapshot_revisions: list[SnapshotRevision]
    counts: dict[str, int]
    issues: list[ExportIssue]
    created_at: WireDatetime
    started_at: WireDatetime | None = None
    ended_at: WireDatetime | None = None
    failure_code: str | None = None
    glb_bytes: int | None = None
