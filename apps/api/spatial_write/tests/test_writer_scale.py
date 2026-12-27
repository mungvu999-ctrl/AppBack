"""Tỉ lệ, `merge` và `dimensions` của `write_layer` (B3-03 [6] bước 6-9, [8]).

Ba luật dễ sai nằm cả ở đây: hạng nguồn (`human > pipeline > project_default > none`,
K19), luật theo trang của #35 (tỉ lệ của **trang khác** không nói gì về lớp đang có), và
"chỉ mục chưa duyệt mới đổi tỉ lệ".
"""

import json
from collections.abc import Sequence
from decimal import Decimal
from hashlib import sha256

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.spatial_read.tests._helpers import make_scene
from apps.api.spatial_read.tests.test_routes_layer import CRITICAL_SUMMARY, _completed_classic_run
from apps.api.spatial_write.tests._helpers import (
    WALL_ID,
    RecordingMerge,
    log_rows,
    make_dimension,
    make_room,
    make_wall,
    reread,
    simple_layer,
    write,
)
from apps.api.spatial_write.writer import LayerWrite, ScaleEvidence, body_sha256
from packages.core.errors import AppError
from packages.db.models.auth import User
from packages.db.models.floors import FloorRow
from packages.domain.spatial import Dimension, Opening, ScaleAcceptance, SpatialLayer
from packages.storage.local import LocalDiskStorage
from packages.storage.port import ObjectStorage
from packages.testing.factories.drawings import make_drawing, make_upload, png_bytes
from packages.testing.factories.spatial import make_floor_document
from packages.testing.fixtures.clock import FakeClock

PAGE_1 = "P1"
PAGE_2 = "P2"


def _wall_length(layer: SpatialLayer, index: int = 0) -> int:
    """Chiều dài đường tim của một tường - số duy nhất các test tỉ lệ cần đọc."""
    return layer.walls[index].centreline.end.x


async def _prepared(
    db: AsyncSession,
    floor: FloorRow,
    clock: FakeClock,
    *,
    scale: Decimal | None = None,
    scale_source: str = "none",
    scale_page_key: str | None = None,
    length: int = 1000,
    reviewed_wall: bool = False,
    dimensions: Sequence[Dimension] = (),
) -> None:
    """Tầng đã có tài liệu ở bản ghi 1: một tường AI dài `length`, tuỳ chọn thêm tường đã duyệt."""
    walls = [make_wall(floor.level_id, length=length)]
    if reviewed_wall:
        walls.append(make_wall(floor.level_id, entity_id="W-TESTWALL02", length=length, source="human", reviewed=True))
    await make_floor_document(
        db,
        floor_pk=floor.pk,
        layer=simple_layer(floor.level_id, walls=walls),
        dimensions=dimensions,
        revision=1,
        scale=scale,
        scale_source=scale_source,
        scale_page_key=scale_page_key,
        clock=clock,
    )


