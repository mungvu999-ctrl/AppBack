"""Khối trên tờ mái → khối của từng tầng (MAI-01): khớp lưới trục, chọn tầng theo cốt mép, độ đua, tường đỡ khối nổi."""

import math
from typing import Any

import pytest
from pydantic import ValidationError

from packages.domain.drawing_set.roof_sheet import (
    PlanFrame,
    RoofSheet,
    SheetCheck,
    SheetFloors,
    axis_shift,
    check_sheets,
    sheet_blocks,
)

SIZE = (3308, 2339)
MM = 12.7
CROP = (0.1, 0.1, 0.8, 0.8)
CROP_PX = (330, 233)
"""Gốc khung px, cắt nguyên như bước cắt ảnh của lượt chạy tầng."""
AXES_X = (10000.0, 14000.0, 19000.0)
AXES_Y = (8000.0, 12500.0, 16000.0)
PLAN_DX, PLAN_DY = 1200.0, -300.0
"""Mặt bằng đặt lệch tờ mái chừng này trên giấy (mm)."""
FLOORS = SheetFloors({"dwv_1": 0.0, "dwv_2": 3600.0}, "dwv_2")
WALLS = (AXES_X[0], AXES_Y[0], AXES_X[2], AXES_Y[2])


def _shifted(at: tuple[float, float]) -> tuple[float, float]:
    """mm tờ mái → mm lớp của tầng."""
    return at[0] + PLAN_DX - CROP_PX[0] * MM, at[1] + PLAN_DY - CROP_PX[1] * MM


def _block(
    box: tuple[float, float, float, float], *sides: tuple[int, int, float, float], **more: Any
) -> dict[str, Any]:
    """Một khối JSON."""
    return {"box": list(box), "sides": [list(side) for side in sides], "cap": None, "level": True} | more


def _gable(box: tuple[float, float, float, float], eave: float, **more: Any) -> dict[str, Any]:
    """Mái hai dốc 30° nóc ngang."""
    return _block(box, (0, 1, 30.0, eave), (0, -1, 30.0, eave), **more)


MAIN = _gable((9400.0, 7400.0, 19600.0, 16600.0), 6900.0)


def _sheet(*blocks: dict[str, Any], **more: Any) -> RoofSheet:
    """Tờ mái có lưới trục của mặt bằng cùng khung."""
    plan = {
        "fileId": "dwf_1",
        "page": 3,
        "crop": list(CROP),
        "size": list(SIZE),
        "x": [(x + PLAN_DX) / MM / SIZE[0] for x in AXES_X],
        "y": [(y + PLAN_DY) / MM / SIZE[1] for y in AXES_Y],
    }
    raw = {
        "status": "ok",
        "mmPerPx": MM,
        "fit": 1.0,
        "axes": {"x": AXES_X, "y": AXES_Y},
        "blocks": blocks,
        "plans": [plan],
    }
    return RoofSheet.model_validate(raw | more)


def _frame(**more: Any) -> PlanFrame:
    """Khung lớp của tầng, tường nằm trên trục biên."""
    walls = (*_shifted(WALLS[:2]), *_shifted(WALLS[2:]))
    return PlanFrame("dwf_1", 3, CROP, MM, walls)._replace(**more)


def test_block_lands_on_its_floor_in_layer_coordinates() -> None:
    """Khối tờ mái dời theo lưới trục, cao độ thành so với sàn tầng, độ đua bằng quãng mép mái - tường."""
    (block,) = sheet_blocks([_sheet(MAIN)], _frame(), "dwv_2", FLOORS, 3300)
    assert (block.x0_mm, block.y0_mm) == pytest.approx(_shifted((9400, 7400)), abs=1)
    assert (block.x1_mm, block.y1_mm) == pytest.approx(_shifted((19600, 16600)), abs=1)
    assert block.eave_mm == pytest.approx(3300)
    assert block.overhang_mm == pytest.approx(600, abs=1)
    assert block.wall_mm == 0
    assert sheet_blocks([_sheet(MAIN)], _frame(), "dwv_1", FLOORS, 3600) == []


def test_low_block_goes_to_the_floor_below() -> None:
    """Mái hiên có mép dưới sàn tầng trên thuộc tầng dưới; mái thấp hơn mọi sàn thuộc tầng thấp nhất."""
    porch = _block((15000.0, 16000.0, 19000.0, 18500.0), (0, 1, 15.0, 2900.0))
    sheet = _sheet(MAIN, porch)
    assert len(sheet_blocks([sheet], _frame(), "dwv_2", FLOORS, 3300)) == 1
    (low,) = sheet_blocks([sheet], _frame(), "dwv_1", FLOORS, 3600)
    assert low.eave_mm == pytest.approx(2900)
    assert FLOORS.owner(200.0, False) == "dwv_1"


