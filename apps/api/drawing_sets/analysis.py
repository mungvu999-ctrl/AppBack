"""Chặng cuối của lượt phân tích bộ hồ sơ (`drawing_set.publish`, K-32a PR(3)): kết quả đọc → hình `ai`.

Đọc `PageReadingDoc` worker `ml` ghi cho từng trang (có trần byte, kiểm hợp đồng — worker `ml` không được tin),
gọi `packages.domain.drawing_set.set_analysis.solve_set` (loại K-14, tên, tầng của cả bộ, khung tên K-65), thêm
nét và khối mái đọc trên ảnh trang cho hình mái (NHA-13, MAI-01, `machine.roofLines`), rồi dưới khoá dòng bộ thay mọi
hình bằng hình máy đề xuất và chuyển bộ sang `review`. Trang thiếu/hỏng kết quả → một hình cả trang `other` +
`NO_TEXT` (như bản tạm PR(2)): lỗi một trang không làm hỏng cả bộ.

Cũng là lõi của `drawing_set.roof_lines` (NO-751, `read_pending_roof_lines`): nét mái cho hình người duyệt vừa xếp
mái hay đổi vùng ở N59, đọc sau commit thay vì trên đường request.

Worker nhập module này qua `jobs.py`, nên chỉ nhập `packages.*` (không `fastapi`, không `apps.api.core`).
"""

import asyncio
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any, Final, NamedTuple

import cv2
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from packages.core.clock import Clock
from packages.core.ids import new_id
from packages.db.engine import session_scope
from packages.db.models.drawing_sets import DrawingSetRow, DrawingSetViewRow
from packages.domain.drawing_set.building import UnitCounts
from packages.domain.drawing_set.set_analysis import PageReading, Text, ViewGuess, solve_set
from packages.ml_contracts.artifacts import ARTIFACT_JSON_MAX_BYTES
from packages.ml_contracts.drawing_sets import PageReadingDoc, reading_from_json
from packages.storage.keys import drawing_set_page, drawing_set_reading
from packages.storage.port import ObjectStorage, read_all_capped
from packages.vision.preprocess import VisionError
from packages.vision.roofs.lines import raster_roof_lines
from packages.vision.roofs.marks import NO_MARKS, HouseMarks, house_marks
from packages.vision.roofs.sheet import decode_page, grid_lines, roof_sheet

_log: Final = logging.getLogger(__name__)

UNREAD_PAGE: Final = PageReading((1, 1), read=False)
"""Trang không có kết quả đọc dùng được: một hình cả trang, không chữ."""
CROP_DIGITS: Final = 6
ORIGINAL_MAX_BYTES: Final = 100 * 1024 * 1024
"""Trần byte đọc một tệp gốc (= `UPLOAD_MAX_BYTES` mặc định; N54 đã chặn tệp lớn hơn)."""
_ROOF_ERRORS: Final = (VisionError, ValueError, cv2.error, RuntimeError, OSError, ArithmeticError)
"""Lỗi đọc nét mái được nuốt (ghi log, `status: error`): mã lỗi ảnh, OpenCV, numpy. Không có
`MemoryError` và không `Exception` trần: lỗi lập trình phải nổi lên."""


class _NoReadingError(Exception):
    """Kết quả đọc vắng hay quá trần: trang đó dùng `UNREAD_PAGE`."""


def _no_reading() -> Exception:
    """Ngoại lệ của `read_all_capped` khi kết quả đọc vắng hay vượt trần."""
    return _NoReadingError()


def reading_to_domain(doc: PageReadingDoc) -> PageReading:
    """Kết quả đọc trên kho → đầu vào của gói domain (toạ độ điểm ảnh trang).

    Công khai vì thước Mức 3 (`tools/bench/muc3/predict.py`) đổi đệm đọc trang bằng đúng hàm này (NO-589).
    """
    return PageReading(
        size=(doc.width_px, doc.height_px),
        boxes=tuple(((b.x0, b.y0, b.x1, b.y1), b.score) for b in doc.boxes),
        texts=tuple(
            Text(t.text, (t.box.x_min, t.box.y_min, t.box.x_max, t.box.y_max), t.confidence) for t in doc.texts
        ),
        read=doc.read,
    )