async def test_scale_without_drawing_leaves_page_key_null(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """PUT tỉ lệ khi tầng chưa có bản vẽ: `scale_page_key` là NULL, không phải chuỗi rỗng."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]

    await write(db_session, floor=floor, actor=scene.owner, clock=fake_clock, scale=Decimal("10"))

    document = await reread(db_session, floor.pk)
    assert (document.scale_mm_per_px, document.scale_source, document.scale_page_key) == (
        Decimal("10.000000"),
        "human",
        None,
    )


async def test_scale_takes_page_key_of_current_drawing(
    db_session: AsyncSession, local_storage: ObjectStorage, fake_clock: FakeClock
) -> None:
    """Chưa biết trang của lớp thì tỉ lệ mới thuộc về **bản vẽ đang dùng** của tầng."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    upload = await make_upload(db_session, project=scene.project, floor=floor)
    drawing = await make_drawing(db_session, local_storage, upload=upload, png=png_bytes(40, 30))

    await write(db_session, floor=floor, actor=scene.owner, clock=fake_clock, scale=Decimal("10"))

    assert (await reread(db_session, floor.pk)).scale_page_key == drawing.page_key


async def test_scale_keeps_page_key_of_existing_layer(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Lớp đang có đã gắn trang P1 thì tỉ lệ mới vẫn thuộc P1, dù bản vẽ hiện tại đã sang trang khác."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", scale_page_key=PAGE_1)

    await write(db_session, floor=floor, actor=scene.owner, clock=fake_clock, base_revision=1, scale=Decimal("20"))

    assert (await reread(db_session, floor.pk)).scale_page_key == PAGE_1


async def test_scale_rescales_only_unreviewed_entities(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """10 → 20 mm/px: tường chưa duyệt dài gấp đôi, tường đã duyệt nguyên vẹn, nhật ký có đỉnh."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(
        db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", reviewed_wall=True, length=1000
    )

    result = await write(
        db_session, floor=floor, actor=scene.owner, clock=fake_clock, base_revision=1, scale=Decimal("20")
    )

    assert (_wall_length(result.layer, 0), _wall_length(result.layer, 1)) == (2000, 1000)
    assert (await reread(db_session, floor.pk)).scale_source == "human"
    vertices = [row for row in await log_rows(db_session, floor.pk) if row.entity_type == "vertex"]
    assert ("x", 2000) in [(row.field, row.value) for row in vertices]


async def test_scale_from_null_does_not_rescale(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Tỉ lệ cũ NULL nghĩa là chưa hiệu chỉnh: hình cũ không ở hệ nào để mà quy đổi (K19)."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock)

    result = await write(
        db_session, floor=floor, actor=scene.owner, clock=fake_clock, base_revision=1, scale=Decimal("20")
    )

    assert _wall_length(result.layer) == 1000


async def test_layer_only_write_keeps_scale(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Thân chỉ mang `layer` thì tỉ lệ, nguồn và trang giữ nguyên."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", scale_page_key=PAGE_1)
    layer = simple_layer(floor.level_id, walls=(make_wall(floor.level_id, length=1500),))

    await write(db_session, floor=floor, actor=scene.owner, clock=fake_clock, base_revision=1, layer=layer)

    document = await reread(db_session, floor.pk)
    assert (document.scale_mm_per_px, document.scale_source, document.scale_page_key) == (
        Decimal("10.000000"),
        "human",
        PAGE_1,
    )
    assert _wall_length(document.layer) == 1500


async def test_layer_sent_with_new_scale_is_rescaled(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Thân mang cả `layer` lẫn tỉ lệ: lớp gửi lên ở hệ **cũ**, nên cũng phải quy đổi."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human")
    layer = simple_layer(floor.level_id, walls=(make_wall(floor.level_id, length=1500),))

    result = await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        base_revision=1,
        layer=layer,
        scale=Decimal("20"),
    )

    assert _wall_length(result.layer) == 3000


async def test_pipeline_scale_does_not_override_human(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Hạng thấp không đè hạng cao: tỉ lệ người đặt thắng tỉ lệ pipeline suy ra (K19)."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human")

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        base_revision=1,
        scale=Decimal("12"),
        scale_source="pipeline",
        layer=simple_layer(floor.level_id, walls=(make_wall(floor.level_id, length=1500),)),
    )

    document = await reread(db_session, floor.pk)
    assert (document.scale_mm_per_px, document.scale_source) == (Decimal("10.000000"), "human")


async def test_pipeline_scale_overrides_project_default(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """`pipeline` (2) đè được `project_default` (1): tỉ lệ đoán theo dự án là phỏng đoán yếu nhất."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("1"), scale_source="project_default")

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        base_revision=1,
        scale=Decimal("12"),
        scale_source="pipeline",
    )

    document = await reread(db_session, floor.pk)
    assert (document.scale_mm_per_px, document.scale_source) == (Decimal("12.000000"), "pipeline")


async def test_merge_writes_its_own_layer_without_rescaling(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Lớp của `merge` đã ở hệ tỉ lệ đích: ghi thẳng, không nhân thêm lần nữa."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("1"), scale_source="project_default")
    merged = simple_layer(floor.level_id, walls=(make_wall(floor.level_id, length=12000),))
    merge = RecordingMerge(lambda _: merged)

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        scale=Decimal("12"),
        scale_source="pipeline",
        page_key=PAGE_1,
        merge=merge,
    )

    document = await reread(db_session, floor.pk)
    assert _wall_length(document.layer) == 12000
    assert merge.target == Decimal("12")
    assert merge.base is not None
    assert _wall_length(merge.base) == 12000


async def test_merge_on_other_page_rescales_only_unreviewed(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Trang khác: hạng hiện tại tính là `none`, mục chưa duyệt về tỉ lệ mới, mục đã duyệt giữ mm (BENCH3D-27)."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(
        db_session,
        floor,
        fake_clock,
        scale=Decimal("10"),
        scale_source="human",
        scale_page_key=PAGE_1,
        reviewed_wall=True,
    )
    merge = RecordingMerge(lambda base: base)

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        scale=Decimal("12"),
        scale_source="pipeline",
        page_key=PAGE_2,
        merge=merge,
    )

    document = await reread(db_session, floor.pk)
    assert (document.scale_mm_per_px, document.scale_source, document.scale_page_key) == (
        Decimal("12.000000"),
        "pipeline",
        PAGE_2,
    )
    assert merge.target == Decimal("12")
    assert [_wall_length(document.layer, index) for index in range(2)] == [1200, 1000]


