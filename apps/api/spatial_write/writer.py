"""Lõi ghi lớp không gian một tầng, có kiểm version (B3-03 [2], [6]).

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
import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from typing import Final, Literal, Protocol

from sqlalchemy import BigInteger, DateTime, Insert, Text, cast, func, insert, literal, select, update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.drawings.drawings import current_drawing
from apps.api.projects.summaries import set_layer_counts, touch_project
from apps.api.spatial_read.assemble import scale_status
from apps.api.spatial_read.codec import document_to_json, entity_ids, suggestion_keys
from apps.api.spatial_read.counts import layer_counts
from apps.api.spatial_read.documents import FloorDocument, ScaleSource, ensure_document, load_document
from apps.api.spatial_read.entity_ids import claim_entity_ids
from apps.api.spatial_read.readiness import latest_run_facts, scale_snapshot_of
from apps.api.spatial_write.changes import remote_changes_since
from apps.api.spatial_write.errors import (
    LAYER_INTEGRITY_BROKEN,
    LAYER_LEVEL_MISMATCH,
    REVIEW_BY_AI_FORBIDDEN,
    SUGGESTION_CAP,
    SUGGESTION_OVERRIDE_INVALID,
    SUGGESTION_UNKNOWN,
)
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
from packages.domain.suggestions import (
    Ruleset,
    Suggestion,
    SuggestionCapError,
    SuggestionsMeta,
    apply_state,
    check_override,
    flag_collisions,
    load_ruleset,
    reconcile,
)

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

    `suggestion_state`: trạng thái **thưa** của lớp đề xuất M2 (`[{id, state, override?}]`, cả tầng); `None` = giữ.
    `suggestions_enabled`: bật/tắt lớp đề xuất của tầng (§8 quyết định 1); `None` = giữ.
    """

    layer: SpatialLayer | None
    scale_mm_per_px: Decimal | None
    dimensions: tuple[Dimension, ...] | None = None
    axes: tuple[Axis, ...] | None = None
    origin: Point | None = None
    scale_evidence: ScaleEvidence | None = None
    suggestion_state: tuple[Mapping[str, object], ...] | None = None
    suggestions_enabled: bool | None = None


@dataclass(frozen=True)
class WriteResult:
    """Kết quả một lượt ghi; `applied=False` là không có gì đổi (C09b, bước 10) — vẫn là 200."""

    revision: int
    layer: SpatialLayer
    applied: bool
    suggestions: tuple[Suggestion, ...] = ()
    suggestions_meta: SuggestionsMeta | None = None
    suggestions_enabled: bool = False


@dataclass(frozen=True)
class _Suggestions:
    """Lớp đề xuất sắp ghi (M2): danh sách sắp theo id, meta của lượt `reconcile` gần nhất, cờ bật."""

    items: tuple[Suggestion, ...]
    meta: SuggestionsMeta | None
    enabled: bool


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
    check_spans: bool
    project_id: str
    level_id: str