async def _reading(storage: ObjectStorage, key: str) -> PageReading:
    """Kết quả đọc một trang; vắng, quá trần hay sai hợp đồng → `UNREAD_PAGE` (ghi log). Lỗi kho tạm thời lan ra."""
    try:
        data = await read_all_capped(
            storage, key, max_bytes=ARTIFACT_JSON_MAX_BYTES, too_large=_no_reading, on_missing=_no_reading
        )
        return reading_to_domain(reading_from_json(data))
    except (_NoReadingError, ValueError) as exc:
        _log.warning("drawing_set_reading_unusable", extra={"key": key, "error": type(exc).__name__})
        return UNREAD_PAGE


async def page_readings(
    storage: ObjectStorage, project_id: str, set_id: str, pages: Sequence[tuple[str, int]]
) -> list[PageReading]:
    """Kết quả đọc của mọi trang `(file_id, page_index)`, cùng thứ tự.

    Đọc tuần tự (≤ 40 trang, kho không có đọc lô) trong việc nền — không phải N+1 của request (R-20).
    """
    return [await _reading(storage, drawing_set_reading(project_id, set_id, f, i)) for f, i in pages]


async def _page_png(storage: ObjectStorage, key: str) -> bytes | None:
    """Ảnh trang đã dựng để đọc nét mái; vắng hay quá trần → `None` (ghi log, `status: missing`). Lỗi kho tạm thời
    lan ra."""
    try:
        return await read_all_capped(
            storage, key, max_bytes=ORIGINAL_MAX_BYTES, too_large=_no_reading, on_missing=_no_reading
        )
    except _NoReadingError:
        _log.warning("drawing_set_roof_page_missing", extra={"key": key})
        return None


