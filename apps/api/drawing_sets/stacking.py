"""Bước chồng tầng của lịch `drawing_set.assemble` (NHA-11a, thiết kế §2.B, §3 "Nhóm X"; nợ NO-522, NO-527, NO-544).

Chạy ngay sau lượt ráp mái (`assembly.assemble_sets`), cùng hàm lịch. Mỗi lượt:

1. **Chọn việc** (`_plan`): các bộ `confirmed` (trần `SET_CAP`), rồi tầng thật của chúng (hình `floor`/`newFloor`, không
   phải dòng mặt cắt `is_section`, mỗi tầng một lần) xếp theo cốt; mỗi hai tầng liền nhau là một cặp. Cặp tới lượt khi
   lượt chạy mới nhất của cả hai tầng đã xong và kết quả đã lưu (`building.stacking[<levelRef tầng trên>]`) khác tầng
   dưới hay khác `revision` tài liệu. Bộ có mục lưu của hình không còn là tầng trên nào thì được dọn, kể cả khi không
   cặp nào tới lượt (tầng trên cùng bị xoá/loại, bộ còn dưới hai tầng).
2. **Tính** ngoài mọi khoá: đọc hai tài liệu tầng, `stack_floors` + luật nhóm X (`check_pair`) trong luồng riêng (CPU
   cỡ giây, R-23).
3. **Lưu** dưới khoá dòng bộ (`FOR UPDATE`, cùng khoá mà lượt ráp mái giữ khi ghi `building.assembly`), gộp vào
   `building` đọc lại dưới khoá.

`revisions` lưu là `revision` của tài liệu **đã đọc**: người dùng ghi xen giữa bước 2 và 3 thì lượt sau thấy lệch và
tính lại. Cặp mà phép tính hỏng được lưu một mục đánh dấu hỏng (`error`, X-06) với `revision` hiện tại, nên chỉ thử lại
khi tài liệu đổi: cặp hỏng mãi không chiếm chỗ của cặp lành ở các lượt sau. Lỗi lạ (ngoài `_PAIR_ERRORS`, không phải
của DB) cũng để lại mục đánh dấu hỏng rồi mới nổi lên (NO-688): lượt sau đi tiếp các cặp khác thay vì dừng ở cùng cặp.
Không ghi gì vào tài liệu tầng, không migration, ra dây ở route `building` (NHA-11b, `stale_uppers`); mái đã ráp xong
trước bước này.

shortcut: mỗi chu kỳ đọc mọi bộ đã xác nhận tới `SET_CAP` (quá trần thì ghi cảnh báo, bộ sau trần không được chồng —
NO-653); khi số bộ lên hàng nghìn thì chỉ quét bộ có tầng vừa đổi.
"""

import asyncio
import itertools
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

import cv2
from shapely.errors import GEOSException
from sqlalchemy import func, select, true
from sqlalchemy.exc import SQLAlchemyError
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
SET_CAP: Final = 1000
"""Số bộ đã xác nhận tối đa xét mỗi lượt (R-21); quá trần thì ghi cảnh báo (NO-653)."""
ROW_CAP: Final = 5000
"""Số hình tầng tối đa đọc mỗi lượt (R-21); bộ cuối bị cắt ngang thì để lượt sau, kèm cảnh báo."""
_EMPTY: Final = SpatialLayer(walls=(), openings=(), rooms=(), furniture=())
# Lỗi của phép tính một cặp (dữ liệu lạ trong lớp tầng); lỗi lạ khác để lại mục hỏng rồi nổi lên (`_run_pair`), lỗi DB
# nổi lên ngay (R-16).
_PAIR_ERRORS: Final = (ValueError, ZeroDivisionError, DocumentCorruptError, GEOSException, cv2.error)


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


@dataclass(frozen=True, slots=True)
class _Plan:
    """Việc của một lượt: cặp cần tính (tối đa `batch`) và bộ chỉ cần dọn mục cũ (bộ → các tầng trên hiện có)."""

    pairs: list[_Pair]
    prunes: dict[str, frozenset[str]] = field(default_factory=dict)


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


