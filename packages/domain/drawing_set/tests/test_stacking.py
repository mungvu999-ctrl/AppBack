"""Luật nhóm X kiểm lúc ráp (NHA-11a, thiết kế §3): số đo hình học trên hai lớp tầng đã áp độ dời, và mức từng luật.

Độ dời đưa ra trực tiếp (không chạy phép chồng): phần chồng có test riêng ở `packages/vision/stacking`. Tầng trên dựng
bằng `house(dx=-sx, dy=-sy)`, nên áp độ dời `(sx, sy)` là đặt nó đúng lên tầng dưới.
"""

from collections.abc import Sequence

import pytest

from packages.domain.drawing_set.rules import RULES, x01_overhang, x02_support, x03_stairs, x06_shift
from packages.domain.drawing_set.stacking import (
    UNCHECKABLE,
    FloorStack,
    StackConflict,
    check_pair,
    overhang_mm,
    stair_boxes,
    stair_iou,
    support,
)
from packages.domain.spatial.model import Point, Segment, SpatialLayer
from packages.testing.factories.stacking import HOUSE_ROOMS, HOUSE_WALLS, XY, WallKind, house, stair

LOW, UP = "L-0000000001", "L-0000000002"
SHIFT = (1200, -800)


def _floors(
    walls: Sequence[tuple[XY, XY, WallKind, int]] = HOUSE_WALLS,
    rooms: Sequence[tuple[tuple[XY, XY], str]] = HOUSE_ROOMS,
) -> tuple[SpatialLayer, SpatialLayer]:
    """Tầng dưới gốc và tầng trên dời `-SHIFT`, với tường/phòng thay bằng `walls`/`rooms` (ca vi phạm)."""
    lower, _ = house(LOW)
    top, _ = house(UP, dx=-SHIFT[0], dy=-SHIFT[1], suffix="U", walls=walls, rooms=rooms)
    return lower, top


def test_rule_table_lists_the_x_rules_it_checks() -> None:
    """X-01, X-02, X-03, X-06 là Cảnh báo; X-04, X-05 chưa có hàm nên không nằm trong bảng mà trong `UNCHECKABLE`."""
    assert {RULES[code].level for code in ("X-01", "X-02", "X-03", "X-06")} == {"warning"}
    assert (RULES["X-01"].tolerance, RULES["X-02"].tolerance) == (1500, 150)
    assert UNCHECKABLE == ("X-04", "X-05")
    assert not {"X-04", "X-05"} & set(RULES)


@pytest.mark.parametrize(("depth", "hit"), [(0, False), (1500, False), (1501, True)])
def test_x01_allows_a_console_up_to_one_and_a_half_metres(depth: int, hit: bool) -> None:
    """X-01: vượt ≤ 1 500 mm là ban công/console; vượt hơn là vi phạm, kèm bề sâu."""
    found = x01_overhang(("v1", "v2"), depth)
    assert (found is not None) == hit
    if found is not None:
        assert (found.code, found.level, found.floor_refs, found.values) == ("X-01", "warning", ("v1", "v2"), (1501,))


@pytest.mark.parametrize(("percent", "hit"), [(100, False), (70, False), (69, True), (0, True)])
def test_x02_needs_seventy_percent_of_the_bearing_walls_supported(percent: int, hit: bool) -> None:
    """X-02: ≥ 70 % chiều dài tường chịu lực tầng trên có tường bên dưới; vi phạm kèm tỉ lệ và loại tường đã xét."""
    found = x02_support(("v1", "v2"), percent, "envelope")
    assert (found is not None) == hit
    if found is not None:
        assert found.values == (percent, "envelope")


@pytest.mark.parametrize(("iou", "hit"), [(1.0, False), (0.5, False), (0.49, True)])
def test_x03_needs_the_stairs_to_overlap_by_half(iou: float, hit: bool) -> None:
    """X-03: IoU ô thang ≥ 0,5 sau khi áp độ dời."""
    found = x03_stairs(("v1", "v2"), iou)
    assert (found is not None) == hit
    if found is not None:
        assert found.values == (0.49,)


@pytest.mark.parametrize(
    ("confidence", "conflicts", "hit"), [(0.9, 0, False), (0.7, 0, False), (0.69, 0, True), (0.95, 1, True)]
)
def test_x06_wants_a_confident_shift_without_conflict(confidence: float, conflicts: int, hit: bool) -> None:
    """X-06: độ tin < 0,7 hay có đầu mối xung đột → cảnh báo, kèm độ tin và số xung đột."""
    found = x06_shift(("v1", "v2"), confidence, conflicts)
    assert (found is not None) == hit
    if found is not None:
        assert found.values == (confidence, conflicts)