def test_mansard_skirt_around_the_attic_floor_stays_with_it() -> None:
    """Sườn Mansard có mép ngang sàn tầng áp mái vẫn thuộc tầng áp mái."""
    sides = [(dx, dy, 72.0, 3500.0) for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0))]
    (block,) = sheet_blocks(
        [_sheet(_block((9400.0, 7400.0, 19600.0, 16600.0), *sides, cap=6900.0))], _frame(), "dwv_2", FLOORS, 3300
    )
    assert (block.eave_mm, block.cap_mm) == pytest.approx((-100, 3300))


def test_roofs_joined_to_a_mansard_stay_on_its_floor() -> None:
    """Mái hồi nhỏ gắn vào sườn Mansard, mép ngang nhau, đi cùng Mansard; mái đứng riêng thì về tầng dưới."""
    sides = [(dx, dy, 72.0, 4200.0) for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0))]
    mansard = _block((9400.0, 7400.0, 19600.0, 16600.0), *sides, cap=6900.0)
    joined = _gable((19000.0, 9000.0, 21000.0, 12000.0), 4250.0)
    apart = _gable((21500.0, 9000.0, 23500.0, 12000.0), 4250.0)
    sheet = _sheet(mansard, joined, apart)
    assert len(sheet_blocks([sheet], _frame(), "dwv_2", FLOORS, 3300)) == 2
    (low,) = sheet_blocks([sheet], _frame(), "dwv_1", FLOORS, 3600)
    assert low.x0_mm == pytest.approx(_shifted((21500, 0))[0], abs=1)


def test_a_frame_roof_belongs_to_the_attic_floor() -> None:
    """Nhà chữ A: mái 55° có mép dưới sàn tầng áp mái vẫn là mái của tầng áp mái."""
    box = (9400.0, 7400.0, 19600.0, 16600.0)
    frame = _block(box, (0, 1, 55.0, 3400.0), (0, -1, 55.0, 3400.0))
    (block,) = sheet_blocks([_sheet(frame)], _frame(), "dwv_2", FLOORS, 3300)
    assert block.eave_mm == pytest.approx(-200)


def test_single_roof_axis_is_trusted_only_beside_the_walls() -> None:
    """Tờ mái chỉ thấy một trục: nhận khi độ dời ấy đặt mái ngay trên khung tường, không thì bỏ tờ."""
    axes = {"x": [AXES_X[1]], "y": list(AXES_Y)}
    (block,) = sheet_blocks([_sheet(MAIN, axes=axes)], _frame(), "dwv_2", FLOORS, 3300)
    assert block.x0_mm == pytest.approx(_shifted((9400, 0))[0], abs=1)
    far = {"x": [AXES_X[1] + 700], "y": list(AXES_Y)}
    assert sheet_blocks([_sheet(MAIN, axes=far)], _frame(), "dwv_2", FLOORS, 3300) == []


def test_block_without_level_sits_at_the_lower_wall_top() -> None:
    """Mái hiên không ghi cốt: đỉnh ngang đỉnh tường tầng dưới; khối không cốt trùng khối đã có cốt thì bỏ."""
    porch = _block((15000.0, 16700.0, 19000.0, 18500.0), (0, 1, 15.0, 0.0), level=False)
    twin = MAIN | {"level": False}
    (block,) = sheet_blocks([_sheet(MAIN, porch, twin)], _frame(), "dwv_1", FLOORS, 3600)
    assert block.eave_mm == pytest.approx(3600 - 1800 * math.tan(math.radians(15)), abs=1)
    single = SheetFloors({"dwv_1": 0.0}, "dwv_1")
    assert single.below_main() == "dwv_1"


def test_raised_blocks_get_supporting_walls() -> None:
    """Cổ lầu đứng trên mái chính, và mái nâng cao hơn hẳn đỉnh tường, có tường đỡ từ mặt dưới lên."""
    lantern = _gable((12000.0, 10000.0, 17000.0, 14000.0), 9800.0)
    main, top = sheet_blocks([_sheet(MAIN, lantern)], _frame(), "dwv_2", FLOORS, 3300)
    assert main.wall_mm == 0
    under = 6900 + 2600 * math.tan(math.radians(30))
    assert top.wall_mm == pytest.approx(9800 - under, abs=2)
    lifted = MAIN | {"sides": [[0, 1, 3.0, 8800.0]]}
    (alone,) = sheet_blocks([_sheet(lifted)], _frame(), "dwv_2", FLOORS, 3300)
    assert alone.wall_mm == pytest.approx(1900)


def test_second_sheet_only_adds_uncovered_blocks() -> None:
    """Hai tờ mái: tờ lớn trước, tờ kia chỉ thêm khối chưa bị phủ."""
    side = _gable((20000.0, 8000.0, 23000.0, 11000.0), 6900.0)
    found = sheet_blocks([_sheet(side), _sheet(MAIN), _sheet(MAIN)], _frame(), "dwv_2", FLOORS, 3300)
    assert len(found) == 2