@dataclass(frozen=True)
class _Scale:
    """Tỉ lệ đích của lượt ghi; `factor` khác `None` nghĩa là tỉ lệ đổi và lớp phải tính lại.

    `include_reviewed`: tỉ lệ cũ chỉ là đoán (`scale_status` = `unresolved`, hay số máy người chỉ chấp nhận),
    nên co giãn cả mục đã duyệt — người dùng duyệt hình dạng theo pixel, không duyệt số mm của tỉ lệ tạm (H4).
    `accepted`: ảnh chụp căn cứ máy khi tỉ lệ `human` này là chấp nhận số máy (K4); `None` = đo thật / không phải người.
    """

    value: Decimal | None
    source: ScaleSource
    page_key: str | None
    factor: tuple[float, float] | None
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
    payload: dict[str, object] = {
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
    # Hai khoá M2 cũng chỉ vào vân tay khi có mặt; dòng gửi lại khác thứ tự khoá vẫn cùng vân tay (`sort_keys`).
    if body.suggestion_state is not None:
        payload["suggestionState"] = [dict(row) for row in body.suggestion_state]
    if body.suggestions_enabled is not None:
        payload["suggestionsEnabled"] = body.suggestions_enabled
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(canonical.encode()).hexdigest()


async def actor_name(db: AsyncSession, user_id: str) -> str:
    """Tên người ghi đọc **trong cùng giao dịch** với lượt ghi (`actor_name` của `write_layer`).

    Nhật ký lưu tên **lúc ghi** (`changed_by_name`), nên đọc nó ở đây chứ không lấy từ token:
    token chỉ mang `sub` (K05, W18), và một lần đổi tên sau đó không được sửa dòng cũ.
    """
    return (await db.execute(select(User.name).where(User.id == user_id))).scalar_one()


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
    check_spans: bool = False,
) -> WriteResult:
    """Ghi lớp (và/hoặc tỉ lệ) của một tầng trong giao dịch của người gọi; **không** `commit`.

    `may_approve`: người ghi có `qc.approve` (NFR-02). Thiếu mà lượt ghi làm một thực thể hay
    kích thước **mới** mang `reviewed=True` (tức là duyệt) → `FORBIDDEN`. Mặc định `False` (đóng):
    pipeline không bao giờ duyệt, route của người truyền `can(role, "qc.approve")`.

    `check_spans`: kiểm H4 ô mở trong tường chủ (`_check_opening_spans`) — chỉ lượt sửa của người (route N16).
    Khôi phục phiên bản ghi lại đúng tài liệu đã lưu, kể cả ô mở cũ đã vượt; pipeline đi `merge`, không qua đây.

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
        check_spans=check_spans,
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
    if request.check_spans and request.body.layer is not None:
        _check_opening_spans(request.body.layer, current.layer)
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
    suggestions = _next_suggestions(request, current, nxt.layer)
    keys = suggestion_keys(suggestions.items, suggestions.meta, enabled=suggestions.enabled)
    document = document_to_json(nxt.layer, axes, dimensions, origin, scale.accepted, keys)
    if _unchanged(current, document, scale):
        return _unapplied(current)
    return await _commit(
        db,
        request,
        current,
        expected=settled,
        nxt=nxt,
        document=document,
        scale=scale,
        dimensions=dimensions,
        suggestions=suggestions,
    )


def _unapplied(current: FloorDocument) -> WriteResult:
    """Kết quả của lượt không ghi gì (C09b, bước 10): đúng tài liệu đang lưu, kể cả lớp đề xuất."""
    return WriteResult(
        current.revision,
        current.layer,
        applied=False,
        suggestions=current.suggestions,
        suggestions_meta=current.suggestions_meta,
        suggestions_enabled=current.suggestions_enabled,
    )


def _next_suggestions(request: _Request, current: FloorDocument, layer: SpatialLayer) -> _Suggestions:
    """Bước 9b (M2, HOP-DONG-DU-LIEU-LOP-DE-XUAT §4): lớp đề xuất đi cùng revision của lượt ghi này.

    `suggestionState` (nếu gửi) áp **trước** `reconcile`, để trạng thái người dùng vừa đặt sống qua lượt sinh lại.
    `reconcile` chỉ chạy khi lớp bật **và** `layer` đổi (người sửa, `merge` của pipeline, đổi tỉ lệ) hoặc lớp vừa
    được bật; còn lại giữ nguyên danh sách, nên gửi lại cùng thân hay chỉ đổi trạng thái không sinh lại gì, và bộ
    luật mới chỉ áp ở lượt đổi `layer` đầu tiên sau deploy (§8 quyết định 4). Tắt lớp giữ nguyên các bản đã lưu.
    Lượt chỉ bật lại bản ghi thì không sinh lại, nên bản vừa bật mà va món luật đặt lúc nó tắt bị `flag_collisions`
    đánh `stale` có lý do (review F6), không dựng chồng.
    """
    body = request.body
    ruleset = load_ruleset()
    items = current.suggestions
    if body.suggestion_state is not None:
        items = _applied_state(items, body.suggestion_state, ruleset)
    enabled = current.suggestions_enabled if body.suggestions_enabled is None else body.suggestions_enabled
    switched_on = enabled and not current.suggestions_enabled
    if not enabled or (layer == current.layer and not switched_on):
        was_on = {item.id for item in current.suggestions if item.is_effective()}
        first = frozenset(item.id for item in items if item.is_effective() and item.id not in was_on)
        if enabled and first:
            flagged, notes = flag_collisions(items, layer, current.revision + 1, first)
            items = tuple(flagged)
            if notes:
                hosts = {note.host: note.reason_vi for note in notes}
                _log.warning("suggestions_switched_on_collide", extra={"floor_pk": request.floor_pk, "notes": hosts})
        return _Suggestions(items, current.suggestions_meta, enabled)
    # Món mang `origin.suggestionId` → đề xuất ấy `adopted`, `adoptedAs` = id món (§3 bước 6).
    adopted = {item.origin.suggestion_id: item.id for item in layer.furniture if item.origin is not None}
    try:
        result = reconcile(
            items,
            layer,
            ruleset,
            None,
            revision=current.revision + 1,
            adopted=adopted,
            prev_meta=current.suggestions_meta,
        )
    except SuggestionCapError as error:
        raise SUGGESTION_CAP.error(count=error.count) from error
    previous = current.suggestions_meta
    if previous is not None and previous.ruleset_sha != result.meta.ruleset_sha:
        # §8 quyết định 4: bộ luật mới áp ở lượt đổi `layer` này; một dòng đủ để tra tầng nào đổi bộ luật lúc nào.
        _log.info(
            "suggestions_ruleset_changed",
            extra={
                "floor_pk": request.floor_pk,
                "ruleset_from": previous.ruleset_sha,
                "ruleset_to": result.meta.ruleset_sha,
                "notes": [note.reason_vi for note in result.notes if note.status == "log"],
            },
        )
    return _Suggestions(tuple(result.suggestions), result.meta, enabled)


def _applied_state(
    items: Sequence[Suggestion], rows: Sequence[Mapping[str, object]], ruleset: Ruleset
) -> tuple[Suggestion, ...]:
    """`suggestionState` đã kiểm rồi áp bằng `apply_state`; `field` của lỗi trỏ dòng lỗi đầu tiên.

    Id trùng → `VALIDATION`, id lạ → `SUGGESTION_UNKNOWN`, khoá `override` ngoài `overridable` của luật →
    `SUGGESTION_OVERRIDE_INVALID`, giá trị sai lược đồ `kind` (âm, sai kiểu, quá trần — `check_override`) cũng vậy.
    Kiểm ở đây chứ không bắt `UnknownSuggestionError` của `apply_state`: lỗi ấy gộp hai trường hợp FE xử lý khác nhau
    (id lạ là danh sách cũ, phải tải lại; khoá sai là lỗi của form "Điều chỉnh").
    """
    by_id = {item.id: item for item in items}
    seen: set[object] = set()
    for index, row in enumerate(rows):
        sid = row["id"]
        if sid in seen:
            raise VALIDATION.error(field=f"body.suggestionState.{index}.id")
        seen.add(sid)
        item = by_id.get(str(sid))
        if item is None:
            raise SUGGESTION_UNKNOWN.error(field=f"body.suggestionState.{index}.id")
        spec = ruleset.rules.get(item.rule)
        allowed = () if spec is None else spec.overridable
        override = row.get("override")
        if isinstance(override, Mapping) and not _override_ok(item, override, allowed):
            raise SUGGESTION_OVERRIDE_INVALID.error(field=f"body.suggestionState.{index}.override")
    return tuple(apply_state(items, rows, ruleset))


def _override_ok(item: Suggestion, override: Mapping[str, object], allowed: Sequence[str]) -> bool:
    """Khoá trong `overridable` của luật và giá trị hợp lược đồ `kind` của bản ghi (`check_override`)."""
    if any(key not in allowed for key in override):
        return False
    try:
        check_override(item.kind, item.params, override)
    except ValueError:
        return False
    return True


def _check_opening_spans(sent: SpatialLayer, stored: SpatialLayer) -> None:
    """H4 (HOP-DONG-M1 §7): ô mở phải nằm trong tường chủ — `0 ≤ offsetMm` và `offsetMm + widthMm ≤ dài + 1 mm`.

    Chỉ kiểm ô mở **bị chạm** trong lượt ghi: mới, đổi `wallId`/`offsetMm`/`widthMm` so với bản đã lưu, hoặc
    tường chủ đổi `centreline`. Ô mở cũ đã vượt mà không ai chạm vẫn ghi được — dữ liệu cũ không làm kẹt autosave
    (bộ biên dịch xuất xử lý nó theo §1, không kẹp). Đổi trường khác (`swing`, …) không tính là chạm vì không đổi
    phép đo này. So ở tỉ lệ của thân (trước co giãn), cùng hệ với `stored`.

    Tường cong (`curveOffsetMm ≠ 0`) bỏ qua phép kiểm: chưa rõ Pascal đo `offsetMm` theo cung hay theo dây, dùng dây
    cung sẽ chặn nhầm ô mở hợp lệ gần đầu tường; bộ biên dịch cũng bỏ qua ô mở trên tường cong (§1). Tường chủ luôn
    có trong `sent`: `_check_candidate` đã chặn ô mở mất tường (toàn vẹn `critical`).
    """
    walls = {wall.id: wall for wall in sent.walls}
    stored_lines = {wall.id: wall.centreline for wall in stored.walls}
    stored_spans = {item.id: (item.wall_id, item.offset_mm, item.width_mm) for item in stored.openings}
    for index, opening in enumerate(sent.openings):
        host = walls[opening.wall_id]
        touched = (
            stored_spans.get(opening.id) != (opening.wall_id, opening.offset_mm, opening.width_mm)
            or stored_lines.get(host.id) != host.centreline
        )
        if host.curve_offset_mm != 0 or not touched:
            continue
        start, end = host.centreline.start, host.centreline.end
        length = math.hypot(end.x - start.x, end.y - start.y)
        if opening.offset_mm < 0 or opening.offset_mm + opening.width_mm > length + 1:
            raise VALIDATION.error(field=f"body.layer.openings.{index}.offsetMm")


type _Reviewable = Wall | Opening | Room | Furniture | Roof | Dimension | Axis
"""Mục mang dấu duyệt và `id` trong một tài liệu tầng."""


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
        return _unapplied(current)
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
    """Bước 6: tỉ lệ, nguồn và trang sau lượt ghi; `factor` khác `None` thì lớp phải tính lại.

    Luật theo trang: một lượt `merge` mang tỉ lệ của **trang khác** thì tỉ lệ đang có không nói gì về trang ấy, nên
    hạng của nó tính là `none`. Mục giữ lại chưa duyệt phải cùng hệ với mục AI mới, không thì lớp trộn chồng lên nhau
    (BENCH3D-27): chúng quy về tỉ lệ mới, còn mục đã duyệt giữ nguyên mm (K21, HOP-DONG-MOI §4). Tỉ lệ mới chỉ là
    `project_default` thì không phải số đo: nền giữ nguyên, FE đã báo đỏ theo `scaleStatus`. Cùng tệp thì
    `upsert_drawing` đã chuyển khoá nên không vào nhánh này.

    Cờ chấp nhận số máy (K4) đi theo **lần đặt** tỉ lệ: không đặt (thiếu tỉ lệ, bị hạng chặn) → giữ ảnh chụp cũ;
    đặt → ảnh chụp mới khi người gửi `machineAccepted`, còn lại xoá (đo thật, pipeline, `project_default`).
    """
    other_page = _merge_on_other_page(request, current)
    rank = 0 if other_page else _RANK[current.scale_source]
    target = request.body.scale_mm_per_px
    provisional = not other_page and (
        scale_status(current.scale_source) == "unresolved" or current.scale_accepted is not None
    )
    if target is None or _RANK[request.scale_source] < rank:
        return _Scale(
            current.scale_mm_per_px,
            current.scale_source,
            current.scale_page_key,
            factor=None,
            include_reviewed=provisional,
            accepted=current.scale_accepted,
        )
    previous = current.scale_mm_per_px
    unmeasured = other_page and request.scale_source == "project_default"
    # ponytail: giữ pixel, đúng khi hai tệp cùng độ phân giải. Tệp khác độ phân giải thì mm mục chưa duyệt lệch theo;
    # hoàn tác bằng phiên bản "trước khi ghi kết quả AI". Thêm phép đặt khớp hai trang nếu người dùng hay gặp ca này.
    factor = None if unmeasured or previous is None or previous == target else (float(previous), float(target))
    page_key = await _page_of(db, request, current)
    accepted = await _acceptance(db, request, current)
    return _Scale(
        target, request.scale_source, page_key, factor=factor, include_reviewed=provisional, accepted=accepted
    )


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


def _rescaled_layer(layer: SpatialLayer, factor: tuple[float, float], *, include_reviewed: bool) -> SpatialLayer:
    """`rescale_unreviewed` với lỗi đổi sang 422 của #35 (người dùng sửa bằng cách gửi tỉ lệ khác)."""
    try:
        return rescale_unreviewed(layer, *factor, include_reviewed=include_reviewed)
    except RescaleError as error:
        raise VALIDATION.error(field="body.scaleMillimetresPerPixel") from error


