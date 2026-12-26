"""Xếp ba task suy luận ML sau khi ghim model và có trang đã nắn (B5-06a [2], [6]).

`queue_infer` là hàm worker nhập: chạy **trong** giao dịch (không commit), đăng ký gửi task
qua `on_after_commit` (J09) để rollback không để lại thông điệp mồ côi. Gọi lại được (`start`
và quét bù B5-06c): họ đã có trong `pins.used` bị bỏ qua nên không gửi lặp bước đã xong.
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.worker.pipeline_orchestrate.pins import RunPins
from packages.db.hooks import on_after_commit
from packages.db.models.floors import FloorRow
from packages.messaging.celery_app import send_task
from packages.ml_contracts.families import FAMILY_STEP, ModelFamily
from packages.ml_contracts.payloads import InferStepPayload

INFER_TASKS: Mapping[ModelFamily, str] = MappingProxyType(
    {
        "wallSegmentation": "ml.infer.walls.segment",
        "openingAndFurnitureDetection": "ml.infer.objects.detect",
        "dimensionReading": "ml.infer.text.read",
    }
)
"""Tên task suy luận theo họ model (BE-00 §7 đặt tên task, K34: không chord/group/chain)."""

DISPATCH_ORDER: Final[tuple[ModelFamily, ...]] = (
    "dimensionReading",
    "wallSegmentation",
    "openingAndFurnitureDetection",
)
"""Thứ tự gửi lên `ml.infer` (hàng FIFO): bước dài nhất trước (LPT, PERF-20). Log f14 18/12, 12 lượt: bước chữ
(~5,5 s) luôn bắt đầu sau khi tường (~2,9 s) và đồ đạc (~1,4 s) xong, vì `ml` chỉ chạy 2 task một lúc; gửi nó trước
thì tường và đồ đạc chạy nối nhau bên cạnh nó. Chỉ đổi thứ tự, không đổi task hay payload nào."""

MULTISTOREY_MIN_FLOORS: Final = 2
"""Số tầng (sống, không phải mặt cắt) từ đó dự án là nhà nhiều tầng và bước đồ đạc bật lớp `stair` (NHA-54)."""


async def is_multistorey(db: AsyncSession, floor_pk: int) -> bool:
    """Dự án của tầng `floor_pk` có ≥ `MULTISTOREY_MIN_FLOORS` tầng sống không phải mặt cắt (NHA-54, NO-529).

    Đọc lúc xếp bước ML (không chép vào lượt): tầng thêm sau chỉ đổi lượt chạy sau. Mặt cắt/mặt đứng (HS-03)
    không phải một sàn nên không đếm; tầng đã xoá mềm cũng không. `floor_pk` không tồn tại → 0 tầng → `False`.
    """
    project = select(FloorRow.project_id).where(FloorRow.pk == floor_pk).scalar_subquery()
    count = (
        select(func.count())
        .select_from(FloorRow)
        .where(FloorRow.project_id == project, FloorRow.deleted_at.is_(None), FloorRow.is_section.is_(False))
    )
    return (await db.execute(count)).scalar_one() >= MULTISTOREY_MIN_FLOORS


async def storey_place(db: AsyncSession, floor_pk: int) -> tuple[bool, bool]:
    """Tầng `floor_pk` là (tầng trệt, tầng trên cùng) của dự án nhiều tầng; một tầng hay tầng lạ → `(False, False)`.

    Tầng trệt là tầng thấp nhất có cốt sàn từ 0 trở lên (hầm có cốt âm). Tầng đếm như `is_multistorey`.
    """
    project = select(FloorRow.project_id).where(FloorRow.pk == floor_pk).scalar_subquery()
    rows = await db.execute(
        select(FloorRow.pk, FloorRow.elevation_mm)
        .where(FloorRow.project_id == project, FloorRow.deleted_at.is_(None), FloorRow.is_section.is_(False))
        .order_by(FloorRow.elevation_mm, FloorRow.floor_order)
    )
    floors = [(pk, elevation) for pk, elevation in rows]
    if len(floors) < MULTISTOREY_MIN_FLOORS:
        return False, False
    ground = next((pk for pk, elevation in floors if elevation >= 0), None)
    return floor_pk == ground, floor_pk == floors[-1][0]


def queue_infer(
    db: AsyncSession,
    *,
    pins: RunPins,
    run_prefix: str,
    page_key: str,
    width_px: int,
    height_px: int,
    px_per_paper_mm: float | None = None,
    vectors_key: str | None = None,
    detect_stairs: bool = False,
) -> tuple[ModelFamily, ...]:
    """Đăng ký gửi `ml.infer.*` cho mọi họ chưa có trong `pins.used`; trả các họ đã xếp.

    `vectors_key` (nét PDF của trang, UX41 B1) đi cùng mọi payload; chỉ bước tường đọc nó. `detect_stairs`
    (`is_multistorey`, NHA-54) cũng vậy; chỉ bước đồ đạc đọc nó.
    Không commit, không gọi `send_task` trực tiếp: mỗi thông điệp qua `on_after_commit` với một
    closure bắt giá trị theo tham số mặc định (không bắt biến vòng lặp `family` muộn, K18).
    """
    queued: list[ModelFamily] = []
    for family in DISPATCH_ORDER:
        if family in pins.used:
            continue
        step = FAMILY_STEP[family]
        payload = InferStepPayload(
            run_id=pins.run_id,
            step=family,
            page_key=page_key,
            width_px=width_px,
            height_px=height_px,
            artifact_prefix=f"{run_prefix}{step}/",
            model=pins.pinned[family],
            px_per_paper_mm=px_per_paper_mm,
            vectors_key=vectors_key,
            detect_stairs=detect_stairs,
        )

        def _send(task: str = INFER_TASKS[family], body: InferStepPayload = payload) -> None:
            """Gửi một thông điệp; tham số mặc định bắt giá trị của lượt lặp này, không biến vòng lặp."""
            send_task(task, body)

        on_after_commit(db, _send)
        queued.append(family)
    return tuple(queued)
