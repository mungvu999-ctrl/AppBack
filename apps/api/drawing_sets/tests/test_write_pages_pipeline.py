"""`_write_pages` dựng trang k+1 chồng lên nén + ghi trang k (PERF): byte, thứ tự ghi, log và lỗi y như vòng tuần tự cũ.

Bản cũ (ec6d40d6) chép nguyên văn dưới đây và chạy trên một kho local riêng; hai kho phải chứa đúng cùng các object
cùng byte, cùng thứ tự `put`. Không cần Postgres: `_write_pages` chỉ chạm kho.
"""

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import numpy as np
import pytest

from apps.api.drawing_sets import jobs
from apps.api.drawing_sets.analysis import ORIGINAL_MAX_BYTES
from apps.api.drawing_sets.jobs import EMPTY_TEXT_LAYER, render_page
from packages.core.clock import SystemClock
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.core.errors import AppError
from packages.core.ids import new_id
from packages.storage.keys import drawing_set_original, drawing_set_page, drawing_set_page_text
from packages.storage.local import LocalDiskStorage
from packages.storage.port import ObjectStorage, read_all_capped
from packages.vision.preprocess import RgbImage, VisionError, encode_png
from packages.vision.preprocess.tests.synthetic import COVER_OPS, PLAN_OPS, make_pdf

PAGES: Final = 5
CLOCK: Final = SystemClock()


async def _old_write_pages(storage: ObjectStorage, project_id: str, set_id: str, file: jobs._File) -> list[int]:
    """Bản tham chiếu: `_write_pages` tuần tự trước PERF (ec6d40d6), chép nguyên văn."""
    try:
        data = await read_all_capped(
            storage, file.original_key, max_bytes=ORIGINAL_MAX_BYTES, too_large=jobs._missing, on_missing=jobs._missing
        )
    except jobs._MissingOriginalError:
        jobs._log.warning("drawing_set_original_missing", extra={"set_id": set_id, "file_id": file.id})
        return []
    written: list[int] = []
    for index in range(file.page_count if file.sniffed_kind == "pdf" else 1):
        try:
            png, text_layer = await asyncio.to_thread(render_page, file.sniffed_kind, data, index, file.id)
        except VisionError as exc:
            jobs._log.warning(
                "drawing_set_page_unrenderable", extra={"file_id": file.id, "page": index, "code": exc.code}
            )
            continue
        key = drawing_set_page(project_id, set_id, file.id, index)
        await storage.put(key, png, content_type="image/png", max_bytes=len(png))
        layer = EMPTY_TEXT_LAYER if text_layer is None else text_layer
        text_key = drawing_set_page_text(project_id, set_id, file.id, index)
        await storage.put(text_key, layer, content_type="application/json", max_bytes=len(layer))
        written.append(index)
    return written


class _Recorder:
    """Kho local thật, ghi lại thứ tự `put` và (tuỳ chọn) ném kho bận ở một khoá."""

    def __init__(self, root: Path, fail_on: Callable[[str], bool] = lambda _key: False) -> None:
        """`fail_on(key)` đúng → `put` khoá đó ném `DEPENDENCY_UNAVAILABLE` (không ghi gì)."""
        self.storage = LocalDiskStorage(root, CLOCK, None)
        self.puts: list[str] = []
        real_put = self.storage.put

        async def put(key: str, data: bytes, **kwargs: Any) -> object:
            """Ghi thứ tự rồi `put` thật."""
            if fail_on(key):
                raise DEPENDENCY_UNAVAILABLE.error(retry_after=5)
            self.puts.append(key)
            return await real_put(key, data, **kwargs)

        self.storage.put = put  # type: ignore[method-assign,assignment]  # vá thẳng instance cho test

    def objects(self) -> dict[str, bytes]:
        """Mọi tệp dưới gốc kho (đường tương đối → byte)."""
        root = self.storage._root
        return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _ids() -> tuple[str, str, str]:
    """(dự án, bộ, tệp) mới."""
    return new_id("prj", CLOCK), new_id("dws", CLOCK), new_id("dwf", CLOCK)


async def _both(
    tmp_path: Path,
    kind: str,
    data: bytes,
    pages: int,
    fail_on: Callable[[str], bool] = lambda _key: False,
) -> tuple[tuple[object, list[str], dict[str, bytes]], tuple[object, list[str], dict[str, bytes]]]:
    """Chạy bản cũ và bản mới trên hai kho riêng cùng id; mỗi bên trả (kết quả hay lỗi, thứ tự `put`, object)."""
    project_id, set_id, file_id = _ids()
    key = drawing_set_original(project_id, set_id, file_id, kind)
    file = jobs._File(id=file_id, sniffed_kind=kind, original_key=key, page_count=pages)
    out = []
    for name, run in (("old", _old_write_pages), ("new", jobs._write_pages)):
        rec = _Recorder(tmp_path / name, fail_on)
        await rec.storage.put(key, data, content_type="application/octet-stream", max_bytes=len(data))
        rec.puts.clear()
        try:
            result: object = await run(rec.storage, project_id, set_id, file)
        except Exception as exc:  # noqa: BLE001 — so loại + nội dung lỗi giữa hai bản
            result = (type(exc).__name__, getattr(getattr(exc, "code", None), "code", str(exc)))
        out.append((result, rec.puts, rec.objects()))
    return out[0], out[1]


