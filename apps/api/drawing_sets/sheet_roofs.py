"""Mái của một tầng dựng từ khối mái đọc trên tờ mặt bằng mái (MAI-01), cho mái chính và mái tầng thấp.

`floor_blocks` đọc `machine.roofLines.sheet` của các hình mái trong bộ và đặt khối lên tầng (`roof_sheet`);
`blocks_roof` ghép khối dốc với mái bằng ở phần nhà không khối nào che, thành một `Roof`. Vùng che lấy từ khối trên tờ
mái chứ không từ tên phòng: tên phòng chỉ còn quyết phần mái bằng còn lại.

Rỗng (bộ phân tích trước MAI-01, tờ mái không đọc nổi, hai lưới trục không khớp) → nơi gọi dựng mái như cũ.
"""

import logging
from collections.abc import Sequence
from typing import Final

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.spatial_read.documents import FloorDocument
from packages.db.models.drawing_sets import DrawingSetViewRow
from packages.domain.drawing_set.building import BuildingProposal
from packages.domain.drawing_set.roof_sheet import PlanFrame, RoofSheet, SheetFloors, sheet_blocks
from packages.domain.spatial.model import Roof
from packages.domain.spatial.roof_blocks import RoofBlock, block_nodes
from packages.vision.roofs import XY, open_rects

__all__ = ["blocks_roof", "floor_blocks"]

_log: Final = logging.getLogger(__name__)

_CONFIDENCE: Final = 0.9
"""Độ tin của mái đọc từ tờ mái: trên mọi mái suy từ quy ước, dưới số người duyệt nhập."""
_MIN_DEPTH_MM: Final = 1500.0
"""Phần nhà không khối nào che mà hẹp hơn mức này là mép tường, không phải mái bằng (ngưỡng M-14)."""


def _sheets(rows: Sequence[DrawingSetViewRow]) -> list[RoofSheet]:
    """Tờ mái đọc được (`status: ok`) của các hình mái; JSONB sai dạng → bỏ kèm một dòng log."""
    out: list[RoofSheet] = []
    for row in rows:
        lines = row.machine.get("roofLines") if isinstance(row.machine, dict) else None
        raw = lines.get("sheet") if isinstance(lines, dict) else None
        if not isinstance(raw, dict) or raw.get("status") != "ok":
            continue
        try:
            out.append(RoofSheet.model_validate(raw))
        except ValidationError as exc:
            _log.warning("drawing_set_roof_sheet_unreadable", extra={"view_id": row.id, "errors": exc.error_count()})
    return out


def _frame(view: DrawingSetViewRow, document: FloorDocument) -> PlanFrame | None:
    """Hệ toạ độ lớp của tầng; chưa có tỉ lệ hay chưa có tường → `None`."""
    points = [point for wall in document.layer.walls for point in (wall.centreline.start, wall.centreline.end)]
    if document.scale_mm_per_px is None or not points:
        return None
    crop = view.crop or {"x_ratio": 0.0, "y_ratio": 0.0, "width_ratio": 1.0, "height_ratio": 1.0}
    xs, ys = [point.x for point in points], [point.y for point in points]
    return PlanFrame(
        view.file_id,
        view.page_index,
        (crop["x_ratio"], crop["y_ratio"], crop["width_ratio"], crop["height_ratio"]),
        float(document.scale_mm_per_px),
        (min(xs), min(ys), max(xs), max(ys)),
    )


async def floor_blocks(
    db: AsyncSession, frozen: BuildingProposal, view_id: str, document: FloorDocument, height_mm: int
) -> list[RoofBlock]:
    """Khối mái đọc trên tờ mái thuộc tầng của hình `view_id`, theo toạ độ lớp và sàn của tầng.

    Tầng mang mái chính là tầng có `RoofSpec` cao nhất. Bản đóng băng không có cốt sàn, hay bộ không có tờ mái đọc
    được → rỗng. Người dùng đổi chiều cao tầng sau khi xác nhận thì mái đi theo đỉnh tường. Hai câu SQL.
    """
    elevations = {
        level.level_ref: float(level.elevation_mm.value) for level in frozen.levels if level.elevation_mm is not None
    }
    roofed = [spec.level_ref for spec in frozen.roofs if spec.level_ref in elevations]
    view = await db.get(DrawingSetViewRow, view_id)
    if view is None or not roofed or (frame := _frame(view, document)) is None:
        return []
    stmt = select(DrawingSetViewRow).where(
        DrawingSetViewRow.set_id == view.set_id,
        DrawingSetViewRow.kind == "roof",
        DrawingSetViewRow.excluded.is_(False),
    )
    sheets = _sheets((await db.execute(stmt.order_by(DrawingSetViewRow.ord))).scalars().all())
    floors = SheetFloors(elevations, max(roofed, key=elevations.__getitem__))
    frozen_mm = next(
        (int(v.height_mm.value) for v in frozen.levels if v.level_ref == view_id and v.height_mm), height_mm
    )
    blocks = sheet_blocks(sheets, frame, view_id, floors, frozen_mm)
    return [block.lifted(height_mm - frozen_mm) for block in blocks]


def blocks_roof(
    blocks: Sequence[RoofBlock],
    rooms: Sequence[Sequence[XY]],
    *,
    under: Sequence[Sequence[XY]] = (),
    thickness_mm: int,
    own_id: str,
    level_id: str,
    height_mm: int,
) -> Roof | None:
    """Mái AI gồm các khối dốc và mái bằng ở đỉnh tường cho phần `rooms` không khối nào che; `under` là phòng tầng
    trên, cũng che. `None` khi khối không dựng được bằng hình Pascal (log, nơi gọi dựng mái như cũ).

    Khối nổi có tường đỡ (`wall_mm`) không che gì: dưới nó vẫn là mái bằng.
    """
    covers = [*under, *(block.corners for block in blocks if block.wall_mm <= 0)]
    flats = [
        RoofBlock(*box, sides={}, cap_mm=float(height_mm))
        for box in open_rects(rooms, thickness_mm / 2, covers, _MIN_DEPTH_MM)
    ]
    try:
        nodes = block_nodes([*blocks, *flats], roof_id=own_id, wall_thickness_mm=thickness_mm)
        return Roof(id=own_id, level_id=level_id, nodes=nodes, confidence=_CONFIDENCE, source="ai", reviewed=False)
    except ValueError as exc:
        _log.warning("drawing_set_sheet_roof_refused", extra={"level_id": level_id, "error": str(exc)[:200]})
        return None