async def _guarded[**P, T](
    file_id: str, page_index: int, func: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T | None:
    """`func` ở luồng phụ (OpenCV/numpy, R-23); hỏng → log kèm traceback rồi `None`: nét mái là tín hiệu nội bộ, không
    được làm hỏng publish. Bắt đúng các lỗi OpenCV/numpy có thể ném; `MemoryError` và lỗi lạ vẫn lan ra."""
    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    except _ROOF_ERRORS as exc:
        extra = {"file_id": file_id, "page": page_index, "error": repr(exc)}
        _log.warning("drawing_set_roof_lines_failed", extra=extra, exc_info=True)
        return None


type _Page = tuple[str, int]

_SIDES: Final = frozenset({"elevation", "section"})


class ViewSpot(NamedTuple):
    """Một hình của bộ: loại, trang `(tệp, số trang)` và khung theo tỉ lệ trang."""

    kind: str
    page: _Page
    crop: tuple[float, float, float, float]


class PlanPage(NamedTuple):
    """Một hình mặt bằng tầng của bộ: trang và khung, nơi đọc lưới trục để đặt khối mái lên tầng (MAI-01)."""

    file_id: str
    page_index: int
    crop: tuple[float, float, float, float]


def side_marks(views: Iterable[ViewSpot], readings: Mapping[_Page, PageReading]) -> HouseMarks:
    """Cốt và độ dốc ghi trên các trang có mặt đứng, mặt cắt, để đối chiếu với số đọc trên tờ mái (MAI-02).

    Lấy chữ cả trang vì cốt thường ghi ở lề ngoài khung hình; chữ nằm trong một hình mái cùng trang thì bỏ, để số trên
    tờ mái không tự xác nhận chính nó.
    """
    spots = list(views)
    pages = dict.fromkeys(spot.page for spot in spots if spot.kind in _SIDES)
    roofs = [spot for spot in spots if spot.kind == "roof"]
    texts: list[str] = []
    for page in pages:
        reading = readings.get(page, UNREAD_PAGE)
        width, height = reading.size
        for text in reading.texts:
            x, y = (text.box[0] + text.box[2]) / 2 / width, (text.box[1] + text.box[3]) / 2 / height
            if not any(roof.page == page and _within(x, y, roof.crop) for roof in roofs):
                texts.append(text.text)
    return house_marks(texts)


def _within(x: float, y: float, crop: tuple[float, float, float, float]) -> bool:
    """Điểm (tỉ lệ trang) nằm trong khung hình."""
    return crop[0] <= x <= crop[0] + crop[2] and crop[1] <= y <= crop[1] + crop[3]


def _sheet(
    png: bytes, crop: tuple[float, float, float, float], reading: PageReading, marks: HouseMarks
) -> dict[str, Any]:
    """Khối mái của hình mái `crop` trên ảnh trang (`roof_sheet`), với chữ OCR của trang đưa về tỉ lệ trang."""
    width, height = reading.size
    texts = [
        (
            text.text,
            (text.box[0] / width, text.box[1] / height, text.box[2] / width, text.box[3] / height),
            text.confidence,
        )
        for text in reading.texts
    ]
    return roof_sheet(decode_page(png)[0], crop, texts, marks)


def _plan_axes(png: bytes, crop: tuple[float, float, float, float]) -> dict[str, Any]:
    """Lưới trục của một hình mặt bằng trên ảnh trang, kèm khổ ảnh."""
    image, size = decode_page(png)
    return {"size": [*size], **grid_lines(image, crop)}


class _RoofReader:
    """Đọc `roofLines` từng hình mái trên ảnh trang tác vụ phân tích đã dựng (`drawing_set_page`), mọi loại tệp như
    nhau: nét vector của PDF không được đọc. Giữ **một** ảnh trang trong bộ nhớ mỗi lúc: đề xuất theo thứ tự trang nên
    mỗi trang tải một lần dù có nhiều hình mái; trang vắng cũng được nhớ.

    Hình mái đọc ra khối (`roofLines.sheet`, MAI-01) thì đọc thêm lưới trục của các mặt bằng `plans`, mỗi hình một lần.
    """

    def __init__(
        self,
        storage: ObjectStorage,
        project_id: str,
        set_id: str,
        plans: Sequence[PlanPage] = (),
        marks: HouseMarks = NO_MARKS,
    ) -> None:
        """Bộ đọc rỗng cho bộ `set_id` trong dự án `project_id`; `marks` là số ghi ở mặt đứng, mặt cắt của bộ."""
        self._storage, self._project_id, self._set_id = storage, project_id, set_id
        self._png: tuple[tuple[str, int], bytes | None] = (("", -1), None)
        self._plans, self._marks = plans, marks
        self._axes: list[dict[str, Any]] | None = None

    async def _page(self, file_id: str, page_index: int) -> bytes | None:
        """Ảnh trang, nhớ trang gần nhất."""
        if self._png[0] != (file_id, page_index):
            key = drawing_set_page(self._project_id, self._set_id, file_id, page_index)
            self._png = ((file_id, page_index), await _page_png(self._storage, key))
        return self._png[1]

    async def doc(
        self, file_id: str, page_index: int, crop: tuple[float, float, float, float], reading: PageReading = UNREAD_PAGE
    ) -> dict[str, Any]:
        """`machine.roofLines` của một hình: kết quả đọc (`ok`/`degenerate`) hay lý do không đọc (ảnh trang vắng →
        `missing`, hỏng → `error`). Trang đã đọc chữ thì kèm `sheet`: khối mái và lưới trục các mặt bằng."""
        png = await self._page(file_id, page_index)
        if png is None:
            return {"status": "missing"}
        found = await _guarded(file_id, page_index, raster_roof_lines, png, crop)
        if found is None:
            return {"status": "error"}
        if not reading.texts:
            return found
        sheet = await _guarded(file_id, page_index, _sheet, png, crop, reading, self._marks)
        if sheet is None:
            return found
        if sheet["status"] == "tooDense":
            extra = {"file_id": file_id, "page": page_index, **sheet["counts"]}
            _log.warning("drawing_set_roof_sheet_too_dense", extra=extra)
        return found | {"sheet": sheet | ({"plans": await self._grids()} if sheet["status"] == "ok" else {})}

    async def _grids(self) -> list[dict[str, Any]]:
        """Lưới trục (tỉ lệ trang) của mọi mặt bằng; trang vắng hay không đọc nổi thì bỏ."""
        if self._axes is None:
            self._axes = []
            for plan in self._plans:
                png = await self._page(plan.file_id, plan.page_index)
                axes = (
                    None if png is None else await _guarded(plan.file_id, plan.page_index, _plan_axes, png, plan.crop)
                )
                if axes is not None:
                    self._axes.append({"fileId": plan.file_id, "page": plan.page_index, "crop": [*plan.crop], **axes})
        return self._axes


async def with_roof_lines(
    storage: ObjectStorage,
    guesses: Sequence[ViewGuess],
    pages: Sequence[tuple[str, int]],
    set_ref: tuple[str, str],
    readings: Sequence[PageReading] = (),
) -> list[ViewGuess]:
    """Thêm `machine.roofLines` (NHA-13) cho mọi hình máy xếp `roof` của bộ `set_ref` (`project_id`, `set_id`), đọc
    trên ảnh trang; `readings` là chữ từng trang, cho khối mái (MAI-01). Luôn có `status`; lỗi kho tạm thời lan ra (hàng
    đợi thử lại cả lượt publish). Đọc tuần tự trong việc nền, không phải N+1 của request (R-20).
    """
    plans = [PlanPage(*pages[guess.page], guess.crop) for guess in guesses if guess.kind == "plan"]
    spots = [ViewSpot(guess.kind, pages[guess.page], guess.crop) for guess in guesses]
    marks = side_marks(spots, dict(zip(pages, readings, strict=False)))
    reader = _RoofReader(storage, *set_ref, plans, marks)
    out = list(guesses)
    for index, guess in enumerate(guesses):
        if guess.kind == "roof":
            reading = readings[guess.page] if readings else UNREAD_PAGE
            doc = await reader.doc(*pages[guess.page], guess.crop, reading)
            out[index] = replace(guess, machine=guess.machine | {"roofLines": doc})
    return out


class _PendingRoof(NamedTuple):
    """Hình mái chờ đọc nét, chép ra khỏi DB trước khi chạm kho; `crop` ở dạng cột (`x_ratio`…)."""

    view_id: str
    file_id: str
    page_index: int
    crop: dict[str, float]


_FULL_CROP: Final = {"x_ratio": 0.0, "y_ratio": 0.0, "width_ratio": 1.0, "height_ratio": 1.0}


def _box(crop: dict[str, float]) -> tuple[float, float, float, float]:
    """Khung dạng cột → (x, y, rộng, cao) theo tỉ lệ trang."""
    return crop["x_ratio"], crop["y_ratio"], crop["width_ratio"], crop["height_ratio"]


def has_roof_lines(machine: object) -> bool:
    """`machine` của hình đã có `roofLines` (đọc rồi, bất kể kết quả); vắng = chờ việc nền `drawing_set.roof_lines`."""
    return isinstance(machine, dict) and "roofLines" in machine


async def _pending_roofs(
    sessionmaker: async_sessionmaker[AsyncSession], set_id: str
) -> tuple[str, list[_PendingRoof], list[ViewSpot]]:
    """Dự án của bộ, hình mái chưa có `roofLines` của bộ chưa xoá, theo tệp rồi trang (mỗi trang tải một lần,
    `_RoofReader`), và mọi hình mặt bằng, mái, mặt đứng, mặt cắt. Session ngắn, trả kết nối trước khi chạm
    kho (K36); bộ không còn → không hình nào (dự án rỗng)."""
    async with sessionmaker() as db:
        views = (
            await db.execute(
                select(
                    DrawingSetViewRow.id,
                    DrawingSetViewRow.file_id,
                    DrawingSetViewRow.page_index,
                    DrawingSetViewRow.crop,
                    DrawingSetViewRow.machine,
                    DrawingSetViewRow.kind,
                    DrawingSetRow.project_id,
                )
                .join(DrawingSetRow, DrawingSetRow.id == DrawingSetViewRow.set_id)
                .where(
                    DrawingSetViewRow.set_id == set_id,
                    DrawingSetViewRow.kind.in_(("roof", "plan", *_SIDES)),
                    DrawingSetRow.deleted_at.is_(None),
                )
                .order_by(DrawingSetViewRow.file_id, DrawingSetViewRow.page_index)
            )
        ).all()
    pending = [
        _PendingRoof(view.id, view.file_id, view.page_index, view.crop or _FULL_CROP)
        for view in views
        if view.kind == "roof" and not has_roof_lines(view.machine)
    ]
    spots = [ViewSpot(v.kind, (v.file_id, v.page_index), _box(v.crop or _FULL_CROP)) for v in views]
    return (views[0].project_id if views else ""), pending, spots


async def _store_roof_lines(
    sessionmaker: async_sessionmaker[AsyncSession], set_id: str, read: Sequence[tuple[_PendingRoof, dict[str, Any]]]
) -> int:
    """Dưới khoá dòng bộ (xếp hàng sau lượt N59 đang ghi): ghi `roofLines` cho hình **vẫn** là mái chưa có nét, cùng
    tệp, trang và khung như lúc đọc; hình đã bị xoá, đổi vùng hay đổi loại trong lúc đọc thì bỏ (lượt N59 đó đã xếp
    việc nền mới nếu còn mái chờ đọc). Phần còn lại của `machine` giữ nguyên. Trả số hình đã ghi."""
    async with session_scope(sessionmaker) as db:
        alive = (
            await db.execute(
                select(DrawingSetRow.id)
                .where(DrawingSetRow.id == set_id, DrawingSetRow.deleted_at.is_(None))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if alive is None:
            return 0
        wanted = {pending.view_id: (pending, doc) for pending, doc in read}
        rows = (await db.execute(select(DrawingSetViewRow).where(DrawingSetViewRow.id.in_(wanted)))).scalars()
        written = 0
        for row in rows:
            pending, doc = wanted[row.id]
            same = _PendingRoof(row.id, row.file_id, row.page_index, row.crop or _FULL_CROP) == pending
            if same and row.kind == "roof" and not has_roof_lines(row.machine):
                row.machine = (row.machine or {}) | {"roofLines": doc}
                written += 1
    return written


async def read_pending_roof_lines(
    sessionmaker: async_sessionmaker[AsyncSession], storage: ObjectStorage, set_id: str
) -> int:
    """Lõi của `drawing_set.roof_lines` (NO-751): đọc `roofLines` cho mọi hình mái chưa có của bộ rồi ghi; trả số hình
    đã ghi (giao lặp, bộ đã xoá hay không còn hình chờ → 0, J06).

    Chạy ở worker sau commit của N59, không trên đường request: tải ảnh trang (≤ `ORIGINAL_MAX_BYTES`) không giữ
    kết nối DB hay khoá dòng nào. Cùng bộ đọc và kết quả với publish (`_RoofReader`); lỗi kho tạm thời lan ra để hàng
    đợi thử lại (J02). Hình chờ đọc chỉ thiếu `roofLines` trên dây, như hình đọc hỏng trước đây.
    """
    project_id, pending, spots = await _pending_roofs(sessionmaker, set_id)
    if not pending:
        return 0
    wanted = [*(spot.page for spot in spots if spot.kind in _SIDES), *((v.file_id, v.page_index) for v in pending)]
    pages = list(dict.fromkeys(wanted))
    readings = dict(zip(pages, await page_readings(storage, project_id, set_id, pages), strict=True))
    plans = [PlanPage(*spot.page, spot.crop) for spot in spots if spot.kind == "plan"]
    reader = _RoofReader(storage, project_id, set_id, plans, side_marks(spots, readings))
    read: list[tuple[_PendingRoof, dict[str, Any]]] = []
    for view in pending:
        page = view.file_id, view.page_index
        read.append((view, await reader.doc(*page, _box(view.crop), readings[page])))
    return await _store_roof_lines(sessionmaker, set_id, read)


def _crop(guess: ViewGuess) -> dict[str, float]:
    """Khung theo tỉ lệ trang ở dạng cột `crop` (khoá như `CropRect` #5)."""
    x, y, width, height = (round(v, CROP_DIGITS) for v in guess.crop)
    return {"x_ratio": x, "y_ratio": y, "width_ratio": width, "height_ratio": height}


def view_rows(
    set_id: str, pages: Sequence[tuple[str, int]], guesses: Sequence[ViewGuess], clock: Clock
) -> list[DrawingSetViewRow]:
    """Dòng `drawing_set_views` nguồn `ai` cho từng đề xuất, `ord` theo thứ tự đề xuất (trang rồi khung)."""
    return [
        DrawingSetViewRow(
            id=new_id("dwv", clock),
            set_id=set_id,
            file_id=pages[guess.page][0],
            ord=ord_,
            page_index=pages[guess.page][1],
            crop=_crop(guess),
            source="ai",
            kind=guess.kind,
            kind_confidence=guess.kind_confidence,
            title_text=guess.title_text,
            storey_label=guess.storey_label,
            storey_no=guess.storey_no,
            storey_confidence=guess.storey_confidence,
            machine=guess.machine,
        )
        for ord_, guess in enumerate(guesses)
    ]


async def publish_views(
    sessionmaker: async_sessionmaker[AsyncSession],
    set_id: str,
    rows: Sequence[DrawingSetViewRow],
    units: UnitCounts,
) -> bool:
    """Dưới khoá dòng bộ: còn `analyzing` (chưa xoá) thì thay mọi hình bằng `rows`, lưu bằng chứng hệ đơn vị `units`
    của cả bộ (`units_metric`, `units_imperial`; NO-702), bộ sang `review` 100 %.

    Xoá hình cũ trước khi chèn: lượt giao lặp tới sau một lượt dở không nhân đôi hình (J06). Trả đã ghi.
    """
    async with session_scope(sessionmaker) as db:
        drawing_set = (
            await db.execute(select(DrawingSetRow).where(DrawingSetRow.id == set_id).with_for_update())
        ).scalar_one_or_none()
        if drawing_set is None or drawing_set.status != "analyzing" or drawing_set.deleted_at is not None:
            return False
        await db.execute(delete(DrawingSetViewRow).where(DrawingSetViewRow.set_id == set_id))
        db.add_all(rows)
        drawing_set.status, drawing_set.progress_percent = "review", 100
        drawing_set.units_metric, drawing_set.units_imperial = units
    return True


async def publish_set(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: ObjectStorage,
    project_id: str,
    set_id: str,
    pages: Sequence[tuple[str, int]],
    clock: Clock,
) -> bool:
    """Đọc kết quả mọi trang, đề xuất hình (kèm nét mái của hình mái) và ghi cùng hệ đơn vị của bộ; trả `True` khi bộ
    đã sang `review`."""
    readings = await page_readings(storage, project_id, set_id, pages)
    guesses, _, units = await asyncio.to_thread(solve_set, readings)  # luật chữ thuần Python, vài giây/40 trang (R-23)
    guesses = await with_roof_lines(storage, guesses, pages, (project_id, set_id), readings)
    return await publish_views(sessionmaker, set_id, view_rows(set_id, pages, guesses, clock), units)