@pytest.fixture
def text_pdf() -> bytes:
    """PDF 5 trang có chữ thật (lớp chữ khác rỗng) và nét vector."""
    return make_pdf(PAGES, ops=COVER_OPS + PLAN_OPS)


@pytest.fixture
def renders(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int, float]]:
    """Ghi (`start`/`end`, trang, giờ) mỗi lượt `_raster_page` và (`enc`/`encend`, lượt thứ, giờ) mỗi `encode_png`."""
    events: list[tuple[str, int, float]] = []
    lock = threading.Lock()
    real_raster, real_encode = jobs._raster_page, encode_png

    def raster(kind: str, data: bytes, index: int, file_id: str) -> tuple[RgbImage, bytes | None]:
        """`_raster_page` thật, có ghi mốc."""
        with lock:
            events.append(("start", index, time.perf_counter()))
        try:
            return real_raster(kind, data, index, file_id)
        finally:
            with lock:
                events.append(("end", index, time.perf_counter()))

    def encode(image: RgbImage) -> bytes:
        """`encode_png` thật, có ghi mốc đầu (`enc`) và cuối (`encend`) theo số thứ tự lượt nén."""
        with lock:
            index = sum(e == "enc" for e, _, _ in events)
            events.append(("enc", index, time.perf_counter()))
        try:
            return real_encode(image)
        finally:
            with lock:
                events.append(("encend", index, time.perf_counter()))

    monkeypatch.setattr(jobs, "_raster_page", raster)
    monkeypatch.setattr(jobs, "encode_png", encode)
    return events


async def test_write_pages__pdf_bytes_and_order_identical(tmp_path: Path, text_pdf: bytes) -> None:
    """PDF 5 trang có chữ: cùng trang ghi, cùng thứ tự `put`, cùng byte PNG và lớp chữ với vòng cũ."""
    old, new = await _both(tmp_path, "pdf", text_pdf, PAGES)
    assert new == old
    assert old[0] == list(range(PAGES))
    texts = [old[2][key] for key in old[1] if "/texts/" in key]
    assert len(texts) == PAGES
    assert all(t != EMPTY_TEXT_LAYER for t in texts)  # lớp chữ thật, không phải nhánh rỗng


async def test_write_pages__raster_and_missing_original_identical(tmp_path: Path) -> None:
    """Ảnh PNG một trang, và tệp gốc vắng (`[]`, không ghi gì): y như vòng cũ."""
    png = encode_png(RgbImage(np.full((30, 40, 3), 200, dtype=np.uint8)))
    old, new = await _both(tmp_path / "png", "png", png, 1)
    assert new == old
    assert old[0] == [0]
    project_id, set_id, file_id = _ids()
    original = drawing_set_original(project_id, set_id, file_id, "pdf")
    file = jobs._File(id=file_id, sniffed_kind="pdf", original_key=original, page_count=3)
    rec = _Recorder(tmp_path / "vang")
    assert await jobs._write_pages(rec.storage, project_id, set_id, file) == []
    assert rec.puts == []