def _rescaled_dimensions(
    dimensions: Sequence[Dimension], factor: tuple[float, float], *, include_reviewed: bool
) -> tuple[Dimension, ...]:
    """`rescale_dimensions` với cùng cách đổi lỗi như `_rescaled_layer`."""
    try:
        return rescale_dimensions(dimensions, *factor, include_reviewed=include_reviewed)
    except RescaleError as error:
        raise VALIDATION.error(field="body.scaleMillimetresPerPixel") from error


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
    base = (
        current.layer
        if scale.factor is None
        else _rescaled_layer(current.layer, scale.factor, include_reviewed=scale.include_reviewed)
    )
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
        if scale.factor is not None:
            sent = _rescaled_layer(sent, scale.factor, include_reviewed=scale.include_reviewed)
        return _Next(_with_areas(sent), {})
    return _Next(_with_areas(base), {})


def _next_dimensions(request: _Request, current: FloorDocument, scale: _Scale, nxt: _Next) -> tuple[Dimension, ...]:
    """Bước 9: danh sách kích thước mới (khác `current.dimensions` thì bước 13 ghi nhật ký theo id).

    Đường `merge` trộn danh sách AI gửi vào nền thay vì thay cả danh sách (H3):
    `merge_dimensions` giữ mục người đã chạm và tự ánh xạ `referenceIds` qua `id_map`.
    Đường người ghi lấy nguyên danh sách gửi, đã đánh `edited` trước khi co giãn (H1 §2.3).
    """
    base = (
        current.dimensions
        if scale.factor is None
        else _rescaled_dimensions(current.dimensions, scale.factor, include_reviewed=scale.include_reviewed)
    )
    sent = request.body.dimensions
    if sent is None:
        dimensions = base
    elif request.merge is not None:
        ai = _sent_dimensions(sent, request.body.scale_mm_per_px, scale)
        dimensions = merge_dimensions(base, ai, nxt.id_map)
    else:
        if request.actor_id != SYSTEM_PIPELINE:
            sent = mark_edited_dimensions(current.dimensions, sent)
        dimensions = _sent_dimensions(sent, request.body.scale_mm_per_px, scale)
    return _drop_missing_refs(dimensions, entity_ids(nxt.layer))


