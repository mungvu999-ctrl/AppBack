"""Bước chồng tầng của lịch `drawing_set.assemble` (NHA-11a, thiết kế §2.B, §3 "Nhóm X"; nợ NO-522, NO-527, NO-544).

Chạy ngay sau lượt ráp mái (`assembly.assemble_sets`), cùng hàm lịch. Mỗi lượt:

1. **Chọn cặp** (`_due`): mỗi bộ `confirmed`, các tầng thật của nó (hình `floor`/`newFloor`, không phải dòng mặt cắt
   `is_section`) xếp theo cốt; mỗi hai tầng liền nhau là một cặp. Cặp tới lượt khi lượt chạy mới nhất của cả hai tầng
   đã xong và kết quả đã lưu (`building.stacking[<levelRef tầng trên>]`) khác tầng dưới hay khác `revision` tài liệu.
2. **Tính** ngoài mọi khoá: đọc hai tài liệu tầng, `stack_floors` + luật nhóm X (`check_pair`) trong luồng riêng (CPU
   cỡ giây, R-23).
3. **Lưu** dưới khoá dòng bộ (`FOR UPDATE`, cùng khoá mà lượt ráp mái giữ khi ghi `building.assembly`), gộp vào
   `building` đọc lại dưới khoá; mục của tầng không còn là tầng trên của cặp nào bị bỏ.

`revisions` lưu là `revision` của tài liệu **đã đọc**: người dùng ghi xen giữa bước 2 và 3 thì lượt sau thấy lệch và
tính lại. Không ghi gì vào tài liệu tầng, không migration, không ra dây (NHA-11b). Một cặp hỏng chỉ ghi log, không
chặn cặp khác; mái đã ráp xong trước bước này.

shortcut: mỗi chu kỳ đọc mọi hình tầng của mọi bộ đã xác nhận (trần `ROW_CAP` dòng), như lượt ráp mái (NO-598); khi số
bộ lên hàng nghìn thì chỉ quét bộ có tầng vừa đổi.
"""

import asyncio
import itertools
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.drawing_sets.assembly import FLOOR_MODES, latest_run
from apps.api.drawings.runs import FINAL_RUN_STATUSES
from apps.api.spatial_read.codec import DocumentCorruptError
from apps.api.spatial_read.documents import FloorDocument, load_documents
from packages.db.engine import session_scope
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.db.models.drawings import UploadRow
from packages.db.models.floors import FloorRow
from packages.db.models.projects import Project
from packages.db.models.spatial import FloorDocumentRow
from packages.domain.drawing_set.stacking import FloorStack, StackConflict, check_pair
from packages.domain.spatial.model import SpatialLayer
from packages.vision.stacking.floors import stack_floors

_log: Final = logging.getLogger(__name__)

STACK_BATCH: Final = 10
"""Số cặp tối đa mỗi lượt: mỗi cặp 2-4 giây CPU (đo trên DS-466), lượt quét phải gọn trong chu kỳ 60 giây."""
ROW_CAP: Final = 5000
"""Số hình tầng tối đa đọc mỗi lượt (R-21); bộ cuối bị cắt ngang thì để lượt sau."""
_EMPTY: Final = SpatialLayer(walls=(), openings=(), rooms=(), furniture=())


@dataclass(frozen=True, slots=True)
class _Storey:
    """Một tầng thật của bộ: hình mặt bằng đại diện (`levelRef`), dòng tầng, `revision` tài liệu, lượt chạy đã xong."""

    view_id: str
    floor_pk: int
    revision: int
    ready: bool


@dataclass(frozen=True, slots=True)
class _Pair:
    """Một cặp tầng liền nhau tới lượt chồng, kèm mọi `levelRef` tầng trên của bộ (để bỏ mục cũ khi lưu)."""

    set_id: str
    lower: _Storey
    upper: _Storey
    uppers: frozenset[str]


def _stale(stored: Mapping[str, Any], lower: _Storey, upper: _Storey) -> bool:
    """Kết quả lưu của tầng trên vắng, hay tính với tầng dưới khác / `revision` khác."""
    entry = stored.get(upper.view_id)
    if not isinstance(entry, Mapping):
        return True
    return entry.get("lowerRef") != lower.view_id or entry.get("revisions") != [lower.revision, upper.revision]


def _set_pairs(set_id: str, stored: Mapping[str, Any], storeys: Sequence[_Storey]) -> list[_Pair]:
    """Các cặp tới lượt của một bộ (tầng đã xếp theo cốt): cả hai tầng xong lượt chạy và kết quả lưu đã cũ."""
    uppers = frozenset(storey.view_id for storey in storeys[1:])
    return [
        _Pair(set_id, lower, upper, uppers)
        for lower, upper in itertools.pairwise(storeys)
        if lower.ready and upper.ready and _stale(stored, lower, upper)
    ]


