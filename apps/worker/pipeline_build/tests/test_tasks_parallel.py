"""Đọc artifact song song (PERF): kết quả, lỗi thắng và dòng log y như bản đọc tuần tự trước đó (ec6d40d6).

Mỗi artifact được đặt vào một trạng thái (có, vắng, quá trần, hỏng, kho bận) và mọi tổ hợp được chạy qua cả bản cũ
(chép nguyên văn dưới đây) lẫn bản mới trên cùng kho `local_storage` thật; "kho bận" vá `open_read`/`stat` của chính
kho đó để ném `DEPENDENCY_UNAVAILABLE` cho đúng khoá.
"""

import asyncio
import itertools
import logging
from collections.abc import AsyncIterator, Awaitable
from typing import Final

import pytest

from apps.worker.pipeline_build import tasks
from apps.worker.pipeline_build.artifacts import input_key, walls_mask_key
from apps.worker.pipeline_build.errors import PIPELINE_ARTIFACT_INVALID
from apps.worker.pipeline_build.residual import PageRaster, decode_page_raster
from packages.core.clock import SystemClock
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.core.errors import AppError
from packages.core.ids import new_id
from packages.messaging.payloads.pipeline import BuildStepPayload
from packages.messaging.tasks import PermanentError
from packages.ml_contracts.artifacts import (
    ObjectsResult,
    TextResult,
    WallsResult,
    encode_mask,
    encode_rgb_png,
    objects_from_json,
    objects_to_json,
    text_from_json,
    text_to_json,
    walls_from_json,
    walls_to_json,
)
from packages.ml_contracts.families import ModelFamily
from packages.ml_contracts.synthetic import render_plan
from packages.storage.local import LocalDiskStorage
from packages.storage.port import CHUNK_SIZE, ObjectStorage

MAX_BYTES: Final = 64 * 1024
WIDTH, HEIGHT = 1600, 1200  # khổ mặc định của `render_plan` (B5-05)
_LEVEL = "L-ABCDEFGHIJ"
_INPUTS: Final[tuple[ModelFamily, ...]] = ("wallSegmentation", "openingAndFurnitureDetection", "dimensionReading")
Outcome = tuple[str, object]


# --- Bản tham chiếu: chép nguyên văn từ apps/worker/pipeline_build/tasks.py @ ec6d40d6 -------------------------------


async def _old_read_inputs(
    storage: ObjectStorage, payload: BuildStepPayload, max_bytes: int
) -> tuple[WallsResult, ObjectsResult, TextResult]:
    """Đọc ba artifact tuần tự (bản cũ)."""
    walls_bytes = await tasks._read_artifact(storage, input_key(payload.run_prefix, "wallSegmentation"), max_bytes)
    objects_bytes = await tasks._read_artifact(
        storage, input_key(payload.run_prefix, "openingAndFurnitureDetection"), max_bytes
    )
    text_bytes = await tasks._read_artifact(storage, input_key(payload.run_prefix, "dimensionReading"), max_bytes)
    try:
        return walls_from_json(walls_bytes), objects_from_json(objects_bytes), text_from_json(text_bytes)
    except ValueError as exc:
        raise PermanentError(PIPELINE_ARTIFACT_INVALID) from exc


async def _old_read_page(storage: ObjectStorage, payload: BuildStepPayload, max_bytes: int) -> PageRaster | None:
    """Trang rồi mặt nạ, tuần tự (bản cũ)."""
    if payload.page_key is None:
        return None
    try:
        page = await tasks._read_artifact(storage, payload.page_key, max_bytes)
        mask = await tasks._read_artifact(storage, walls_mask_key(payload.run_prefix), max_bytes)
        return await asyncio.to_thread(
            decode_page_raster, page, mask, width_px=payload.width_px, height_px=payload.height_px
        )
    except (PermanentError, ValueError):
        logging.getLogger(tasks.__name__).warning("pipeline_build_page_unavailable", extra={"run_id": payload.run_id})
        return None


async def _old_extras(
    storage: ObjectStorage, payload: BuildStepPayload, max_bytes: int
) -> tuple[PageRaster | None, bool]:
    """Thứ tự cũ trong `_build_and_write`: trang, rồi `stat` vectors."""
    page = await _old_read_page(storage, payload, max_bytes)
    vector_page = await tasks._vector_page(storage, payload)
    return page, vector_page


