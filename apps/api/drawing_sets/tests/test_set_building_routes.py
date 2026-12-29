"""Case của route đọc đề xuất ngôi nhà `drawing_sets_read_building` (Đ) — NHA-06a.

Bộ `review` dựng bằng factory; kết quả đọc từng trang ghi thẳng vào kho đúng khoá worker `ml` ghi. Loại hình và khung
lấy từ dòng `drawing_set_views` (thứ người duyệt đã sửa), không đoán lại từ chữ.
"""

from typing import Any, Final, get_args

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.drawing_sets import building_read
from apps.api.drawing_sets.building_schemas import BuildingSource, ConflictField, RuleLevel, set_building_out
from apps.api.drawing_sets.set_review import USER_CONFIDENCE
from apps.api.drawing_sets.settings import reset_drawing_set_settings_cache
from apps.api.drawing_sets.tests._set_helpers import MISSING_SET, ReviewSet, seed_review_set, set_path
from apps.api.drawing_sets.tests._set_helpers import (
    drawing_set_on as drawing_set_on,
)
from apps.api.drawings.tests._upload_helpers import Stage, headers_of, make_stage
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.db.models.drawing_sets import DrawingSetRow
from packages.domain.drawing_set import building, heights, rules
from packages.domain.drawing_set.assembly import FloorAssembly, LowerRoof
from packages.domain.drawing_set.stacking import FloorStack
from packages.ml_contracts.artifacts import BoxPx, TextPx
from packages.ml_contracts.drawing_sets import PageReadingDoc, reading_to_json
from packages.storage.keys import drawing_set_reading
from packages.storage.local import LocalDiskStorage
from packages.testing.factories.auth import make_user
from packages.testing.factories.drawing_sets import make_drawing_set
from packages.testing.fixtures.clock import FakeClock

pytestmark = pytest.mark.usefixtures("drawing_set_on")

PAGE: Final = (2000, 1200)
HALF: Final = {"x_ratio": 0.5, "y_ratio": 0.0, "width_ratio": 0.5, "height_ratio": 1.0}
LEFT: Final = {"x_ratio": 0.0, "y_ratio": 0.0, "width_ratio": 0.5, "height_ratio": 1.0}


def _path(stage: Stage, set_id: str) -> str:
    """Đường của route đọc đề xuất ngôi nhà."""
    return f"{set_path(stage.project_id, set_id)}/building"


def _text(value: str, x0: float, y0: float, x1: float, y1: float) -> TextPx:
    """Một dòng chữ OCR."""
    return TextPx(text=value, box=BoxPx(x_min=x0, y_min=y0, x_max=x1, y_max=y1), confidence=0.9)


def _drawing(title: str, *marks: str, x0: int = 0) -> list[TextPx]:
    """Chữ của một hình rộng nửa trang đặt tại `x0`: vài nhãn nhỏ, các cốt/độ dốc, tên lớn ở giữa dưới hình."""
    texts = [_text(f"P{i}", x0 + 60 + 90 * i, 100, x0 + 120 + 90 * i, 130) for i in range(6)]
    texts += [_text(mark, x0 + 60 + 200 * i, 300, x0 + 180 + 200 * i, 330) for i, mark in enumerate(marks)]
    return [*texts, _text(title, x0 + 250, 1000, x0 + 750, 1080)]


async def _store(storage: LocalDiskStorage, stage: Stage, seeded: ReviewSet, index: int, texts: list[TextPx]) -> None:
    """Ghi kết quả đọc trang `index` của tệp duy nhất trong bộ."""
    doc = PageReadingDoc(width_px=PAGE[0], height_px=PAGE[1], boxes=(), texts=tuple(texts), read=True)
    key = drawing_set_reading(stage.project_id, seeded.drawing_set.id, seeded.file.id, index)
    body = reading_to_json(doc)
    await storage.put(key, body, content_type="application/json", max_bytes=len(body))


async def _house(
    db: AsyncSession, storage: LocalDiskStorage, *, section: list[TextPx] | None = None, **overrides: Any
) -> tuple[Stage, ReviewSet]:
    """Bộ ba trang: hai mặt bằng (±0.000, +3.300) và một mặt bằng mái ghi `i=30%`, loại hình đã chốt chắc.

    `section`: chữ của trang thứ tư, một mặt cắt (vắng = bộ ba trang như cũ).
    """
    pages = 3 if section is None else 4
    stage = await make_stage(db)
    seeded = await seed_review_set(db, storage, stage, views=pages, pages=pages, **overrides)
    for view, kind in zip(seeded.views, ("plan", "plan", "roof", "section")[:pages], strict=True):
        view.kind, view.kind_confidence = kind, 0.9
    await db.commit()
    await _store(storage, stage, seeded, 0, _drawing("MẶT BẰNG TẦNG 1", "±0.000"))
    await _store(storage, stage, seeded, 1, _drawing("MẶT BẰNG TẦNG 2", "+3.300"))
    await _store(storage, stage, seeded, 2, _drawing("MẶT BẰNG MÁI", "i=30%"))
    if section is not None:
        await _store(storage, stage, seeded, 3, section)
    return stage, seeded