async def _due(db: AsyncSession, batch: int, row_cap: int) -> list[_Pair]:
    """Các cặp tới lượt, tối đa `batch` (bước 1 ở docstring module); một câu SQL, ghép cặp bằng Python.

    Tầng chưa có lượt chạy hay đang chạy vẫn giữ chỗ trong thứ tự (nó chỉ làm hai cặp kề nó chưa tới lượt), nên hai tầng
    cách nhau một tầng không bao giờ bị chồng lên nhau.
    """
    run = latest_run()
    stmt = (
        select(
            DrawingSetRow.id,
            DrawingSetRow.building["stacking"],
            DrawingSetViewRow.id,
            FloorRow.pk,
            func.coalesce(FloorDocumentRow.revision, 0),
            run.c.status,
        )
        .select_from(DrawingSetRow)
        .join(Project, Project.id == DrawingSetRow.project_id)
        .join(DrawingSetViewRow, DrawingSetViewRow.set_id == DrawingSetRow.id)
        .join(UploadRow, UploadRow.id == DrawingSetViewRow.upload_id)
        .join(FloorRow, FloorRow.pk == UploadRow.floor_pk)
        .outerjoin(run, true())
        .outerjoin(FloorDocumentRow, FloorDocumentRow.floor_pk == FloorRow.pk)
        .where(
            DrawingSetRow.status == "confirmed",
            DrawingSetRow.deleted_at.is_(None),
            Project.deleted_at.is_(None),
            DrawingSetViewRow.excluded.is_(False),
            DrawingSetViewRow.target_mode.in_(FLOOR_MODES),
            FloorRow.deleted_at.is_(None),
            FloorRow.is_section.is_(False),
        )
        .order_by(DrawingSetRow.id, FloorRow.elevation_mm, FloorRow.floor_order, DrawingSetViewRow.ord)
        .limit(row_cap)
    )
    rows = (await db.execute(stmt)).all()
    if len(rows) == row_cap:  # bộ cuối có thể bị cắt ngang: ghép cặp trên nửa bộ sẽ chồng nhầm và xoá mục đúng
        rows = [row for row in rows if row[0] != rows[-1][0]]
    sets: dict[str, tuple[Mapping[str, Any], list[_Storey]]] = {}
    for set_id, stored, view_id, floor_pk, revision, status in rows:
        sets.setdefault(set_id, (stored or {}, []))[1].append(
            _Storey(view_id, floor_pk, revision, status in FINAL_RUN_STATUSES)
        )
    pairs = [pair for set_id, (stored, storeys) in sets.items() for pair in _set_pairs(set_id, stored, storeys)]
    return pairs[:batch]


def _measure(pair: _Pair, lower: FloorDocument | None, upper: FloorDocument | None) -> FloorStack:
    """Chồng tầng trên lên tầng dưới và kiểm nhóm X (thuần, nặng CPU); tầng chưa có tài liệu: lớp rỗng, `revision` 0."""
    below = (_EMPTY, ()) if lower is None else (lower.layer, lower.axes)
    above = (_EMPTY, ()) if upper is None else (upper.layer, upper.axes)
    result = stack_floors(below, above)
    refs = (pair.lower.view_id, pair.upper.view_id)
    hits, unchecked = check_pair(
        refs, below[0], above[0], result.shift_mm, result.confidence, conflicts=len(result.conflict)
    )
    return FloorStack(
        lower_ref=pair.lower.view_id,
        revisions=(0 if lower is None else lower.revision, 0 if upper is None else upper.revision),
        shift_mm=result.shift_mm,
        confidence=result.confidence,
        basis=result.basis,
        conflict=tuple(StackConflict(cue=item.cue, shift_mm=item.shift_mm) for item in result.conflict),
        hits=hits,
        unchecked=unchecked,
    )


async def _store(db: AsyncSession, pair: _Pair, entry: FloorStack) -> str:
    """Ghi kết quả của cặp vào `building.stacking` dưới khoá dòng bộ; `SKIPPED` khi bộ không còn `confirmed`.

    Trả `TRUSTED` khi độ dời qua X-06, không thì `UNTRUSTED` (người dùng tự căn, không sinh mái tầng thấp).
    """
    row = (
        await db.execute(
            select(DrawingSetRow)
            .where(
                DrawingSetRow.id == pair.set_id,
                DrawingSetRow.status == "confirmed",
                DrawingSetRow.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        return "SKIPPED"
    building: Mapping[str, Any] = row.building or {}
    stored: Mapping[str, Any] = building.get("stacking") or {}
    kept = {ref: value for ref, value in stored.items() if ref in pair.uppers}
    row.building = {**building, "stacking": kept | {pair.upper.view_id: entry.model_dump(mode="json", by_alias=True)}}
    return "UNTRUSTED" if any(hit.code == "X-06" for hit in entry.hits) else "TRUSTED"


async def stack_sets(
    sessionmaker: async_sessionmaker[AsyncSession], *, batch: int = STACK_BATCH, row_cap: int = ROW_CAP
) -> Counter[str]:
    """Lõi của bước chồng tầng (tiêm được cho test): một lượt; trả số cặp theo mã kết quả.

    Mỗi cặp một lượt đọc và một giao dịch ghi riêng (R-20: tính hình theo từng cặp, không gom được). Tài liệu tầng hỏng
    hay số liệu bị mô hình từ chối chỉ ghi log rồi đếm `FAILED`; cặp đó được thử lại ở chu kỳ sau. Lỗi hạ tầng (DB)
    không bị bắt: lượt dừng, chu kỳ sau làm tiếp (R-16).
    """
    async with sessionmaker() as db:
        pairs = await _due(db, batch, row_cap)
    done: Counter[str] = Counter()
    for pair in pairs:
        try:
            async with sessionmaker() as db:
                documents = await load_documents(db, [pair.lower.floor_pk, pair.upper.floor_pk])
            lower, upper = documents.get(pair.lower.floor_pk), documents.get(pair.upper.floor_pk)
            entry = await asyncio.to_thread(_measure, pair, lower, upper)
            async with session_scope(sessionmaker) as db:
                code = await _store(db, pair, entry)
        except (ValueError, DocumentCorruptError):
            extra = {"set_id": pair.set_id, "upper": pair.upper.view_id}
            _log.exception("drawing_set_stack_pair_failed", extra=extra)
            code = "FAILED"
        done[code] += 1
    return done