def _sent_dimensions(
    dimensions: tuple[Dimension, ...], sent_scale: Decimal | None, scale: _Scale
) -> tuple[Dimension, ...]:
    """Kích thước người gọi gửi, đưa từ hệ tỉ lệ của thân về hệ tỉ lệ đích."""
    target = scale.value
    if sent_scale is None or target is None or sent_scale == target:
        return dimensions
    factor = (float(sent_scale), float(target))
    return _rescaled_dimensions(dimensions, factor, include_reviewed=scale.include_reviewed)


def _drop_missing_refs(dimensions: tuple[Dimension, ...], live: frozenset[str]) -> tuple[Dimension, ...]:
    """Gỡ khỏi `referenceIds` mọi id không còn trong lớp."""
    return tuple(
        item
        if all(ref in live for ref in item.reference_ids)
        else item.model_copy(update={"reference_ids": tuple(ref for ref in item.reference_ids if ref in live)})
        for item in dimensions
    )


def _unchanged(current: FloorDocument, document: Mapping[str, object], scale: _Scale) -> bool:
    """Bước 10: jsonb (kể cả cờ chấp nhận K4), tỉ lệ, nguồn và trang đều như cũ → không `UPDATE`, nhật ký, đếm.

    Tài liệu hiện tại dựng lại với cờ lớp đề xuất **đã suy** (`suggestions_enabled`): tầng mới (revision 0) chưa
    lưu khoá `suggestionsEnabled`, và lượt ghi không đổi gì không được tăng revision chỉ để ghi khoá ấy.
    """
    stored = suggestion_keys(current.suggestions, current.suggestions_meta, enabled=current.suggestions_enabled)
    return (
        document
        == document_to_json(
            current.layer, current.axes, current.dimensions, current.origin, current.scale_accepted, stored
        )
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
    dimensions: tuple[Dimension, ...],
    suggestions: _Suggestions,
) -> WriteResult | None:
    """Bước 11-15 trong một SAVEPOINT; `None` = `UPDATE` ăn 0 dòng, lượt này thua đua."""
    async with db.begin_nested() as savepoint:
        if not await _bump(db, request, expected=expected, document=document, scale=scale):
            await savepoint.rollback()
            return None
        await _claim(db, request, current=current, layer=nxt.layer)
        await _write_log(
            db, request, revision=expected + 1, current=current, after=(nxt.layer, dimensions, suggestions.items)
        )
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
    return WriteResult(
        expected + 1,
        nxt.layer,
        applied=True,
        suggestions=suggestions.items,
        suggestions_meta=suggestions.meta,
        suggestions_enabled=suggestions.enabled,
    )


