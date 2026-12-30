"""`jambs.settle_openings`: trang vẽ tổng hợp 10 mm/px, tường tô đen dày 220 mm, kính và cánh lùa là nét 1 px (CUA-01).

Tường trên `TOP` mang bốn cửa sổ chắc chắn để trang qua cổng mực đậm; mỗi ca vẽ thứ cần thử trên tường `ROW`.
"""

import math
from dataclasses import dataclass, field
from typing import Literal

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from apps.worker.pipeline_build.jambs import settle_openings
from apps.worker.pipeline_build.residual import PageRaster
from apps.worker.pipeline_build.tests.helpers import build_wrapped
from packages.ml_contracts.artifacts import BoxPx, DetectionPx, PointPx, TextPx, WallPx
from packages.testing.fixtures.clock import FakeClock

SIZE = 700
MM = 10.0
HALF = 11
TOP = 60
ROW = 300
WINDOWS = ((90, 190), (240, 340), (390, 490), (540, 640))
Label = Literal["door", "double_door", "window"]


def _box(x0: float, y0: float, x1: float, y1: float) -> BoxPx:
    return BoxPx(x_min=x0, y_min=y0, x_max=x1, y_max=y1)


def _wall(x0: float, y0: float, x1: float, y1: float, thickness: float = 2 * HALF) -> WallPx:
    return WallPx(start=PointPx(x=x0, y=y0), end=PointPx(x=x1, y=y1), thickness_px=thickness, confidence=0.9)


@dataclass
class Plan:
    """Trang và kết quả mô hình của một ca; `solid`/`line` vẽ nét, `box`/`tag` thêm hộp dò và chữ OCR."""

    gray: NDArray[np.uint8] = field(default_factory=lambda: np.full((SIZE, SIZE), 255, np.uint8))
    mask: NDArray[np.bool_] = field(default_factory=lambda: np.zeros((SIZE, SIZE), np.bool_))
    walls: list[WallPx] = field(default_factory=list)
    boxes: list[DetectionPx] = field(default_factory=list)
    texts: list[TextPx] = field(default_factory=list)

    def solid(self, x0: int, x1: int, y: int = ROW) -> None:
        """Tường đen ngang tim `y`."""
        self.gray[y - HALF : y + HALF + 1, x0 : x1 + 1] = 0
        self.mask[y - HALF : y + HALF + 1, x0 : x1 + 1] = True

    def line(self, x0: int, x1: int, *offsets: int, y: int = ROW) -> None:
        """Nét ngang 1 px ở các độ lệch `offsets` so với tim `y`."""
        for offset in offsets:
            self.gray[y + offset, x0 : x1 + 1] = 0

    def box(self, label: Label, x0: float, x1: float, confidence: float, y: float = ROW) -> None:
        """Hộp dò dẹt trên tường ngang tim `y`."""
        box = _box(x0, y - HALF, x1, y + HALF)
        self.boxes.append(DetectionPx(label=label, box=box, confidence=confidence))

    def tag(self, text: str, x: float, y: float) -> None:
        """Chữ 20x12 px tâm `(x, y)`."""
        self.texts.append(TextPx(text=text, box=_box(x - 10, y - 6, x + 10, y + 6), confidence=0.9))

    def settle(self, *, vertical: bool = False) -> tuple[list[WallPx], list[DetectionPx]]:
        """Chạy `settle_openings`; `vertical` chuyển vị cả trang rồi chuyển vị kết quả về."""
        gray = self.gray.T.copy() if vertical else self.gray
        page = PageRaster(gray=gray, walls=self.mask.T.copy() if vertical else self.mask)
        walls, boxes, texts = self.walls, self.boxes, self.texts
        if vertical:
            walls, boxes = [_flip_wall(w) for w in walls], [_flip(b) for b in boxes]
            texts = [t.model_copy(update={"box": _flip_box(t.box)}) for t in texts]
        settled, found, _ = settle_openings(tuple(walls), tuple(boxes), texts, page, MM)
        if vertical:
            return [_flip_wall(w) for w in settled], [_flip(b) for b in found]
        return list(settled), list(found)


def _flip_box(box: BoxPx) -> BoxPx:
    return _box(box.y_min, box.x_min, box.y_max, box.x_max)


def _flip(det: DetectionPx) -> DetectionPx:
    return det.model_copy(update={"box": _flip_box(det.box)})


def _flip_wall(wall: WallPx) -> WallPx:
    return _wall(wall.start.y, wall.start.x, wall.end.y, wall.end.x, wall.thickness_px)


def _window_wall(plan: Plan, y: int, *, tagged: bool = False) -> None:
    """Tường ngang tim `y` có bốn cửa sổ bốn nét tin 0,9; `tagged` in thêm nhãn S1 cạnh mỗi cửa."""
    plan.walls.append(_wall(40, y, 660, y))
    plan.solid(40, 660, y)
    for low, high in WINDOWS:
        plan.gray[y - HALF : y + HALF + 1, low : high + 1] = 255
        plan.line(low, high, -HALF, -3, 3, HALF, y=y)
        plan.box("window", low, high, 0.9, y)
        if tagged:
            plan.tag("S1", (low + high) / 2, y + 40)


def _plan(*, tagged: bool = False) -> Plan:
    """Trang có tường trên và bốn cửa sổ của nó."""
    plan = Plan()
    _window_wall(plan, TOP, tagged=tagged)
    return plan


def _sides(plan: Plan, low: int, high: int) -> None:
    """Hai khúc tường `ROW` hai bên khe `[low, high]`, vẽ và mô hình cùng thấy."""
    for x0, x1 in ((40, low), (high, 660)):
        plan.solid(x0, x1)
        plan.walls.append(_wall(x0, ROW, x1, ROW))


def _panels(plan: Plan, low: int, high: int) -> None:
    """Hai tấm lùa so le trong khe: mỗi tấm hai nét, chung hàng giữa."""
    middle = (low + high) // 2
    plan.line(low, middle, -6, 0)
    plan.line(middle, high, 0, 6)


def _row(found: list[DetectionPx], y: float = ROW) -> list[tuple[str, int, int]]:
    """Ô mở trên tường tim `y`: `(nhãn, mép trái, mép phải)`."""
    rows = [(d.label, round(d.box.x_min), round(d.box.x_max)) for d in found if d.box.y_min <= y <= d.box.y_max]
    return sorted(rows, key=lambda item: item[1])


@pytest.mark.parametrize("vertical", [False, True])
def test_settle__wide_slide_box_grows_to_both_jambs(vertical: bool) -> None:
    """Hộp ôm 1/3 cửa lùa 4 m → nới tới hai má; khe > 2,4 m không tường nào nối thì thêm tường qua khe."""
    plan = _plan()
    _sides(plan, 150, 550)
    _panels(plan, 150, 550)
    plan.box("door", 160, 300, 0.5)
    walls, found = plan.settle(vertical=vertical)
    ((label, low, high),) = _row(found)
    assert (label, abs(low - 150) <= 2, abs(high - 550) <= 2) == ("door", True, True)
    assert [w for w in walls if w.start.y == ROW and min(w.start.x, w.end.x) < 200 and max(w.start.x, w.end.x) > 500]


def test_settle__two_boxes_in_one_gap_become_one() -> None:
    """Hai hộp ở hai đầu cùng một cửa lùa → một ô, nhãn của hộp tin cao hơn."""
    plan = _plan()
    _sides(plan, 150, 550)
    _panels(plan, 150, 550)
    plan.box("window", 420, 540, 0.45)
    plan.box("door", 160, 300, 0.6)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["door"]


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize(
    ("label", "confidence", "low", "expected"),
    [
        ("door", 0.76, 300, "door"),
        ("door", 0.4, 300, "window"),
        ("door", 0.76, 440, "window"),
        ("bed", 0.76, 300, "window"),
    ],
)
def test_settle__front_door_between_glass_panels(
    vertical: bool, label: str, confidence: float, low: int, expected: str
) -> None:
    """Khe 3,2 m: hai ô kính hai bên, cửa hai cánh ở giữa có hộp ôm cả cung → cả khe là cửa đi, không phải cửa sổ.
    Hộp cửa kém tin, nằm lệch ra ngoài khe hay hộp đồ đạc thì giữ cửa sổ."""
    plan = _plan()
    _sides(plan, 200, 520)
    for offset in (-8, 0, 8):
        plan.line(200, 300, offset)
        plan.line(420, 520, offset)
    plan.line(300, 420, 8)  # ngưỡng cửa
    plan.box("window", 200, 300, 0.85)
    plan.box("window", 420, 520, 0.89)
    plan.boxes.append(DetectionPx(label=label, box=_box(low, ROW - 80, low + 120, ROW + HALF), confidence=confidence))
    found = [d for d in plan.settle(vertical=vertical)[1] if d.box.y_max - d.box.y_min < 40]
    assert [name for name, x0, x1 in _row(found) if x1 - x0 > 250] == [expected]


def test_settle__box_that_fits_keeps_model_edges() -> None:
    plan = _plan()
    _sides(plan, 200, 300)
    plan.box("door", 197, 303, 0.9)
    assert _row(plan.settle()[1]) == [("door", 197, 303)]