@pytest.mark.parametrize(("page_key", "kept"), [(PAGE_2, False), (PAGE_1, True)], ids=["other_page", "same_page"])
async def test_merge_on_other_page_clears_review_marks(
    db_session: AsyncSession, fake_clock: FakeClock, page_key: str, kept: bool
) -> None:
    """L2-N03: lượt trộn trên bản vẽ khác (trang khác trang tỉ lệ) bỏ dấu duyệt mọi mục, giữ hình học và `source`;
    chạy lại cùng trang giữ dấu duyệt. Lượt trộn không thêm mục nào (`merge` trả nền) vẫn bỏ dấu."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(
        db_session,
        floor,
        fake_clock,
        scale=Decimal("10"),
        scale_source="human",
        scale_page_key=PAGE_1,
        reviewed_wall=True,
    )
    merge = RecordingMerge(lambda base: base)

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        scale=Decimal("10"),
        scale_source="pipeline",
        page_key=page_key,
        merge=merge,
    )

    document = await reread(db_session, floor.pk)
    reviewed = document.layer.walls[1]
    assert (reviewed.id, reviewed.source, reviewed.reviewed) == ("W-TESTWALL02", "human", kept)
    assert _wall_length(document.layer, 1) == 1000


async def test_merge_on_other_page_keeps_base_for_project_default(
    db_session: AsyncSession, fake_clock: FakeClock
) -> None:
    """Tỉ lệ mới chỉ là mặc định dự án, không phải số đo: nền giữ mm, nguồn `project_default` để FE báo đỏ."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", scale_page_key=PAGE_1)
    merge = RecordingMerge(lambda base: base)

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        scale=Decimal("1"),
        scale_source="project_default",
        page_key=PAGE_2,
        merge=merge,
    )

    document = await reread(db_session, floor.pk)
    assert (document.scale_mm_per_px, document.scale_source) == (Decimal("1.000000"), "project_default")
    assert _wall_length(document.layer) == 1000


async def test_merge_on_same_page_keeps_higher_ranked_scale(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Cùng trang thì hạng vẫn xử: `merge` nhận tỉ lệ **đang giữ**, và kích thước gửi kèm quy về hệ ấy."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", scale_page_key=PAGE_1)
    merge = RecordingMerge(lambda base: base)

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        scale=Decimal("12"),
        scale_source="pipeline",
        page_key=PAGE_1,
        merge=merge,
        dimensions=(make_dimension(floor.level_id, refs=(WALL_ID,), length=1200),),
    )

    assert merge.target == Decimal("10")
    document = await reread(db_session, floor.pk)
    assert document.scale_mm_per_px == Decimal("10.000000")
    assert document.dimensions[0].line.end.x == 1000


async def test_merge_remaps_dimension_references(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """`id_map` của `merge` áp lên `referenceIds`; id không còn trong lớp bị lọc hẳn."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock)
    dropped, kept = "W-TESTWALL77", WALL_ID
    merge = RecordingMerge(lambda base: base, id_map={dropped: kept})

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        merge=merge,
        dimensions=(
            make_dimension(floor.level_id, refs=(dropped,)),
            make_dimension(floor.level_id, entity_id="M-TESTDIM002", refs=("R-TESTROOM09",)),
        ),
    )

    document = await reread(db_session, floor.pk)
    assert [item.reference_ids for item in document.dimensions] == [(kept,), ()]


async def test_scale_change_breaking_a_wall_is_a_validation_error(
    db_session: AsyncSession, fake_clock: FakeClock
) -> None:
    """Quy đổi làm tường co về một điểm → 422 trỏ đúng trường tỉ lệ, không phải lỗi 500.

    Bề dày AI giờ bắt lại về bậc chuẩn (≥ 100 mm) khi đổi tỉ lệ (QT-SCALE), nên ca hỏng dùng đường tim:
    tường 400 mm ở hệ số 1/1000 còn 0,4 mm, làm tròn về 0.
    """
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("1000"), scale_source="human", length=400)

    with pytest.raises(AppError) as caught:
        await write(db_session, floor=floor, actor=scene.owner, clock=fake_clock, base_revision=1, scale=Decimal("1"))

    assert caught.value.params["field"] == "body.scaleMillimetresPerPixel"


async def test_scale_change_breaking_a_dimension_is_a_validation_error(
    db_session: AsyncSession, fake_clock: FakeClock
) -> None:
    """Kích thước co về một điểm cũng là 422 của cùng trường: người dùng chỉ sửa được tỉ lệ."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await make_floor_document(
        db_session,
        floor_pk=floor.pk,
        layer=SpatialLayer(walls=(), openings=(), rooms=(), furniture=()),
        dimensions=(make_dimension(floor.level_id, length=100),),
        revision=1,
        scale=Decimal("1000"),
        scale_source="human",
        clock=fake_clock,
    )

    with pytest.raises(AppError) as caught:
        await write(db_session, floor=floor, actor=scene.owner, clock=fake_clock, base_revision=1, scale=Decimal("1"))

    assert caught.value.params["field"] == "body.scaleMillimetresPerPixel"