@pytest.mark.parametrize(
    ("sheet", "frame", "ref"),
    [
        (_sheet(MAIN, fit=0.5), _frame(), "dwv_2"),
        (_sheet(MAIN, plans=[]), _frame(), "dwv_2"),
        (_sheet(MAIN), _frame(page=4), "dwv_2"),
        (_sheet(MAIN, axes={"x": [1.0], "y": list(AXES_Y)}), _frame(), "dwv_2"),
        (_sheet(MAIN, axes={"x": list(AXES_X), "y": [0.0, 700.0, 1900.0]}), _frame(), "dwv_2"),
        (_sheet(MAIN), _frame(), "dwv_9"),
    ],
    ids=["poor-fit", "no-plan-axes", "other-page", "one-axis", "axes-disagree", "floor-without-level"],
)
def test_unusable_sheet_gives_no_blocks(sheet: RoofSheet, frame: PlanFrame, ref: str) -> None:
    """Không tin được hay không khớp được lưới trục → không khối nào, mái dựng như cũ."""
    assert sheet_blocks([sheet], frame, ref, FLOORS, 3300) == []


def test_axis_shift_prefers_most_axes_then_nearest() -> None:
    """Bước trục đều khớp được ở nhiều chỗ: nhiều trục khớp hơn thắng, hoà thì gần chỗ dự đoán; hai mép tường quanh một
    trục chỉ tính là một trục."""
    even = [0.0, 4000.0, 8000.0]
    assert axis_shift(even, [100.0, 4100.0, 8100.0, 12100.0], 0.0) == pytest.approx(100)
    assert axis_shift(even, [100.0, 4100.0, 8100.0, 12100.0], 4000.0) == pytest.approx(4100)
    assert axis_shift([0.0, 110.0, 220.0], [5000.0, 5110.0, 5220.0], 0.0) is None
    assert axis_shift([], [1.0], 0.0) is None


def test_axis_shift_refuses_a_noisy_grid_but_keeps_the_largest_real_one() -> None:
    """NO-1125: 43 trục (nhiều nhất từng gặp) vẫn khớp; 150 trục từng mất 21,6 s trong giao dịch, nay không khớp."""

    def grid(count: int) -> list[float]:
        """`count` trục bước không đều."""
        return [4000.0 * k + 37.0 * k * k for k in range(count)]

    assert axis_shift(grid(43), [x + 100 for x in grid(43)], 0.0) == pytest.approx(100)
    assert axis_shift(grid(60), [x + 100 for x in grid(60)], 0.0) == pytest.approx(100)
    assert axis_shift(grid(61), [x + 100 for x in grid(60)], 0.0) is None
    assert axis_shift(grid(4), [x + 100 for x in grid(150)], 0.0) == pytest.approx(100)


def test_stored_json_is_validated() -> None:
    """JSONB sai dạng bị từ chối ở biên; khoá lạ của mã mới hơn được bỏ qua."""
    with pytest.raises(ValidationError):
        _sheet(_block((0.0, 0.0, 1.0, 1.0)))
    assert _sheet(MAIN, later=1).fit == 1.0


def _raw(*blocks: dict[str, Any], **more: Any) -> dict[str, Any]:
    """Tờ mái ở dạng JSON lưu trong `machine`."""
    return _sheet(*blocks, **more).model_dump(by_alias=True, mode="json")


def test_check_lists_doubts_of_the_big_blocks_and_the_main_eave() -> None:
    """Gộp nghi ngờ của mọi khối từ 5 % diện tích mái trở lên; cốt mép lấy ở khối lớn nhất."""
    porch = _gable((9400.0, 16600.0, 14000.0, 18600.0), 3000.0, doubts=["pitch"])
    tiny = _gable((9400.0, 1000.0, 10400.0, 2000.0), 3000.0, doubts=["level"])
    assert check_sheets([_raw(MAIN, porch, tiny)]) == SheetCheck(("pitch",), 6900.0)
    assert check_sheets([_raw(MAIN)]) == SheetCheck((), 6900.0)


def test_check_skips_the_eave_of_steep_or_unlevelled_blocks() -> None:
    """Sườn Mansard ôm tường tầng áp mái, hay khối chưa có cốt: không so mép với đỉnh tường."""
    box = (9400.0, 7400.0, 19600.0, 16600.0)
    assert check_sheets([_raw(_block(box, (0, 1, 70.0, 6900.0)))]) == SheetCheck((), None)
    assert check_sheets([_raw(MAIN | {"level": False, "doubts": ["level"]})]) == SheetCheck(("level",), None)


def test_check_tells_unread_sheets_from_misfitting_ones() -> None:
    """Không tờ nào ra khối → `unread`; khối không giải thích được nét vẽ → `shape`; chưa đọc tờ nào → `None`."""
    assert check_sheets([{"status": "noScale"}, "rác"]) == SheetCheck(("unread",), None)
    assert check_sheets([{"status": "tooDense"}]) == SheetCheck(("unread",), None)
    assert check_sheets([{"status": "noScale"}, _raw(MAIN, fit=0.5)]) == SheetCheck(("shape",), None)
    assert check_sheets([]) is None