@pytest.mark.parametrize("vertical", [False, True])
def test_settle__missed_slide_is_added(vertical: bool) -> None:
    """Khe 3 m có hai tấm lùa, mô hình không cho hộp nào → cửa đi tin 0,5."""
    plan = _plan(tagged=True)
    _sides(plan, 200, 500)
    _panels(plan, 200, 500)
    _, found = plan.settle(vertical=vertical)
    assert [label for label, _, _ in _row(found)] == ["door"]
    assert [d.confidence for d in found if d.box.y_min <= ROW <= d.box.y_max] == [0.5]


@pytest.mark.parametrize(
    ("offsets", "tagged", "expected"),
    [
        pytest.param((), False, [], id="void"),
        pytest.param((0,), False, [], id="one-line"),
        pytest.param((-5, 5), False, ["window"], id="two-lines"),
        pytest.param((-5, 5), True, [], id="two-lines-untagged-railing"),
        pytest.param((-8, 0, 8), True, ["window"], id="three-lines-glass"),
    ],
)
def test_settle__missed_gap_needs_drawn_glass(offsets: tuple[int, ...], tagged: bool, expected: list[str]) -> None:
    """Khe trống hay một nét không thành cửa; hai nét là cửa sổ, trừ trang gắn nhãn (lan can không có nhãn)."""
    plan = _plan(tagged=tagged)
    _sides(plan, 200, 400)
    plan.line(200, 400, *offsets)
    assert [label for label, _, _ in _row(plan.settle()[1])] == expected


@pytest.mark.parametrize(("tag", "expected"), [("D9", ["door"]), ("S2", ["window"]), ("LAN CAN", []), ("P1", [])])
def test_settle__missed_gap_takes_the_tag_beside_it(tag: str, expected: list[str]) -> None:
    plan = _plan(tagged=True)
    _sides(plan, 200, 300)
    plan.line(200, 300, 0)
    plan.tag(tag, 250, ROW + 40)
    assert [label for label, _, _ in _row(plan.settle()[1])] == expected


def test_settle__tag_does_not_claim_a_very_wide_gap() -> None:
    """Nhãn của cửa kề không biến khoảng sân 4 m có một nét chạy qua thành cửa."""
    plan = _plan(tagged=True)
    _sides(plan, 150, 550)
    plan.line(150, 550, 0)
    plan.tag("D6", 300, ROW + 40)
    assert _row(plan.settle()[1]) == []


@pytest.mark.parametrize(("tagged", "kept"), [(True, 0), (False, 1)])
def test_settle__untagged_railing_dropped_only_on_tagged_page(tagged: bool, kept: int) -> None:
    """Hộp cửa kém tin trên lan can hai nét: trang nhãn đủ mọi cửa thì bỏ, trang không nhãn thì giữ cho người duyệt."""
    plan = _plan(tagged=tagged)
    _sides(plan, 200, 400)
    plan.line(200, 400, -5, 5)
    plan.box("door", 200, 400, 0.45)
    assert len(_row(plan.settle()[1])) == kept


def test_settle__thin_rail_read_at_the_edge_survives_the_solid_ink_check() -> None:
    """Lan can `edge_rails` đọc được chỉ có nét mảnh: không bị bỏ như vách kính ở bước xét tường."""
    plan = _plan()
    _sides(plan, 200, 300)
    front = ROW + 150
    plan.line(100, 400, -5, 5, y=front)
    for x in (100, 390):
        plan.gray[ROW + HALF : front + 6, [x, x + 10]] = 0
    assert any(wall.start.y == wall.end.y == pytest.approx(front, abs=1) for wall in plan.settle()[0])


@pytest.mark.parametrize(
    ("text", "confidence", "expected"),
    [
        pytest.param("D2", 0.5, ["door"], id="tag-wins"),
        pytest.param("BAN CONG (D2", 0.5, ["door"], id="tag-glued-to-text"),
        pytest.param("D2", 0.9, ["window"], id="sure-box-stays"),
        pytest.param("LAM GỖ", 0.5, [], id="louvre"),
        pytest.param("LAM GỖ", 0.9, ["window"], id="louvre-beside-sure-box"),
    ],
)
def test_settle__text_beside_box_sets_its_kind(text: str, confidence: float, expected: list[str]) -> None:
    plan = _plan(tagged=True)
    _sides(plan, 200, 400)
    plan.line(200, 400, 0)
    plan.box("window", 200, 400, confidence)
    plan.tag(text, 300, ROW + 40)
    assert [label for label, _, _ in _row(plan.settle()[1])] == expected


def test_settle__glass_is_not_renamed_by_a_door_tag() -> None:
    """Nhãn D của cửa kề nằm sát cửa sổ bốn nét → vẫn là cửa sổ."""
    plan = _plan(tagged=True)
    _sides(plan, 200, 300)
    plan.line(200, 300, -HALF, -3, 3, HALF)
    plan.box("window", 200, 300, 0.6)
    plan.tag("D1", 250, ROW + 40)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["window"]


@pytest.mark.parametrize("tagged", [True, False])
def test_settle__glass_called_door_becomes_window(tagged: bool) -> None:
    """Vách kính bốn nét, mô hình cho hai hộp và "door" tin hơn, không nhãn nào cạnh → nét quyết: một cửa sổ."""
    plan = _plan(tagged=tagged)
    _sides(plan, 200, 360)
    plan.line(200, 360, -HALF, -3, 3, HALF)
    plan.box("door", 200, 360, 0.56)
    plan.box("window", 200, 360, 0.46)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["window"]


@pytest.mark.parametrize("tight", [0, 2])
def test_settle__glass_beats_even_a_sure_door(tight: int) -> None:
    """Bốn nét kính chạy suốt khe: hộp cửa đi tin 0,9 vẫn thành cửa sổ, kể cả khi hộp ôm hụt hai nét ngoài cùng."""
    plan = _plan()
    _sides(plan, 200, 360)
    plan.line(200, 360, -HALF, -3, 3, HALF)
    box = _box(200, ROW - HALF + tight, 360, ROW + HALF - tight)
    plan.boxes.append(DetectionPx(label="door", box=box, confidence=0.9))
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["window"]


@pytest.mark.parametrize(
    ("tag", "frame", "tip", "expected"),
    [("", False, 310, "door"), ("S1", False, 310, "window"), ("", True, 310, "window"), ("", False, 293, "window")],
    ids=["khong-nhan", "nhan-cua-so", "co-khung", "khong-goi-nhau"],
)
def test_settle__lapped_leaves_beat_a_sure_window(tag: str, frame: bool, tip: int, expected: str) -> None:
    """Hộp cửa sổ tin 0,9 mà khe chỉ có hai cánh lùa gối nhau → cửa đi; có nhãn S1, có nét khung hay hai nét không
    chạm tim khe thì giữ cửa sổ."""
    plan = _plan(tagged=True)
    _sides(plan, 200, 400)
    plan.line(200, tip, -6)
    plan.line(600 - tip, 400, 6)
    if frame:
        plan.line(200, 400, -HALF, HALF)
    if tag:
        plan.tag(tag, 300, ROW + 40)
    plan.box("window", 200, 400, 0.9)
    assert [label for label, _, _ in _row(plan.settle()[1])] == [expected]


@pytest.mark.parametrize("tight", [0, 2])
@pytest.mark.parametrize(("tag", "confidence"), [("D1", 0.7), ("", 0.5)], ids=["nhan-cua-di", "khong-nhan"])
def test_settle__glass_keeps_an_unsure_window(tight: int, tag: str, confidence: float) -> None:
    """Đủ nét kính thì nhãn D1 của cửa bên cạnh, hay thiếu nhãn, không đổi, không bỏ cửa sổ; hộp ôm hụt mép cũng vậy."""
    plan = _plan(tagged=True)
    _sides(plan, 200, 360)
    plan.line(200, 360, -HALF, -3, 3, HALF)
    box = _box(200, ROW - HALF + tight, 360, ROW + HALF - tight)
    plan.boxes.append(DetectionPx(label="window", box=box, confidence=confidence))
    if tag:
        plan.tag(tag, 280, ROW + 40)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["window"]


def _swing(plan: Plan, low: int, high: int) -> None:
    """Cánh mở vuông góc ở má `low` và cung tới má `high`, phía dưới tường."""
    radius, foot = high - low, ROW + HALF
    plan.gray[foot : foot + radius, low : low + 2] = 0
    page = np.ascontiguousarray(plan.gray)
    cv2.ellipse(page, (low, foot), (radius, radius), 0, 0, 90, 0, 1)
    plan.gray = page


@pytest.mark.parametrize(("confidence", "tag"), [(0.9, ""), (0.65, ""), (0.9, "S1")])
@pytest.mark.parametrize("vertical", [False, True])
def test_settle__sliding_door_in_a_frame_stays_a_door(confidence: float, tag: str, vertical: bool) -> None:
    """Hai cánh lùa giữa hai ray và nét giữa chạy suốt: đủ ba nét như cửa sổ nhưng đọc được cánh thì vẫn là cửa đi,
    kể cả khi hộp đủ tin đứng cạnh nhãn S1 của ô kề."""
    plan = _plan(tagged=bool(tag))
    if tag:
        plan.tag(tag, 300, ROW + 40)
    _sides(plan, 200, 400)
    plan.line(200, 400, -HALF, 0, HALF)
    plan.line(200, 305, -6)
    plan.line(295, 400, 6)
    plan.box("door", 200, 400, confidence)
    assert [label for label, _, _ in _row(plan.settle(vertical=vertical)[1])] == ["door"]


