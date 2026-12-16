"""`readiness` của N16: tầng "chạy xong" khác tầng "dùng được" (FIX-P0-10, thiết kế H5 §2.2).

Tính **lúc đọc**, không lưu: luật nằm một chỗ ở `readiness_of` (hàm thuần), dữ kiện của lượt
lấy bằng **một** truy vấn ở `latest_run_facts`. Lý do cấp lượt (`criticalIssues`, `geometrySuspect`,
`fallback*Model`) tắt bằng chính `level_reviewed` của `Level.reviewed` (xét trên lớp bỏ mái, NO-606) — không thêm
định nghĩa "đã kiểm" thứ hai. Cờ ấy suy lúc đọc, không lưu (L2-N03): lượt mới thêm mục AI chưa duyệt làm tầng hết
"đã duyệt";
thay bản vẽ khác thì tỉ lệ `human` gắn trang cũ hết hiệu lực ngay và lượt trộn bỏ dấu duyệt mọi mục — phải duyệt lại
toàn tầng; chạy lại cùng trang mà không thêm mục nào thì vẫn tắt (`test_readiness_after_review.py`).
`scaleUnresolved` chỉ tắt khi tỉ lệ thật sự là `human` (đã chấm hạng theo trang, cùng nguồn với `scaleStatus`)
và là số đo thật — tỉ lệ `human` chấp nhận số máy (ML-ACC-R10 K4) giữ độ tin của ảnh chụp căn cứ lúc chấp nhận
(`scale_snapshot_of`), thêm mã `userAccepted`.

Module này nhập được trong ngữ cảnh worker: không `fastapi`, không `starlette`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, cast, get_args

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.spatial_read.assemble import level_reviewed
from apps.api.spatial_read.documents import ScaleSource
from apps.api.spatial_read.wire import NoticeOut, ReadinessOut, ReadinessReason, ScaleBasis, ScaleState
from packages.db.models.drawings import PipelineRunRow
from packages.db.models.pipeline_orchestrate import PipelineRunModelsRow
from packages.domain.spatial import ScaleAcceptance, SpatialLayer
from packages.ml_contracts.families import ModelFamily
from packages.ml_contracts.labels import OPENING_BLIND_PINNED
from packages.ml_contracts.payloads import ModelRef

_FALLBACK_REASONS: Final[tuple[tuple[ModelFamily, ReadinessReason], ...]] = (
    ("wallSegmentation", "fallbackWallModel"),
    ("openingAndFurnitureDetection", "fallbackObjectModel"),
    ("dimensionReading", "fallbackTextModel"),
)
"""Họ model → lý do khi họ ấy chạy bằng ref cổ điển; thứ tự này là thứ tự trên dây."""

GEOMETRY_CHECK_ORDER: Final = (
    "OPEN_ENVELOPE",
    "WALL_FRAGMENTS",
    "MULTIPLE_PLANS",
    "ROOMS_WITHOUT_DOOR",
    "ROOM_USAGE_UNKNOWN",
    "ROTATED_PLAN",
    "AREA_TEXT_MISMATCH",
    "PAGE_RASTER_UNAVAILABLE",
    "OPENING_SIZE_IMPLAUSIBLE",
    "ROOM_AREA_TEXT_MISMATCH",
    "NOT_A_FLOOR_PLAN_LIKELY",
)
"""Thứ tự `readiness.checks` trên dây (BENCH3D-09); mã lạ đứng sau, giữ thứ tự của lượt."""

_MEASURED_BASES: Final = frozenset({"chain", "paired"})
"""Tỉ lệ đo từ nhiều số đo đồng thuận trên bản vẽ (chuỗi kích thước, cặp chữ-tường): không có nghi vấn thì không
báo `scaleUnresolved`. `note` (một chữ OCR `TL 1:N` chia khổ giấy, in co trang là lệch x2), `door`/`wallThickness`
/`default` (ước lượng) vẫn báo."""

_ESTIMATED_BASES: Final = frozenset({"note", "door", "wallThickness"})
"""Gốc ước lượng (cửa 745 mm, bề dày tường 150 mm, một chữ `TL 1:N`): tối đa `estimated`, không bao giờ `determined`."""

_PIPELINE_BASES: Final = frozenset(get_args(ScaleBasis)) - {"human"}

SECTION_ONLY_KEY: Final = "sectionOnly"
"""Khoá của `quality_summary` do lượt mặt cắt chỉ đọc chữ ghi (K-32c, `pipeline_orchestrate.section`): tầng đó không
có tường để kiểm nên `readiness` là `ready`, không chặn dự án bằng kiểm tường, tỉ lệ hay model dự phòng."""


@dataclass(frozen=True, slots=True)
class RunFacts:
    """Dữ kiện của lượt `completed` mới nhất: `pinned` thô (JSONB) và tóm tắt quality (có thể `None`)."""

    pinned: Mapping[str, object]
    quality_summary: Mapping[str, object] | None


def _is_fallback(family: ModelFamily, value: object) -> bool:
    """Họ chạy bằng model dự phòng: ref cổ điển (`pinned_name`, `weights_key` đều trống), hoặc họ dò ô mở/đồ đạc
    ghim detector COCO gốc (`OPENING_BLIND_PINNED`, không có lớp cửa/cửa sổ). Đọc qua `ModelRef` như `load_pins`."""
    ref = ModelRef.model_validate(value)
    return ref.is_classic or (family == "openingAndFurnitureDetection" and ref.pinned_name in OPENING_BLIND_PINNED)


def _pipeline_basis(value: object) -> ScaleBasis | None:
    """Một gốc của pipeline (`chain`…`default`); mọi giá trị khác (`human`, gốc lạ, không phải chuỗi) → `None`."""
    return cast("ScaleBasis", value) if value in _PIPELINE_BASES else None


def _checks_of(summary: Mapping[str, object]) -> tuple[str, ...] | None:
    """`quality_summary.scaleChecks` thành bộ mã; vắng/`null` = `()`, hỏng dạng (không phải list chuỗi) = `None`."""
    raw = summary.get("scaleChecks")
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(c, str) for c in raw):
        return None
    return tuple(raw)


def scale_snapshot_of(stored: ScaleSource, summary: Mapping[str, object] | None) -> ScaleAcceptance:
    """Ảnh chụp căn cứ của máy khi người dùng chấp nhận số máy (ML-ACC-R10 K4), lấy **lúc ghi**.

    Tỉ lệ đang là `project_default` → gốc `default`; còn lại = gốc + `scaleChecks` của tóm tắt lượt mới nhất.
    Chưa có lượt, gốc lạ hay `scaleChecks` hỏng dạng → `basis=None` (đọc ra `unresolved`/`basisUnknown`, như #70).
    """
    if stored == "project_default":
        return ScaleAcceptance(basis="default")
    basis = None if summary is None else _pipeline_basis(summary.get("scaleBasis"))
    checks = None if summary is None else _checks_of(summary)
    if basis is None or checks is None:
        return ScaleAcceptance(basis=None)
    return ScaleAcceptance(basis=basis, checks=checks)


def scale_basis_of(
    run: RunFacts | None, stored: ScaleSource, effective: ScaleSource, accepted: ScaleAcceptance | None = None
) -> ScaleBasis | None:
    """Gốc tỉ lệ cho `scaleBasis`: `human` khi tỉ lệ người đo còn hiệu lực; tỉ lệ pipeline → gốc lượt mới nhất ghi.

    Tỉ lệ `human` chấp nhận số máy → gốc của ảnh chụp lúc chấp nhận (`None` thì vắng). Tỉ lệ người đặt bị hạ hạng
    (trang đổi, `stored` vẫn `human`) không phải do lượt nào đo → vắng.
    """
    if effective == "human":
        return "human" if accepted is None else _pipeline_basis(accepted.basis)
    if stored not in ("pipeline", "project_default") or run is None or run.quality_summary is None:
        return None
    return _pipeline_basis(run.quality_summary.get("scaleBasis"))


def scale_state_of(
    effective: ScaleSource,
    stored: ScaleSource,
    basis: ScaleBasis | None,
    summary: Mapping[str, object] | None,
    accepted: ScaleAcceptance | None = None,
) -> tuple[ScaleState | None, tuple[str, ...]]:
    """Độ tin của tỉ lệ (ML-ACC-R9): một luật cho `scaleState`/`scaleReasons` và cho `scaleUnresolved` của readiness.

    `None` khi tầng chưa có tỉ lệ. Lý do = gốc, rồi tên khoá `quality_summary.scaleChecks` theo thứ tự lượt ghi.
    `scaleChecks` hỏng dạng (không phải danh sách chuỗi: chuỗi, số, dict, list lẫn phần tử khác chuỗi) → `unresolved`
    với `basisUnknown`, không bao giờ `determined`/`estimated` (ML-ACC-R10); vắng khoá, `null`, `[]` = hợp lệ.
    Tỉ lệ `human` chấp nhận số máy (`accepted`, K4) → đúng độ tin của máy theo ảnh chụp lúc chấp nhận, thêm
    `userAccepted`; không bao giờ `userCalibrated`, không đọc lượt chạy sau đó (`summary` bỏ qua).
    """
    if effective == "human":
        if accepted is None:
            return "userCalibrated", ()
        machine = {"scaleChecks": list(accepted.checks)}
        state, reasons = scale_state_of("pipeline", "pipeline", _pipeline_basis(accepted.basis), machine)
        return state, (*reasons, "userAccepted")
    if effective == "none":
        return None, ()
    if effective == "project_default" or basis == "default":
        return "unresolved", ("projectDefault",)
    if stored == "human":
        return "unresolved", ("pageChanged",)
    if basis is None or basis == "human" or summary is None:
        return "unresolved", ("basisUnknown",)
    checks = _checks_of(summary)
    if checks is None:
        return "unresolved", ("basisUnknown",)
    reasons = (basis, *checks)
    if basis in _MEASURED_BASES:
        return ("unresolved" if checks else "determined"), reasons
    if basis in _ESTIMATED_BASES and "sourceConflict" not in checks:
        return "estimated", reasons
    return "unresolved", reasons


def _critical_checks(summary: Mapping[str, object]) -> tuple[str, ...] | None:
    """Mã kiểm hình học critical của tóm tắt, theo `GEOMETRY_CHECK_ORDER`.

    Vắng khoá / `null` → `()` (lượt trước BENCH3D-09, không có nghi vấn nào để báo).
    Hỏng dạng (không phải danh sách chuỗi: chuỗi, số, dict, list lẫn phần tử khác chuỗi) → `None`:
    lượt CÓ ghi nghi vấn nhưng ta không đọc được mã nào. Cùng luật với `scaleChecks` (ML-ACC-R10 #70) —
    không đọc được thì coi như còn nghi vấn, không im lặng trả "ready".
    """
    codes = summary.get("criticalChecks")
    if codes is None:
        return ()
    if not isinstance(codes, list) or not all(isinstance(code, str) for code in codes):
        return None
    known = [code for code in GEOMETRY_CHECK_ORDER if code in codes]
    return (*known, *(code for code in codes if code not in GEOMETRY_CHECK_ORDER))


def _ordered(codes: Sequence[str]) -> list[str]:
    """Mã theo `GEOMETRY_CHECK_ORDER`, mã lạ đứng sau giữ thứ tự gốc."""
    known = [code for code in GEOMETRY_CHECK_ORDER if code in codes]
    return [*known, *(code for code in codes if code not in GEOMETRY_CHECK_ORDER)]


def notices_of(summary: Mapping[str, object], layer: SpatialLayer) -> tuple[NoticeOut, ...]:
    """Nhắc mức nhẹ (`quality_summary.noticeChecks`, NO-488): `[{code, entityIds}]` của kiểm `critical:false`.

    Đọc khoan dung: khoá vắng/`null`/không phải danh sách → `()`; mục hỏng dạng (không phải dict, `code` không phải
    chuỗi không rỗng, `entityIds` không phải danh sách chuỗi) bị bỏ im, không sinh `geometrySuspect`. Id lọc theo
    lớp hiện tại (cửa, phòng, tường, đồ đạc còn tồn tại); mục từng có id mà hết id (đối tượng đã xoá) bị bỏ, mục không
    gắn đối tượng nào (`entityIds` rỗng từ đầu) giữ. Mã trùng: lấy mục đầu. Thứ tự theo `GEOMETRY_CHECK_ORDER`.

    Giới hạn (NO-489): nhãn K-16 tính theo toạ độ lúc dựng; lọc theo id chỉ loại phòng đã xoá, chưa nhận ra phòng bị
    sửa hình hay lượt chạy lại/đổi tỉ lệ làm lệch phòng — chấp nhận.
    """
    raw = summary.get("noticeChecks")
    if not isinstance(raw, list):
        return ()
    alive = {item.id for items in (layer.walls, layer.openings, layer.furniture, layer.rooms) for item in items}
    found: dict[str, tuple[str, ...]] = {}
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        code, ids = item.get("code"), item.get("entityIds")
        if not isinstance(code, str) or not code or code in found:
            continue
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            continue
        kept = tuple(i for i in ids if i in alive)
        if ids and not kept:
            continue
        found[code] = kept
    return tuple(NoticeOut(code=code, entity_ids=found[code]) for code in _ordered(list(found)))


def _integrity_critical(summary: Mapping[str, object], checks: tuple[str, ...], *, trusted: bool) -> bool:
    """Còn lỗi toàn vẹn critical: `criticalCount` đếm cả kiểm hình học, trừ chúng ra; lượt cũ → theo `hasCritical`.

    `trusted=False` (mã kiểm hỏng dạng): không trừ được gì nên theo `hasCritical`, như lượt cũ.
    """
    if summary.get("hasCritical") is not True:
        return False
    count = summary.get("criticalCount")
    if not trusted or "criticalChecks" not in summary or not isinstance(count, int):
        return True
    return count > len(checks)


def readiness_of(
    *,
    run: RunFacts | None,
    scale_source: ScaleSource,
    layer: SpatialLayer,
    scale_basis: ScaleBasis | None = None,
    scale_accepted: ScaleAcceptance | None = None,
) -> ReadinessOut:
    """Luật H5 §2.2: `notEvaluated` khi chưa có lượt; còn lý do → `needsReview`; hết → `ready`.

    `scaleUnresolved` là dữ kiện của tầng nên vẫn báo cả khi chưa có lượt — trừ tỉ lệ đo từ bản vẽ
    (`_MEASURED_BASES`) mà lượt không ghi nghi vấn `scaleChecks` (BENCH3D-09). Tóm tắt `NULL` (lượt
    cũ, trước FIX-P0-08) không sinh `criticalIssues`; họ vắng trong `pinned` không sinh lý do.
    Kiểm hình học critical → `geometrySuspect` kèm `checks`; `criticalIssues` chỉ còn cho lỗi toàn vẹn.
    `scale_accepted` (K4): tỉ lệ `human` chấp nhận số máy vẫn báo `scaleUnresolved` khi ảnh chụp không `determined`.
    `criticalChecks` hỏng dạng → vẫn `geometrySuspect` (không có `checks` để kèm), không bao giờ im lặng "ready".
    `notices` (NO-488): kiểm `critical:false` kèm id, chỉ thêm vào dây — không đổi `state`/`reasons`/`checks`.
    `roofUnreviewed` (NHA-07b, luật M-10): tầng có mái `source="ai"` chưa duyệt, kể cả khi mọi thứ khác đã duyệt; là
    dữ kiện của tầng nên báo cả khi chưa có lượt, và luôn đứng cuối `reasons`. Mái người vẽ không tính. Xét cả trên
    tầng `sectionOnly` (NO-635: mái AI trên tầng mặt cắt không được im lặng). Mái không tính vào "tầng đã duyệt" khi
    tắt lý do mức lượt (NO-606): mái chưa duyệt chỉ thêm `roofUnreviewed`, không bật lại `criticalIssues`/`fallback*`.
    """
    reasons: list[ReadinessReason] = []
    roof_reason: tuple[ReadinessReason, ...] = (
        ("roofUnreviewed",) if any(roof.source == "ai" and not roof.reviewed for roof in layer.roofs) else ()
    )
    summary = None if run is None else run.quality_summary
    if summary is not None and summary.get(SECTION_ONLY_KEY) is True:
        return ReadinessOut(state="needsReview" if roof_reason else "ready", reasons=roof_reason)
    state, _ = scale_state_of(scale_source, scale_source, scale_basis, summary, scale_accepted)
    if state not in (None, "determined", "userCalibrated"):
        reasons.append("scaleUnresolved")
    checks: tuple[str, ...] = ()
    notices: tuple[NoticeOut, ...] = ()
    # NO-606: mái có lý do riêng (`roofUnreviewed`); mái chưa duyệt không được bật lại lý do mức lượt của mặt bằng.
    if run is not None and not level_reviewed(layer.model_copy(update={"roofs": ()}), scale_source):
        if summary is not None:
            notices = notices_of(summary, layer)
            read = _critical_checks(summary)
            checks = read or ()
            if _integrity_critical(summary, checks, trusted=read is not None):
                reasons.append("criticalIssues")
            if checks or read is None:
                reasons.append("geometrySuspect")
        reasons.extend(
            reason
            for family, reason in _FALLBACK_REASONS
            if family in run.pinned and _is_fallback(family, run.pinned[family])
        )
    reasons.extend(roof_reason)
    if run is None:
        return ReadinessOut(state="notEvaluated", reasons=tuple(reasons))
    return ReadinessOut(
        state="needsReview" if reasons else "ready",
        reasons=tuple(reasons),
        checks=checks or None,
        notices=notices or None,
    )


async def latest_run_facts(db: AsyncSession, floor_pk: int) -> RunFacts | None:
    """Lượt `completed` mới nhất chưa bị thay của tầng, join `pipeline_run_models`; chưa có → `None`.

    Join trái: lượt xong mà không có dòng ghim (dữ liệu trước B5-06a) vẫn là "đã có lượt", chỉ
    không có lý do cấp lượt nào.
    """
    stmt = (
        select(PipelineRunModelsRow.pinned, PipelineRunModelsRow.quality_summary)
        .select_from(PipelineRunRow)
        .outerjoin(PipelineRunModelsRow, PipelineRunModelsRow.run_id == PipelineRunRow.id)
        .where(
            PipelineRunRow.floor_pk == floor_pk,
            PipelineRunRow.status == "completed",
            PipelineRunRow.superseded_by.is_(None),
        )
        .order_by(PipelineRunRow.created_at.desc(), PipelineRunRow.id.desc())
        .limit(1)
    )
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        return None
    pinned, quality_summary = row
    return RunFacts(pinned=pinned or {}, quality_summary=quality_summary)
