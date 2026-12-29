"""Lõi ghi lớp không gian một tầng, có kiểm version (B3-03 [2], [6]); `clear_layer` xoá sạch lớp khi gỡ bản vẽ (NO-885).

Một lượt ghi phải làm xong bốn việc trong đúng một giao dịch của người gọi: quyết xem
bản ghi gửi lên còn hợp thời không (W20, C09b), đổi tỉ lệ cho các mục chưa duyệt khi
người hiệu chỉnh tỉ lệ, nhận quyền sở hữu id thực thể (W4), và để lại nhật ký theo trường
cho FE giải xung đột. Thứ tự khoá là thứ tự của BE-00 §7 — `floors` → `floor_documents`
→ `floor_entity_ids` → `project_floor_summaries` → `projects` — nên hai lượt ghi song
song không thể chờ vòng.

Bước 11-14 nằm trong một SAVEPOINT: `claim_entity_ids` hỏng **sau** khi `UPDATE` đã tăng
`revision`, và không rollback tới savepoint thì người gọi bắt `LAYER_INTEGRITY_BROKEN`
rồi `commit` sẽ giữ lại một bản ghi không ai ghi. Thua đua (`UPDATE` ăn 0 dòng) không
phải lỗi: quay lại bước 3 với `base_revision` **gốc**, tối đa `SPATIAL_WRITE_ATTEMPTS` lần.

Module nhập được trong ngữ cảnh worker (BE-00 §7): không `fastapi`, không phần HTTP của
`apps.api.core`. Lỗi là `AppError` mã của `errors.py`, hay `ValueError` khi **người gọi
Python** truyền sai đối số (không bao giờ do dây gửi lên).
"""

import json
import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from math import dist
from typing import Final, Literal, Protocol

from sqlalchemy import BigInteger, DateTime, Insert, Text, cast, func, insert, literal, select, update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.drawings.drawings import current_drawing
from apps.api.projects.summaries import set_layer_counts, touch_project
from apps.api.spatial_read.assemble import is_scale_provisional
from apps.api.spatial_read.codec import document_to_json, entity_ids
from apps.api.spatial_read.counts import layer_counts
from apps.api.spatial_read.documents import (
    FloorDocument,
    ScaleChange,
    ScaleSource,
    ensure_document,
    load_document,
    scale_history_to_json,
)
from apps.api.spatial_read.entity_ids import claim_entity_ids
from apps.api.spatial_read.readiness import latest_run_facts, scale_snapshot_of
from apps.api.spatial_write.changes import remote_changes_since
from apps.api.spatial_write.errors import LAYER_INTEGRITY_BROKEN, LAYER_LEVEL_MISMATCH, REVIEW_BY_AI_FORBIDDEN
from apps.api.spatial_write.settings import get_spatial_write_settings
from packages.core.clock import Clock
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE, FORBIDDEN, NOT_FOUND, VALIDATION
from packages.core.errors import MISSING, SYSTEM_PIPELINE, VersionConflictError
from packages.db.models.auth import User
from packages.db.models.floors import FloorRow
from packages.db.models.spatial import FloorChangeLogRow, FloorDocumentRow
from packages.domain.rules_ai import merge_dimensions
from packages.domain.scale import RescaleError, rescale_dimensions, rescale_unreviewed
from packages.domain.spatial import (
    DELETED,
    Axis,
    ChangeEntityType,
    Dimension,
    FieldChange,
    Furniture,
    Opening,
    Point,
    Roof,
    Room,
    ScaleAcceptance,
    SpatialLayer,
    Wall,
    ai_reviewed_ids,
    change_entity_type,
    check_integrity,
    clear_reviewed,
    diff_layers,
    has_critical,
    has_untracked_changes,
    mark_edited,
    mark_edited_dimensions,
    polygon_area_m2,
)
from packages.domain.spatial.arc import arc_points

_log: Final = logging.getLogger(__name__)

ScaleWriter = Literal["human", "pipeline", "project_default"]
"""Ai đặt tỉ lệ của lượt ghi này; `none` không phải lựa chọn của người ghi (W24)."""

ScaleEvidence = Literal["measured", "machineAccepted"]
"""Căn cứ của tỉ lệ người gửi (ML-ACC-R10 K4): đưa kích thước thật, hay chấp nhận số máy (không nâng độ tin)."""

_RANK: Final[Mapping[str, int]] = {"human": 3, "pipeline": 2, "project_default": 1, "none": 0}
"""Hạng nguồn tỉ lệ: nguồn hạng thấp không đè được tỉ lệ của nguồn hạng cao (K19)."""

_LISTS: Final = ("walls", "openings", "rooms", "furniture", "roofs")
"""Thứ tự duyệt danh sách khi dựng `field` của lỗi ([6] bước 2)."""

_TOUCH_FIELD: Final[Mapping[ChangeEntityType, str]] = {
    "wall": "thickness_mm",
    "door": "width_mm",
    "window": "width_mm",
    "room": "name",
    "furniture": "kind",
    "dimension": "value_mm",
    "roof": "nodes",
}
"""Trường đại diện của dấu chạm (HOP-DONG-MOI §1.3): một dòng cho thay đổi ngoài bảng diff."""

_SCALE_HISTORY_MAX: Final = 20
"""Số lần đổi tỉ lệ còn hoàn tác được; lần cũ hơn bị bỏ, quay về nó thì theo luật K21 thường."""

_LOG_CHUNK_ROWS: Final = 20_000
"""Dòng nhật ký mỗi câu `INSERT`: ~1 s một câu trên máy cổng, xa `statement_timeout` 10 s."""

_LOG_COLUMNS: Final = (
    "floor_pk",
    "revision",
    "entity_type",
    "entity_id",
    "field",
    "value",
    "removed",
    "changed_at",
    "changed_by",
    "changed_by_name",
    "created_at",
    "updated_at",
)
"""Cột của câu chèn nhật ký, đúng thứ tự cột `select` trong `_log_insert`."""


class MergeOutcome(Protocol):
    """Kết quả gộp của B3-06 (`MergeResult`); khai bằng Protocol để không nhập ngược B3-06."""

    @property
    def layer(self) -> SpatialLayer:
        """Lớp sau khi gộp, đã ở hệ tỉ lệ đích."""
        ...

    @property
    def id_map(self) -> Mapping[str, str]:
        """Id mục AI bị bỏ → id mục được giữ; `referenceIds` của kích thước đi theo bảng này."""
        ...