async def test_scale_from_project_default_rescales_reviewed(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Tỉ lệ cũ chỉ là mặc định dự án: đặt gấp 10 thì cả tường đã duyệt cũng thành 10.000 mm (H4)."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(
        db_session, floor, fake_clock, scale=Decimal("1"), scale_source="project_default", reviewed_wall=True
    )

    result = await write(
        db_session, floor=floor, actor=scene.owner, clock=fake_clock, base_revision=1, scale=Decimal("10")
    )

    assert (_wall_length(result.layer, 0), _wall_length(result.layer, 1)) == (10000, 10000)


async def test_scale_from_pipeline_rescales_reviewed(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Tỉ lệ pipeline suy ra cũng là tạm (`scale_status` = `unresolved`): người đặt tỉ lệ thì co giãn hết."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="pipeline", reviewed_wall=True)

    result = await write(
        db_session, floor=floor, actor=scene.owner, clock=fake_clock, base_revision=1, scale=Decimal("20")
    )

    assert (_wall_length(result.layer, 0), _wall_length(result.layer, 1)) == (2000, 2000)


async def test_merge_over_project_default_rescales_reviewed(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Lượt pipeline suy được tỉ lệ trên tầng `project_default`: nền đưa cho `merge` co giãn cả mục đã duyệt."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(
        db_session, floor, fake_clock, scale=Decimal("1"), scale_source="project_default", reviewed_wall=True
    )
    merge = RecordingMerge(lambda base: base)

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        scale=Decimal("12"),
        scale_source="pipeline",
        page_key=PAGE_1,
        merge=merge,
    )

    assert merge.base is not None
    assert (_wall_length(merge.base, 0), _wall_length(merge.base, 1)) == (12000, 12000)
    assert [_wall_length((await reread(db_session, floor.pk)).layer, i) for i in (0, 1)] == [12000, 12000]


async def test_merge_keeps_overridden_dimension(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Lượt pipeline không thay kích thước có `overrideValueMm`; mục AI mới không trùng vẫn được thêm (H3)."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    overridden = make_dimension(floor.level_id).model_copy(update={"override_value_mm": 1234})
    await _prepared(db_session, floor, fake_clock, dimensions=(overridden,))
    fresh = make_dimension(floor.level_id, entity_id="M-TESTDIM002", length=3000)

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        merge=RecordingMerge(lambda base: base),
        dimensions=(fresh,),
    )

    dimensions = (await reread(db_session, floor.pk)).dimensions
    assert [(item.id, item.override_value_mm) for item in dimensions] == [
        ("M-TESTDIM001", 1234),
        ("M-TESTDIM002", None),
    ]