# --- Dàn dựng ------------------------------------------------------------------------------------------------------


@pytest.fixture
def busy(local_storage: LocalDiskStorage, monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """Tập khoá mà kho báo bận (`DEPENDENCY_UNAVAILABLE`) ở `open_read` và `stat`; khoá khác đi đường thật."""
    down: set[str] = set()
    real_open, real_stat = local_storage.open_read, local_storage.stat

    async def unavailable() -> AsyncIterator[bytes]:
        """Luồng đọc ném lỗi kho bận ngay khúc đầu."""
        raise DEPENDENCY_UNAVAILABLE.error(retry_after=5)
        yield b""  # không bao giờ chạy tới; chỉ để hàm là async generator thật

    def open_read(key: str, *, chunk_size: int = CHUNK_SIZE) -> AsyncIterator[bytes]:
        """`open_read` thật, trừ khoá bận."""
        return unavailable() if key in down else real_open(key, chunk_size=chunk_size)

    async def stat(key: str) -> object:
        """`stat` thật, trừ khoá bận."""
        if key in down:
            raise DEPENDENCY_UNAVAILABLE.error(retry_after=5)
        return await real_stat(key)

    monkeypatch.setattr(local_storage, "open_read", open_read)
    monkeypatch.setattr(local_storage, "stat", stat)
    return down


def _payload(**overrides: object) -> BuildStepPayload:
    """Thông điệp mới (tiền tố lượt chạy riêng) khổ nhỏ để giải PNG nhanh."""
    clock = SystemClock()
    run_id = new_id("run", clock)
    prefix = f"projects/{new_id('prj', clock)}/floors/{_LEVEL}/uploads/{new_id('upl', clock)}/runs/{run_id}/"
    base: dict[str, object] = {
        "run_id": run_id,
        "level_id": _LEVEL,
        "run_prefix": prefix,
        "width_px": WIDTH,
        "height_px": HEIGHT,
        "fallback_mm_per_px": "10",
    }
    return BuildStepPayload.model_validate(base | overrides)


async def _place(storage: LocalDiskStorage, down: set[str], key: str, state: str, good: bytes) -> None:
    """Đặt khoá vào trạng thái: `ok` (byte tốt), `missing`, `big` (quá trần), `bad` (byte hỏng), `down` (kho bận)."""
    data = {"ok": good, "big": b"x" * (MAX_BYTES + 1), "bad": b"{\x89PNG hong"}.get(state)
    if state == "down":
        down.add(key)
    elif data is not None:
        await storage.put(key, data, content_type="application/octet-stream", max_bytes=len(data))


async def _outcome(call: Awaitable[object]) -> Outcome:
    """`("ok", tóm tắt)`, `("permanent", mã)` hay `("app", mã)` của một lời gọi."""
    try:
        value = await call
    except PermanentError as exc:
        return "permanent", exc.code
    except AppError as exc:
        return "app", exc.code.code
    return "ok", _summary(value)


def _summary(value: object) -> object:
    """Dạng so được bằng `==`: ảnh trang đổi ra byte (mảng numpy không so bằng `==` trong tuple)."""
    if isinstance(value, PageRaster):
        return value.gray.tobytes(), value.walls.tobytes()
    if isinstance(value, tuple):
        return tuple(_summary(item) for item in value)
    return value


def _page_warnings(caplog: pytest.LogCaptureFixture) -> int:
    """Số dòng `pipeline_build_page_unavailable` đã ghi rồi xoá bộ ghi."""
    count = sum(r.getMessage() == "pipeline_build_page_unavailable" for r in caplog.records)
    caplog.clear()
    return count


# --- Test ----------------------------------------------------------------------------------------------------------


async def test_read_inputs__parallel_matches_sequential_for_every_state(
    local_storage: LocalDiskStorage, busy: set[str]
) -> None:
    """5³ tổ hợp trạng thái của ba artifact: cùng kết quả hay cùng lỗi (loại + mã) với bản tuần tự cũ."""
    plan = render_plan(100, width_px=WIDTH, height_px=HEIGHT)
    good = {
        "wallSegmentation": walls_to_json(WallsResult(walls=plan.walls)),
        "openingAndFurnitureDetection": objects_to_json(ObjectsResult(detections=plan.detections)),
        "dimensionReading": text_to_json(TextResult(items=plan.texts)),
    }
    seen: set[Outcome] = set()
    for states in itertools.product(("ok", "missing", "big", "bad", "down"), repeat=3):
        payload = _payload()
        for step, state in zip(_INPUTS, states, strict=True):
            await _place(local_storage, busy, input_key(payload.run_prefix, step), state, good[step])
        old = await _outcome(_old_read_inputs(local_storage, payload, MAX_BYTES))
        new = await _outcome(tasks._read_inputs(local_storage, payload, MAX_BYTES))
        assert new == old, states
        seen.add(old if old[0] != "ok" else ("ok", None))
    # Đủ bốn loại kết cục để phép so có nghĩa: thành công, vắng, sai hợp đồng, kho bận.
    assert {kind for kind, _ in seen} == {"ok", "permanent", "app"}
    assert len(seen) == 4


async def test_read_extras__parallel_matches_sequential_for_every_state(
    local_storage: LocalDiskStorage, busy: set[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Trang x mặt nạ x `stat` vectors (5 x 4 x 3) và thông điệp không `page_key`: cùng kết quả, cùng lỗi thắng, cùng
    số dòng log `pipeline_build_page_unavailable` với bản tuần tự cũ."""
    plan = render_plan(100, width_px=WIDTH, height_px=HEIGHT)
    page_png, mask_png = encode_rgb_png(plan.pixels), encode_mask(plan.walls_mask)
    assert decode_page_raster(page_png, mask_png, width_px=WIDTH, height_px=HEIGHT).gray.any()
    caplog.set_level(logging.WARNING)
    kinds: set[str] = set()
    combos = itertools.product(("ok", "missing", "big", "bad", "down"), ("ok", "missing", "bad", "down"), (1, 0, -1))
    for page_state, mask_state, vectors in [*combos, (None, "ok", 1)]:
        payload = _payload(px_per_paper_mm=5.9)
        if page_state is not None:
            payload = payload.model_copy(update={"page_key": f"{payload.run_prefix}page/0.png"})
            await _place(local_storage, busy, f"{payload.run_prefix}page/0.png", page_state, page_png)
        await _place(local_storage, busy, walls_mask_key(payload.run_prefix), mask_state, mask_png)
        vectors_key = f"{payload.run_prefix}preprocess/vectors.json"
        await _place(local_storage, busy, vectors_key, {1: "ok", 0: "missing", -1: "down"}[vectors], b"{}")
        caplog.clear()
        old = await _outcome(_old_extras(local_storage, payload, MAX_BYTES))
        old_logs = _page_warnings(caplog)
        new = await _outcome(tasks._read_extras(local_storage, payload, MAX_BYTES))
        assert (new, _page_warnings(caplog)) == (old, old_logs), (page_state, mask_state, vectors)
        kinds.add(old[0])
    assert kinds == {"ok", "app"}  # lỗi vĩnh viễn của trang bị nuốt thành `None`; kho bận nổi lên


async def test_read_inputs__reads_overlap(local_storage: LocalDiskStorage, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ba lượt đọc chồng lên nhau: lúc đông nhất có 3 lượt `open_read` đang chạy (bản cũ chỉ 1)."""
    payload = _payload()
    plan = render_plan(100, width_px=WIDTH, height_px=HEIGHT)
    for step, data in zip(
        _INPUTS,
        (
            walls_to_json(WallsResult(walls=plan.walls)),
            objects_to_json(ObjectsResult(detections=plan.detections)),
            text_to_json(TextResult(items=plan.texts)),
        ),
        strict=True,
    ):
        await local_storage.put(
            input_key(payload.run_prefix, step), data, content_type="application/json", max_bytes=MAX_BYTES
        )
    real_open = local_storage.open_read
    active = [0, 0]

    async def slow_open(key: str, *, chunk_size: int = CHUNK_SIZE) -> AsyncIterator[bytes]:
        """`open_read` thật, giữ chỗ 50 ms để đo số lượt cùng chạy."""
        active[0] += 1
        active[1] = max(active)
        await asyncio.sleep(0.05)
        async for chunk in real_open(key, chunk_size=chunk_size):
            yield chunk
        active[0] -= 1

    monkeypatch.setattr(local_storage, "open_read", slow_open)
    await tasks._read_inputs(local_storage, payload, MAX_BYTES)
    assert active[1] == 3
    assert active[0] == 0