@dataclass(frozen=True)
class LayerWrite:
    """Thân một lượt ghi. `dimensions`/`axes`: thay nguyên danh sách; `None` = giữ như cũ.

    `axes` và `origin` (gốc toạ độ mm) là dữ liệu màn Trục (G4b-17), chỉ người gửi qua #35.
    `scale_evidence` (K4): `None` = `measured` (thân cũ); `machineAccepted` chỉ có nghĩa khi người đặt tỉ lệ.
    """

    layer: SpatialLayer | None
    scale_mm_per_px: Decimal | None
    dimensions: tuple[Dimension, ...] | None = None
    axes: tuple[Axis, ...] | None = None
    origin: Point | None = None
    scale_evidence: ScaleEvidence | None = None


@dataclass(frozen=True)
class WriteResult:
    """Kết quả một lượt ghi; `applied=False` là không có gì đổi (C09b, bước 10) — vẫn là 200."""

    revision: int
    layer: SpatialLayer
    applied: bool


@dataclass(frozen=True)
class _Request:
    """Đối số một lượt ghi đã gom lại, cộng `project_id`/`level_id` đọc dưới khoá ở bước 1."""

    floor_pk: int
    base_revision: int
    body: LayerWrite
    actor_id: str
    actor_name: str
    clock: Clock
    merge: Callable[[SpatialLayer, Decimal | None], MergeOutcome] | None
    scale_source: ScaleWriter
    page_key: str | None
    may_approve: bool
    drop_scale_history: bool
    project_id: str
    level_id: str


type _Reviewable = Wall | Opening | Room | Furniture | Roof | Dimension | Axis
"""Mục mang dấu duyệt và `id` trong một tài liệu tầng."""


@dataclass(frozen=True)
class _Step:
    """Một phép co giãn `old → new`: mục đã duyệt chỉ đổi khi `include_reviewed`.

    `kept` (bước hoàn tác): id mà lần đổi tỉ lệ không co giãn vì đã duyệt.
    """

    old: float
    new: float
    include_reviewed: bool
    kept: frozenset[str] = frozenset()


@dataclass(frozen=True)
class _Scale:
    """Tỉ lệ đích của lượt ghi; `steps` khác rỗng nghĩa là tỉ lệ đổi và lớp phải tính lại lần lượt qua từng bước.

    `include_reviewed`: tỉ lệ cũ chỉ là tạm (`is_scale_provisional`), nên co giãn cả mục đã duyệt — người dùng
    duyệt hình dạng theo pixel, không duyệt số mm của tỉ lệ tạm (H4).
    `accepted`: ảnh chụp căn cứ máy khi tỉ lệ `human` này là chấp nhận số máy (K4); `None` = đo thật / không phải người.
    """

    value: Decimal | None
    source: ScaleSource
    page_key: str | None
    steps: tuple[_Step, ...]
    include_reviewed: bool
    accepted: ScaleAcceptance | None = None


@dataclass(frozen=True)
class _Next:
    """Lớp sắp ghi và bảng đổi id của đường `merge` (rỗng ở đường thường)."""

    layer: SpatialLayer
    id_map: Mapping[str, str]


def _wire(model: SpatialLayer | Dimension | Axis | Point) -> dict[str, object]:
    """Dạng dây của một mô hình miền, đúng luật xuất của `codec` (camelCase, vắng khoá thay `null`)."""
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


def body_sha256(body: LayerWrite) -> str:
    """Vân tay của một thân, để C09b nhận ra lượt gửi lại của cùng người.

    JSON chuẩn (`sort_keys`, không khoảng trắng, `ensure_ascii=False`) nên thân khác thứ
    tự khoá vẫn cho cùng vân tay; tỉ lệ là `str(Decimal)` vì `10` và `10.000000` là cùng
    một tỉ lệ nhưng khác `float`. Mô hình B3-01 chuẩn hoá NFC ngay lúc kiểm, nên thân gửi
    lại dạng NFD ra đúng vân tay này.

    Đổi lại, `Decimal("10")` và `Decimal("10.000000")` ra **hai** vân tay khác nhau. Vô hại
    cho #35 (Pydantic luôn quantize 6 chữ số trước khi tới đây); người gọi Python phải tự
    quantize nếu muốn C09b khớp, không thì lượt gửi lại chỉ **trượt** C09b rồi rơi vào phép
    kiểm xung đột — hướng an toàn.
    """
    payload = {
        "layer": None if body.layer is None else _wire(body.layer),
        "dimensions": None if body.dimensions is None else [_wire(item) for item in body.dimensions],
        "scaleMillimetresPerPixel": None if body.scale_mm_per_px is None else str(body.scale_mm_per_px),
    }
    # Hai khoá G4b-17 chỉ vào vân tay khi có mặt: thân cũ giữ đúng vân tay đã lưu (C09b).
    if body.axes is not None:
        payload["axes"] = [_wire(item) for item in body.axes]
    if body.origin is not None:
        payload["origin"] = _wire(body.origin)
    if body.scale_evidence is not None:
        payload["scaleEvidence"] = body.scale_evidence
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(canonical.encode()).hexdigest()