async def _get(client: httpx.AsyncClient, stage: Stage, seeded: ReviewSet) -> dict[str, Any]:
    """Gọi route, khẳng định 200, trả thân."""
    response = await client.get(_path(stage, seeded.drawing_set.id), headers=stage.headers)
    assert response.status_code == 200, response.text
    return dict(response.json())


async def test_drawing_sets_read_building__C01(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Bộ `review` → 200: tầng theo mã hình, một mái có nguồn `roofPlan`, vi phạm theo mã; không ghi gì."""
    stage, seeded = await _house(db_session, local_storage)
    ground, upper, roof_plan = (view.id for view in seeded.views)
    wire = await _get(api_client, stage, seeded)
    proposal = wire["proposal"]
    assert wire["enabled"] is True
    assert [(f["floorId"], f["storeyNo"], f["elevationMm"]) for f in proposal["floors"]] == [
        (ground, 1, 0),
        (upper, 2, 3300),
    ]
    assert proposal["unitSystem"] == {"value": "metric", "confidence": 0.9, "source": "plan", "viewIds": []}
    (roof,) = proposal["roofs"]
    assert roof["levelRef"] == upper
    assert roof["pitchDeg"] == {"value": 16.7, "confidence": 0.8, "source": "roofPlan", "viewIds": [roof_plan]}
    assert (roof["form"]["value"], roof["eaveElevationMm"]["value"], roof["overhangMm"]["value"]) == (
        "gable",
        6600,
        300,
    )
    assert proposal["conflicts"] == []
    unsure = [hit for hit in proposal["violations"] if hit["code"] == "M-18"]
    key = f"M-18|{roof_plan}|convention"
    assert unsure == [
        {"key": key, "code": "M-18", "level": "warning", "floorRefs": [roof_plan], "values": ["convention"]}
    ]
    await db_session.refresh(seeded.drawing_set)
    assert seeded.drawing_set.revision == 0


async def test_stored_set_units_decide_the_unit_system(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """NO-702: bộ đã lưu bằng chứng hệ đơn vị lúc phân tích (`units_*`) → đề xuất dùng đúng quyết định đó (cùng màn
    loại hình), không đếm lại trên mặt bằng + mặt cắt: chữ mặt bằng chỉ có cốt mét mà bộ là imperial thì ra imperial,
    kèm T-06 theo số đã lưu."""
    stage, seeded = await _house(db_session, local_storage)
    seeded.drawing_set.units_metric, seeded.drawing_set.units_imperial = 2, 5
    await db_session.commit()
    proposal = (await _get(api_client, stage, seeded))["proposal"]
    assert proposal["unitSystem"] == {"value": "imperial", "confidence": 0.5, "source": "plan", "viewIds": []}
    assert [hit["values"] for hit in proposal["violations"] if hit["code"] == "T-06"] == [[2, 5]]


async def test_drawing_sets_read_building__C17(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Trường tuỳ chọn không có giá trị → vắng khoá, không `null` (W2): mái chưa có cốt đỉnh, parapet, vật liệu."""
    stage, seeded = await _house(db_session, local_storage)
    (roof,) = (await _get(api_client, stage, seeded))["proposal"]["roofs"]
    assert set(roof) == {"levelRef", "form", "pitchDeg", "quarterTurns", "eaveElevationMm", "overhangMm"}


async def test_reviewed_kind_decides_what_is_read(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Người duyệt đổi hình mái thành "khác" và loại một mặt bằng: mái hết nguồn `roofPlan`, tầng bị loại vắng."""
    stage, seeded = await _house(db_session, local_storage)
    seeded.views[2].kind = "other"
    seeded.views[0].excluded = True
    await db_session.commit()
    proposal = (await _get(api_client, stage, seeded))["proposal"]
    assert [floor["floorId"] for floor in proposal["floors"]] == [seeded.views[1].id]
    assert [(roof["form"]["value"], roof["form"]["source"]) for roof in proposal["roofs"]] == [("flat", "default")]
    assert "M-18" not in {hit["code"] for hit in proposal["violations"]}


async def test_unsure_roof_kind_is_not_a_roof_source(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Hình máy xếp là mái nhưng chưa chắc (< 0,8) và người duyệt chưa chốt: chưa dùng làm nguồn mái."""
    stage, seeded = await _house(db_session, local_storage)
    seeded.views[2].kind_confidence = 0.5
    await db_session.commit()
    (roof,) = (await _get(api_client, stage, seeded))["proposal"]["roofs"]
    assert roof["pitchDeg"]["source"] == "default"


async def test_hip_lines_of_a_sure_roof_view_decide_the_form(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """`machine.roofLines.hint` của hình mái đã chắc là `hip` → dạng mái `hip`, nguồn `roofPlan`, hết câu hỏi M-18;
    hình mái chưa chắc thì nét của nó không được dùng."""
    stage, seeded = await _house(db_session, local_storage)
    roof_plan = seeded.views[2]
    roof_plan.machine = {"roofLines": {"status": "ok", "hint": "hip", "hips": 4}}
    await db_session.commit()
    proposal = (await _get(api_client, stage, seeded))["proposal"]
    assert proposal["roofs"][0]["form"] == {
        "value": "hip",
        "confidence": 0.6,
        "source": "roofPlan",
        "viewIds": [roof_plan.id],
    }
    assert not [hit for hit in proposal["violations"] if hit["code"] == "M-18"]
    roof_plan.kind_confidence = 0.5
    await db_session.commit()
    assert (await _get(api_client, stage, seeded))["proposal"]["roofs"][0]["form"]["source"] != "roofPlan"


@pytest.mark.parametrize(
    ("lines", "decides"),
    [
        ({"hint": "hip", "hips": 2, "ridges": 1}, True),
        ({"hint": "hip", "hips": 2, "ridges": 0}, False),  # hai nét gạch tường chắn mái trên mái bằng (can02)
        ({"hint": "hip", "hips": 2}, False),
        ({"hint": None, "hips": 1, "ridges": 0}, False),
    ],
)
async def test_hip_lines_need_a_ridge_or_a_pyramid(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    lines: dict[str, object],
    decides: bool,
) -> None:
    """Hai nét hip không có nóc không đủ để gọi là mái bốn mái: dạng mái không lấy từ hình mái."""
    stage, seeded = await _house(db_session, local_storage)
    seeded.views[2].machine = {"roofLines": {"status": "ok", **lines}}
    await db_session.commit()
    form = (await _get(api_client, stage, seeded))["proposal"]["roofs"][0]["form"]
    assert (form["source"] == "roofPlan") is decides


async def test_unsure_roof_blocks_reach_the_review_screen(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """`machine.roofLines.sheet` có khối mái chưa chắc cao độ → màn duyệt nhận M-21 mức cảnh báo trên hình mái; khối
    chắc thì không (MAI-02)."""
    stage, seeded = await _house(db_session, local_storage)
    roof_plan = seeded.views[2]
    block = {"box": [0, 0, 9000, 8000], "sides": [[0, 1, 30, 6600], [0, -1, 30, 6600]], "cap": None, "level": True}
    for doubts, expected in ((["level"], [("warning", [roof_plan.id], ["level"])]), ([], [])):
        sheet = {"status": "ok", "fit": 1.0, "axes": {"x": [], "y": []}, "blocks": [block | {"doubts": doubts}]}
        roof_plan.machine = {"roofLines": {"status": "ok", "sheet": sheet}}
        await db_session.commit()
        found = (await _get(api_client, stage, seeded))["proposal"]["violations"]
        assert [(hit["level"], hit["floorRefs"], hit["values"]) for hit in found if hit["code"] == "M-21"] == expected


async def test_crop_decides_which_text_belongs_to_a_view(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Hai hình trên một trang (nửa trái, nửa phải): mỗi hình chỉ nhận chữ trong khung của nó."""
    stage = await make_stage(db_session)
    seeded = await seed_review_set(db_session, local_storage, stage, views=2, pages=1, kind="plan", kind_confidence=0.9)
    seeded.views[0].crop, seeded.views[1].crop = LEFT, HALF
    await db_session.commit()
    texts = [*_drawing("MẶT BẰNG TẦNG 1", "±0.000"), *_drawing("MẶT BẰNG TẦNG 2", "+3.300", x0=1000)]
    await _store(local_storage, stage, seeded, 0, texts)
    floors = (await _get(api_client, stage, seeded))["proposal"]["floors"]
    assert [(f["storeyNo"], f["elevationMm"]) for f in floors] == [(1, 0), (2, 3300)]


async def test_page_without_a_reading_is_a_view_without_text(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Trang không có kết quả đọc trong kho: hình đó ra `NO_TEXT`, cả route không hỏng."""
    stage = await make_stage(db_session)
    seeded = await seed_review_set(db_session, local_storage, stage, views=1, pages=1, kind="plan", kind_confidence=0.9)
    (floor,) = (await _get(api_client, stage, seeded))["proposal"]["floors"]
    assert [question["code"] for question in floor["questions"]] == ["NO_TEXT"]


@pytest.mark.parametrize("status", ["receiving", "analyzing", "failed"])
async def test_set_not_analysed_yet_has_no_proposal(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage, status: str
) -> None:
    """Bộ chưa qua phân tích (chưa có hình, chưa có kết quả đọc): 200 không có khoá `proposal`."""
    stage = await make_stage(db_session)
    seeded = await seed_review_set(db_session, local_storage, stage, status=status)
    assert await _get(api_client, stage, seeded) == {"enabled": True}


async def test_drawing_sets_read_building__disabled(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Công tắc tắt → 200 `{"enabled": false}`, không đọc kho (mẫu N52), không `Retry-After`."""
    stage, seeded = await _house(db_session, local_storage)
    monkeypatch.setenv("DRAWING_SET_ENABLED", "false")
    reset_drawing_set_settings_cache()
    response = await api_client.get(_path(stage, seeded.drawing_set.id), headers=stage.headers)
    assert (response.status_code, response.json()) == (200, {"enabled": False})
    assert "Retry-After" not in response.headers


async def test_drawing_sets_read_building__C06(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Người ngoài dự án → 404 `resource:"project"`."""
    stage, seeded = await _house(db_session, local_storage)
    outsider = await make_user(db_session, role="admin")
    await db_session.commit()
    denied = await api_client.get(_path(stage, seeded.drawing_set.id), headers=headers_of(outsider))
    assert (denied.status_code, denied.json()["resource"]) == (404, "project")


@pytest.mark.parametrize("deleted", [False, True])
async def test_drawing_sets_read_building__C08(
    api_client: httpx.AsyncClient, db_session: AsyncSession, fake_clock: FakeClock, deleted: bool
) -> None:
    """Bộ không có, hay đã xoá mềm → 404 `resource:"drawingSet"`."""
    stage = await make_stage(db_session)
    drawing_set = await make_drawing_set(db_session, project=stage.scene.project, deleted_at=fake_clock.now())
    await db_session.commit()
    response = await api_client.get(_path(stage, drawing_set.id if deleted else MISSING_SET), headers=stage.headers)
    assert (response.status_code, response.json()["resource"]) == (404, "drawingSet")


async def test_reading_past_the_deadline_is_a_retryable_503(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Đọc + tính quá `DEADLINE_S` → 503 `DEPENDENCY_UNAVAILABLE` có `Retry-After`, không nửa kết quả."""
    stage, seeded = await _house(db_session, local_storage)
    monkeypatch.setattr(building_read, "DEADLINE_S", 0.0)
    response = await api_client.get(_path(stage, seeded.drawing_set.id), headers=stage.headers)
    assert (response.status_code, response.json()["code"]) == (503, "DEPENDENCY_UNAVAILABLE")
    assert response.headers["Retry-After"] == str(building_read.RETRY_AFTER_S)


def test_wire_enums_cover_what_the_domain_can_produce() -> None:
    """Mọi nguồn và mức luật của miền nằm trong enum dây — miền thêm giá trị mới thì test này đỏ."""
    assert set(get_args(building.Source)) == set(get_args(BuildingSource.__value__))
    assert set(get_args(rules.RuleLevel.__value__)) == set(get_args(RuleLevel.__value__))
    assert set(get_args(heights.LevelSource)) <= set(get_args(building.Source))  # vào thẳng `Measured.source`
    fields = building.Conflict.model_fields["field"].annotation
    assert set(get_args(fields)) == set(get_args(ConflictField.__value__))


def test_no_proposal_is_an_absent_key() -> None:
    """Không có đề xuất → khoá `proposal` vắng (W2)."""
    assert set_building_out(None).model_dump(by_alias=True) == {"enabled": True}


async def test_set_of_another_project_is_not_found(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Thành viên dự án A hỏi bộ của dự án B qua đường của A → 404 `drawingSet`: không đọc được bộ của dự án khác."""
    stage, _ = await _house(db_session, local_storage)
    _, theirs = await _house(db_session, local_storage)
    response = await api_client.get(_path(stage, theirs.drawing_set.id), headers=stage.headers)
    assert (response.status_code, response.json()["resource"]) == (404, "drawingSet")


@pytest.mark.parametrize(("confidence", "source"), [(0.9, "section"), (0.5, "default")])
async def test_sure_section_feeds_the_level_ladder(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    confidence: float,
    source: str,
) -> None:
    """Mặt cắt chắc loại có ba cốt cho chiều cao tầng trên cùng (nguồn `section`); mặt cắt chưa chắc thì không.

    Khung của hình mặt cắt để trống trong DB (= cả trang).
    """
    stage, seeded = await _house(db_session, local_storage)
    side = seeded.views[2]
    side.kind, side.kind_confidence, side.crop = "section", confidence, None
    await db_session.commit()
    marks = [("±0.000", 1000), ("+3.300", 670), ("+6.600", 340)]
    await _store(local_storage, stage, seeded, 2, [_text(mark, 1500, y - 15, 1620, y + 15) for mark, y in marks])
    proposal = (await _get(api_client, stage, seeded))["proposal"]
    assert [floor["heightSource"] for floor in proposal["floors"]][-1] == source
    assert len(proposal["floors"]) == 2


async def test_set_with_every_view_excluded_proposes_nothing(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Người duyệt loại hết hình: 200 với đề xuất rỗng, không đọc trang nào."""
    stage, seeded = await _house(db_session, local_storage)
    for view in seeded.views:
        view.excluded = True
    await db_session.commit()
    proposal = (await _get(api_client, stage, seeded))["proposal"]
    assert (proposal["floors"], proposal["roofs"], proposal["conflicts"]) == ([], [], [])


async def test_storage_failure_surfaces_as_the_first_error(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kho lỗi tạm thời khi đọc trang: lỗi đầu tiên lan nguyên ra (503 thử lại được), không phải 500 gói nhóm lỗi."""
    stage, seeded = await _house(db_session, local_storage)

    async def down(*_: object) -> list[object]:
        """Kho không đọc được."""
        raise DEPENDENCY_UNAVAILABLE.error(retry_after=3)

    monkeypatch.setattr(building_read, "page_readings", down)
    response = await api_client.get(_path(stage, seeded.drawing_set.id), headers=stage.headers)
    assert (response.status_code, response.json()["code"]) == (503, "DEPENDENCY_UNAVAILABLE")
    assert response.headers["Retry-After"] == "3"


GROUND, UPPER, TOP = "dsv_ground", "dsv_upper", "dsv_top"


def _x(code: str, *values: int | float) -> rules.RuleHit:
    """Một vi phạm nhóm X giữa `UPPER` và `TOP` (số liệu không ra dây)."""
    return rules.RuleHit(code=code, level="warning", floor_refs=(UPPER, TOP), values=values)


def _stack(shift: tuple[int, int] | None, *hits: rules.RuleHit, **overrides: Any) -> FloorStack:
    """Một kết quả chồng tầng đã lưu, tầng dưới `GROUND`, `revisions` (3, 4)."""
    fields: dict[str, Any] = {
        "lower_ref": GROUND,
        "revisions": (3, 4),
        "shift_mm": shift,
        "confidence": 0.79,
        "basis": None if shift is None else "mask",
        "hits": hits,
        "unchecked": ("X-03", "X-04", "X-05"),
    }
    return FloorStack(**(fields | overrides))


def _dumped(**entries: FloorStack) -> dict[str, Any]:
    """`building.stacking` đúng như lượt quét ghi (JSON, camelCase)."""
    return {ref: entry.model_dump(mode="json", by_alias=True) for ref, entry in entries.items()}


async def _stacked(db: AsyncSession, storage: LocalDiskStorage, stacking: Any) -> tuple[Stage, ReviewSet]:
    """Bộ `_house` đã xác nhận, `building.stacking` lưu đúng `stacking` (như lượt quét chồng tầng NHA-11a ghi)."""
    stage, seeded = await _house(db, storage)
    seeded.drawing_set.status, seeded.drawing_set.building = "confirmed", {"stacking": stacking}
    await db.commit()
    return stage, seeded


async def _all_fresh(*_: object) -> frozenset[str]:
    """Thay `stale_uppers`: mọi mục còn khớp tầng hiện tại (luật cũ/mới có test DB thật ở `test_set_stacking.py`)."""
    return frozenset()


async def test_stacking_goes_on_the_wire_trusted_or_not(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NHA-11b: cặp tin được ra kèm độ dời; mục đánh dấu hỏng (X-06, không độ dời) ra `trusted: false`, không
    `shiftMm`. `revisions`, `basis`, `conflict`, `supportBasis`, `error` và số liệu của vi phạm không ra dây."""
    monkeypatch.setattr(building_read, "stale_uppers", _all_fresh)
    sure = _stack((0, 350), _x("X-01", 3128), support_basis="envelope")
    failed = _stack(None, _x("X-06", 0.0, 0), lower_ref=UPPER, confidence=0.0, error="ValueError")
    stage, seeded = await _stacked(db_session, local_storage, _dumped(dsv_upper=sure, dsv_top=failed))
    assert (await _get(api_client, stage, seeded))["stacking"] == {
        UPPER: {
            "lowerRef": GROUND,
            "shiftMm": {"x": 0, "y": 350},
            "confidence": 0.79,
            "trusted": True,
            "hits": ["X-01"],
            "unchecked": ["X-03", "X-04", "X-05"],
        },
        TOP: {
            "lowerRef": UPPER,
            "confidence": 0.0,
            "trusted": False,
            "hits": ["X-06"],
            "unchecked": ["X-03", "X-04", "X-05"],
        },
    }


async def test_bad_stacking_entry_is_dropped_and_stale_entry_is_untrusted(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Một mục lành + một mục hỏng: mục hỏng bị bỏ kèm log nêu `levelRef` và loại lỗi, mục lành vẫn ra. Hình của bộ
    không còn là tầng thật (ở đây: không có tầng nào) → mục lành là cũ: `trusted: false`, `shiftMm` vẫn ra."""
    stored = _dumped(dsv_upper=_stack((0, 350))) | {TOP: {"lowerRef": 1}}
    stage, seeded = await _stacked(db_session, local_storage, stored)
    with caplog.at_level("WARNING", logger="apps.api.drawing_sets.building_read"):
        wire = await _get(api_client, stage, seeded)
    assert list(wire["stacking"]) == [UPPER]
    assert (wire["stacking"][UPPER]["trusted"], wire["stacking"][UPPER]["shiftMm"]) == (False, {"x": 0, "y": 350})
    (record,) = caplog.records
    logged = vars(record)
    assert (record.message, logged["level_ref"], logged["error"]) == ("set_stacking_unreadable", TOP, "ValidationError")


@pytest.mark.parametrize("stacking", [{"dsv_upper": {"lowerRef": 1}}, ["dsv_upper"], "x"])
async def test_unreadable_stacking_is_an_absent_key(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    caplog: pytest.LogCaptureFixture,
    stacking: Any,
) -> None:
    """Không mục nào đọc được (mã mới đổi trường, hay `stacking` không phải map): khoá vắng kèm một dòng log, màn duyệt
    vẫn đọc được đề xuất — không 500 vì một kết quả dẫn xuất."""
    stage, seeded = await _stacked(db_session, local_storage, stacking)
    with caplog.at_level("WARNING", logger="apps.api.drawing_sets.building_read"):
        wire = await _get(api_client, stage, seeded)
    assert "stacking" not in wire
    assert "proposal" in wire
    assert [record.message for record in caplog.records] == ["set_stacking_unreadable"]


async def test_set_without_stacking_has_no_stacking_key(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Bộ chưa được chồng tầng (chưa xác nhận, hay lượt quét chưa tới) → khoá `stacking` vắng (W2)."""
    stage, seeded = await _house(db_session, local_storage)
    assert "stacking" not in await _get(api_client, stage, seeded)


def test_trusted_needs_a_shift_no_x06_and_a_fresh_entry() -> None:
    """`trusted` chỉ khi có độ dời, không X-06 và mục còn khớp tầng hiện tại; FE chỉ xét `trusted`, nên độ dời của cặp
    X-06 vẫn ra (để hiển thị) mà không được áp."""
    proposal = building.propose_building([])
    stacking = {
        "x06": (_stack((10, 20), _x("X-06", 0.5, 0)), True),
        "marker": (_stack(None, _x("X-06", 0.0, 0), error="ValueError"), True),
        "stale": (_stack((10, 20)), False),
        "sure": (_stack((10, 20)), True),
    }
    wire = set_building_out(proposal, None, stacking).model_dump(by_alias=True, exclude_none=True)["stacking"]
    assert {ref: (out["trusted"], out.get("shiftMm")) for ref, out in wire.items()} == {
        "x06": (False, {"x": 10, "y": 20}),
        "marker": (False, None),
        "stale": (False, {"x": 10, "y": 20}),
        "sure": (True, {"x": 10, "y": 20}),
    }


async def test_reviewer_storey_number_drives_the_proposal(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """NHA-20 (NO-584): số tầng người duyệt đặt ở N59 (độ tin 1) vào đề xuất; số máy ghi lúc phân tích (độ tin < 1)
    không ghim gì — số vẫn đọc từ chữ."""
    stage, seeded = await _house(db_session, local_storage)
    ground, upper = seeded.views[0], seeded.views[1]
    ground.storey_no, ground.storey_confidence = 5, 0.9
    upper.storey_no, upper.storey_confidence = 3, USER_CONFIDENCE
    await db_session.commit()
    floors = (await _get(api_client, stage, seeded))["proposal"]["floors"]
    assert [(f["floorId"], f["storeyNo"], f["storeyConfidence"]) for f in floors] == [
        (ground.id, 1, floors[0]["storeyConfidence"]),
        (upper.id, 3, 1.0),
    ]
    assert floors[0]["storeyConfidence"] < 1.0


async def test_two_targeted_plans_on_one_level_are_flagged(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """BUG-67: hai mặt bằng cùng ghi ±0.000, người duyệt gán vào hai tầng mới → T-01 lỗi chồng lấn (N60 chặn); chưa gán
    đích thì chưa báo (có thể là hai bản của một tầng)."""
    stage, seeded = await _house(db_session, local_storage)
    await _store(local_storage, stage, seeded, 1, _drawing("MẶT BẰNG TẦNG 1", "±0.000"))
    first, second = seeded.views[0], seeded.views[1]
    assert "T-01" not in {hit["code"] for hit in (await _get(api_client, stage, seeded))["proposal"]["violations"]}
    for view, level_id in ((first, "L-" + "A" * 20), (second, "L-" + "B" * 20)):
        view.target_mode, view.new_floor_id, view.new_floor_name = "newFloor", level_id, level_id
    await db_session.commit()
    violations = (await _get(api_client, stage, seeded))["proposal"]["violations"]
    overlap = [hit for hit in violations if hit["code"] == "T-01"]
    assert [(hit["level"], set(hit["floorRefs"])) for hit in overlap] == [("error", {first.id, second.id})]


async def test_drawing_sets_read_building__C11(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NHA-20 (NO-591): quá `DRAWING_SET_BUILDING_RATE_LIMIT` lượt đọc của một người → 429 `RATE_LIMITED` +
    `Retry-After`, không đọc kho thêm lần nào."""
    monkeypatch.setenv("DRAWING_SET_BUILDING_RATE_LIMIT", "1")
    reset_drawing_set_settings_cache()
    stage, seeded = await _house(db_session, local_storage)
    await _get(api_client, stage, seeded)
    second = await api_client.get(_path(stage, seeded.drawing_set.id), headers=stage.headers)
    assert (second.status_code, second.json()["code"]) == (429, "RATE_LIMITED")
    assert "retry-after" in second.headers


_UNREADABLE: Final = {"levels": [{"levelRef": 1}], "obsolete": True}
"""`building.decisions` mà mô hình `Decisions` hiện tại không còn đọc được (mã mới đổi trường)."""


async def test_unreadable_decisions_of_a_confirmed_set_are_an_absent_key(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """NHA-20 (NO-607): bộ đã xác nhận mà quyết định lưu không còn khớp mô hình → 200, khoá `decisions` vắng kèm một
    dòng log; đề xuất vẫn ra (không 500 mãi cho bộ đã xác nhận)."""
    stage, seeded = await _house(db_session, local_storage)
    seeded.drawing_set.status, seeded.drawing_set.building = "confirmed", {"decisions": _UNREADABLE}
    await db_session.commit()
    with caplog.at_level("WARNING", logger="apps.api.drawing_sets.building_read"):
        wire = await _get(api_client, stage, seeded)
    assert ("decisions" in wire, "proposal" in wire) == (False, True)
    (record,) = caplog.records
    assert (record.message, vars(record)["set_id"], vars(record)["error"]) == (
        "set_decisions_unreadable",
        seeded.drawing_set.id,
        "ValidationError",
    )


def test_unreadable_decisions_of_an_unconfirmed_set_still_fail() -> None:
    """Bộ chưa xác nhận: quyết định không đọc được vẫn ném, để N60 không xác nhận bằng quyết định đọc thiếu."""
    drawing_set = DrawingSetRow(id="dws_x", status="review", building={"decisions": _UNREADABLE})
    with pytest.raises(ValidationError):
        building_read.stored_decisions(drawing_set)


def _assembled(code: str, *hits: rules.RuleHit, **lower: Any) -> dict[str, Any]:
    """Một mục `building.assembly` (hay `lowerRoofs` khi có `lower`) đúng như lượt ráp ghi (JSON, camelCase)."""
    entry: dict[str, Any] = {
        "level_id": "L-0000000001",
        "run_id": "run_1",
        "revision": 4,
        "height_mm": 3300,
        "code": code,
        "fingerprint": "f" * 32,
        "roof_ids": ("RF-0000000000000001",),
        "hits": hits,
    }
    model = LowerRoof if lower else FloorAssembly
    return model(**(entry | lower)).model_dump(mode="json", by_alias=True)


async def _assembled_set(db: AsyncSession, storage: LocalDiskStorage, **stored: Any) -> tuple[Stage, ReviewSet]:
    """Bộ `_house` đã xác nhận, `building` mang đúng các map kết quả ráp `stored` (`assembly`, `lowerRoofs`)."""
    stage, seeded = await _house(db, storage)
    seeded.drawing_set.status, seeded.drawing_set.building = "confirmed", stored
    await db.commit()
    return stage, seeded


async def test_drawing_sets_read_building__C01_assembly(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """NHA-34 (NO-595/627/662): mã kết quả ráp từng tầng và mã luật ra dây; mái tầng thấp kèm tầng trên che nó và gợi
    ý M-14. Bộ ba, dấu vân, id mái, cờ người xoá, khoá chồng tầng và số liệu của luật không ra dây."""
    m04 = rules.RuleHit(code="M-04", level="warning", floor_refs=(TOP,), values=(9000, 8100))
    m14 = rules.m14_lower_roof((GROUND, UPPER), "SHIFT_UNTRUSTED")
    lower = {"upper_ref": UPPER, "stack_revisions": (3, 4), "shift_mm": None}
    stage, seeded = await _assembled_set(
        db_session,
        local_storage,
        assembly={TOP: _assembled("BUILT", m04), UPPER: _assembled("ROOF_SHAPE_COMPLEX")},
        lowerRoofs={GROUND: _assembled("SHIFT_UNTRUSTED", m14, **lower)},
    )
    wire = await _get(api_client, stage, seeded)
    assert wire["assembly"] == {
        TOP: {"code": "BUILT", "hits": ["M-04"]},
        UPPER: {"code": "ROOF_SHAPE_COMPLEX", "hits": []},
    }
    assert wire["lowerRoofs"] == {GROUND: {"code": "SHIFT_UNTRUSTED", "hits": ["M-14"], "upperRef": UPPER}}


async def test_bad_assembly_entry_is_dropped_and_unknown_keys_are_read(
    api_client: httpx.AsyncClient,
    db_session: AsyncSession,
    local_storage: LocalDiskStorage,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Mục hỏng bị bỏ kèm một log nêu `levelRef` và loại lỗi, mục lành vẫn ra (mẫu `_stored_entries`); khoá lạ do mã
    mới hơn ghi không làm hỏng mục (NO-600). `lowerRoofs` không phải map → khoá vắng kèm một log, không 500."""
    stage, seeded = await _assembled_set(
        db_session,
        local_storage,
        assembly={TOP: _assembled("NO_WALLS") | {"newField": 1}, UPPER: {"code": "BUILT"}},
        lowerRoofs=["x"],
    )
    with caplog.at_level("WARNING", logger="apps.api.drawing_sets.building_read"):
        wire = await _get(api_client, stage, seeded)
    assert wire["assembly"] == {TOP: {"code": "NO_WALLS", "hits": []}}
    assert "lowerRoofs" not in wire
    assert "proposal" in wire
    logged = [(record.message, vars(record)["level_ref"]) for record in caplog.records]
    assert logged == [("set_assembly_unreadable", UPPER), ("set_lower_roofs_unreadable", None)]


async def test_set_without_assembly_has_no_assembly_keys(
    api_client: httpx.AsyncClient, db_session: AsyncSession, local_storage: LocalDiskStorage
) -> None:
    """Bộ chưa ráp (chưa xác nhận, hay lượt ráp chưa tới) hoặc map rỗng → `assembly`, `lowerRoofs` vắng (W2)."""
    stage, seeded = await _assembled_set(db_session, local_storage, assembly={})
    wire = await _get(api_client, stage, seeded)
    assert not {"assembly", "lowerRoofs"} & set(wire)