async def test_merge_replaces_plain_ai_dimensions(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """Kích thước AI chưa ai chạm thì lượt pipeline mới thay hẳn (H3)."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, dimensions=(make_dimension(floor.level_id),))

    await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        merge=RecordingMerge(lambda base: base),
        dimensions=(make_dimension(floor.level_id, entity_id="M-TESTDIM002", length=3000),),
    )

    assert [item.id for item in (await reread(db_session, floor.pk)).dimensions] == ["M-TESTDIM002"]


async def _accepted_floor(
    db: AsyncSession, storage: LocalDiskStorage, clock: FakeClock, *, reviewed_wall: bool = False
) -> tuple[FloorRow, User]:
    """Tầng pipeline 10 mm/px ở trang P1, lượt mới nhất báo gốc `door`, rồi người chấp nhận số máy 12 (bản ghi 2)."""
    scene = await make_scene(db)
    floor = scene.floors[0]
    await _prepared(
        db,
        floor,
        clock,
        scale=Decimal("10"),
        scale_source="pipeline",
        scale_page_key=PAGE_1,
        reviewed_wall=reviewed_wall,
    )
    summary = {**CRITICAL_SUMMARY, "scaleBasis": "door", "scaleChecks": ["estimateSpread"]}
    await _completed_classic_run(db, storage, clock, scene=scene, floor=floor, summary=summary)
    await write(
        db,
        floor=floor,
        actor=scene.owner,
        clock=clock,
        base_revision=1,
        scale=Decimal("12"),
        evidence="machineAccepted",
    )
    return floor, scene.owner


async def test_put_machine_accepted_sets_flag_keeps_human_source(
    db_session: AsyncSession, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """K4: chấp nhận số máy vẫn là quyết định của người (`human`, trang giữ), kèm ảnh chụp căn cứ máy lúc ghi."""
    floor, _ = await _accepted_floor(db_session, local_storage, fake_clock)

    document = await reread(db_session, floor.pk)
    assert (document.revision, document.scale_mm_per_px, document.scale_source, document.scale_page_key) == (
        2,
        Decimal("12.000000"),
        "human",
        PAGE_1,
    )
    assert document.scale_accepted == ScaleAcceptance(basis="door", checks=("estimateSpread",))


@pytest.mark.parametrize("evidence", ["measured", None])
async def test_put_measured_clears_flag(
    db_session: AsyncSession, local_storage: LocalDiskStorage, fake_clock: FakeClock, evidence: ScaleEvidence | None
) -> None:
    """K4 #13/#20: đo thật sau khi chấp nhận (hay thân cũ không có `scaleEvidence`) → xoá cờ, `human` thường."""
    floor, owner = await _accepted_floor(db_session, local_storage, fake_clock)

    await write(
        db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, scale=Decimal("15"), evidence=evidence
    )

    document = await reread(db_session, floor.pk)
    assert (document.scale_mm_per_px, document.scale_source, document.scale_accepted) == (
        Decimal("15.000000"),
        "human",
        None,
    )


async def test_layer_only_write_keeps_flag(
    db_session: AsyncSession, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """K4 #15/#16: lượt ghi không đặt tỉ lệ (sửa lớp, khôi phục phiên bản) giữ nguyên cờ chấp nhận."""
    floor, owner = await _accepted_floor(db_session, local_storage, fake_clock)
    layer = simple_layer(floor.level_id, walls=[make_wall(floor.level_id, length=1500)])

    await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, layer=layer)

    document = await reread(db_session, floor.pk)
    assert document.revision == 3
    assert document.scale_accepted == ScaleAcceptance(basis="door", checks=("estimateSpread",))


async def test_accept_same_value_bumps_revision(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """K4 #12: tầng đã đo 10 → chấp nhận đúng số 10 của máy: cờ đổi nên vẫn ghi (bản ghi +1), không trượt bước 10."""
    scene = await make_scene(db_session)
    floor = scene.floors[0]
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", scale_page_key=PAGE_1)

    result = await write(
        db_session,
        floor=floor,
        actor=scene.owner,
        clock=fake_clock,
        base_revision=1,
        scale=Decimal("10"),
        evidence="machineAccepted",
    )

    assert (result.revision, result.applied) == (2, True)
    assert (await reread(db_session, floor.pk)).scale_accepted == ScaleAcceptance(basis=None)


async def test_recalibrate_after_accept_rescales_reviewed(
    db_session: AsyncSession, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """K4 lỗi phụ: số máy người chỉ chấp nhận vẫn là tạm — đo thật sau đó co giãn cả tường đã duyệt."""
    floor, owner = await _accepted_floor(db_session, local_storage, fake_clock, reviewed_wall=True)

    result = await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=2,
        scale=Decimal("24"),
        evidence="measured",
    )

    assert (_wall_length(result.layer, 0), _wall_length(result.layer, 1)) == (2400, 2400)


async def test_pipeline_same_page_keeps_flag(
    db_session: AsyncSession, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """K4 #18 (R2): pipeline chạy lại cùng trang bị hạng chặn — số, nguồn và ảnh chụp lúc chấp nhận giữ nguyên."""
    floor, owner = await _accepted_floor(db_session, local_storage, fake_clock)

    await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        scale=Decimal("13"),
        scale_source="pipeline",
        page_key=PAGE_1,
        merge=RecordingMerge(lambda base: base),
    )

    document = await reread(db_session, floor.pk)
    assert (document.scale_mm_per_px, document.scale_source) == (Decimal("12.000000"), "human")
    assert document.scale_accepted == ScaleAcceptance(basis="door", checks=("estimateSpread",))


async def test_pipeline_merge_other_page_clears_flag(
    db_session: AsyncSession, local_storage: LocalDiskStorage, fake_clock: FakeClock
) -> None:
    """K4 #17: merge trang khác ghi tỉ lệ pipeline mới — cờ chấp nhận của tỉ lệ cũ không còn nghĩa, bị xoá."""
    floor, owner = await _accepted_floor(db_session, local_storage, fake_clock)

    await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        scale=Decimal("13"),
        scale_source="pipeline",
        page_key=PAGE_2,
        merge=RecordingMerge(lambda base: base),
    )

    document = await reread(db_session, floor.pk)
    assert (document.scale_source, document.scale_page_key, document.scale_accepted) == ("pipeline", PAGE_2, None)


def test_body_sha_unchanged_without_evidence() -> None:
    """Vân tay C09b: thân không có `scaleEvidence` giữ đúng vân tay cũ; có khoá thì vân tay khác."""
    old = LayerWrite(layer=None, scale_mm_per_px=Decimal("12.000000"))
    canonical = json.dumps(
        {"dimensions": None, "layer": None, "scaleMillimetresPerPixel": "12.000000"},
        sort_keys=True,
        separators=(",", ":"),
    )
    assert body_sha256(old) == sha256(canonical.encode()).hexdigest()
    accepted = LayerWrite(layer=None, scale_mm_per_px=Decimal("12.000000"), scale_evidence="machineAccepted")
    assert body_sha256(accepted) != body_sha256(old)


def _lengths(layer: SpatialLayer) -> list[int]:
    """Chiều dài mọi tường theo thứ tự trong lớp."""
    return [_wall_length(layer, index) for index in range(len(layer.walls))]


@pytest.mark.parametrize("evidence", ["machineAccepted", "measured", None])
async def test_undo_calibration_brings_reviewed_back(
    db_session: AsyncSession, fake_clock: FakeClock, evidence: ScaleEvidence | None
) -> None:
    """NO-1179: tỉ lệ máy 10 → người đo 20 co giãn cả tường đã duyệt; gửi lại 10 (thân "Hoàn tác" của FE) trả cả hai."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="pipeline", reviewed_wall=True)
    done = await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=1,
        scale=Decimal("20"),
        evidence="measured",
    )
    assert _lengths(done.layer) == [2000, 2000]

    undone = await write(
        db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, scale=Decimal("10"), evidence=evidence
    )

    assert _lengths(undone.layer) == [1000, 1000]
    assert (await reread(db_session, floor.pk)).scale_history == ()


async def test_undo_calibration_keeps_later_edits_on_the_drawing(
    db_session: AsyncSession, fake_clock: FakeClock
) -> None:
    """NO-1179: tường người sửa dài hay vẽ thêm (đã duyệt) **sau** lần hiệu chỉnh nằm trên hệ 20 mm/px, nên hoàn tác
    về 10 cũng đưa chúng theo: vẫn đúng chỗ trên bản vẽ, đúng tỉ lệ với tường cũ, không mất lần sửa; bề dày giữ."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="pipeline", reviewed_wall=True)
    done = await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=1,
        scale=Decimal("20"),
        evidence="measured",
    )
    edited = make_wall(floor.level_id, entity_id="W-TESTWALL02", length=3000, thickness=130, source="human")
    added = make_wall(floor.level_id, entity_id="W-TESTWALL03", length=5000, thickness=220, source="human")
    approved = tuple(wall.model_copy(update={"reviewed": True}) for wall in (edited, added))
    layer = simple_layer(floor.level_id, walls=(done.layer.walls[0], *approved))
    await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, layer=layer)

    undone = await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=3,
        scale=Decimal("10"),
        evidence="machineAccepted",
    )

    assert _lengths(undone.layer) == [1000, 1500, 2500]
    assert [wall.thickness_mm for wall in undone.layer.walls[1:]] == [130, 220]
    assert all(wall.reviewed for wall in undone.layer.walls[1:])