async def write_layer(
    db: AsyncSession,
    *,
    floor_pk: int,
    base_revision: int,
    body: LayerWrite,
    actor_id: str,
    actor_name: str,
    clock: Clock,
    merge: Callable[[SpatialLayer, Decimal | None], MergeOutcome] | None = None,
    scale_source: ScaleWriter = "human",
    page_key: str | None = None,
    may_approve: bool = False,
    drop_scale_history: bool = False,
) -> WriteResult:
    """Ghi lớp (và/hoặc tỉ lệ) của một tầng trong giao dịch của người gọi; **không** `commit`.

    `may_approve`: người ghi có `qc.approve` (NFR-02). Thiếu mà lượt ghi làm một thực thể hay
    kích thước **mới** mang `reviewed=True` (tức là duyệt) → `FORBIDDEN`. Mặc định `False` (đóng):
    pipeline không bao giờ duyệt, route của người truyền `can(role, "qc.approve")`.

    `drop_scale_history`: lớp gửi lên thay cả hình học (phục hồi phiên bản) nên các lần đổi tỉ lệ đã ghi không còn nói
    về nó; đổi tỉ lệ sau đó theo luật K21 thường.

    Ném `NOT_FOUND` (`resource="floor"`), `FORBIDDEN`, `VALIDATION`, `REVIEW_BY_AI_FORBIDDEN`,
    `LAYER_LEVEL_MISMATCH`, `LAYER_INTEGRITY_BROKEN`, `VersionConflictError` (W20), hay
    `DEPENDENCY_UNAVAILABLE` + `Retry-After: 1` khi thua đua `SPATIAL_WRITE_ATTEMPTS` lần
    liền. `ValueError` chỉ khi **người gọi Python** truyền sai đối số ([2]).
    """
    floor = await _locked_floor(db, floor_pk)
    _check_arguments(body, merge=merge, actor_id=actor_id, level_id=floor.level_id)
    if body.layer is not None:
        _check_candidate(body.layer, level_id=floor.level_id)
    if body.dimensions is not None and actor_id != SYSTEM_PIPELINE:
        _check_human_items(body.dimensions, key="dimensions", level_id=floor.level_id)
    if body.axes is not None:
        _check_human_items(body.axes, key="axes", level_id=floor.level_id)
    request = _Request(
        floor_pk=floor_pk,
        base_revision=base_revision,
        body=body,
        actor_id=actor_id,
        actor_name=actor_name,
        clock=clock,
        merge=merge,
        scale_source=scale_source,
        page_key=page_key,
        may_approve=may_approve,
        drop_scale_history=drop_scale_history,
        project_id=floor.project_id,
        level_id=floor.level_id,
    )
    attempts = get_spatial_write_settings().spatial_write_attempts
    for _ in range(attempts):
        result = await _attempt(db, request)
        if result is not None:
            return result
    # Người vận hành thấy 503 mà không biết tầng nào: một dòng đủ để tra ngay tầng đang bị
    # ghi dồn, không cần bật lại log gỡ lỗi.
    _log.warning("spatial_write_exhausted_attempts", extra={"floor_pk": floor_pk, "attempts": attempts})
    raise DEPENDENCY_UNAVAILABLE.error(retry_after=1)


_EMPTY_LAYER: Final = SpatialLayer(walls=(), openings=(), rooms=(), furniture=())
"""Lớp không thực thể nào (mái mặc định rỗng)."""

_CLEARED: Final = LayerWrite(layer=_EMPTY_LAYER, scale_mm_per_px=None, dimensions=())
"""Thân của `clear_layer`: lớp rỗng, không kích thước; trục, gốc toạ độ và tỉ lệ giữ nguyên (`None` = giữ)."""


async def actor_name(db: AsyncSession, user_id: str) -> str:
    """Tên người ghi đọc **trong cùng giao dịch** với lượt ghi.

    Nhật ký lưu tên **lúc ghi** (`changed_by_name`), nên đọc nó ở đây chứ không lấy từ token:
    token chỉ mang `sub` (K05, W18), và một lần đổi tên sau đó không được sửa dòng cũ.
    """
    return (await db.execute(select(User.name).where(User.id == user_id))).scalar_one()


async def clear_layer(db: AsyncSession, *, floor_pk: int, actor_id: str, clock: Clock) -> WriteResult:
    """Xoá sạch lớp không gian của tầng do **người** `actor_id` quyết (gỡ bản vẽ, NO-885); **không** `commit`.

    Xoá mọi tường, ô mở, phòng, nội thất, mái và kích thước — kể cả mục đã duyệt hay người vẽ — bằng một lượt ghi thường
    của `write_layer`: `revision` tăng một, nhật ký `__deleted__` theo trường mang tên người gỡ (W18, W20), id thực thể
    được trả, dòng đếm về 0. Trục, gốc toạ độ và tỉ lệ (W24) không phải hình học của bản vẽ nên giữ. Không chụp phiên
    bản: lượt xoá **không hoàn tác được**. Khoá `floors` → `floor_documents FOR UPDATE` (BE-00 §7) trước khi đọc
    `revision`, nên không lượt ghi nào chen vào và không có 409. Tầng chưa có tài liệu hay lớp đã rỗng →
    `applied=False`.
    """
    await _locked_floor(db, floor_pk)
    current = await load_document(db, floor_pk, for_update=True)
    if current is None:
        return WriteResult(0, _EMPTY_LAYER, applied=False)
    return await write_layer(
        db,
        floor_pk=floor_pk,
        base_revision=current.revision,
        body=_CLEARED,
        actor_id=actor_id,
        actor_name=await actor_name(db, actor_id),
        clock=clock,
    )