async def test_write_pages__unrenderable_pages_skipped_identically(
    tmp_path: Path, text_pdf: bytes, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """`VisionError` ở trang 0, 2 (dựng) và trang 3 (nén PNG): bỏ đúng các trang đó, cùng log, cùng byte."""
    real_raster, real_encode = jobs._raster_page, encode_png

    def raster(kind: str, data: bytes, index: int, file_id: str) -> tuple[RgbImage, bytes | None]:
        """Trang 0 và 2 không dựng được; trang 3 dựng ra ảnh đánh dấu để nén hỏng."""
        if index in (0, 2):
            raise VisionError("PDF_UNREADABLE")
        image, text = real_raster(kind, data, index, file_id)
        return (RgbImage(image.pixels[:1, :1]) if index == 3 else image), text

    def encode(image: RgbImage) -> bytes:
        """Ảnh 1x1 (trang 3) → `VisionError` như nén hỏng."""
        if image.pixels.shape[:2] == (1, 1):
            raise VisionError("FILE_CORRUPT")
        return real_encode(image)

    monkeypatch.setattr(jobs, "_raster_page", raster)
    monkeypatch.setattr(jobs, "encode_png", encode)
    caplog.set_level(logging.WARNING)
    old, new = await _both(tmp_path, "pdf", text_pdf, PAGES)
    assert new == old
    assert old[0] == [1, 4]
    logged = sorted(
        (r.page, r.code)  # type: ignore[attr-defined]  # `extra` của bản ghi log
        for r in caplog.records
        if r.getMessage() == "drawing_set_page_unrenderable"
    )
    once = [(0, "PDF_UNREADABLE"), (2, "PDF_UNREADABLE"), (3, "FILE_CORRUPT")]
    assert logged == sorted(once * 2)  # mỗi bản ghi đúng ba dòng như nhau


async def test_write_pages__render_crash_propagates_and_stops_identically(
    tmp_path: Path, text_pdf: bytes, monkeypatch: pytest.MonkeyPatch, renders: list[tuple[str, int, float]]
) -> None:
    """Lỗi khác `VisionError` khi dựng trang 2: cùng lỗi, cùng các `put` trước đó; bản mới không bắt đầu trang 3."""
    recorded_raster = jobs._raster_page

    def raster(kind: str, data: bytes, index: int, file_id: str) -> tuple[RgbImage, bytes | None]:
        """Trang 2 hỏng không mã (lỗi lập trình, PDFium sập)."""
        result = recorded_raster(kind, data, index, file_id)
        if index == 2:
            raise RuntimeError("pdfium sập")
        return result

    monkeypatch.setattr(jobs, "_raster_page", raster)
    old, new = await _both(tmp_path, "pdf", text_pdf, PAGES)
    assert new == old
    assert old[0] == ("RuntimeError", "pdfium sập")
    assert len(old[1]) == 4  # trang 0, 1: PNG + lớp chữ
    started = [i for event, i, _ in renders if event == "start"]
    assert started == [0, 1, 2, 0, 1, 2]  # bản cũ rồi bản mới: không ai bắt đầu trang 3


async def test_write_pages__put_failure_propagates_after_inflight_render_settles(
    tmp_path: Path, text_pdf: bytes, renders: list[tuple[str, int, float]]
) -> None:
    """Kho bận khi ghi PNG trang 1: cùng lỗi, cùng `put` trước đó với vòng cũ. Bản mới: trang 2 đang dựng được đợi xong
    trước khi lỗi nổi lên (không bỏ luồng PDFium chạy rông), trang 3 không bắt đầu."""

    def fail_on(key: str) -> bool:
        """PNG trang 1 không ghi được."""
        return key.endswith("/pages/1.png")

    old, new = await _both(tmp_path / "so", "pdf", text_pdf, PAGES, fail_on)
    assert new == old
    assert old[0] == ("AppError", DEPENDENCY_UNAVAILABLE.code)
    assert len(old[1]) == 2  # chỉ trang 0: PNG + lớp chữ

    renders.clear()
    project_id, set_id, file_id = _ids()
    key = drawing_set_original(project_id, set_id, file_id, "pdf")
    rec = _Recorder(tmp_path / "moi", fail_on)
    await rec.storage.put(key, text_pdf, content_type="application/pdf", max_bytes=len(text_pdf))
    with pytest.raises(AppError):
        await jobs._write_pages(rec.storage, project_id, set_id, jobs._File(file_id, "pdf", key, PAGES))
    # Chụp ngay khi lỗi nổi lên: trang 2 đã dựng xong, không còn lượt dựng nào dở hay mới.
    assert [(e, p) for e, p, _ in renders if e in ("start", "end")] == [
        ("start", 0),
        ("end", 0),
        ("start", 1),
        ("end", 1),
        ("start", 2),
        ("end", 2),
    ]


async def test_write_pages__one_render_at_a_time_and_encode_overlaps_next_render(
    tmp_path: Path, text_pdf: bytes, renders: list[tuple[str, int, float]]
) -> None:
    """Bản mới: không bao giờ hai lượt dựng cùng lúc (PDFium), trang k+1 chỉ bắt đầu sau khi trang k dựng xong (tối đa
    hai trang trong tay), và lượt nén trang k chạy chồng lên lượt dựng trang k+1."""
    project_id, set_id, file_id = _ids()
    key = drawing_set_original(project_id, set_id, file_id, "pdf")
    rec = _Recorder(tmp_path)
    await rec.storage.put(key, text_pdf, content_type="application/pdf", max_bytes=len(text_pdf))

    assert await jobs._write_pages(rec.storage, project_id, set_id, jobs._File(file_id, "pdf", key, PAGES)) == list(
        range(PAGES)
    )

    assert [(e, p) for e, p, _ in renders if e in ("start", "end")] == [
        (e, p) for p in range(PAGES) for e in ("start", "end")
    ]
    at = {(e, p): t for e, p, t in renders}
    overlaps = [at["enc", k] < at["end", k + 1] and at["start", k + 1] < at["encend", k] for k in range(PAGES - 1)]
    assert any(overlaps), renders