@pytest.mark.parametrize("evidence", ["measured", "machineAccepted"])
async def test_undo_measured_replacement_reverses_only_what_moved(
    db_session: AsyncSession, fake_clock: FakeClock, evidence: ScaleEvidence
) -> None:
    """K21 giữ: 10 đã đo → 20 (đo lại, hay "áp mọi tầng" gửi `machineAccepted`) không đụng tường đã duyệt, nên hoàn tác
    cũng không đụng nó — kể cả khi 20 chỉ là số chấp nhận. Tường duyệt **sau** đó thì đã co giãn nên phải về."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", reviewed_wall=True)
    done = await write(
        db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=1, scale=Decimal("20"), evidence=evidence
    )
    assert _lengths(done.layer) == [2000, 1000]
    approved = done.layer.walls[0].model_copy(update={"source": "human", "reviewed": True})
    layer = done.layer.model_copy(update={"walls": (approved, done.layer.walls[1])})
    await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, layer=layer)

    undone = await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=3,
        scale=Decimal("10"),
        evidence="measured",
    )

    assert _lengths(undone.layer) == [1000, 1000]


async def test_undo_two_calibrations_in_one_write(db_session: AsyncSession, fake_clock: FakeClock) -> None:
    """FE gộp hai lần Ctrl+Z thành một thân: 10 (máy) → 20 → 40 (đo, tường duyệt đứng yên) → về thẳng 10 trả mọi tường,
    cả kích thước gửi kèm (ở tỉ lệ cũ như `layer`)."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="pipeline", reviewed_wall=True)
    for base, scale in ((1, "20"), (2, "40")):
        done = await write(
            db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=base, scale=Decimal(scale)
        )
    assert _lengths(done.layer) == [4000, 2000]

    undone = await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=3,
        scale=Decimal("10"),
        layer=done.layer,
        dimensions=(make_dimension(floor.level_id, length=4000),),
        evidence="machineAccepted",
    )

    assert _lengths(undone.layer) == [1000, 1000]
    assert (await reread(db_session, floor.pk)).dimensions[0].line.end.x == 1000