def test_stair_boxes_prefer_stairwell_rooms_then_stair_furniture() -> None:
    """Ô thang = khung phòng `stairwell`; tầng không có phòng thang thì lấy đồ `stair`; không có gì → rỗng."""
    lower, _ = house(LOW)
    assert stair_boxes(lower) == ((4700.0, 0.0, 7000.0, 3000.0),)
    rooms = [item for item in HOUSE_ROOMS if item[1] != "stairwell"]
    bare, _ = house(LOW, rooms=rooms)
    assert stair_boxes(bare) == ()
    furnished = bare.model_copy(update={"furniture": (stair(LOW, 1, ((100, 200), (1100, 3200))),)})
    assert stair_boxes(furnished) == ((100.0, 200.0, 1100.0, 3200.0),)


def test_overhang_is_zero_for_the_same_outline_and_measures_a_cantilever() -> None:
    """X-01: cùng đường bao → 0; một phòng nhô 2,5 m (hay 1,2 m) ra khỏi tầng dưới → bề sâu đó (± 1 điểm làm tròn)."""
    lower, top = _floors()
    assert overhang_mm(lower, top, SHIFT) == 0
    for depth in (2500, 1200):
        _, wide = _floors(rooms=(*HOUSE_ROOMS, (((12000, 0), (12000 + depth, 4000)), "bedroom")))
        assert abs((overhang_mm(lower, wide, SHIFT) or 0) - depth) <= 1


def test_overhang_is_unknown_without_rooms() -> None:
    """X-01 không đo được khi một tầng không có phòng nào."""
    lower, top = _floors(rooms=())
    assert overhang_mm(lower, top, SHIFT) is None
    assert overhang_mm(top, lower, SHIFT) is None


def test_support_counts_the_bearing_walls_that_stand_on_lower_walls() -> None:
    """X-02: cùng tường → 100 %; tường chịu lực dời sang chỗ không có tường dưới → tỉ lệ thấp."""
    lower, top = _floors()
    assert support(lower, top, SHIFT) == (100, "loadBearing")
    moved = [(a, b, k, t) if k != "loadBearing" else ((10000, 0), (10000, 9000), k, t) for a, b, k, t in HOUSE_WALLS]
    _, loose = _floors(walls=moved)
    percent, basis = support(lower, loose, SHIFT) or (100, "")
    assert basis == "loadBearing"
    assert percent < 70


def test_support_falls_back_to_the_envelope_and_needs_walls() -> None:
    """X-02: tầng trên không có tường chịu lực → xét tường bao; không có tường nào để xét → không đo được."""
    lower, _ = house(LOW)
    plain: list[tuple[XY, XY, WallKind, int]] = [
        (a, b, "partition" if k == "loadBearing" else k, t) for a, b, k, t in HOUSE_WALLS
    ]
    _, top = _floors(walls=plain)
    assert support(lower, top, SHIFT) == (100, "envelope")
    _, empty = _floors(walls=[(a, b, "partition", t) for a, b, _, t in HOUSE_WALLS])
    assert support(lower, empty, SHIFT) is None
    _, bare = _floors(walls=())
    assert support(bare, top, SHIFT) is None


def test_support_ignores_bearing_walls_of_zero_length() -> None:
    """Tường dài 0 lọt qua mô hình (dựng không kiểm) → X-02 không đo được, không chia cho 0."""
    lower, top = _floors()
    point = Point(x=4700, y=0)
    flat = tuple(
        w.model_copy(update={"centreline": Segment.model_construct(start=point, end=point)})
        if w.kind == "loadBearing"
        else w
        for w in top.walls
    )
    assert support(lower, top.model_copy(update={"walls": flat}), SHIFT) is None


def test_stair_iou_after_the_shift() -> None:
    """X-03: thang trùng → 1,0; thang tầng trên dời sang góc khác → 0; một tầng không có thang → không đo được."""
    lower, top = _floors()
    assert stair_iou(lower, top, SHIFT) == 1.0
    rooms = [item if item[1] != "stairwell" else (((9000, 6000), (11300, 9000)), "stairwell") for item in HOUSE_ROOMS]
    _, moved = _floors(rooms=rooms)
    assert stair_iou(lower, moved, SHIFT) == 0.0
    _, none = _floors(rooms=[item for item in HOUSE_ROOMS if item[1] != "stairwell"])
    assert stair_iou(lower, none, SHIFT) is None


def test_check_pair_passes_a_well_stacked_house() -> None:
    """Độ dời tin được, nhà chồng đúng → không vi phạm; chỉ X-04, X-05 là chưa kiểm được."""
    lower, top = _floors()
    assert check_pair(("v1", "v2"), lower, top, SHIFT, 0.93, conflicts=0) == ((), UNCHECKABLE, "loadBearing")