async def _confirmed_sets(db: AsyncSession, set_cap: int) -> dict[str, Mapping[str, Any]]:
    """Bộ `confirmed` chưa xoá (dự án chưa xoá) → `building.stacking` đã lưu, theo id, tối đa `set_cap`."""
    stmt = (
        select(DrawingSetRow.id, DrawingSetRow.building["stacking"])
        .join(Project, Project.id == DrawingSetRow.project_id)
        .where(DrawingSetRow.status == "confirmed", DrawingSetRow.deleted_at.is_(None), Project.deleted_at.is_(None))
        .order_by(DrawingSetRow.id)
        .limit(set_cap)
    )
    rows = (await db.execute(stmt)).all()
    if len(rows) == set_cap:
        _log.warning("drawing_set_stack_sets_capped", extra={"cap": set_cap, "last_set_id": rows[-1][0]})
    return {set_id: stored or {} for set_id, stored in rows}


async def _storeys(
    db: AsyncSession, set_ids: Sequence[str], row_cap: int
) -> tuple[dict[str, list[_Storey]], frozenset[str] | None]:
    """Tầng thật của các bộ, xếp theo cốt, mỗi tầng một lần (hình `ord` nhỏ nhất); kèm các bộ đã đọc trọn.

    Không chạm trần dòng → `None` (mọi bộ đã đọc trọn, kể cả bộ không có tầng nào). Chạm trần → chỉ các bộ có dòng trong
    kết quả, trừ bộ bị cắt ngang: bộ sau chỗ cắt chưa được đọc, coi "không có tầng" thì xoá nhầm mục đã lưu của chúng.
    Tầng chưa có lượt chạy hay đang chạy vẫn giữ chỗ trong thứ tự (nó chỉ làm hai cặp kề nó chưa tới lượt), nên hai tầng
    cách nhau một tầng không bao giờ bị chồng lên nhau.
    """
    run = latest_run()
    stmt = (
        select(
            DrawingSetViewRow.set_id,
            DrawingSetViewRow.id,
            FloorRow.pk,
            func.coalesce(FloorDocumentRow.revision, 0),
            run.c.status,
        )
        .join(UploadRow, UploadRow.id == DrawingSetViewRow.upload_id)
        .join(FloorRow, FloorRow.pk == UploadRow.floor_pk)
        .outerjoin(run, true())
        .outerjoin(FloorDocumentRow, FloorDocumentRow.floor_pk == FloorRow.pk)
        .where(
            DrawingSetViewRow.set_id.in_(set_ids),
            DrawingSetViewRow.excluded.is_(False),
            DrawingSetViewRow.target_mode.in_(FLOOR_MODES),
            # NO-885: hình mà tầng đã gỡ bản vẽ không còn là tầng của bộ, không xếp chồng.
            UploadRow.removed_at.is_(None),
            FloorRow.deleted_at.is_(None),
            FloorRow.is_section.is_(False),
        )
        .order_by(
            DrawingSetViewRow.set_id, FloorRow.elevation_mm, FloorRow.floor_order, FloorRow.pk, DrawingSetViewRow.ord
        )
        .limit(row_cap)
    )
    rows = (await db.execute(stmt)).all()
    cut = None
    if len(rows) == row_cap:  # ghép cặp trên nửa bộ sẽ chồng nhầm và xoá mục đúng: bộ cuối để lượt sau
        cut = rows[-1][0]
        _log.warning("drawing_set_stack_rows_capped", extra={"cap": row_cap, "set_id": cut})
    out: dict[str, list[_Storey]] = {}
    seen: set[tuple[str, int]] = set()
    for set_id, view_id, floor_pk, revision, status in rows:
        if set_id == cut or (set_id, floor_pk) in seen:  # hai hình một tầng: tầng không được chồng lên chính nó
            continue
        seen.add((set_id, floor_pk))
        out.setdefault(set_id, []).append(_Storey(view_id, floor_pk, revision, status in FINAL_RUN_STATUSES))
    return out, None if cut is None else frozenset(out)