async def test_new_measurement_after_undoable_change_keeps_reviewed(
    db_session: AsyncSession, fake_clock: FakeClock
) -> None:
    """K21 không bị nới: sau 10 (máy) → 20 (đo), đo ra số **mới** 30 thì tường đã duyệt vẫn giữ mm."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="pipeline", reviewed_wall=True)
    await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=1, scale=Decimal("20"))

    result = await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, scale=Decimal("30"))

    assert _lengths(result.layer) == [3000, 2000]


@pytest.mark.parametrize("how", ["other_drawing", "old_code"])
async def test_scale_history_dropped_when_it_no_longer_applies(
    db_session: AsyncSession, fake_clock: FakeClock, how: str
) -> None:
    """Lịch sử tỉ lệ hết nghĩa khi pipeline trộn bản vẽ khác, hay bản mã cũ (không biết cột này) vừa đổi tỉ lệ."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    floor_pk = floor.pk
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", scale_page_key=PAGE_1)
    await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=1, scale=Decimal("20"))
    assert len((await reread(db_session, floor_pk)).scale_history) == 1

    if how == "other_drawing":
        await write(
            db_session,
            floor=floor,
            actor=owner,
            clock=fake_clock,
            scale=Decimal("20"),
            scale_source="pipeline",
            page_key=PAGE_2,
            merge=RecordingMerge(lambda base: base),
        )
    else:
        update_scale = text("UPDATE floor_documents SET scale_mm_per_px = 15 WHERE floor_pk = :pk")
        await db_session.execute(update_scale, {"pk": floor_pk})
        db_session.expire_all()

    assert (await reread(db_session, floor_pk)).scale_history == ()


@pytest.mark.parametrize("cleared", [False, True], ids=["edit_keeps_mark", "edit_clears_mark"])
@pytest.mark.parametrize("together", [False, True], ids=["separate_puts", "one_body"])
async def test_undo_edit_then_scale_keeps_approved_millimetres(
    db_session: AsyncSession, fake_clock: FakeClock, cleared: bool, together: bool
) -> None:
    """K21: 10 đã đo, tường duyệt 1000 → 20 → sửa 1010 → hoàn tác sửa → hoàn tác tỉ lệ: vẫn 1000, dù lần sửa có bỏ dấu
    duyệt (FE bỏ khi kéo tường) và dù hai lần hoàn tác gửi riêng hay chung một thân."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    await _prepared(db_session, floor, fake_clock, scale=Decimal("10"), scale_source="human", reviewed_wall=True)
    done = await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=1, scale=Decimal("20"))
    edited = make_wall(floor.level_id, entity_id="W-TESTWALL02", length=1010, source="human", reviewed=not cleared)
    layer = done.layer.model_copy(update={"walls": (done.layer.walls[0], edited)})
    await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, layer=layer)
    base = 3
    if not together:
        await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=3, layer=done.layer)
        base = 4

    undone = await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=base,
        scale=Decimal("10"),
        layer=done.layer if together else None,
        evidence="measured",
    )

    assert _lengths(undone.layer) == [1000, 1000]


@pytest.mark.parametrize(("reviewed", "expected"), [(True, 2400), (False, 1200)], ids=["reviewed", "unreviewed"])
async def test_undo_scale_after_redrawing_a_kept_item(
    db_session: AsyncSession, fake_clock: FakeClock, reviewed: bool, expected: int
) -> None:
    """Tường, kích thước đã duyệt đứng yên ở 10 → 20 rồi được sửa thành 2400: còn dấu duyệt thì hoàn tác giữ đúng số ấy
    (K21); hết dấu duyệt thì là hình vẽ trên hệ 20, phải về 1200."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    line = make_dimension(floor.level_id).model_copy(update={"source": "human", "reviewed": True})
    await _prepared(
        db_session,
        floor,
        fake_clock,
        scale=Decimal("10"),
        scale_source="human",
        reviewed_wall=True,
        dimensions=(line,),
    )
    done = await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=1, scale=Decimal("20"))
    redrawn = make_wall(floor.level_id, entity_id="W-TESTWALL02", length=2400, source="human", reviewed=reviewed)
    moved = make_dimension(floor.level_id, length=2400).model_copy(update={"source": "human", "reviewed": reviewed})
    layer = done.layer.model_copy(update={"walls": (done.layer.walls[0], redrawn)})
    await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=2,
        layer=layer,
        dimensions=(moved,),
    )

    undone = await write(
        db_session,
        floor=floor,
        actor=owner,
        clock=fake_clock,
        base_revision=3,
        scale=Decimal("10"),
        evidence="measured",
    )

    assert _lengths(undone.layer) == [1000, expected]
    assert (await reread(db_session, floor.pk)).dimensions[0].line.end.x == expected