async def _bump(
    db: AsyncSession, request: _Request, *, expected: int, document: Mapping[str, object], scale: _Scale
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


def _diff_suggestion_state(old: Sequence[Suggestion], new: Sequence[Suggestion]) -> list[FieldChange]:
    """Trường người dùng sở hữu của đề xuất đã đổi: `state` (giá trị mới), `override` (mới, hay `MISSING` khi gỡ).

    So với mặc định `active` không điều chỉnh, nên sinh mới hay dọn bản không dữ liệu người dùng không ra dòng nào;
    `reconcile` ép `adopted` → `disabled` thì có (người kia cần thấy). `params` sinh lại không ghi.
    """
    before = {item.id: (item.state, item.override) for item in old}
    changes: list[FieldChange] = []
    for item in new:
        state, override = before.get(item.id, ("active", None))
        if item.state != state:
            changes.append(FieldChange(item.id, "suggestion", "state", item.state))
        if item.override != override:
            changes.append(FieldChange(item.id, "suggestion", "override", item.override or MISSING))
    return changes


async def _write_log(
    db: AsyncSession,
    request: _Request,
    *,
    revision: int,
    current: FloorDocument,
    after: tuple[SpatialLayer, tuple[Dimension, ...], tuple[Suggestion, ...]],
) -> None:
    """Bước 13: nhật ký theo trường vào `floor_change_log`; không có gì đổi thì không câu nào.

    Đổi `state`/`override` của đề xuất M2 cũng vào nhật ký (loại `suggestion`): lượt ghi cầm bản cũ nhận 409 thay vì
    lặng lẽ đè lựa chọn của người kia (HOP-DONG-DU-LIEU-LOP-DE-XUAT §4).

    Mỗi khúc `_LOG_CHUNK_ROWS` dòng là **một** câu `INSERT … SELECT FROM unnest(…)`: lô
    `executemany` cũ tốn ~80 µs/dòng, 12 s cho 140.000 dòng của lớp 20.000 tường dưới khoá tầng
    (NO-296). Chia khúc để mỗi câu xa `statement_timeout`; `id` vẫn tăng theo thứ tự `changes`.
    """
    old, (new, dimensions, suggestions) = current.layer, after
    changes = diff_layers(old, new)
    if not changes and has_untracked_changes(old, new):
        changes = _touch_marks(old, new)
    dimension_changes = _diff_dimensions(current.dimensions, dimensions)
    changes += dimension_changes or _dimension_marks(current.dimensions, dimensions)
    changes += _diff_suggestion_state(current.suggestions, suggestions)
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