async def stale_uppers(db: AsyncSession, set_id: str, stored: Mapping[str, Any]) -> frozenset[str]:
    """Khoá của `stored` (`building.stacking` thô) không còn khớp tầng hiện tại của bộ — FE không được áp (NHA-11b).

    Cùng luật `_stale` của lượt quét: hình không còn là tầng trên, tầng dưới khác, hay `revision` tài liệu một trong
    hai tầng đã đổi (người dùng sửa tầng, lượt chạy mới) kể từ lúc tính. Một câu SQL (`_storeys`); bộ bị trần dòng cắt
    thì coi mọi mục là cũ (thà không căn còn hơn căn sai).
    """
    storeys, _ = await _storeys(db, [set_id], ROW_CAP)
    floors = storeys.get(set_id, [])
    fresh = {upper.view_id for lower, upper in itertools.pairwise(floors) if not _stale(stored, lower, upper)}
    return frozenset(stored) - fresh


async def _plan(db: AsyncSession, batch: int, set_cap: int, row_cap: int) -> _Plan:
    """Việc của lượt này (bước 1 ở docstring module): hai câu SQL, ghép cặp bằng Python.

    Bộ chưa đọc trọn (trần dòng) không ghép cặp và không dọn: để lượt sau, mục đã lưu giữ nguyên.
    """
    sets = await _confirmed_sets(db, set_cap)
    storeys, complete = await _storeys(db, list(sets), row_cap)
    pairs: list[_Pair] = []
    prunes: dict[str, frozenset[str]] = {}
    for set_id, stored in sets.items():
        if complete is not None and set_id not in complete:
            continue
        floors = storeys.get(set_id, [])
        pairs += _set_pairs(set_id, stored, floors)
        uppers = frozenset(storey.view_id for storey in floors[1:])
        if not set(stored) <= uppers:
            prunes[set_id] = uppers
    return _Plan(pairs[:batch], prunes)


def _failed(pair: _Pair, error: str) -> FloorStack:
    """Mục đánh dấu hỏng: không độ dời, X-06, mọi luật chưa kiểm; `revisions` lúc chọn nên chỉ thử lại khi chúng đổi."""
    hits, unchecked, _ = check_pair((pair.lower.view_id, pair.upper.view_id), _EMPTY, _EMPTY, None, 0.0, conflicts=0)
    return FloorStack(
        lower_ref=pair.lower.view_id,
        revisions=(pair.lower.revision, pair.upper.revision),
        shift_mm=None,
        confidence=0.0,
        basis=None,
        hits=hits,
        unchecked=unchecked,
        error=error,
    )


def _measure(pair: _Pair, lower: FloorDocument | None, upper: FloorDocument | None) -> FloorStack:
    """Chồng tầng trên lên tầng dưới và kiểm nhóm X (thuần, nặng CPU); tầng chưa có tài liệu: lớp rỗng, `revision` 0."""
    below = (_EMPTY, ()) if lower is None else (lower.layer, lower.axes)
    above = (_EMPTY, ()) if upper is None else (upper.layer, upper.axes)
    result = stack_floors(below, above)
    refs = (pair.lower.view_id, pair.upper.view_id)
    checked = check_pair(refs, below[0], above[0], result.shift_mm, result.confidence, conflicts=len(result.conflict))
    return FloorStack(
        lower_ref=pair.lower.view_id,
        revisions=(0 if lower is None else lower.revision, 0 if upper is None else upper.revision),
        shift_mm=result.shift_mm,
        confidence=result.confidence,
        basis=result.basis,
        conflict=tuple(StackConflict(cue=item.cue, shift_mm=item.shift_mm) for item in result.conflict),
        hits=checked.hits,
        unchecked=checked.unchecked,
        support_basis=checked.support_basis,
    )