@pytest.mark.parametrize(("shift", "confidence", "conflicts"), [(None, 0.0, 0), (SHIFT, 0.6, 0), (SHIFT, 0.93, 2)])
def test_check_pair_stops_at_x06_when_the_shift_is_not_trusted(
    shift: tuple[int, int] | None, confidence: float, conflicts: int
) -> None:
    """X-06 vi phạm (không trả lời, độ tin thấp, xung đột) → X-01…X-03 không kiểm (độ dời sai sẽ báo nhầm)."""
    lower, top = _floors()
    hits, unchecked, basis = check_pair(("v1", "v2"), lower, top, shift, confidence, conflicts=conflicts)
    assert [hit.code for hit in hits] == ["X-06"]
    assert (unchecked, basis) == (("X-01", "X-02", "X-03", *UNCHECKABLE), None)


def test_check_pair_hides_a_real_overhang_behind_a_low_confidence() -> None:
    """Tầng trên nhô thật 3 m nhưng độ tin 0,6 → chỉ X-06; X-01 không báo vì độ dời chưa tin."""
    _, top = _floors(rooms=(*HOUSE_ROOMS, (((12000, 0), (15000, 4000)), "bedroom")))
    lower, _ = house(LOW)
    hits, unchecked, _ = check_pair(("v1", "v2"), lower, top, SHIFT, 0.6, conflicts=0)
    assert [hit.code for hit in hits] == ["X-06"]
    assert "X-01" in unchecked


@pytest.mark.parametrize(("depth", "codes"), [(1450, []), (1550, ["X-01"])])
def test_check_pair_near_the_console_limit(depth: int, codes: list[str]) -> None:
    """X-01 quanh ngưỡng 1 500 mm qua cả đường đo: nhô 1 450 mm đạt, 1 550 mm vi phạm."""
    lower, _ = house(LOW)
    _, top = _floors(rooms=(*HOUSE_ROOMS, (((12000, 0), (12000 + depth, 4000)), "bedroom")))
    hits, _, _ = check_pair(("v1", "v2"), lower, top, SHIFT, 0.93, conflicts=0)
    assert [hit.code for hit in hits] == codes


def test_check_pair_records_that_x02_used_the_envelope() -> None:
    """Tầng trên không có tường chịu lực: X-02 đạt trên tường bao và kết quả ghi rõ loại tường đã xét."""
    plain: list[tuple[XY, XY, WallKind, int]] = [
        (a, b, "partition" if k == "loadBearing" else k, t) for a, b, k, t in HOUSE_WALLS
    ]
    lower, top = _floors(walls=plain)
    assert check_pair(("v1", "v2"), lower, top, SHIFT, 0.93, conflicts=0).support_basis == "envelope"


def test_check_pair_reports_each_violation() -> None:
    """Tầng trên nhô 3 m, tường chịu lực không gối, thang lệch → X-01, X-02, X-03 cùng lúc."""
    lower, _ = house(LOW)
    walls = [(a, b, k, t) if k != "loadBearing" else ((10000, 0), (10000, 9000), k, t) for a, b, k, t in HOUSE_WALLS]
    rooms = [item if item[1] != "stairwell" else (((9000, 6000), (11300, 9000)), "stairwell") for item in HOUSE_ROOMS]
    rooms.append((((12000, 0), (15000, 4000)), "bedroom"))
    _, top = _floors(walls=walls, rooms=rooms)
    hits, unchecked, _ = check_pair(("v1", "v2"), lower, top, SHIFT, 0.93, conflicts=0)
    assert [hit.code for hit in hits] == ["X-01", "X-02", "X-03"]
    assert unchecked == UNCHECKABLE


def test_check_pair_lists_what_it_could_not_measure() -> None:
    """Không phòng (X-01), không tường để xét (X-02), không thang (X-03) → ghi vào danh sách chưa kiểm được."""
    lower, top = _floors(walls=(), rooms=())
    assert check_pair(("v1", "v2"), lower, top, SHIFT, 0.93, conflicts=0) == (
        (),
        ("X-01", "X-02", "X-03", *UNCHECKABLE),
        None,
    )


def test_floor_stack_round_trips_through_json() -> None:
    """Kết quả lưu ở `building.stacking` đọc lại đúng như ghi (khoá camelCase, bộ trục thiếu là `null`)."""
    stored = FloorStack(
        lower_ref="v1",
        revisions=(3, 4),
        shift_mm=SHIFT,
        confidence=0.62,
        basis="mask",
        conflict=(StackConflict(cue="grid", shift_mm=(900, None)),),
        hits=(),
        unchecked=UNCHECKABLE,
    )
    dumped = stored.model_dump(mode="json", by_alias=True)
    assert dumped["shiftMm"] == [1200, -800]
    assert dumped["conflict"] == [{"cue": "grid", "shiftMm": [900, None]}]
    assert FloorStack.model_validate(dumped) == stored