@pytest.mark.parametrize("confidence", [0.9, 0.5])
def test_settle__swing_door_with_a_three_line_sill_stays_a_door(confidence: float) -> None:
    """Ngưỡng cửa vẽ ba nét suốt khe, cung và cánh rõ: hộp cửa đi, kể cả kém tin, không thành cửa sổ."""
    plan = _plan()
    _sides(plan, 200, 290)
    plan.line(200, 290, -HALF, 0, HALF)
    _swing(plan, 200, 290)
    plan.box("door", 200, 290, confidence)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["door"]


@pytest.mark.parametrize(("label", "strokes"), [("door", (-HALF, -3, 3, HALF)), ("window", ())], ids=["kinh", "lua"])
def test_settle__louvre_note_never_drops_a_sure_box(label: Label, strokes: tuple[int, ...]) -> None:
    """Chữ "LAM GỖ" cạnh ô: hộp tin 0,9 được sửa loại theo nét chứ không bị bỏ."""
    plan = _plan()
    _sides(plan, 200, 400)
    plan.line(200, 400, *strokes)
    if not strokes:
        plan.line(200, 310, -6, 0)
        plan.line(290, 400, 0, 6)
    plan.box(label, 200, 400, 0.9)
    plan.tag("LAM GỖ", 300, ROW + 40)
    assert [name for name, _, _ in _row(plan.settle()[1])] == ["window" if label == "door" else "door"]


@pytest.mark.parametrize("confidence", [0.9, 0.55])
def test_settle__two_windows_beside_a_thin_mullion_stay_two(confidence: float) -> None:
    """Đố mảnh giữa hai cửa sổ bốn nét, nét kính hai bên lệch nhau: không phải chỗ hai cánh lùa gối nhau."""
    plan = _plan()
    _sides(plan, 150, 550)
    plan.solid(345, 355)
    plan.line(150, 550, -HALF, 0, HALF)
    plan.line(150, 350, -5)
    plan.line(350, 550, 5)
    plan.box("window", 150, 345, confidence)
    plan.box("window", 355, 550, confidence)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["window", "window"]