def _with_door(layer: SpatialLayer, *, offset: int, width: int, reviewed: bool = True) -> SpatialLayer:
    """Lớp có một cửa người vẽ trên tường đầu tiên."""
    host = layer.walls[0]
    door = Opening.model_validate(
        {
            "id": "D-TESTOPEN01",
            "wallId": host.id,
            "kind": "door",
            "offsetMm": offset,
            "widthMm": width,
            "heightMm": 2200,
            "sillHeightMm": 0,
            "swing": "left",
            "confidence": 1.0,
            "source": "human",
            "reviewed": reviewed,
        }
    )
    hosting = host.model_copy(update={"opening_ids": (door.id,)})
    return layer.model_copy(update={"walls": (hosting, *layer.walls[1:]), "openings": (door,)})


@pytest.mark.parametrize(("reviewed", "door"), [(True, (500, 400)), (False, (1000, 800))], ids=["approved", "draft"])
async def test_undo_keeps_items_hosted_by_a_still_wall(
    db_session: AsyncSession, fake_clock: FakeClock, reviewed: bool, door: tuple[int, int]
) -> None:
    """20 → 10 giữ tường đã duyệt; thêm cửa, phòng, kích thước đã duyệt gắn vào tường ấy rồi về 20: tường đứng yên thì
    chúng đứng yên theo. Cửa chưa duyệt co giãn, như mọi lần đổi tỉ lệ thường."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    wall = make_wall(floor.level_id, source="human", reviewed=True)
    await make_floor_document(
        db_session,
        floor_pk=floor.pk,
        layer=simple_layer(floor.level_id, walls=(wall,)),
        revision=1,
        scale=Decimal("20"),
        scale_source="human",
        clock=fake_clock,
    )
    done = await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=1, scale=Decimal("10"))
    room = make_room(floor.level_id, source="human", reviewed=True).model_copy(update={"wall_ids": (wall.id,)})
    line = make_dimension(floor.level_id, refs=(wall.id,)).model_copy(update={"source": "human", "reviewed": True})
    layer = _with_door(done.layer, offset=500, width=400, reviewed=reviewed).model_copy(update={"rooms": (room,)})
    await write(
        db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, layer=layer, dimensions=(line,)
    )

    undone = await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=3, scale=Decimal("20"))

    opening = undone.layer.openings[0]
    assert _lengths(undone.layer) == [1000]
    assert (opening.offset_mm, opening.width_mm) == door
    assert undone.layer.rooms[0].outline == room.outline
    assert (await reread(db_session, floor.pk)).dimensions[0].line == line.line


@pytest.mark.parametrize(
    ("offset", "door"), [(500, (500, 400)), (1500, (750, 200))], ids=["still_fits", "moved_past_the_end"]
)
async def test_undo_keeps_kept_door_inside_a_moving_wall(
    db_session: AsyncSession, fake_clock: FakeClock, offset: int, door: tuple[int, int]
) -> None:
    """Chiều ngược: 10 → 20 giữ cửa đã duyệt (500, rộng 400), co giãn tường chưa duyệt; tường duyệt sau đó nên hoàn tác
    đưa nó về 1000. Cửa giữ mm khi còn lọt; đã dời tới chỗ tường ngắn lại không chứa nổi thì đi theo tường."""
    scene = await make_scene(db_session)
    floor, owner = scene.floors[0], scene.owner
    await make_floor_document(
        db_session,
        floor_pk=floor.pk,
        layer=_with_door(simple_layer(floor.level_id), offset=500, width=400),
        revision=1,
        scale=Decimal("10"),
        scale_source="human",
        clock=fake_clock,
    )
    done = await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=1, scale=Decimal("20"))
    assert (done.layer.openings[0].offset_mm, _lengths(done.layer)) == (500, [2000])
    approved = done.layer.walls[0].model_copy(update={"source": "human", "reviewed": True})
    layer = _with_door(done.layer.model_copy(update={"walls": (approved,)}), offset=offset, width=400)
    await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=2, layer=layer)

    undone = await write(db_session, floor=floor, actor=owner, clock=fake_clock, base_revision=3, scale=Decimal("10"))

    opening = undone.layer.openings[0]
    assert _lengths(undone.layer) == [1000]
    assert (opening.offset_mm, opening.width_mm) == door