async def _write(db: AsyncSession, set_id: str, uppers: frozenset[str], entry: tuple[str, FloorStack] | None) -> bool:
    """Dưới khoá dòng bộ: bỏ mục của hình ngoài `uppers`, ghi `entry` (nếu có); `False` khi bộ không còn `confirmed`."""
    row = (
        await db.execute(
            select(DrawingSetRow)
            .where(DrawingSetRow.id == set_id, DrawingSetRow.status == "confirmed", DrawingSetRow.deleted_at.is_(None))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    building: Mapping[str, Any] = row.building or {}
    stored: Mapping[str, Any] = building.get("stacking") or {}
    kept = {ref: value for ref, value in stored.items() if ref in uppers}
    if entry is not None:
        kept[entry[0]] = entry[1].model_dump(mode="json", by_alias=True)
    row.building = {**building, "stacking": kept}
    return True


async def _store(db: AsyncSession, pair: _Pair, entry: FloorStack) -> str:
    """Ghi kết quả của cặp; `SKIPPED` khi bộ không còn `confirmed`, `FAILED` cho mục đánh dấu hỏng.

    Còn lại trả `TRUSTED` khi độ dời qua X-06, không thì `UNTRUSTED` (người dùng tự căn, không sinh mái tầng thấp).
    """
    if not await _write(db, pair.set_id, pair.uppers, (pair.upper.view_id, entry)):
        return "SKIPPED"
    if entry.error is not None:
        return "FAILED"
    return "TRUSTED" if entry.trusted else "UNTRUSTED"


async def _compute(sessionmaker: async_sessionmaker[AsyncSession], pair: _Pair) -> FloorStack:
    """Đọc hai tài liệu tầng rồi tính trong luồng riêng; lỗi dữ liệu của cặp → mục đánh dấu hỏng kèm log."""
    try:
        async with sessionmaker() as db:
            documents = await load_documents(db, [pair.lower.floor_pk, pair.upper.floor_pk])
        lower, upper = documents.get(pair.lower.floor_pk), documents.get(pair.upper.floor_pk)
        return await asyncio.to_thread(_measure, pair, lower, upper)
    except _PAIR_ERRORS as exc:
        extra = {"set_id": pair.set_id, "upper": pair.upper.view_id, "error": type(exc).__name__}
        _log.exception("drawing_set_stack_pair_failed", extra=extra)
        return _failed(pair, type(exc).__name__)


async def _run_pair(sessionmaker: async_sessionmaker[AsyncSession], pair: _Pair) -> str:
    """Tính rồi lưu một cặp, mỗi việc một giao dịch; trả mã kết quả của `_store`.

    Lỗi lạ của phép tính (ngoài `_PAIR_ERRORS`: `TypeError`, `KeyError`…) → log kèm vết, lưu mục đánh dấu hỏng rồi ném
    lại (NO-688, R-16): lỗi vẫn nổi lên, còn cặp chỉ tới lượt lại khi tài liệu đổi. Lỗi DB không để lại mục nào: nó là
    lỗi hạ tầng, chu kỳ sau thử lại.
    """
    try:
        entry = await _compute(sessionmaker, pair)
    except SQLAlchemyError:
        raise
    except Exception as exc:
        extra = {"set_id": pair.set_id, "upper": pair.upper.view_id, "error": type(exc).__name__}
        _log.exception("drawing_set_stack_pair_failed", extra=extra)
        async with session_scope(sessionmaker) as db:
            await _store(db, pair, _failed(pair, type(exc).__name__))
        raise
    async with session_scope(sessionmaker) as db:
        return await _store(db, pair, entry)


async def stack_sets(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    batch: int = STACK_BATCH,
    set_cap: int = SET_CAP,
    row_cap: int = ROW_CAP,
) -> Counter[str]:
    """Lõi của bước chồng tầng (tiêm được cho test): một lượt; trả số cặp theo mã kết quả, `PRUNED` cho bộ chỉ dọn.

    Mỗi cặp một lượt đọc và một giao dịch ghi riêng (R-20: tính hình theo từng cặp, không gom được). Lỗi hạ tầng (DB)
    và lỗi lạ của một cặp không bị nuốt: lượt dừng, chu kỳ sau làm tiếp (R-16; lỗi lạ đã để lại mục hỏng, `_run_pair`).
    """
    async with sessionmaker() as db:
        plan = await _plan(db, batch, set_cap, row_cap)
    done: Counter[str] = Counter()
    for pair in plan.pairs:
        done[await _run_pair(sessionmaker, pair)] += 1
    computed = {pair.set_id for pair in plan.pairs}
    for set_id, uppers in plan.prunes.items():
        if set_id not in computed:  # bộ vừa ghi cặp đã được dọn trong `_write`
            async with session_scope(sessionmaker) as db:
                done["PRUNED" if await _write(db, set_id, uppers, None) else "SKIPPED"] += 1
    return done