def test_settle__slanted_glass_is_not_a_sliding_door() -> None:
    """Nét kính hơi nghiêng nhảy một hàng giữa khe trông như hai tấm so le; đủ nét chạy suốt thì vẫn là cửa sổ."""
    plan = _plan()
    _sides(plan, 200, 360)
    plan.line(200, 360, -HALF, 4, HALF)
    plan.line(200, 280, -4)
    plan.line(280, 360, -3)
    plan.box("window", 200, 360, 0.7)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["window"]


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize(
    ("lap", "expected"),
    [(8, ["door"]), (40, ["door"]), (90, ["window", "window"])],
    ids=["goi-nhau", "goi-dai", "tru-tuong"],
)
def test_settle__thick_lap_does_not_cut_a_sliding_door(vertical: bool, lap: int, expected: list[str]) -> None:
    """Chỗ hai cánh lùa gối nhau ra vệt đậm giữa khe 4 m: vẫn một cửa đi; mảng đậm rộng thì là trụ giữa hai ô kính."""
    plan = _plan()
    _sides(plan, 150, 550)
    plan.line(150, 350 + lap // 2, -8, -2)
    plan.line(350 - lap // 2, 550, 2, 8)
    plan.gray[ROW - 8 : ROW + 9, 350 - lap // 2 : 350 + lap // 2 + 1] = 0
    plan.walls.append(_wall(350 - lap // 2, ROW, 350 + lap // 2, ROW))
    assert [label for label, _, _ in _row(plan.settle(vertical=vertical)[1])] == expected


@pytest.mark.parametrize(
    ("confidence", "stroke", "kept"),
    [(0.7, 0, 0), (0.7, 20, 0), (0.85, 0, 1), (0.7, 40, 1)],
    ids=["dau-tuong-ho", "net-cut", "du-tin", "co-net-doc-khe"],
)
def test_settle__box_off_a_wall_end_needs_a_stroke_along_it(confidence: float, stroke: int, kept: int) -> None:
    """Hộp cửa nối từ đầu tường ra khoảng trống, tường kia cách 4 m: không nét nào chạy dọc hộp thì không phải cửa."""
    plan = _plan()
    _sides(plan, 150, 550)
    if stroke:
        plan.line(150, 150 + stroke, 3)
    plan.box("door", 150, 240, confidence)
    assert len(_row(plan.settle()[1])) == kept


@pytest.mark.parametrize(("tag", "kept"), [("D2", 1), ("LAN CAN", 0)])
def test_settle__door_tag_keeps_a_box_off_a_wall_end(tag: str, kept: int) -> None:
    """Hộp ở đầu tường không nét nào chạy dọc, nhưng có nhãn cửa ngay cạnh thì giữ."""
    plan = _plan()
    _sides(plan, 150, 550)
    plan.box("door", 150, 240, 0.7)
    plan.tag(tag, 195, ROW + 40)
    assert len(_row(plan.settle()[1])) == kept


def test_settle__swing_read_at_an_open_wall_end_is_kept() -> None:
    """Hộp ở đầu tường hở mà đọc được cung và cánh: cửa thật, giữ dù tin 0,7."""
    plan = _plan()
    _sides(plan, 150, 550)
    _swing(plan, 150, 240)
    plan.box("door", 150, 240, 0.7)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["door"]


def test_settle__box_an_eighth_short_grows() -> None:
    """Hộp hụt 12 % (cửa sổ 2,8 m dò ra 2,44 m) → nới tới má."""
    plan = _plan()
    _sides(plan, 200, 480)
    plan.line(200, 480, -HALF, -3, 3, HALF)
    plan.box("window", 234, 480, 0.84)
    ((_, low, high),) = _row(plan.settle()[1])
    assert (abs(low - 200) <= 2, abs(high - 480) <= 2) == (True, True)


def test_settle__page_for_later_steps_keeps_only_black_ink() -> None:
    """Đường trục, gạch lát nhạt không còn trên trang đưa cho bước đọc nét kính và cánh cửa; mặt nạ tường giữ nguyên."""
    plan = _plan()
    plan.gray[400, 100:600] = 200
    page = PageRaster(gray=plan.gray, walls=plan.mask)
    _, _, strokes = settle_openings(tuple(plan.walls), tuple(plan.boxes), [], page, MM)
    assert strokes is not None
    assert strokes.walls is plan.mask
    assert np.array_equal(strokes.gray == 0, plan.gray < 128)
    assert set(np.unique(strokes.gray)) == {0, 255}


def test_settle__slide_called_window_becomes_door_without_tags() -> None:
    plan = _plan()
    _sides(plan, 200, 450)
    _panels(plan, 200, 450)
    plan.box("window", 200, 450, 0.6)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["door"]


def test_settle__hatched_railing_dropped() -> None:
    """Hộp trên lan can tô gạch chéo → không phải cửa sổ."""
    plan = _plan()
    _sides(plan, 200, 400)
    plan.line(200, 400, -HALF, HALF)
    for x in range(200, 390, 10):
        cv2.line(plan.gray, (x, ROW + HALF), (x + HALF, ROW - HALF), 0, 1)
    plan.box("window", 200, 400, 0.7)
    assert _row(plan.settle()[1]) == []


@pytest.mark.parametrize("y", [pytest.param(ROW, id="on-solid-wall"), pytest.param(500, id="off-any-wall")])
def test_settle__box_without_gap_dropped(y: int) -> None:
    """Hộp nằm trên tường đặc hay lơ lửng giữa giấy trắng → bỏ. Trang nhiều cửa đúng nên một hộp sai
    không làm hỏng cổng."""
    plan = _plan()
    _window_wall(plan, 180)
    _window_wall(plan, 620)
    _sides(plan, 200, 300)
    plan.box("door", 500, 600, 0.7, y)
    assert _row(plan.settle()[1], y) == []


def test_settle__pool_edge_is_not_a_wall() -> None:
    """Mép hồ bơi nét mảnh mô hình nhận là tường có cửa sổ → bỏ cả hai; tường đậm và tường chéo giữ."""
    plan = _plan()
    _sides(plan, 200, 300)
    plan.line(100, 600, -3, 3, y=500)
    plan.walls += [_wall(100, 500, 600, 500), _wall(100, 400, 300, 600), _wall(900, 900, 950, 900)]
    plan.box("window", 150, 550, 0.7, 500)
    walls, found = plan.settle()
    assert _row(found, 500) == []
    assert [w.start.y for w in walls] == [TOP, ROW, ROW, 400, 900]


def test_settle__stub_between_two_slides_is_added() -> None:
    """Trụ 500 mm giữa hai cửa lùa mà mô hình tường bỏ sót → thêm tường để hai cửa có chỗ gắn."""
    plan = _plan()
    _sides(plan, 150, 550)
    plan.solid(330, 380)
    for low, high in ((150, 330), (380, 550)):
        _panels(plan, low, high)
        plan.box("door", low, high, 0.7)
    walls, found = plan.settle()
    assert len(_row(found)) == 2
    (stub,) = [w for w in walls if w.start.x > 300 and w.end.x < 400]
    assert (abs(stub.start.x - 330) <= 2, abs(stub.end.x - 380) <= 2, stub.confidence) == (True, True, 0.5)


def test_settle__wall_ending_inside_gap_is_pulled_back() -> None:
    """Nét kính vector hoá thành vụn: vụn trong khe bị bỏ, đầu tường lấn vào khe rút về má."""
    plan = _plan()
    _sides(plan, 200, 400)
    plan.line(200, 400, -HALF, -3, 3, HALF)
    plan.walls[1] = _wall(40, ROW, 290, ROW)
    plan.walls += [_wall(320, ROW, 330, ROW, 2)]
    plan.box("window", 200, 400, 0.9)
    walls, _ = plan.settle()
    tips = sorted((w.start.x, w.end.x) for w in walls if w.start.y == ROW)
    assert tips == [(40, 200), (400, 660)]


def _leaf(plan: Plan, hinge: int, toward: int, radius: int) -> None:
    """Một cánh mở lên trên từ mặt tường, cung quét về phía `toward` (±1)."""
    face = ROW - HALF
    cv2.line(plan.gray, (hinge, face), (hinge, face - radius), 0, 1)
    angles = np.linspace(0, math.pi / 2, 40)
    turn = [(hinge + toward * radius * math.cos(a), face - radius * math.sin(a)) for a in angles]
    cv2.polylines(plan.gray, [np.rint(turn).astype(np.int32)], False, 0, 1)


@pytest.mark.parametrize("pairs", [1, 2])
def test_settle__two_double_doors_in_one_gap_are_split(pairs: int) -> None:
    """Khe 2,4 m có bốn cánh → hai bộ cửa; hai cánh thì giữ một."""
    plan = _plan()
    _sides(plan, 200, 440)
    span = 240 // pairs
    for low in range(200, 440, span):
        _leaf(plan, low, 1, span // 2)
        _leaf(plan, low + span, -1, span // 2)
    plan.box("door", 200, 440, 0.7)
    found = _row(plan.settle()[1])
    assert len(found) == pairs
    assert (found[0][1], found[-1][2]) == (200, 440)


@pytest.mark.parametrize(("pairs", "boxed"), [(2, True), (2, False), (1, False)])
def test_settle__folding_doors_wider_than_a_double_door(pairs: int, boxed: bool) -> None:
    """Cửa bức bàn 3 m: hai bộ hai cánh chung một cánh giữa → hai cửa, kể cả khi mô hình không dò; một bộ 3 m thì không
    phải (nét cung của hoa văn, đồ đạc)."""
    plan = _plan(tagged=True)
    _sides(plan, 200, 500)
    span = 300 // pairs
    for low in range(200, 500, span):
        _leaf(plan, low, 1, span // 2)
        _leaf(plan, low + span, -1, span // 2)
    if boxed:
        plan.box("door", 200, 500, 0.42)
    found = _row(plan.settle()[1])
    assert [label for label, _, _ in found] == ["door", "door"] * (pairs - 1)
    assert not found or (abs(found[0][1] - 200) <= 2, abs(found[-1][2] - 500) <= 2) == (True, True)


@pytest.mark.parametrize(("tagged", "confidence", "kept"), [(True, 0.5, 0), (True, 0.7, 1), (False, 0.5, 1)])
def test_settle__bare_square_box(tagged: bool, confidence: float, kept: int) -> None:
    """Hộp vuông kém tin ở góc cột, không nhãn: chỉ bỏ trên trang gắn nhãn; hộp đồ đạc không đụng tới."""
    plan = _plan(tagged=tagged)
    plan.boxes.append(DetectionPx(label="door", box=_box(300, 480, 350, 530), confidence=confidence))
    plan.boxes.append(DetectionPx(label="bed", box=_box(300, 480, 350, 530), confidence=0.3))
    labels = [d.label for d in plan.settle()[1] if d.box.y_min == 480]
    assert labels == ["door"] * kept + ["bed"]


def _coloured(plan: Plan) -> None:
    plan.gray[plan.gray == 255] = 190


def _thin(plan: Plan) -> None:
    plan.gray[TOP - HALF + 1 : TOP + HALF, :] = 255
    plan.line(40, 660, -HALF, HALF, y=TOP)


def _few(plan: Plan) -> None:
    del plan.boxes[1:]


@pytest.mark.parametrize("spoil", [_coloured, _thin, _few])
def test_settle__unreadable_page_returns_input(spoil: object) -> None:
    """Ảnh phối màu, tường hai nét mảnh, ít hộp → mực đậm không tách được tường với ô mở: trả nguyên đầu vào."""
    plan = _plan()
    plan.box("door", 300, 400, 0.3, 500)
    assert callable(spoil)
    spoil(plan)
    walls, found = plan.settle()
    assert (walls, found) == (plan.walls, plan.boxes)


def test_settle__no_page_or_bad_input_returns_input() -> None:
    plan = _plan()
    walls, boxes = tuple(plan.walls), tuple(plan.boxes)
    page = PageRaster(gray=plan.gray, walls=np.zeros((SIZE, SIZE), np.bool_))
    skewed = PageRaster(gray=plan.gray, walls=np.zeros((SIZE, SIZE - 1), np.bool_))
    assert settle_openings(walls, boxes, [], None, MM) == (walls, boxes, None)
    assert settle_openings(walls, boxes, [], skewed, MM) == (walls, boxes, skewed)
    assert settle_openings(walls, boxes, [], page, 0.0) == (walls, boxes, page)
    assert settle_openings((), boxes, [], page, MM) == ((), boxes, page)


def test_settle__short_tick_inside_gap_is_not_a_jamb() -> None:
    """Đố kính 40 mm giữa khe ngắn hơn má tường (60 mm) → hộp nửa khe vẫn nới hết khe."""
    plan = _plan()
    _sides(plan, 200, 400)
    plan.line(200, 400, -HALF, -3, 3, HALF)
    plan.gray[ROW - HALF : ROW + HALF + 1, 298:302] = 0
    plan.box("window", 200, 290, 0.9)
    ((_, low, high),) = _row(plan.settle()[1])
    assert (abs(low - 200) <= 2, abs(high - 400) <= 2) == (True, True)


def test_settle__missed_gap_needs_walls_on_both_sides() -> None:
    """Nét kính giữa hai khối đậm mà chỉ một khối là tường của mô hình (khối kia: bàn, chữ) → không thêm cửa sổ."""
    plan = _plan()
    _sides(plan, 200, 400)
    plan.line(200, 400, -5, 5)
    del plan.walls[-1]
    assert _row(plan.settle()[1]) == []


@pytest.mark.parametrize(("confidence", "left", "right"), [(0.9, 200, 300), (0.7, 200, 800), (0.7, 600, 790)])
def test_settle__glass_with_one_jamb_keeps_model_box(confidence: float, left: int, right: int) -> None:
    """Vách kính chạy ra mép trang (một má): không biết khe rộng bao nhiêu → giữ hộp của mô hình, không thêm tường."""
    plan = _plan()
    plan.solid(40, left)
    plan.walls.append(_wall(40, ROW, left, ROW))
    plan.line(left, SIZE - 1, -HALF, -3, 3, HALF)
    plan.box("window", left, right, confidence)
    walls, found = plan.settle()
    assert (_row(found), len(walls)) == ([("window", left, right)], 2)


def test_settle__thin_scraps_are_not_walls() -> None:
    """Vụn 1 px và tường nằm trọn trên một vệt xám → không phải tường, cũng không phải gạch chéo."""
    plan = _plan()
    plan.gray[499:502, 100:251] = 180
    plan.walls += [_wall(100, 500, 250, 500, 2), _wall(300, 420, 300.2, 420)]
    assert plan.settle()[0] == plan.walls[:1]


def test_settle__walls_only_under_boxes_cannot_be_judged() -> None:
    """Mọi tường nằm dưới hộp cửa sổ → không đo được tường đậm hay nhạt: trả nguyên đầu vào."""
    plan = _plan()
    plan.walls = [_wall(low, TOP, high, TOP) for low, high in WINDOWS]
    assert plan.settle() == (plan.walls, plan.boxes)


def test_settle__box_off_page_does_not_crash() -> None:
    """Hộp và chữ ngoài mép trang không làm lát cắt quét ngược; hộp ngoài trang bị bỏ vì không má nào đỡ."""
    plan = _plan()
    plan.box("door", 1400, 1500, 0.5, 900)
    assert _row(plan.settle()[1], 900) == []


@pytest.mark.parametrize(("paper", "added"), [(255, 1), (200, 0)], ids=["net-tren-giay-trang", "anh-xam"])
def test_settle__railing_is_read_on_a_page_without_openings(paper: int, added: int) -> None:
    """Tờ sân thượng (moi1) không đủ ô mở để đo cỡ nét: vẫn đọc bù lan can hai nét; ảnh nền xám thì không."""
    plan = Plan()
    plan.gray[:] = paper
    _sides(plan, 300, 300)
    plan.walls += [_wall(40, 60, 40, 640), _wall(660, 60, 660, 640)]
    plan.line(200, 500, -4, -3, -2, 2, 3, 4, y=500)
    settled, _ = plan.settle()
    assert len(settled) - len(plan.walls) == added


def _built_swing(plan: Plan, clock: FakeClock) -> str:
    """Kiểu mở của cửa duy nhất trên tường `ROW` sau cả bước dựng, tính trên trang gốc còn nét xám."""
    page = PageRaster(gray=plan.gray, walls=plan.mask)
    built = build_wrapped(
        walls=plan.walls, detections=plan.boxes, width_px=SIZE, height_px=SIZE, clock=clock, page=page
    )
    (door,) = [opening for opening in built.layer.openings if opening.kind == "door"]
    return door.swing


def _door_gap(width: int) -> Plan:
    """Tường `ROW` có khe rộng `width` px từ 300, hộp cửa khớp khe."""
    plan = _plan()
    plan.walls.append(_wall(40, ROW, 660, ROW))
    plan.solid(40, 300)
    plan.solid(300 + width, 660)
    plan.box("door", 300, 300 + width, 0.9)
    return plan


@pytest.mark.parametrize("pen", [0, 76, 150, 192])
def test_leaf_drawn_in_any_grey_survives_the_whole_build(pen: int, fake_clock: FakeClock) -> None:
    """Cánh 0,9 m vẽ đen, đỏ, xanh lá, xám nhạt đều ra cửa một cánh; bước tách mực đen không được làm mất cánh."""
    plan = _door_gap(90)
    cv2.line(plan.gray, (300, ROW + HALF), (300, ROW + HALF + 90), pen, 2)
    arc = [(300 + 90 * math.cos(q), ROW + HALF + 90 * math.sin(q)) for q in np.linspace(0, math.pi / 2, 60)]
    cv2.polylines(plan.gray, [np.rint(arc).astype(np.int32)], False, pen, 1)
    assert _built_swing(plan, fake_clock) in ("left", "right")


def test_blank_gap_is_a_passage_but_a_dashed_line_is_a_roller_door(fake_clock: FakeClock) -> None:
    """Khe 3 m trống là lối thông; có một nét đứt giữa bề dày tường (cửa cuốn) thì là cửa."""
    plan = _door_gap(300)
    assert _built_swing(plan, fake_clock) == "fixed"
    for x in range(302, 598, 14):
        plan.line(x, min(x + 8, 599), 0)
    assert _built_swing(plan, fake_clock) == "sliding"


def test_settle__lapped_panels_need_only_one_known_jamb() -> None:
    """Hai tấm lùa gối nhau, má kia là cột mô hình không thấy (anh32) → cửa đi; mép thang nối lan can thì không."""
    plan = _plan(tagged=True)
    _sides(plan, 200, 500)
    del plan.walls[-1]
    plan.line(200, 360, -6, 0)
    plan.line(340, 500, 0, 6)
    assert [label for label, _, _ in _row(plan.settle()[1])] == ["door"]


def test_settle__stair_edge_running_into_a_rail_is_not_a_sliding_door() -> None:
    """Mép vế thang hết ở 44 % khe rồi tới lan can giếng (anh10 T2): so le nhưng không gối nhau → không có ô mở."""
    plan = _plan(tagged=True)
    _sides(plan, 200, 500)
    plan.line(200, 332, -6)
    plan.line(334, 500, 6)
    assert _row(plan.settle()[1]) == []


def test_settle__box_on_a_grid_axis_does_not_grow_to_a_dimension_text() -> None:
    """Đường trục gạch chấm chạy từ mẩu tường tới một khối mực không phải tường (anh06): hộp kém tin bị bỏ."""
    plan = _plan(tagged=True)
    plan.solid(40, 200)
    plan.walls.append(_wall(40, ROW, 200, ROW))
    plan.gray[ROW - HALF : ROW + HALF + 1, 500:530] = 0
    for x in range(201, 500, 20):
        plan.line(x, min(x + 16, 499), 0)
    plan.box("door", 210, 330, 0.65)
    _, found = plan.settle()
    assert all(high - low < 200 for _, low, high in _row(found))


def test_settle__sliding_door_beside_a_balcony_rail_keeps_its_own_wall() -> None:
    """Cửa ban công 2 m, lan can song song cách 0,6 m (anh25): thêm tường cho cửa bám, không bám sang lan can."""
    plan = _plan(tagged=True)
    _sides(plan, 250, 450)
    _panels(plan, 250, 450)
    plan.walls.append(_wall(150, ROW + 60, 550, ROW + 60, 10))
    plan.gray[ROW + 55 : ROW + 65, 150:551] = 0
    plan.mask[ROW + 55 : ROW + 65, 150:551] = True
    walls, _ = plan.settle()
    spans = [sorted((w.start.x, w.end.x)) for w in walls if w.start.y == ROW]
    assert any(low <= 255 and high >= 445 for low, high in spans)


def test_settle__outline_touching_a_known_wall_adds_no_stub() -> None:
    """Nét bao bồn cây nối liền mẩu tường sát má khe (can07): má ấy đã có tường thì không sinh tường dày giả."""
    plan = _plan()
    _sides(plan, 200, 300)
    plan.walls[-1] = _wall(300, ROW, 340, ROW)
    plan.box("door", 200, 300, 0.9)
    walls, _ = plan.settle()
    assert walls == plan.walls


def test_settle__ground_floor_told_by_the_project_has_no_edge_rails() -> None:
    """`ground=True` thay cho chữ ±0.000 không đọc được: không đọc bù lan can mép tầng trên."""
    plan = _plan()
    page = PageRaster(gray=plan.gray, walls=plan.mask)
    walls, _, _ = settle_openings(tuple(plan.walls), tuple(plan.boxes), [], page, MM, ground=True)
    assert list(walls) == plan.walls


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize("glass", [100, 24], ids=["o-kinh-dai", "o-kinh-gan-vuong"])
def test_settle__sliding_door_between_two_windows_keeps_its_own_box(vertical: bool, glass: int) -> None:
    """Cửa lùa liền hai ô kính trong một khe (tt095): ba ô riêng, cửa không bị bỏ cũng không nới trùm lên kính."""
    plan = _plan()
    _sides(plan, 250 - glass, 400 + glass)
    for low, high in ((250 - glass, 250), (400, 400 + glass)):
        plan.line(low, high, -HALF, -3, 3, HALF)
        plan.box("window", low, high, 0.9)
    _panels(plan, 250, 400)
    plan.box("door", 250, 400, 0.77)
    assert _row(plan.settle(vertical=vertical)[1]) == [
        ("window", 250 - glass, 250),
        ("door", 250, 400),
        ("window", 400, 400 + glass),
    ]


@pytest.mark.parametrize(("confidence", "kept"), [(0.7, 1), (0.5, 0)])
def test_settle__sliding_door_without_jambs_needs_confidence(confidence: float, kept: int) -> None:
    """Hai tấm lùa so le không gặp má tường nào (tt041): hộp cửa đủ tin thì giữ, kém tin thì vẫn bỏ."""
    plan = _plan()
    _panels(plan, 250, 400)
    plan.box("door", 250, 400, confidence)
    assert len(_row(plan.settle()[1])) == kept


def test_settle__short_sure_box_still_grows_to_its_jambs() -> None:
    """Hộp 450 mm tin cao trong khe 900: nó không phải "hộp đứng cạnh" của chính nó, vẫn nới tới hai má."""
    plan = _plan()
    _sides(plan, 200, 290)
    _panels(plan, 200, 290)
    plan.box("door", 222, 267, 0.9)
    ((label, low, high),) = _row(plan.settle()[1])
    assert (label, abs(low - 200) <= 2, abs(high - 290) <= 2) == ("door", True, True)


@pytest.mark.parametrize("ground", [False, True])
def test_settle__named_balcony_gets_its_rails(ground: bool) -> None:
    """Ban công có tên và số m² được lan can cả khi tầng bị xếp là tầng trệt (ở đó `edge_rails` không chạy)."""
    plan = _plan()
    plan.solid(40, 660)
    plan.walls.append(_wall(40, ROW, 660, ROW))
    for x in (200, 500):
        plan.gray[ROW:451, x] = 0
    plan.line(200, 500, 0, y=450)
    plan.tag("BAN CONG", 350, 370)
    plan.tag("4,1 m2", 350, 386)
    page = PageRaster(gray=plan.gray, walls=plan.mask)
    walls, _, _ = settle_openings(tuple(plan.walls), tuple(plan.boxes), plan.texts, page, MM, ground=ground)
    assert len(walls) == len(plan.walls) + 3


def _balcony_gap(plan: Plan) -> None:
    """Phòng ngủ trên, ban công dưới, khe 1,6 m giữa hai khúc tường chỉ vẽ một nét."""
    for low, high in ((40, 270), (430, 660)):
        plan.solid(low, high)
        plan.walls.append(_wall(low, ROW, high, ROW))
    plan.line(270, 430, 0)
    for x, top, bottom in ((200, ROW, 450), (500, ROW, 450), (40, 150, ROW), (660, 150, ROW)):
        plan.gray[top : bottom + 1, x] = 0
    plan.line(200, 500, 0, y=450)
    plan.line(40, 660, 0, y=150)
    plan.tag("BAN CONG", 350, 370)
    plan.tag("4,5 m2", 350, 386)
    plan.tag("PHONG NGU", 350, 220)


@pytest.mark.parametrize("plan", [_plan(), Plan()], ids=["du-o-mo", "it-o-mo"])
def test_settle__missed_balcony_door_joins_the_detections(plan: Plan) -> None:
    """Cửa ban công đọc bù ra tới kết quả ở cả hai đường: trang đo được cỡ nét, và trang không đủ ô mở để đo."""
    _balcony_gap(plan)
    doors = [det.box for det in plan.settle()[1] if det.label == "door"]
    assert [(box.x_min < 310, box.x_max > 390) for box in doors] == [(True, True)]


@pytest.mark.parametrize(("label", "added"), [("door", 0), ("window", 1)])
def test_settle__only_a_hinged_door_stands_for_the_balcony_door(label: Label, added: int) -> None:
    """Hộp gần vuông của cửa mở quay phủ khe: không thêm cửa; hộp cửa sổ gần vuông thì không thay được cửa (tt076)."""
    plan = Plan()
    _balcony_gap(plan)
    square = DetectionPx(label=label, box=_box(280, ROW - 130, 420, ROW + 5), confidence=0.9)
    plan.boxes.append(square)
    assert len([det for det in plan.settle()[1] if det != square]) == added


def _post(plan: Plan, *columns: int) -> None:
    """Đố dày 4 px hay nét bịt đầu cắt ngang hết bề dày tường `ROW`."""
    for x in columns:
        plan.gray[ROW - HALF : ROW + HALF + 1, x : x + 4] = 0


def _kinds(found: list[DetectionPx]) -> list[str]:
    """Loại các ô mở trên tường `ROW`, từ trái sang."""
    return [label for label, _, _ in _row(found)]


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize("label", ["door", "window"])
def test_settle__door_and_window_sharing_a_gap_are_two_openings(label: Label, vertical: bool) -> None:
    """Ô kính và cửa một cánh cách nhau một đố, mô hình cho một hộp trùm cả hai → cửa sổ rồi cửa đi, cùng một tường."""
    plan = _plan()
    _sides(plan, 200, 420)
    plan.line(200, 330, -HALF, 0, HALF)
    _post(plan, 326)
    _swing(plan, 330, 420)
    plan.box(label, 200, 420, 0.7)
    walls, found = plan.settle(vertical=vertical)
    assert _kinds(found) == ["window", "door"]
    assert any(abs(w.start.y - ROW) <= 1 and w.start.x <= 201 and w.end.x >= 419 for w in walls)


@pytest.mark.parametrize("vertical", [False, True])
def test_settle__glass_panes_beside_a_door_stay_one_window(vertical: bool) -> None:
    """Hai ô kính kề nhau rồi tới cửa đi: đố giữa hai ô kính không tách cửa sổ."""
    plan = _plan()
    _sides(plan, 200, 480)
    plan.line(200, 390, -HALF, 0, HALF)
    _post(plan, 290, 386)
    _swing(plan, 390, 480)
    plan.box("door", 200, 480, 0.7)
    assert _kinds(plan.settle(vertical=vertical)[1]) == ["window", "door"]


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize("mirrored", [False, True], ids=["so-le-deu", "ngoai-trong-trong-ngoai"])
@pytest.mark.parametrize(("post", "doors"), [(False, 1), (True, 2)], ids=["bon-canh", "hai-bo-co-do"])
def test_settle__four_sliding_leaves_are_one_door_unless_a_post_parts_them(
    post: bool, doors: int, mirrored: bool, vertical: bool
) -> None:
    """Bốn cánh lùa trong một khe là một cửa (NO-1292); có đố nhô ra khỏi hai ray ở giữa mới là hai cửa."""
    plan = _plan()
    _sides(plan, 200, 520)
    for low, flip in ((200, 1), (360, -1 if mirrored else 1)):
        plan.line(low, low + 84, -4 * flip, 0)
        plan.line(low + 76, low + 160, 0, 4 * flip)
    plan.gray[ROW - 4 : ROW + 5, 360] = 0  # mép hai cánh giáp nhau
    if post:
        plan.gray[ROW - 7 : ROW + 8, 359:362] = 0
    plan.box("door", 200, 520, 0.95)
    assert _kinds(plan.settle(vertical=vertical)[1]) == ["door"] * doors


def test_settle__gap_with_an_unreadable_part_keeps_the_model_box() -> None:
    """Một bên đố không đọc ra gì → không đoán, giữ một ô như mô hình."""
    plan = _plan()
    _sides(plan, 200, 420)
    _post(plan, 326)
    _swing(plan, 330, 420)
    plan.box("door", 200, 420, 0.7)
    assert _kinds(plan.settle()[1]) == ["door"]


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize("glazed", [True, False])
def test_settle__short_opening_in_a_thick_wall(glazed: bool, vertical: bool) -> None:
    """Ô 400 mm trong tường 220: hộp gần vuông nhưng nét kính chạy dọc tường → có tường nối qua khe; khe trống thì để
    nguyên hộp."""
    plan = _plan()
    _sides(plan, 300, 340)
    if glazed:
        plan.line(300, 340, -HALF, 0, HALF)
    plan.box("window", 300, 340, 0.7)
    walls, found = plan.settle(vertical=vertical)
    assert _kinds(found) == ["window"]
    assert any(w.start.y == ROW and w.start.x <= 300 and w.end.x >= 340 for w in walls) is glazed


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize(("confidence", "kept"), [(0.5, 0), (0.95, 1)])
def test_settle__weaker_box_on_the_swing_of_a_door_is_dropped(confidence: float, kept: int, vertical: bool) -> None:
    """Hộp cửa nằm trọn trong ô cánh quét của cửa khác là cung hay cánh của cửa ấy; tin hơn cửa ấy thì giữ."""
    plan = _plan()
    _sides(plan, 200, 290)
    _swing(plan, 200, 290)
    plan.box("door", 200, 290, 0.9)
    plan.boxes.append(DetectionPx(label="door", box=_box(230, 330, 280, 380), confidence=confidence))
    assert len([d for d in plan.settle(vertical=vertical)[1] if d.box.y_min == 330]) == kept


@pytest.mark.parametrize(("side", "kept"), [(25, 0), (60, 1)])
def test_settle__tiny_square_door_box_is_dropped(side: int, kept: int) -> None:
    """Hộp cửa vuông cạnh 250 mm là góc đồ đạc; 600 mm thì có thể là cửa."""
    plan = _plan()
    plan.boxes.append(DetectionPx(label="door", box=_box(300, 480, 300 + side, 480 + side), confidence=0.9))
    assert len([d for d in plan.settle()[1] if d.box.y_min == 480]) == kept


@pytest.mark.parametrize(("end", "strokes", "whole"), [(950, 3, True), (950, 2, False), (1600, 3, False)])
def test_settle__long_glass_front_is_one_window(end: int, strokes: int, whole: bool) -> None:
    """Dãy kính 7,5 m đủ ba nét mà hộp chỉ ôm 0,4 m (tt005) → một cửa sổ cả dãy; hai nét, hay dài 14 m thì để nguyên
    hộp và không dựng tường từ mảnh ấy."""
    plan = Plan()
    plan.gray = np.full((SIZE, 1700), 255, np.uint8)
    plan.mask = np.zeros((SIZE, 1700), np.bool_)
    _window_wall(plan, TOP)
    for x0, x1 in ((40, 200), (end, 1690)):
        plan.solid(x0, x1)
        plan.walls.append(_wall(x0, ROW, x1, ROW))
    plan.line(200, end, *(-HALF, 0, HALF)[:strokes])
    plan.box("window", 200, 240, 0.7)
    walls, found = plan.settle()
    assert (max(high for _, _, high in _row(found)) >= end - 2) is whole
    assert not [w for w in walls if w.start.y == ROW and w.start.x >= 200 and w.end.x <= 240]


def test_settle__desk_beside_a_wide_window_is_not_a_door_leaf() -> None:
    """Cửa sổ 2,2 m có bàn đặt sát, mô hình đoán cửa đi: cạnh bàn trông như một cánh nhưng cánh đơn không rộng thế."""
    plan = _plan()
    _sides(plan, 200, 420)
    plan.line(200, 420, -HALF, -3, 3, HALF)
    _swing(plan, 200, 420)
    plan.box("door", 200, 420, 0.57)
    assert _kinds(plan.settle()[1]) == ["window"]


def _four_leaves(plan: Plan, low: int, high: int, reach: int) -> None:
    """Bốn cánh lùa so le trên hai ray cách tim `reach` px, cánh 2 và 3 giáp mép nhau."""
    middle, quarter = (low + high) // 2, (high - low) // 4
    for start in (low, middle):
        plan.line(start, start + quarter + 4, -reach, 0)
        plan.line(start + quarter - 4, start + 2 * quarter, 0, reach)
    plan.gray[ROW - reach : ROW + reach + 1, middle] = 0


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize(("post", "doors"), [(0, 1), (HALF, 2)], ids=["bon-canh", "do-tron-tuong"])
def test_settle__four_leaves_on_tracks_as_wide_as_the_wall(post: int, doors: int, vertical: bool) -> None:
    """Hai ray chiếm ba phần tư bề dày tường: mép cánh giáp nhau cao gần bằng đố mà vẫn là một cửa (NO-1297)."""
    plan = _plan()
    _sides(plan, 200, 520)
    _four_leaves(plan, 200, 520, 8)
    if post:
        plan.gray[ROW - post : ROW + post + 1, 358:363] = 0
    plan.box("door", 200, 520, 0.95)
    assert _kinds(plan.settle(vertical=vertical)[1]) == ["door"] * doors


def test_settle__window_beside_a_four_leaf_door_keeps_both() -> None:
    """Cửa sổ, đố, rồi cửa lùa bốn cánh trong một khe, mô hình cho một hộp (tt016) → một cửa sổ và một cửa đi."""
    plan = _plan()
    _sides(plan, 160, 564)
    plan.line(160, 240, -HALF, 0, HALF)
    _post(plan, 240)
    _four_leaves(plan, 244, 564, 4)
    plan.box("door", 160, 564, 0.7)
    assert _kinds(plan.settle()[1]) == ["window", "door"]


@pytest.mark.parametrize("vertical", [False, True])
def test_settle__door_between_two_panes_in_a_frame_thinner_than_the_wall(vertical: bool) -> None:
    """Khung cửa chỉ dày một phần ba tường, nằm sát một mép (tt058): vẫn ra cửa sổ, cửa lùa, cửa sổ."""
    plan = _plan()
    _sides(plan, 200, 480)
    for low, high in ((200, 260), (420, 480)):
        plan.line(low, high, -HALF, -8, -5)
        plan.gray[ROW - HALF : ROW - 4, [low, high]] = 0
    plan.line(260, 344, -10, -8)
    plan.line(336, 420, -8, -6)
    plan.box("window", 200, 265, 0.65)
    walls, found = plan.settle(vertical=vertical)
    assert _kinds(found) == ["window", "door", "window"]
    assert any(abs(w.start.y - ROW) <= 1 and w.start.x <= 201 and w.end.x >= 479 for w in walls)


def test_settle__post_off_centre_still_parts_two_sliding_doors() -> None:
    """Hai cửa lùa rộng khác nhau, đố lệch tim khe → vẫn hai cửa."""
    plan = _plan()
    _sides(plan, 200, 500)
    for low, high in ((200, 320), (320, 500)):
        middle = (low + high) // 2
        plan.line(low, middle + 4, -4, 0)
        plan.line(middle - 4, high, 0, 4)
    plan.gray[ROW - 7 : ROW + 8, 318:323] = 0
    plan.box("door", 200, 500, 0.95)
    assert _kinds(plan.settle()[1]) == ["door", "door"]


@pytest.mark.parametrize(("pen", "expected"), [(0, ["window"]), (110, [])], ids=["net-tuong", "net-do-dac"])
def test_settle__grey_furniture_strokes_are_not_a_missed_window(pen: int, expected: list[str]) -> None:
    """Hai nét suốt khe không có hộp: đen như tường → cửa sổ bị sót; xám như bếp, bồn tắm → không có gì (NO-1288)."""
    plan = _plan()
    _sides(plan, 200, 380)
    for offset in (-4, 4):
        plan.gray[ROW + offset, 200:381] = pen
    assert _kinds(plan.settle()[1]) == expected


@pytest.mark.parametrize(("glass", "expected"), [(0, []), (100, ["window"])], ids=["kinh-den", "kinh-xam"])
def test_settle__grey_strokes_are_judged_by_the_glass_of_the_page(glass: int, expected: list[str]) -> None:
    """Hai nét xám 110 suốt khe: kính đen thì là đồ đạc, nửa số ô kính vẽ xám thì là cửa sổ (NO-1300)."""
    plan = _plan()
    for low, high in WINDOWS[2:]:
        view = plan.gray[TOP - HALF : TOP + HALF + 1, low + 1 : high]
        view[view == 0] = glass
    _sides(plan, 200, 380)
    for offset in (-4, 4):
        plan.gray[ROW + offset, 200:381] = 110
    assert _kinds(plan.settle()[1]) == expected


@pytest.mark.parametrize(("width", "boxed", "whole"), [(600, False, True), (800, False, False), (800, True, True)])
def test_settle__glass_wider_than_any_door_needs_a_box(width: int, boxed: bool, whole: bool) -> None:
    """Ba nét suốt khe 8 m mà mô hình không thấy gì là bậc thềm, lan can; có hộp cửa sổ trong khe thì là dãy kính."""
    plan = Plan(np.full((SIZE, 1200), 255, np.uint8), np.zeros((SIZE, 1200), np.bool_))
    _window_wall(plan, TOP)
    for x0, x1 in ((40, 200), (200 + width, 1160)):
        plan.solid(x0, x1)
        plan.walls.append(_wall(x0, ROW, x1, ROW))
    plan.line(200, 200 + width, -HALF, 0, HALF)
    if boxed:
        plan.box("window", 300, 340, 0.7)
    assert any(high - low >= width - 4 for _, low, high in _row(plan.settle()[1])) is whole


@pytest.mark.parametrize(("label", "confidence", "kept"), [("window", 0.7, 1), ("window", 0.5, 0), ("door", 0.9, 0)])
def test_settle__window_painted_solid_is_kept(label: Label, confidence: float, kept: int) -> None:
    """Cửa sổ tô đen đặc như tường (NO-1302): hộp cửa sổ đủ tin thì giữ; hộp cửa đi trên tường đặc vẫn bỏ."""
    plan = _plan()
    _window_wall(plan, 180)
    _window_wall(plan, 620)
    plan.solid(40, 660)
    plan.walls.append(_wall(40, ROW, 660, ROW))
    plan.box(label, 300, 420, confidence)
    assert _row(plan.settle()[1]) == [("window", 300, 420)] * kept


def test_settle__strokes_right_beside_a_window_are_not_a_second_one() -> None:
    """Sofa kê sát cửa sổ, tường mô hình thừa chạy dọc nó (tt045): vẫn một cửa sổ."""
    plan = _plan()
    _sides(plan, 200, 440)
    plan.line(200, 440, -HALF, 0, HALF)
    plan.box("window", 200, 440, 0.9)
    beside = ROW + 2 * HALF - 2
    for x0, x1 in ((40, 200), (440, 660)):
        plan.solid(x0, x1, beside)
        plan.walls.append(_wall(x0, beside, x1, beside))
    plan.line(200, 440, -4, 4, y=beside)
    assert [label for label, _, _ in _row(plan.settle()[1], ROW + HALF)] == ["window"]


def _framed_slide(plan: Plan) -> None:
    """Cửa lùa 2 m giữa hai thanh khung mảnh, không chạm tường nào; mỗi cánh ba nét như một cửa sổ."""
    plan.line(200, 305, -9, -6, -3)
    plan.line(295, 400, 3, 6, 9)
    for x in (200, 400):
        plan.gray[ROW - HALF : ROW + HALF + 1, x] = 0


@pytest.mark.parametrize("vertical", [False, True])
@pytest.mark.parametrize("label", ["door", "window"])
def test_settle__unsure_box_on_two_lapped_leaves_is_a_door(label: Label, vertical: bool) -> None:
    """Cửa lùa hai đầu chỉ có khung mảnh, hộp kém tin (tt037 cửa đi, tt042 cửa sổ): vẫn giữ, là cửa đi."""
    plan = _plan()
    _framed_slide(plan)
    plan.box(label, 200, 400, 0.45)
    assert _kinds(plan.settle(vertical=vertical)[1]) == ["door"]


@pytest.mark.parametrize("vertical", [False, True])
def test_settle__square_window_follows_its_jambs_not_its_strokes(vertical: bool) -> None:
    """Ô vuông giữa hai má tường mà nét kính vẽ ngang qua tường (tt033, tt098) → tường nối hai má, giữ cửa sổ."""
    plan = _plan()
    plan.walls.append(_wall(40, ROW, 300, ROW, 60))
    for x0, x1 in ((40, 300), (360, 660)):
        plan.gray[ROW - 30 : ROW + 31, x0 : x1 + 1] = 0
        plan.mask[ROW - 30 : ROW + 31, x0 : x1 + 1] = True
    for x in (303, 322, 338, 357):
        plan.gray[ROW - 30 : ROW + 31, x] = 0
    plan.boxes.append(DetectionPx(label="window", box=_box(301, ROW - 30, 359, ROW + 30), confidence=0.85))
    walls, found = plan.settle(vertical=vertical)
    assert _kinds(found) == ["window"]
    assert any(w.start.y == w.end.y == ROW and w.start.x <= 303 and w.end.x >= 357 for w in walls)


@pytest.mark.parametrize("square", [False, True], ids=["hop-det", "hop-vuong"])
def test_settle__window_box_on_one_leaf_of_a_sliding_door_is_dropped(square: bool) -> None:
    """Hộp cửa sổ tin hơn nhưng chỉ ôm một phần cửa lùa (tt043, tt066) → chỉ còn cửa đi."""
    plan = _plan()
    _sides(plan, 200, 400)
    plan.line(200, 310, -6, -2)
    plan.line(290, 400, 2, 6)
    plan.box("door", 200, 400, 0.66)
    plan.box("window", 201, 231 if square else 280, 0.82)
    assert _kinds(plan.settle()[1]) == ["door"]


def test_settle__sure_window_box_on_one_framed_leaf_is_dropped() -> None:
    """Hộp cửa sổ 0,9 ôm đúng một cánh ba nét của cửa lùa không chạm tường: nét giống cửa sổ, vẫn chỉ là cánh."""
    plan = _plan()
    _framed_slide(plan)
    plan.box("door", 200, 400, 0.7)
    plan.boxes.append(DetectionPx(label="window", box=_box(205, ROW - 12, 300, ROW), confidence=0.9))
    assert _kinds(plan.settle()[1]) == ["door"]


def test_settle__sure_double_door_box_with_its_swing_is_not_glass() -> None:
    """Hộp cửa hai cánh ôm cả cung mở, ba nét ngang trong đó là bậc thềm: vẫn cửa đi (NO-1285)."""
    plan = _plan()
    _sides(plan, 200, 360)
    plan.line(200, 360, 30, 45, 60)
    plan.boxes.append(DetectionPx(label="double_door", box=_box(200, ROW - HALF, 360, ROW + 69), confidence=0.9))
    assert "window" not in {d.label for d in plan.settle()[1] if d.box.y_max > ROW}


@pytest.mark.parametrize(("offset", "expected"), [(HALF + 1, "window"), (HALF + 5, "door")])
def test_settle__outer_glass_line_must_run_at_the_wall_face(offset: int, expected: str) -> None:
    """Nét thứ ba ngay mép hộp là khung cửa sổ; cách mép 50 mm là cạnh bàn ghế, chưa đủ ba nét kính."""
    plan = _plan()
    _sides(plan, 200, 380)
    plan.line(200, 380, -5, 3, offset)
    plan.box("door", 200, 380, 0.9)
    assert _kinds(plan.settle()[1]) == [expected]


@pytest.mark.parametrize(("width", "expected"), [(220, "door"), (300, "window")])
def test_settle__double_leaves_over_glass_only_up_to_a_real_double_door(width: int, expected: str) -> None:
    """Ba nét suốt khe kèm hai cung: tới 2,6 m là cửa hai cánh có ngưỡng, rộng hơn là cửa sổ có đồ đạc kê sát."""
    plan = _plan()
    _sides(plan, 200, 200 + width)
    plan.line(200, 200 + width, -HALF, 0, HALF)
    _leaf(plan, 200, 1, width // 2)
    _leaf(plan, 200 + width, -1, width // 2)
    plan.box("door", 200, 200 + width, 0.9)
    assert _kinds(plan.settle()[1]) == [expected]


def test_settle__square_piece_of_a_known_window_does_not_compete() -> None:
    """Hộp vuông nằm trên cửa sổ đã có hộp cả ô (tt094) → bỏ, không thành ô thứ hai."""
    plan = _plan()
    _sides(plan, 200, 320)
    plan.line(200, 320, -HALF, 0, HALF)
    plan.box("window", 200, 320, 0.9)
    plan.box("window", 240, 270, 0.6)
    assert _kinds(plan.settle()[1]) == ["window"]


@pytest.mark.parametrize("copies", [1, 2])
def test_door_in_a_slanted_wall_is_built_on_it(copies: int, fake_clock: FakeClock) -> None:
    """Cửa trên tường xiên 45°, mô hình không thấy khúc tường ấy: qua cả bước dựng ra đúng một cửa, trên một tường
    xiên, dù mô hình cho hai hộp trùng nhau."""
    plan = _plan()
    page = np.ascontiguousarray(plan.gray)
    for start, end in (((200, 300), (290, 390)), ((354, 454), (440, 540))):
        cv2.line(page, start, end, 0, 22)
        cv2.line(mask := plan.mask.astype(np.uint8), start, end, 1, 22)
        plan.mask = mask > 0
    plan.gray = page
    for shift in range(copies):
        box = _box(290 + shift, 390 + shift, 354 + shift, 454 + shift)
        plan.boxes.append(DetectionPx(label="door", box=box, confidence=0.7))
    raster = PageRaster(gray=plan.gray, walls=plan.mask)
    built = build_wrapped(
        walls=plan.walls, detections=plan.boxes, width_px=SIZE, height_px=SIZE, clock=fake_clock, page=raster
    ).layer
    (door,) = [opening for opening in built.openings if opening.kind == "door"]
    (host,) = [wall for wall in built.walls if door.id in wall.opening_ids]
    line = host.centreline
    turn = math.degrees(math.atan2(line.end.y - line.start.y, line.end.x - line.start.x)) % 180
    assert abs(turn - 45) <= 8


def test_settle__double_door_with_a_stroke_where_its_leaves_meet_stays_one() -> None:
    """Nét cắt ngang tường ở chỗ hai cánh gặp nhau không phải đố: vẫn một cửa hai cánh."""
    plan = _plan()
    _sides(plan, 200, 360)
    _leaf(plan, 200, 1, 80)
    _leaf(plan, 360, -1, 80)
    _post(plan, 278)
    plan.box("door", 200, 360, 0.7)
    assert _kinds(plan.settle()[1]) == ["door"]


def test_settle__short_blot_in_the_glass_is_not_a_jamb() -> None:
    """Vệt đậm 120 mm chỉ lấp nửa bề dày tường (tay nắm, chữ) giữa cửa sổ: khe vẫn tính tới hai má thật."""
    plan = _plan()
    _sides(plan, 200, 440)
    plan.line(200, 440, -HALF, 0, HALF)
    plan.line(314, 326, *range(-4, 5))
    plan.box("window", 200, 300, 0.7)
    ((label, low, high),) = _row(plan.settle()[1])
    assert (label, abs(low - 200) <= 2, abs(high - 440) <= 2) == ("window", True, True)


def test_settle__flat_box_on_a_door_leaf_is_dropped() -> None:
    """Hộp dẹt ôm đúng cánh của cửa bên cạnh, một đầu chạm tường: vẫn là cánh ấy, không phải cửa thứ hai."""
    plan = _plan()
    _sides(plan, 200, 290)
    _swing(plan, 200, 290)
    plan.box("door", 196, 294, 0.9)
    plan.boxes.append(DetectionPx(label="door", box=_box(196, ROW + HALF + 1, 212, ROW + HALF + 89), confidence=0.5))
    assert not [d for d in plan.settle()[1] if d.box.y_min > ROW]


def test_settle__hairline_along_a_shared_gap_is_not_its_wall() -> None:
    """Vách kính mỏng chạy suốt khe chung của cửa sổ và cửa đi (tt069) bị bước dựng bỏ: vẫn nối tường dày qua khe."""
    plan = _plan()
    _sides(plan, 200, 420)
    plan.walls.append(_wall(150, ROW, 470, ROW, 3))
    plan.line(200, 330, -HALF, 0, HALF)
    _post(plan, 326)
    _swing(plan, 330, 420)
    plan.box("window", 200, 420, 0.7)
    walls, _ = plan.settle()
    assert any(w.thickness_px >= HALF and w.start.x <= 201 and w.end.x >= 419 for w in walls if w.start.y == ROW)


@pytest.mark.parametrize("vertical", [False, True])
def test_settle__wall_short_of_its_ink_still_frames_the_gap(vertical: bool) -> None:
    """Vector hoá để hai đầu tường hụt một nửa bề dày trước cửa lùa không hộp → kéo tới má, cửa vẫn đọc ra."""
    plan = _plan()
    _sides(plan, 200, 330)
    _panels(plan, 200, 330)
    plan.walls[-2:] = [_wall(40, ROW, 200 - 19, ROW), _wall(330 + 19, ROW, 660, ROW)]
    walls, found = plan.settle(vertical=vertical)
    assert _row(found) == [("door", 201, 330)]
    ends = sorted((w.start.x, w.end.x) for w in walls if w.start.y == ROW)
    assert ends == [(40, 201), (330, 660)]


def test_settle__wall_end_on_another_wall_is_not_pulled() -> None:
    """Trước một khe cửa thật: đầu tường đã chạm tường ngang ở góc giữ nguyên tim góc, dù mực còn đi tiếp."""
    plan = _plan()
    _sides(plan, 300 + HALF, 440)
    plan.gray[ROW - 100 : ROW + 100, 300 - HALF : 300 + HALF + 1] = 0
    corner = [_wall(40, ROW, 290, ROW), _wall(300, ROW - 100, 300, ROW + 100)]
    plan.walls[-2:-1] = corner
    walls, _ = plan.settle()
    assert [wall for wall in corner if wall not in walls] == []


def test_settle__wall_end_far_from_the_jamb_is_not_pulled() -> None:
    """Mực đi quá đầu tường hơn một bề dày: không phải đầu tường bị xương ăn mòn."""
    plan = _plan()
    _sides(plan, 200, 330)
    short = _wall(40, ROW, 200 - 2 * HALF - 8, ROW)
    plan.walls[-2] = short
    walls, _ = plan.settle()
    assert short in walls
