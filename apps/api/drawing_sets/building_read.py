"""Đọc đề xuất ngôi nhà của một bộ hồ sơ (NHA-06a, thiết kế §2.E; chỉ đọc).

Đề xuất tính ngay lúc đọc bằng `propose_building`, không lưu DB. Đầu vào là thứ **người duyệt đã chốt** ở N59: loại
hình và khung của từng dòng `drawing_set_views` chưa bị loại, cộng chữ OCR của trang (`PageReadingDoc` worker `ml`
ghi lúc phân tích). Hình `plan` là tầng; hình `roof` và `section` chỉ thành nguồn khi loại đã chắc (máy xếp từ
`NOT_PLAN_SURE`, hoặc người duyệt tự đặt — N59 ghi độ tin 1). Số tầng người duyệt đặt ở N59 (cũng độ tin 1) thắng số
máy đọc từ chữ (NHA-20). Thứ tự hình (`ord`, theo trang/khung) không phải thứ tự tầng: `order_known=False`.

Hai câu SQL (bộ, hình) rồi trả kết nối (`rollback`, K36). Kết quả đọc của các trang lấy song song qua cổng kho; phần
dựng hình + giải chạy trong nhóm luồng riêng `_BUILDERS` (R-23). Cả phần đọc + giải trong `DEADLINE_S`, quá hạn → 503
`DEPENDENCY_UNAVAILABLE`, không trả nửa kết quả (mẫu N52, `service.py`). Trang thiếu hay hỏng kết quả đọc chỉ có
nghĩa "hình không có chữ".
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Final

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.drawing_sets.analysis import page_readings
from apps.api.drawing_sets.assembly import FROZEN_VERSION, frozen_proposal
from apps.api.drawing_sets.service import DEADLINE_S, RETRY_AFTER_S
from apps.api.drawing_sets.set_read import FULL_PAGE, load_set
from apps.api.drawing_sets.set_review import USER_CONFIDENCE
from apps.api.drawing_sets.stacking import stale_uppers
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.db.models.floors import FloorRow
from packages.domain.drawing_set import HouseView, SectionView
from packages.domain.drawing_set.assembly import FloorAssembly, LowerRoof
from packages.domain.drawing_set.building import BuildingProposal, UnitCounts
from packages.domain.drawing_set.decisions import Decisions, decide
from packages.domain.drawing_set.roof_sheet import check_sheets
from packages.domain.drawing_set.set_analysis import (
    NOT_PLAN_SURE,
    Box,
    PageReading,
    Text,
    assign_texts,
    is_ladder_section,
)
from packages.domain.drawing_set.stacking import FloorStack
from packages.storage.port import ObjectStorage

__all__ = [
    "DEADLINE_S",
    "FROZEN_VERSION",
    "RETRY_AFTER_S",
    "BuildingInputs",
    "BuildingSource",
    "load_inputs",
    "propose",
    "propose_from_readings",
    "read_building",
]

_log: Final = logging.getLogger(__name__)

_ANALYSED: Final = frozenset({"review", "confirmed"})
"""Trạng thái mà bộ đã có hình và kết quả đọc trang."""
_READ_CONCURRENCY: Final = 4
"""Số kết quả đọc lấy cùng lúc (như N52)."""
_BUILDERS: Final = ThreadPoolExecutor(max_workers=2, thread_name_prefix="set-building")
"""Luồng giải riêng: quá hạn không dừng được luồng đang chạy, nên số luồng là trần CPU của route này."""
_PYRAMID_HIPS: Final = 4
"""Số nét hip của mái tháp: bốn hip chụm một đỉnh, không có nóc."""

type _Page = tuple[str, int]


@dataclass(frozen=True)
class BuildingSource:
    """Một hình chưa bị loại của bộ: mã, trang, khung theo tỉ lệ trang, loại và độ tin của loại, số tầng người duyệt
    đặt ở N59 (`None`: họ chưa đặt, số do máy đọc)."""

    view_id: str
    page: _Page
    crop: Mapping[str, float]
    kind: str
    kind_confidence: float
    reviewed_storey: int | None = None
    targeted: bool = False
    """Người duyệt đã gán hình vào một tầng (có sẵn hay mới) ở N59: hai hình như vậy là hai tầng khác nhau (T-04)."""
    hip: bool = False
    """Nét vector của hình cho gợi ý mái bốn mái (`machine.roofLines.hint == "hip"`, NHA-13)."""
    sheet: object = None
    """`machine.roofLines.sheet`: khối mái đọc trên hình (MAI-01), `None` khi chưa đọc."""


@dataclass(frozen=True)
class BuildingInputs:
    """Đầu vào của một lần tính đề xuất: hình chưa bị loại theo `ord`, quyết định của người duyệt (nếu có), cốt
    đang lưu của tầng có sẵn mà từng hình được gán (luật T-05 với tầng có sẵn, NHA-32), và bằng chứng hệ đơn vị đã
    lưu lúc phân tích (NO-702; `None` = bộ phân tích trước NHA-50)."""

    sources: tuple[BuildingSource, ...]
    decisions: Decisions | None
    existing: Mapping[str, int] = field(default_factory=dict)
    units: UnitCounts | None = None


def _hip_hint(machine: object) -> bool:
    """`machine.roofLines` của hình cho thấy một mái bốn mái trọn vẹn; JSONB vắng, chưa đọc hay sai hình dạng → `False`.

    Gợi ý `hip` (≥ 2 nét hip) chưa đủ: hai nét hip chụm nhau mà không có nóc là hai nét gạch vật liệu tường chắn mái
    (PDF vẽ nét gạch dài rồi cắt theo khung, bộ đọc vector không áp khung cắt) trên một mái bằng. Mái bốn mái thật có
    nóc nối hai đầu trong của hip, hoặc bốn hip chụm đỉnh (mái tháp).
    """
    lines = machine.get("roofLines") if isinstance(machine, Mapping) else None
    if not isinstance(lines, Mapping) or lines.get("hint") != "hip":
        return False
    hips, ridges = lines.get("hips"), lines.get("ridges")
    return (isinstance(ridges, int) and ridges >= 1) or (isinstance(hips, int) and hips >= _PYRAMID_HIPS)


def _sheet(machine: object) -> object:
    """`machine.roofLines.sheet` thô của hình; vắng hay sai hình dạng → `None`."""
    lines = machine.get("roofLines") if isinstance(machine, Mapping) else None
    return lines.get("sheet") if isinstance(lines, Mapping) else None


async def _load_views(db: AsyncSession, set_id: str) -> list[BuildingSource]:
    """Hình chưa bị loại của bộ theo `ord`, chép ra dữ liệu thường (dòng ORM hết hạn sau `rollback`).

    Số tầng là của người duyệt khi độ tin bằng `USER_CONFIDENCE` (N59 ghi); máy không bao giờ cho độ tin tầng 1.
    """
    rows = (
        await db.execute(
            select(DrawingSetViewRow)
            .where(DrawingSetViewRow.set_id == set_id, DrawingSetViewRow.excluded.is_(False))
            .order_by(DrawingSetViewRow.ord)
        )
    ).scalars()
    return [
        BuildingSource(
            row.id,
            (row.file_id, row.page_index),
            row.crop or FULL_PAGE,
            row.kind,
            row.kind_confidence,
            row.storey_no if row.storey_confidence == USER_CONFIDENCE else None,
            row.target_mode in ("floor", "newFloor"),
            _hip_hint(row.machine),
            _sheet(row.machine),
        )
        for row in rows
    ]


async def _existing_levels(db: AsyncSession, set_id: str) -> dict[str, int]:
    """Hình chưa bị loại có đích "tầng có sẵn" → cốt đang lưu của tầng đó. Tầng đã xoá hay là mặt cắt thì bỏ: N60 từ
    chối đích đó (422) trước khi tới luật này."""
    rows = await db.execute(
        select(DrawingSetViewRow.id, FloorRow.elevation_mm)
        .join(FloorRow, FloorRow.pk == DrawingSetViewRow.target_floor_pk)
        .where(
            DrawingSetViewRow.set_id == set_id,
            DrawingSetViewRow.excluded.is_(False),
            DrawingSetViewRow.target_mode == "floor",
            FloorRow.deleted_at.is_(None),
            FloorRow.is_section.is_(False),
        )
    )
    return {view_id: int(elevation) for view_id, elevation in rows}


async def _read_pages(
    storage: ObjectStorage, project_id: str, set_id: str, pages: Sequence[_Page]
) -> dict[_Page, PageReading]:
    """Kết quả đọc của từng trang, tối đa `_READ_CONCURRENCY` lượt cùng lúc; lỗi kho đầu tiên huỷ các lượt còn lại."""
    gate = asyncio.Semaphore(_READ_CONCURRENCY)

    async def one(page: _Page) -> PageReading:
        """Kết quả đọc một trang."""
        async with gate:
            return (await page_readings(storage, project_id, set_id, [page]))[0]

    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(one(page)) for page in pages]
    except ExceptionGroup as failed:
        raise failed.exceptions[0] from None
    return {page: task.result() for page, task in zip(pages, tasks, strict=True)}


def _box(crop: Mapping[str, float], size: tuple[int, int]) -> Box:
    """Khung theo tỉ lệ trang → hộp điểm ảnh `(x0, y0, x1, y1)`."""
    width, height = size
    x0, y0 = crop["x_ratio"] * width, crop["y_ratio"] * height
    return x0, y0, x0 + crop["width_ratio"] * width, y0 + crop["height_ratio"] * height


def propose_from_readings(inputs: BuildingInputs, readings: Mapping[_Page, PageReading]) -> BuildingProposal:
    """Phần tốn CPU, đồng bộ (chạy trong `_BUILDERS`): chia chữ của trang cho từng hình rồi `decide`.

    Công khai vì thước Mức 3 (`tools/bench/muc3/predict.py`) gọi đúng hàm này trên kết quả đọc có sẵn (NO-621).

    Chữ thuộc hình nhỏ nhất chứa tâm hộp chữ (`assign_texts`, như lúc máy phân tích), nên hình lồng nhau trên một
    trang không nhận trùng chữ.
    """
    sources = inputs.sources
    drawn: dict[str, tuple[tuple[Text, ...], tuple[int, int]]] = {}
    for page, reading in readings.items():
        group = [source for source in sources if source.page == page]
        boxes = [_box(source.crop, reading.size) for source in group]
        for source, box, texts in zip(group, boxes, assign_texts(boxes, reading.texts), strict=True):
            drawn[source.view_id] = texts, (max(1, round(box[2] - box[0])), max(1, round(box[3] - box[1])))
    plans = [source for source in sources if source.kind == "plan"]
    sure = [source for source in sources if source.kind_confidence >= NOT_PLAN_SURE]
    return decide(
        inputs.decisions,
        [HouseView(source.view_id, *drawn[source.view_id], index) for index, source in enumerate(plans)],
        [
            SectionView(*drawn[source.view_id])
            for source in sources
            if is_ladder_section(source.kind, source.kind_confidence, *drawn[source.view_id])
        ],
        roofs=[HouseView(source.view_id, *drawn[source.view_id], 0) for source in sure if source.kind == "roof"],
        storey_nos={source.view_id: source.reviewed_storey for source in plans if source.reviewed_storey is not None},
        existing=inputs.existing,
        units=inputs.units,
        targeted={source.view_id for source in plans if source.targeted},
        hip_views=[source.view_id for source in sure if source.kind == "roof" and source.hip],
        roof_sheets={  # chữ cả tờ của hình mái: ghi chú "đua 900" nằm ngoài khung hình (NO-996)
            source.view_id: readings[source.page].texts
            for source in sure
            if source.kind == "roof" and source.page in readings
        },
        roof_check=check_sheets([s.sheet for s in sources if s.kind == "roof" and s.sheet is not None]),
    )


def stored_decisions(drawing_set: DrawingSetRow) -> Decisions | None:
    """Quyết định của người duyệt lưu trong `building.decisions`; `None` khi chưa ai gửi.

    JSONB không còn đúng hình dạng: bộ chưa xác nhận → ném `ValidationError` (500), thà hỏng ồn ào còn hơn N60 xác
    nhận bằng quyết định đọc thiếu. Bộ `confirmed` → `None` kèm một dòng log (NHA-20, NO-607): N60 không chạy lại,
    quyết định chỉ còn là lịch sử, nên mô hình `Decisions` đổi về sau không được làm route đọc trả 500 mãi.
    """
    raw = (drawing_set.building or {}).get("decisions")
    if raw is None:
        return None
    try:
        return Decisions.model_validate(raw)
    except ValidationError as exc:
        if drawing_set.status != "confirmed":
            raise
        _log.warning("set_decisions_unreadable", extra={"set_id": drawing_set.id, "error": type(exc).__name__})
        return None


def _frozen(drawing_set: DrawingSetRow) -> BuildingProposal | None:
    """Bản đề xuất đóng băng của bộ đã xác nhận; `None` khi bộ chưa xác nhận hoặc chưa từng đóng băng.

    Bản lưu khác `FROZEN_VERSION`, hoặc không còn khớp mô hình hiện tại (mã mới thêm trường), cũng trả `None` kèm một
    dòng log: route đọc khi đó tính lại, chứ không trả 500 mãi mãi cho một bộ đã xác nhận.
    """
    return frozen_proposal(drawing_set.building, drawing_set.id) if drawing_set.status == "confirmed" else None


async def load_inputs(db: AsyncSession, drawing_set: DrawingSetRow) -> BuildingInputs:
    """Mọi thứ của DB mà đề xuất cần (hình chưa bị loại, quyết định đã lưu, cốt tầng có sẵn được gán, hệ đơn vị của
    bộ), chép ra trước khi trả kết nối."""
    views = tuple(await _load_views(db, drawing_set.id))
    metric, imperial = drawing_set.units_metric, drawing_set.units_imperial
    units = None if metric is None or imperial is None else (metric, imperial)
    return BuildingInputs(views, stored_decisions(drawing_set), await _existing_levels(db, drawing_set.id), units)


async def propose(storage: ObjectStorage, project_id: str, set_id: str, inputs: BuildingInputs) -> BuildingProposal:
    """Đọc kết quả đọc của các trang rồi tính đề xuất kèm quyết định; không đụng DB.

    Đọc + giải quá `DEADLINE_S` → 503 `DEPENDENCY_UNAVAILABLE`, không trả nửa kết quả.
    """
    pages = sorted({source.page for source in inputs.sources})
    try:
        async with asyncio.timeout(DEADLINE_S):
            readings = await _read_pages(storage, project_id, set_id, pages)
            # quá hạn không dừng được luồng giải đang chạy; nó tự xong và chỉ chiếm một chỗ của `_BUILDERS`.
            return await asyncio.get_running_loop().run_in_executor(_BUILDERS, propose_from_readings, inputs, readings)
    except TimeoutError as exc:
        raise DEPENDENCY_UNAVAILABLE.error(retry_after=RETRY_AFTER_S) from exc


def _stored_entries[M: BaseModel](
    set_id: str, raw: object, model: type[M], event: str = "set_stacking_unreadable"
) -> dict[str, M]:
    """Từng mục của một map thô trong `building` (`stacking`, `assembly`, `lowerRoofs`) qua `model`; mục hỏng (mã mới
    đổi trường, dữ liệu lạ) bị bỏ kèm một dòng log `event` nêu `levelRef` và loại lỗi — mục lành vẫn ra dây. Không
    phải map → không mục nào."""
    if not isinstance(raw, Mapping):
        _log.warning(event, extra={"set_id": set_id, "level_ref": None, "error": "TypeError"})
        return {}
    entries: dict[str, M] = {}
    for ref, value in raw.items():
        try:
            entries[ref] = model.model_validate(value)
        except ValidationError as exc:
            _log.warning(event, extra={"set_id": set_id, "level_ref": ref, "error": type(exc).__name__})
    return entries


def _read_entries[M: BaseModel](
    drawing_set: DrawingSetRow, key: str, model: type[M], event: str
) -> dict[str, M] | None:
    """Kết quả ráp đã lưu ở `building[key]` (`assembly`: mái chính, `lowerRoofs`: mái tầng thấp; NHA-34, chỉ bộ
    `confirmed` có). `None` khi chưa có hay không mục nào đọc được; mục hỏng bị bỏ kèm một dòng log
    `event` (`_stored_entries`): kết quả dẫn xuất không được làm hỏng (500) cả màn duyệt."""
    raw = (drawing_set.building or {}).get(key)
    if raw is None:
        return None
    return _stored_entries(drawing_set.id, raw, model, event) or None


async def read_stacking(db: AsyncSession, drawing_set: DrawingSetRow) -> dict[str, tuple[FloorStack, bool]] | None:
    """Kết quả chồng tầng đã lưu (lượt quét NHA-11a; chỉ bộ `confirmed`), mỗi mục kèm "còn khớp tầng hiện tại".

    `None` khi chưa có hay không mục nào đọc được. Mục hỏng bị bỏ (`_stored_entries`): kết quả dẫn xuất không được
    làm hỏng (500) cả màn duyệt.
    Mục cũ (`stale_uppers`: tầng đã sửa sau lúc tính, hình không còn là tầng trên/tầng dưới) vẫn ra dây nhưng
    `trusted: false`, để FE không căn theo độ dời của tài liệu cũ (NO-681). Thêm một câu SQL, chỉ khi có mục.
    """
    raw = (drawing_set.building or {}).get("stacking")
    if raw is None:
        return None
    entries = _stored_entries(drawing_set.id, raw, FloorStack)
    if not entries:
        return None
    stale = await stale_uppers(db, drawing_set.id, raw)
    return {ref: (entry, ref not in stale) for ref, entry in entries.items()}


type _Found = tuple[
    BuildingProposal,
    Decisions | None,
    dict[str, tuple[FloorStack, bool]] | None,
    dict[str, FloorAssembly] | None,
    dict[str, LowerRoof] | None,
]


async def read_building(db: AsyncSession, storage: ObjectStorage, *, project_id: str, set_id: str) -> _Found | None:
    """Đề xuất ngôi nhà của một bộ kèm quyết định, kết quả chồng tầng và kết quả ráp mái (chính, tầng thấp) đã lưu;
    `None` khi bộ chưa qua phân tích.

    Bộ đã xác nhận và có bản đóng băng (`building.confirmed`, N60 ghi) → trả đúng bản đó, không tính lại: mã mới
    triển khai sau lúc xác nhận không được làm đề xuất khác cái người dùng đã nhận. Bộ không có, đã xoá hay của dự án
    khác → 404 `resource:"drawingSet"`.
    """
    drawing_set = await load_set(db, project_id=project_id, set_id=set_id)
    if drawing_set.status not in _ANALYSED:
        await db.rollback()
        return None
    stacking = await read_stacking(db, drawing_set)
    assembly = _read_entries(drawing_set, "assembly", FloorAssembly, "set_assembly_unreadable")
    lower_roofs = _read_entries(drawing_set, "lowerRoofs", LowerRoof, "set_lower_roofs_unreadable")
    frozen = _frozen(drawing_set)
    if frozen is not None:
        found = frozen, stored_decisions(drawing_set), stacking, assembly, lower_roofs
        await db.rollback()
        return found
    inputs = await load_inputs(db, drawing_set)
    await db.rollback()
    return await propose(storage, project_id, set_id, inputs), inputs.decisions, stacking, assembly, lower_roofs