async def _locked_floor(db: AsyncSession, floor_pk: int) -> FloorRow:
    """Bước 1: khoá `floors … FOR SHARE` và lấy `(project_id, level_id)`; tầng không sống → 404."""
    row = (
        await db.execute(
            select(FloorRow).where(FloorRow.pk == floor_pk, FloorRow.deleted_at.is_(None)).with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NOT_FOUND.error(resource="floor")
    return row


def _check_arguments(
    body: LayerWrite,
    *,
    merge: Callable[[SpatialLayer, Decimal | None], MergeOutcome] | None,
    actor_id: str,
    level_id: str,
) -> None:
    """Ba điều kiện `ValueError` của [2]: lỗi lập trình của người gọi, không phải lỗi của dây."""
    if merge is not None and body.layer is not None:
        raise ValueError("merge và body.layer loại trừ nhau: nền của merge là lớp đang có")
    if merge is None and body.layer is not None and actor_id == SYSTEM_PIPELINE:
        raise ValueError("ghi lớp của pipeline phải đi qua merge, không đè thẳng (K21)")
    if actor_id != SYSTEM_PIPELINE:
        return
    for dimension in body.dimensions or ():
        if dimension.source != "ai" or dimension.reviewed or dimension.level_id != level_id:
            raise ValueError(f"kích thước {dimension.id} phải là mục AI chưa duyệt của tầng đang ghi")


def _check_human_items(items: Sequence[Dimension | Axis], *, key: str, level_id: str) -> None:
    """Kích thước hay trục do người gửi qua #35 (`key` là khoá thân): `id` trùng, A5, rồi `levelId`."""
    seen: set[str] = set()
    for index, item in enumerate(items):
        if item.id in seen:
            raise VALIDATION.error(field=f"body.{key}.{index}.id")
        seen.add(item.id)
    for index, item in enumerate(items):
        if item.source == "ai" and item.reviewed:
            raise REVIEW_BY_AI_FORBIDDEN.error(field=f"body.{key}.{index}.reviewed")
    for index, item in enumerate(items):
        if item.level_id != level_id:
            raise LAYER_LEVEL_MISMATCH.error(field=f"body.{key}.{index}.levelId")


def _positions(layer: SpatialLayer) -> Iterator[tuple[str, int, object]]:
    """`(tên danh sách, chỉ số, thực thể)` theo đúng thứ tự dựng `field` của lỗi."""
    for name in _LISTS:
        for index, entity in enumerate(getattr(layer, name)):
            yield name, index, entity


def _field_of(layer: SpatialLayer, entity_id: str, field: str) -> str:
    """`field` của lỗi trỏ vào một mục, ví dụ `body.layer.walls.3.reviewed`."""
    paths = [
        f"body.layer.{name}.{index}.{field}"
        for name, index, entity in _positions(layer)
        if getattr(entity, "id", None) == entity_id
    ]
    return paths[0]


def _check_candidate(layer: SpatialLayer, *, level_id: str) -> None:
    """Bước 2: A5 → `levelId` → toàn vẹn `critical`; lỗi đầu tiên dừng ngay.

    Thứ tự này là hợp đồng với FE: một lớp vừa vi phạm A5 vừa hỏng tham chiếu phải ra
    `REVIEW_BY_AI_FORBIDDEN`, vì đó là lỗi người dùng sửa được ngay trên màn hình.
    """
    reviewed_by_ai = ai_reviewed_ids(layer)
    if reviewed_by_ai:
        raise REVIEW_BY_AI_FORBIDDEN.error(field=_field_of(layer, reviewed_by_ai[0], "reviewed"))
    elsewhere = [
        f"body.layer.{name}.{index}.levelId"
        for name, index, entity in _positions(layer)
        if getattr(entity, "level_id", level_id) != level_id
    ]
    if elsewhere:
        raise LAYER_LEVEL_MISMATCH.error(field=elsewhere[0])
    issues = check_integrity(layer, level_id=level_id)
    if has_critical(issues):
        raise LAYER_INTEGRITY_BROKEN.error(count=sum(1 for issue in issues if issue.severity == "critical"))


async def _current_document(db: AsyncSession, request: _Request) -> FloorDocument:
    """Bước 3: tài liệu hiện tại của tầng, và **đã khoá** khi đi đường `merge`.

    Đường thường đọc thẳng và chỉ tạo dòng khi thật sự thiếu — một truy vấn ở ca thường.
    Đường `merge` phải `ensure_document` **trước** rồi đọc lại `FOR UPDATE`: câu đọc lại bên
    trong `ensure_document` (file của B3-02) không khoá, nên nhánh "tầng chưa có dòng" để
    `merge` chạy **không khoá** ở lượt ghi đầu tiên của một tầng — đúng cảnh `merge` được
    thiết kế để không bao giờ gặp, vì nó không thử lại và thua đua đủ số lần là 503.
    """
    if request.merge is None:
        return await load_document(db, request.floor_pk) or await ensure_document(
            db, floor_pk=request.floor_pk, clock=request.clock
        )
    created = await ensure_document(db, floor_pk=request.floor_pk, clock=request.clock)
    # `or created` chỉ là cầu kiểu tĩnh: `floors` đang bị khoá `FOR SHARE` (bước 1) nên không
    # ai xoá được tầng — và cascade dòng tài liệu — giữa hai câu này.
    return await load_document(db, request.floor_pk, for_update=True) or created


async def _attempt(db: AsyncSession, request: _Request) -> WriteResult | None:
    """Một lượt thử bước 3-15; `None` = thua đua ở bước 11, người gọi thử lại từ bước 3."""
    current = await _current_document(db, request)
    settled = await _settle_base(db, request, current)
    if isinstance(settled, WriteResult):
        return settled
    if request.drop_scale_history:
        current = replace(current, scale_history=())
    scale = await _target_scale(db, request, current)
    nxt = _next_layer(request, current, scale)
    dimensions = _next_dimensions(request, current, scale, nxt)
    # ponytail: trục không đổi theo tỉ lệ (chưa có `rescale_axes`); thêm khi màn Trục cho đổi tỉ lệ sau khi vẽ trục.
    axes = current.axes if request.body.axes is None else request.body.axes
    origin = current.origin if request.body.origin is None else request.body.origin
    if not request.may_approve and _approves(
        (*current.layer.entities(), *current.dimensions, *current.axes), (*nxt.layer.entities(), *dimensions, *axes)
    ):
        raise FORBIDDEN.error()
    history = _scale_history(request, current, scale, (*nxt.layer.entities(), *dimensions))
    document = document_to_json(nxt.layer, axes, dimensions, origin, scale.accepted)
    if _unchanged(current, document, scale):
        return WriteResult(current.revision, current.layer, applied=False)
    return await _commit(
        db,
        request,
        current,
        expected=settled,
        nxt=nxt,
        document=document,
        scale=scale,
        history=history,
        dimensions=dimensions,
    )


def _approves(before: Sequence[_Reviewable], after: Sequence[_Reviewable]) -> bool:
    """Lượt ghi có duyệt gì không: một mục của `after` mang `reviewed=True` mà ở `before` chưa duyệt hay chưa có.

    Giữ nguyên dấu duyệt cũ hay bỏ duyệt không tính — chỉ cấp dấu duyệt mới là việc của `qc.approve`.
    Khoá là `(loại, id)`: id đã mang tiền tố theo loại (`_spatial_id`), khoá kèm loại để luật không
    dựa vào bất biến của module khác.
    """
    approved = {(type(item), item.id) for item in before if item.reviewed}
    return any(item.reviewed and (type(item), item.id) not in approved for item in after)


async def _settle_base(db: AsyncSession, request: _Request, current: FloorDocument) -> int | WriteResult:
    """Bước 4-5: bản ghi mà `UPDATE` sẽ đòi, hay một `WriteResult` sớm của C09b.

    Đường `merge` bỏ hẳn hai bước này: nó đã khoá dòng tài liệu ở bước 3, và nền của nó
    **là** lớp hiện tại chứ không phải bản người dùng cầm trên tay.
    """
    if request.merge is not None:
        return current.revision
    if request.base_revision > current.revision:
        raise VALIDATION.error(field="baseVersion")
    if request.base_revision == current.revision:
        return request.base_revision
    if (
        current.last_writer_id == request.actor_id
        and current.last_body_sha256 == body_sha256(request.body)
        and current.last_base_revision == request.base_revision
    ):
        return WriteResult(current.revision, current.layer, applied=False)
    remote = await remote_changes_since(
        db,
        floor_pk=request.floor_pk,
        base_revision=request.base_revision,
        limit=get_spatial_write_settings().spatial_conflict_changes_max,
    )
    if remote:
        raise VersionConflictError(current_version=current.revision, remote_changes=remote)
    return current.revision


async def _target_scale(db: AsyncSession, request: _Request, current: FloorDocument) -> _Scale:
    """Bước 6: tỉ lệ, nguồn và trang sau lượt ghi; `steps` khác rỗng thì lớp phải tính lại.

    Luật theo trang: một lượt `merge` mang tỉ lệ của **trang khác** thì tỉ lệ đang có không nói gì về trang ấy, nên
    hạng của nó tính là `none`. Mục giữ lại chưa duyệt phải cùng hệ với mục AI mới, không thì lớp trộn chồng lên nhau
    (BENCH3D-27): chúng quy về tỉ lệ mới, còn mục đã duyệt giữ nguyên mm (K21, HOP-DONG-MOI §4). Tỉ lệ mới chỉ là
    `project_default` thì không phải số đo: nền giữ nguyên, FE đã báo đỏ theo `scaleStatus`. Cùng tệp thì
    `upsert_drawing` đã chuyển khoá nên không vào nhánh này.

    Người đưa tỉ lệ về một số tầng từng có (`_undone`) là hoàn tác: đảo đúng những lần đổi ấy thay vì hiệu chỉnh mới,
    nên mục đã duyệt mà lần đổi đã co giãn cũng về chỗ cũ (NO-1179).

    Cờ chấp nhận số máy (K4) đi theo **lần đặt** tỉ lệ: không đặt (thiếu tỉ lệ, bị hạng chặn) → giữ ảnh chụp cũ;
    đặt → ảnh chụp mới khi người gửi `machineAccepted`, còn lại xoá (đo thật, pipeline, `project_default`).
    """
    other_page = _merge_on_other_page(request, current)
    rank = 0 if other_page else _RANK[current.scale_source]
    target = request.body.scale_mm_per_px
    provisional = not other_page and is_scale_provisional(current)
    if target is None or _RANK[request.scale_source] < rank:
        return _Scale(
            current.scale_mm_per_px,
            current.scale_source,
            current.scale_page_key,
            steps=(),
            include_reviewed=provisional,
            accepted=current.scale_accepted,
        )
    previous = current.scale_mm_per_px
    unmeasured = other_page and request.scale_source == "project_default"
    # ponytail: giữ pixel, đúng khi hai tệp cùng độ phân giải. Tệp khác độ phân giải thì mm mục chưa duyệt lệch theo;
    # hoàn tác bằng phiên bản "trước khi ghi kết quả AI". Thêm phép đặt khớp hai trang nếu người dùng hay gặp ca này.
    steps: tuple[_Step, ...] = ()
    if not (unmeasured or previous is None or previous == target):
        steps = tuple(
            _Step(float(change.new), float(change.old), include_reviewed=True, kept=change.kept)
            for change in reversed(_undone(request, current, target))
        ) or (_Step(float(previous), float(target), include_reviewed=provisional),)
    page_key = await _page_of(db, request, current)
    accepted = await _acceptance(db, request, current)
    return _Scale(target, request.scale_source, page_key, steps=steps, include_reviewed=provisional, accepted=accepted)


def _undone(request: _Request, current: FloorDocument, target: Decimal | None) -> tuple[ScaleChange, ...]:
    """Các lần đổi tỉ lệ (cũ trước) mà đưa tầng về `target` sẽ đảo ngược; rỗng = tỉ lệ mới, không phải hoàn tác.

    Đo độc lập mà ra đúng số cũ cũng vào đây, và đúng: cùng bản vẽ, cùng mm/px thì mục đã co giãn phải về mm cũ mới khớp
    nét vẽ; giữ mm của tỉ lệ vừa bị bác là để một tầng lẫn hai tỉ lệ.

    Nhận ra bằng **con số** vì thân hoàn tác của FE không khác một lần hiệu chỉnh; `scaleEvidence` không dùng được, FE
    gửi `machineAccepted` cả khi nó không biết nguồn cũ. Có thể đảo nhiều lần một lượt: FE gộp mấy lần Ctrl+Z liền nhau.
    """
    if request.merge is not None:
        return ()
    history = current.scale_history
    starts = [index for index, change in enumerate(history) if change.old == target]
    return history[starts[-1] :] if starts else ()


def _scale_history(
    request: _Request, current: FloorDocument, scale: _Scale, items: Sequence[_Reviewable]
) -> tuple[ScaleChange, ...]:
    """Lịch sử tỉ lệ sau lượt ghi: hoàn tác thì cắt phần vừa đảo, lần đổi mới thì thêm một mục.

    `items` là mọi mục sắp ghi: mục đã duyệt mà lần đổi này không co giãn (K21) vào `kept`. Lượt pipeline đổi tỉ lệ hay
    đổi bản vẽ thì lịch sử cũ hết nghĩa.
    """
    changed = scale.value != current.scale_mm_per_px
    if request.merge is not None and (changed or _merge_on_other_page(request, current)):
        return ()
    if not changed or scale.value is None or current.scale_mm_per_px is None:
        return current.scale_history
    undone = _undone(request, current, scale.value)
    if undone:
        return current.scale_history[: -len(undone)]
    kept = frozenset(item.id for item in items if item.reviewed and not scale.include_reviewed)
    change = ScaleChange(current.scale_mm_per_px, scale.value, kept)
    return (*current.scale_history, change)[-_SCALE_HISTORY_MAX:]


def _merge_on_other_page(request: _Request, current: FloorDocument) -> bool:
    """Lượt `merge` của pipeline mang trang khác trang tỉ lệ đang gắn = tầng đã đổi sang **bản vẽ khác**.

    Cùng tệp, cùng trang, cùng vùng cắt thì `upsert_drawing` đã chuyển khoá (BENCH3D-27), tỉ lệ chưa gắn trang thì nó
    gắn vào trang cũ (L2-N03), nên khác khoá ở đây đúng nghĩa "ảnh khác hẳn"; chạy lại cùng trang không vào nhánh này.
    """
    return (
        request.merge is not None and current.scale_page_key is not None and current.scale_page_key != request.page_key
    )


async def _acceptance(db: AsyncSession, request: _Request, current: FloorDocument) -> ScaleAcceptance | None:
    """Ảnh chụp căn cứ máy cho một lần người đặt tỉ lệ `machineAccepted` (K4); mọi lần đặt khác → `None`.

    Chụp **lúc ghi** từ tóm tắt lượt mới nhất (`scale_snapshot_of`), để lượt chạy sau đó không nâng độ tin
    của con số người đã chấp nhận. Một truy vấn, chỉ ở nhánh này.
    """
    if request.scale_source != "human" or request.body.scale_evidence != "machineAccepted":
        return None
    run = await latest_run_facts(db, request.floor_pk)
    return scale_snapshot_of(current.scale_source, None if run is None else run.quality_summary)


async def _page_of(db: AsyncSession, request: _Request, current: FloorDocument) -> str | None:
    """Trang bản vẽ của tỉ lệ mới: `page_key` của `merge`, không thì trang của lớp đang có."""
    if request.merge is not None:
        return request.page_key
    if current.scale_page_key is not None:
        return current.scale_page_key
    drawing = await current_drawing(db, request.floor_pk)
    return None if drawing is None else drawing.page_key


def _still(step: _Step, layer: SpatialLayer, dimensions: Sequence[Dimension] = ()) -> set[str]:
    """Id mục đứng yên ở một bước hoàn tác; bước thường (`kept` rỗng) → rỗng.

    Mục `kept` đứng yên khi **lúc này** còn dấu duyệt: số mm đã duyệt là căn cứ (K21), kể cả sau khi sửa. Không gỡ id
    khỏi `kept` lúc sửa: FE bỏ dấu duyệt khi kéo tường, và hoàn tác lần kéo trả lại cả hình lẫn dấu.

    Ô mở, phòng, kích thước đã duyệt mà mọi mục chúng gắn vào đều đứng yên thì đứng yên theo, dù thêm sau lần đổi tỉ lệ.
    Mục chưa duyệt vẫn co giãn, như `rescale_unreviewed`. Ngược lại, cửa `kept` trên tường **đã duyệt** đang co lại mà
    không còn lọt thì đi theo tường.
    """
    if not step.kept:
        return set()
    still = {item.id for item in (*layer.entities(), *dimensions) if item.reviewed and item.id in step.kept}
    moving = {wall.id: wall for wall in layer.walls if wall.reviewed and wall.id not in still}
    for opening in layer.openings:
        if not opening.reviewed:
            continue
        if opening.wall_id in still:
            still.add(opening.id)
        elif opening.wall_id in moving and not _fits(opening, moving[opening.wall_id], step.new / step.old):
            still.discard(opening.id)
    hosted = [(room, room.wall_ids) for room in layer.rooms] + [(item, item.reference_ids) for item in dimensions]
    still.update(item.id for item, hosts in hosted if item.reviewed and hosts and still.issuperset(hosts))
    return still


def _fits(opening: Opening, wall: Wall, k: float) -> bool:
    """Ô mở giữ nguyên mm có còn nằm trong `wall` sau khi tường nhân `k` không (đo dọc cung, dung sai làm tròn 1 mm)."""
    start, end = wall.centreline.start, wall.centreline.end
    points = arc_points((start.x, start.y), (end.x, end.y), wall.curve_offset_mm)
    return opening.offset_mm + opening.width_mm <= sum(map(dist, points, points[1:])) * k + 1


def _rescaled_layer(layer: SpatialLayer, steps: Sequence[_Step]) -> SpatialLayer:
    """`rescale_unreviewed` qua từng bước, với lỗi đổi sang 422 của #35 (người dùng sửa bằng cách gửi tỉ lệ khác).

    Mục đứng yên (`_still`) rút ra trước khi co giãn rồi đặt lại đúng chỗ.
    """
    for step in steps:
        still = _still(step, layer)
        moving = {name: tuple(item for item in getattr(layer, name) if item.id not in still) for name in _LISTS}
        try:
            scaled = rescale_unreviewed(
                layer.model_copy(update=moving), step.old, step.new, include_reviewed=step.include_reviewed
            )
        except RescaleError as error:
            raise VALIDATION.error(field="body.scaleMillimetresPerPixel") from error
        after = {item.id: item for item in scaled.entities()}
        layer = layer.model_copy(
            update={name: tuple(after.get(item.id, item) for item in getattr(layer, name)) for name in _LISTS}
        )
    return layer


def _rescaled_dimensions(
    dimensions: tuple[Dimension, ...], steps: Sequence[_Step], layer: SpatialLayer
) -> tuple[Dimension, ...]:
    """`rescale_dimensions` với cách đổi lỗi và luật đứng yên của `_rescaled_layer`; `layer`: lớp trước co giãn."""
    for step in steps:
        still = _still(step, layer, dimensions)
        moving = [item for item in dimensions if item.id not in still]
        try:
            scaled = rescale_dimensions(moving, step.old, step.new, include_reviewed=step.include_reviewed)
        except RescaleError as error:
            raise VALIDATION.error(field="body.scaleMillimetresPerPixel") from error
        after = {item.id: item for item in scaled}
        dimensions = tuple(after.get(item.id, item) for item in dimensions)
    return dimensions


def _with_areas(layer: SpatialLayer) -> SpatialLayer:
    """Bước 8: `areaM2` của **mọi** phòng tính lại từ đường bao (W18), kể cả phòng đã duyệt.

    Không tính là sửa mục đã duyệt: diện tích là số dẫn xuất, và để client gửi lên một
    giá trị tự tính thì hai bên sẽ lệch ở chữ số thứ hai.
    """
    rooms = tuple(room.model_copy(update={"area_m2": float(polygon_area_m2(room.outline))}) for room in layer.rooms)
    return layer if rooms == layer.rooms else layer.model_copy(update={"rooms": rooms})


def _kept_detected_thickness(current: SpatialLayer, sent: SpatialLayer) -> SpatialLayer:
    """U48: `detectedThicknessMm` là số máy đo, server giữ theo id tường; client gửi gì cũng bỏ.

    Tường mới (người vẽ) không có số đo nên vắng. So ở tỉ lệ cũ, trước khi co giãn (như `mark_edited`).
    """
    measured = {wall.id: wall.detected_thickness_mm for wall in current.walls}
    walls = tuple(
        wall
        if wall.detected_thickness_mm == measured.get(wall.id)
        else wall.model_copy(update={"detected_thickness_mm": measured.get(wall.id)})
        for wall in sent.walls
    )
    return sent if walls == sent.walls else sent.model_copy(update={"walls": walls})


def _next_layer(request: _Request, current: FloorDocument, scale: _Scale) -> _Next:
    """Bước 7-8: nền (lớp hiện tại, đã đổi tỉ lệ nếu cần) rồi lớp mới của một trong ba đường.

    Lớp người ghi gửi được đánh `edited` **trước** khi co giãn: thân #35 mang lớp ở tỉ lệ cũ,
    so ở cùng tỉ lệ thì co giãn không bị nhận nhầm là sửa (H1 §2.3).
    """
    base = _rescaled_layer(current.layer, scale.steps)
    if request.merge is not None:
        if _merge_on_other_page(request, current):
            # L2-N03 (chủ dự án chọn phương án 2): bản vẽ khác → mất trạng thái đã duyệt, duyệt lại toàn tầng.
            base = clear_reviewed(base)
        outcome = request.merge(base, scale.value)
        _check_candidate(outcome.layer, level_id=request.level_id)
        return _Next(_with_areas(outcome.layer), outcome.id_map)
    if request.body.layer is not None:
        sent = request.body.layer
        if request.actor_id != SYSTEM_PIPELINE:
            sent = _kept_detected_thickness(current.layer, mark_edited(current.layer, sent))
        return _Next(_with_areas(_rescaled_layer(sent, scale.steps)), {})
    return _Next(_with_areas(base), {})


def _next_dimensions(request: _Request, current: FloorDocument, scale: _Scale, nxt: _Next) -> tuple[Dimension, ...]:
    """Bước 9: danh sách kích thước mới (khác `current.dimensions` thì bước 13 ghi nhật ký theo id).

    Đường `merge` trộn danh sách AI gửi vào nền thay vì thay cả danh sách (H3):
    `merge_dimensions` giữ mục người đã chạm và tự ánh xạ `referenceIds` qua `id_map`.
    Đường người ghi lấy nguyên danh sách gửi, đã đánh `edited` trước khi co giãn (H1 §2.3): như `layer`, thân #35 mang
    kích thước ở tỉ lệ **cũ**.
    """
    base = _rescaled_dimensions(current.dimensions, scale.steps, request.body.layer or current.layer)
    sent = request.body.dimensions
    if sent is None:
        dimensions = base
    elif request.merge is not None:
        ai = _sent_dimensions(sent, request.body.scale_mm_per_px, scale)
        dimensions = merge_dimensions(base, ai, nxt.id_map)
    else:
        if request.actor_id != SYSTEM_PIPELINE:
            sent = mark_edited_dimensions(current.dimensions, sent)
        dimensions = _rescaled_dimensions(sent, scale.steps, request.body.layer or current.layer)
    return _drop_missing_refs(dimensions, entity_ids(nxt.layer))


def _sent_dimensions(
    dimensions: tuple[Dimension, ...], sent_scale: Decimal | None, scale: _Scale
) -> tuple[Dimension, ...]:
    """Kích thước lượt `merge` gửi, đưa từ hệ tỉ lệ của thân về hệ tỉ lệ đích."""
    target = scale.value
    if sent_scale is None or target is None or sent_scale == target:
        return dimensions
    step = _Step(float(sent_scale), float(target), scale.include_reviewed)
    return _rescaled_dimensions(dimensions, (step,), _EMPTY_LAYER)


def _drop_missing_refs(dimensions: tuple[Dimension, ...], live: frozenset[str]) -> tuple[Dimension, ...]:
    """Gỡ khỏi `referenceIds` mọi id không còn trong lớp."""
    return tuple(
        item
        if all(ref in live for ref in item.reference_ids)
        else item.model_copy(update={"reference_ids": tuple(ref for ref in item.reference_ids if ref in live)})
        for item in dimensions
    )


def _unchanged(current: FloorDocument, document: Mapping[str, object], scale: _Scale) -> bool:
    """Bước 10: jsonb (kể cả cờ chấp nhận K4), tỉ lệ, nguồn và trang đều như cũ → không `UPDATE`, nhật ký, đếm."""
    return (
        document
        == document_to_json(current.layer, current.axes, current.dimensions, current.origin, current.scale_accepted)
        and scale.value == current.scale_mm_per_px
        and scale.source == current.scale_source
        and scale.page_key == current.scale_page_key
    )


async def _commit(
    db: AsyncSession,
    request: _Request,
    current: FloorDocument,
    *,
    expected: int,
    nxt: _Next,
    document: Mapping[str, object],
    scale: _Scale,
    history: tuple[ScaleChange, ...],
    dimensions: tuple[Dimension, ...],
) -> WriteResult | None:
    """Bước 11-15 trong một SAVEPOINT; `None` = `UPDATE` ăn 0 dòng, lượt này thua đua."""
    async with db.begin_nested() as savepoint:
        if not await _bump(db, request, expected=expected, document=document, scale=scale, history=history):
            await savepoint.rollback()
            return None
        await _claim(db, request, current=current, layer=nxt.layer)
        await _write_log(db, request, revision=expected + 1, current=current, after=(nxt.layer, dimensions))
        counts = layer_counts(nxt.layer, dimensions)
        await set_layer_counts(
            db,
            project_id=request.project_id,
            floor_level_id=request.level_id,
            walls_total=counts.walls_total,
            walls_reviewed=counts.walls_reviewed,
            area_m2=counts.area_m2,
            unreviewed=counts.unreviewed,
        )
        await touch_project(db, project_id=request.project_id, clock=request.clock)
    return WriteResult(expected + 1, nxt.layer, applied=True)


async def _bump(
    db: AsyncSession,
    request: _Request,
    *,
    expected: int,
    document: Mapping[str, object],
    scale: _Scale,
    history: tuple[ScaleChange, ...],
) -> bool:
    """Bước 11: `UPDATE … WHERE revision = :expected` (K07); `False` khi không ăn dòng nào.

    `last_base_revision` giữ bản ghi **gốc** người dùng cầm, không phải `expected`: C09b
    so đúng con số ấy để nhận ra lượt gửi lại của cùng một thân sau khi đã nhận diff rỗng.
    """
    result = await db.execute(
        update(FloorDocumentRow)
        .where(FloorDocumentRow.floor_pk == request.floor_pk, FloorDocumentRow.revision == expected)
        .values(
            revision=expected + 1,
            document=document,
            scale_mm_per_px=scale.value,
            scale_source=scale.source,
            scale_page_key=scale.page_key,
            scale_history=scale_history_to_json(history),
            last_writer_id=request.actor_id,
            last_body_sha256=body_sha256(request.body),
            last_base_revision=expected if request.merge is not None else request.base_revision,
            updated_at=request.clock.now(),
        )
        .returning(FloorDocumentRow.revision)
    )
    return result.scalar_one_or_none() is not None


async def _claim(db: AsyncSession, request: _Request, *, current: FloorDocument, layer: SpatialLayer) -> None:
    """Bước 12: nhận id mới, trả id vừa bỏ; id nào không nhận được → 422 kèm số id."""
    before, after = entity_ids(current.layer), entity_ids(layer)
    lost = await claim_entity_ids(
        db,
        project_id=request.project_id,
        floor_pk=request.floor_pk,
        removed=before - after,
        added=after - before,
        clock=request.clock,
    )
    if lost:
        raise LAYER_INTEGRITY_BROKEN.error(count=len(lost))


def _touch_marks(old: SpatialLayer, new: SpatialLayer) -> list[FieldChange]:
    """Dấu chạm: thực thể có ở cả hai lớp mà JSON khác nhau, một dòng ở trường đại diện.

    Chỉ dùng khi `diff_layers` rỗng mà hai lớp vẫn khác (đổi `reviewed`, `confidence`…):
    không có dòng nào thì người thứ hai sẽ thấy chẳng ai đổi gì và ghi đè việc duyệt.
    """
    before = {entity.id: entity for entity in old.entities()}
    marks: list[FieldChange] = []
    for entity in new.entities():
        previous = before.get(entity.id)
        if previous is None or previous == entity:
            continue
        entity_type = change_entity_type(entity)
        field = _TOUCH_FIELD[entity_type]
        marks.append(FieldChange(entity.id, entity_type, field, entity.model_dump(mode="json")[field]))
    return marks


def _dimension_values(item: Dimension) -> dict[str, object]:
    """Ba trường theo dõi của kích thước (HOP-DONG-MOI §1.3); `override` vắng thì bỏ."""
    values: dict[str, object] = {"value_mm": item.value_mm, "reference_ids": list(item.reference_ids)}
    if item.override_value_mm is not None:
        values["override_value_mm"] = item.override_value_mm
    return values


def _diff_dimensions(old: Sequence[Dimension], new: Sequence[Dimension]) -> list[FieldChange]:
    """Cùng luật `diff_layers` cho kích thước: mới = mỗi trường một dòng, đổi = trường khác, mất = `__deleted__`."""
    before = {item.id: _dimension_values(item) for item in old}
    changes: list[FieldChange] = []
    for item in new:
        previous = before.get(item.id, {})
        changes += [
            FieldChange(item.id, "dimension", field, value)
            for field, value in _dimension_values(item).items()
            if value != previous.get(field, MISSING)
        ]
        if item.id in before and "override_value_mm" in previous and item.override_value_mm is None:
            changes.append(FieldChange(item.id, "dimension", "override_value_mm", MISSING))
    live = {item.id for item in new}
    return changes + [FieldChange(item.id, "dimension", DELETED, MISSING) for item in old if item.id not in live]


def _dimension_marks(old: Sequence[Dimension], new: Sequence[Dimension]) -> list[FieldChange]:
    """Dấu chạm cho kích thước chỉ đổi `reviewed`/`confidence`: một dòng ở `value_mm`."""
    before = {item.id: item for item in old}
    return [
        FieldChange(item.id, "dimension", _TOUCH_FIELD["dimension"], item.value_mm)
        for item in new
        if item.id in before and before[item.id] != item
    ]


async def _write_log(
    db: AsyncSession,
    request: _Request,
    *,
    revision: int,
    current: FloorDocument,
    after: tuple[SpatialLayer, tuple[Dimension, ...]],
) -> None:
    """Bước 13: nhật ký theo trường vào `floor_change_log`; không có gì đổi thì không câu nào.

    Mỗi khúc `_LOG_CHUNK_ROWS` dòng là **một** câu `INSERT … SELECT FROM unnest(…)`: lô
    `executemany` cũ tốn ~80 µs/dòng, 12 s cho 140.000 dòng của lớp 20.000 tường dưới khoá tầng
    (NO-296). Chia khúc để mỗi câu xa `statement_timeout`; `id` vẫn tăng theo thứ tự `changes`.
    """
    old, (new, dimensions) = current.layer, after
    changes = diff_layers(old, new)
    if not changes and has_untracked_changes(old, new):
        changes = _touch_marks(old, new)
    dimension_changes = _diff_dimensions(current.dimensions, dimensions)
    changes += dimension_changes or _dimension_marks(current.dimensions, dimensions)
    now = request.clock.now()
    for start in range(0, len(changes), _LOG_CHUNK_ROWS):
        await db.execute(_log_insert(request, revision, now, changes[start : start + _LOG_CHUNK_ROWS]))


def _log_insert(request: _Request, revision: int, now: datetime, changes: Sequence[FieldChange]) -> Insert:
    """Một câu chèn một khúc nhật ký: bốn mảng song song, `WITH ORDINALITY` giữ thứ tự `id` identity.

    `value` đi dạng chuỗi JSON rồi `::jsonb` (jsonb chuẩn hoá nên bằng hệt đường ORM cũ); `MISSING`
    là phần tử `NULL` → SQL NULL và `removed = true`, đúng CHECK `removed_matches_value`.
    """
    rows = (
        func.unnest(
            literal([change.entity_type for change in changes], ARRAY(Text)),
            literal([change.entity_id for change in changes], ARRAY(Text)),
            literal([change.field for change in changes], ARRAY(Text)),
            literal([None if change.value is MISSING else json.dumps(change.value) for change in changes], ARRAY(Text)),
        )
        .table_valued("entity_type", "entity_id", "field", "value", with_ordinality="position")
        .render_derived()
    )
    at = literal(now, DateTime(timezone=True))
    source = select(
        literal(request.floor_pk, BigInteger),
        literal(revision, BigInteger),
        rows.c.entity_type,
        rows.c.entity_id,
        rows.c.field,
        cast(rows.c.value, JSONB),
        rows.c.value.is_(None),
        at,
        literal(request.actor_id, Text),
        literal(request.actor_name, Text),
        at,
        at,
    ).order_by(rows.c.position)
    return insert(FloorChangeLogRow).from_select(_LOG_COLUMNS, source)
