"""Tham số thô của một mái → node Pascal `roof` + `roof-segment` (NHA-02, thiết kế §2.C Câu 4-5).

BE ghi đủ khoá hình học để node nạp vào Pascal rồi đọc ngược ra vẫn y nguyên; lệch một khoá là mái AI bị đánh dấu
`edited` ngay lần mở đầu. Ba chỗ Pascal tự sửa node lúc nạp và cách né: `support` là `level` (cao độ do BE quyết,
Pascal không bám đỉnh tường), `pitch` luôn > 0 kể cả mái bằng, không ghi `fascia` / `metadata.autoGutter`.

Quy ước toạ độ: mặt bằng `(x, y)` mm ↔ Pascal `(x, z)` m; mặt bằng quay +θ = yaw -θ (`floorAlignment.ts:85,103`).
"""

import math
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import JsonValue

type RoofForm = Literal["flat", "shed", "gable", "hip", "mansard"]

FLAT_PITCH_DEG: Final = 40.0  # mặc định của schema Pascal; dạng `flat` bỏ qua `pitch` khi dựng hình
MAX_PITCH_DEG: Final = 85.0  # trần của schema Pascal
_DECK_M: Final = 0.1  # hai bề dày mặc định của Pascal, ghi tường minh để BE tính được cốt đỉnh hoàn thiện
_SHINGLE_M: Final = 0.05
_QUARTER_TURN: Final = math.pi / 2
_MANSARD_RATIO: Final = (0.05, 0.45)  # dải `mansardSteepWidthRatio` schema Pascal nhận
_MANSARD_DEFAULT: Final = 0.15  # mặc định của Pascal: sườn dốc chiếm 15 % cạnh ngắn
# Dải `mansardSteepHeightRatio` Pascal nhận. Không biết dốc phần trên thì lấy trần: sườn chiếm 90 % chiều cao, phần
# trên gần như bằng (mái bằng BTCT trên áp mái, như mọi bộ Mansard đã gặp).
_MANSARD_HEIGHT: Final = (0.1, 0.9)


@dataclass(frozen=True, slots=True)
class RoofRect:
    """Một mặt mái chữ nhật: tâm trên mặt bằng (mm), cạnh dọc trục chính và cạnh vuông góc trục chính."""

    cx_mm: float
    cy_mm: float
    along_mm: float
    across_mm: float


@dataclass(frozen=True, slots=True)
class RoofRects:
    """Các chữ nhật của một mái; trục chính chung quay `angle_deg` ngược chiều kim đồng hồ so với trục x."""

    angle_deg: float
    rects: tuple[RoofRect, ...]


def ridge_height_mm(
    form: RoofForm,
    width_mm: float,
    depth_mm: float,
    pitch_deg: float,
    *,
    steep_ratio: float | None = None,
    steep_height: float | None = None,
) -> float:
    """Chiều cao từ diềm tới đỉnh = quãng dốc x tan(độ dốc); quãng dốc theo dạng như `getPrimarySlopeRun` của Pascal.

    `width_mm` là cạnh mang đỉnh mái. Mái bằng không có đỉnh nên ra 0, dù node ghi `pitch` 40. Mansard: quãng dốc là
    `steep_ratio` (vắng: mặc định của Pascal) x cạnh ngắn, và sườn dốc chỉ chiếm `steep_height` chiều cao (vắng: trần
    `_MANSARD_HEIGHT`, như `getPrimarySlopeRiseFraction`).
    """
    short = min(width_mm, depth_mm)
    run = {
        "flat": 0.0,
        "shed": depth_mm,
        "gable": depth_mm / 2,
        "hip": short / 2,
        "mansard": short * (steep_ratio or _MANSARD_DEFAULT),
    }[form]
    rise = run * math.tan(math.radians(pitch_deg))
    return rise / (steep_height or _MANSARD_HEIGHT[1]) if form == "mansard" else rise


def _clamp(value: float, bounds: tuple[float, float]) -> float:
    """`value` kẹp vào `bounds`, tròn 6 chữ số như các số khác ghi vào node."""
    return round(min(max(value, bounds[0]), bounds[1]), 6)


def mansard_steep(short_mm: float, wall_top_mm: float, pitch_deg: float, band_mm: float | None) -> tuple[float, float]:
    """Sườn dốc Mansard chung cho mọi chữ nhật của mái: (quãng ngang sườn, cốt diềm so với sàn), mm. `short_mm` là cạnh
    ngắn nhỏ nhất trong các chữ nhật.

    Có dải `band_mm` (tường áp mái lùi vào so với tầng dưới): sườn vươn đúng dải nên chỗ gãy chạm đỉnh tường
    `wall_top_mm`, và diềm hạ xuống `wall_top_mm - dải x tan(độ dốc)`; dải rộng hơn quãng sườn với được từ sàn thì sườn
    đứng từ sàn. Không dải: mái ngồi trên đỉnh tường, sườn theo tỉ lệ mặc định của Pascal. Quãng kẹp theo dải tỉ lệ
    Pascal nhận (`_MANSARD_RATIO` x `short_mm`) rồi mới tính diềm, để node nạp vào không bị Pascal tự sửa.
    """
    tan = math.tan(math.radians(pitch_deg))
    if band_mm is None or not 0 < pitch_deg < MAX_PITCH_DEG or short_mm <= 0:
        return _MANSARD_DEFAULT * short_mm, wall_top_mm
    run = _clamp(min(band_mm, wall_top_mm / tan) / short_mm, _MANSARD_RATIO) * short_mm
    return run, max(0.0, wall_top_mm - run * tan)


def _mansard_ratios(short_mm: float, run_mm: float | None, pitch_deg: float, top_deg: float | None) -> dict[str, float]:
    """Hai tỉ lệ Mansard của một chữ nhật cạnh ngắn `short_mm`: quãng sườn `run_mm` / cạnh ngắn (vắng: mặc định của
    Pascal), và phần chiều cao của sườn sao cho phần trên dốc `top_deg` (vắng: trần, phần trên gần như bằng)."""
    width = _MANSARD_DEFAULT if run_mm is None else _clamp(run_mm / short_mm, _MANSARD_RATIO)
    height = _MANSARD_HEIGHT[1]
    if top_deg is not None:
        rise = width * short_mm * math.tan(math.radians(pitch_deg))
        upper = (0.5 - width) * short_mm * math.tan(math.radians(top_deg))
        height = _clamp(rise / (rise + upper), _MANSARD_HEIGHT)
    return {"mansardSteepWidthRatio": width, "mansardSteepHeightRatio": height}


def _metres(mm: float) -> float:
    """mm → m, tròn tới micromet; cộng 0.0 để số không âm không ra JSON."""
    return round(mm / 1000, 6) + 0.0


def head_node(roof_id: str, at_mm: tuple[float, float, float], *, rotation: float = 0.0) -> dict[str, JsonValue]:
    """Node `roof` (cha của các `roof-segment`): gốc `at_mm` theo `(x, cao, z)` của Pascal, quay `rotation` rad."""
    return {
        "object": "node",
        "id": f"roof_{roof_id}",
        "type": "roof",
        "visible": True,
        "metadata": {},
        "position": [_metres(value) for value in at_mm],
        "rotation": rotation,
        "support": {"kind": "level"},
    }


def segment_node(
    node_id: str,
    form: RoofForm,
    *,
    at_mm: tuple[float, float, float],
    size_mm: tuple[float, float],
    rotation: float,
    pitch_deg: float,
    wall_thickness_mm: float,
    overhang_mm: float,
    wall_height_mm: float = 0.0,
) -> dict[str, JsonValue]:
    """Một node `roof-segment` đủ khoá hình học: tâm `at_mm` so với node `roof`, `size_mm` = (`width`, `depth`)."""
    return {
        "object": "node",
        "id": node_id,
        "type": "roof-segment",
        "visible": True,
        "metadata": {},
        "position": [_metres(value) for value in at_mm],
        "rotation": rotation,
        "roofType": form,
        "width": _metres(size_mm[0]),
        "depth": _metres(size_mm[1]),
        "wallHeight": _metres(wall_height_mm),
        "pitch": pitch_deg,
        "wallThickness": _metres(wall_thickness_mm),
        "deckThickness": _DECK_M,
        "overhang": _metres(overhang_mm),
        "shingleThickness": _SHINGLE_M,
    }


def roof_nodes(
    rects: RoofRects,
    *,
    form: RoofForm,
    pitch_deg: float,
    quarter_turns: int,
    eave_above_floor_mm: float,
    overhang_mm: float,
    wall_thickness_mm: float,
    roof_id: str,
    mansard_run_mm: float | None = None,
    mansard_top_deg: float | None = None,
) -> tuple[dict[str, JsonValue], ...]:
    """Phần tử của `Roof.nodes`: node `roof` rồi mỗi chữ nhật một `roof-segment`, không mang cây.

    `eave_above_floor_mm` là cốt diềm (mặt dưới kết cấu mái tại mép tường) so với sàn tầng mái che; `overhang_mm` là
    độ đua ngang. `quarter_turns` quay đỉnh mái quanh tâm từng chữ nhật; 0 là đỉnh dọc cạnh dài. Mái một dốc: mép cao
    nằm ở phía -z cục bộ của mặt mái (`getRoofSegmentSurfaceY` của Pascal), tức phía âm của trục vuông góc trục chính
    khi `quarter_turns` = 0 trên chữ nhật nằm dọc trục; mỗi phần tư vòng đưa mép cao sang -dọc, +vuông góc, +dọc.
    Mái bằng bỏ qua `pitch_deg`. Ném `ValueError` cho tham số Pascal sẽ tự sửa (độ dốc ngoài (0, 85), kích thước
    không dương) hoặc dựng sai hình: shed nhiều mặt không che được mặt anh em. Mansard ghi thêm hai tỉ lệ mỗi mặt
    (`_mansard_ratios`): mọi mặt chung quãng sườn `mansard_run_mm` (từ `mansard_steep`) nên các mặt chồng nhau gặp
    nhau đúng chỗ gãy; `mansard_top_deg` là dốc phần trên. Mái bằng nhiều chữ nhật là mỗi chữ nhật một tấm `flat`
    cùng cao độ; trang 3D dựng các tấm chồng nhau thành một khối liền (`changes/NHA-10g.md`).
    """
    sloped = form != "flat"
    if not rects.rects:
        raise ValueError("mái phải có ít nhất một chữ nhật")
    sides = [side for rect in rects.rects for side in (rect.along_mm, rect.across_mm)]
    if not all(0 < side < math.inf for side in sides) or not all(
        0 <= t < math.inf for t in (overhang_mm, wall_thickness_mm)
    ):
        raise ValueError("kích thước mái phải hữu hạn: cạnh chữ nhật dương, độ đua và bề dày tường không âm")
    if sloped and not 0 < pitch_deg < MAX_PITCH_DEG:
        raise ValueError(f"độ dốc mái {pitch_deg}° nằm ngoài (0, {MAX_PITCH_DEG})")
    if quarter_turns not in range(4):
        raise ValueError(f"hướng mái {quarter_turns} phải là 0..3 phần tư vòng")
    if form == "shed" and len(rects.rects) > 1:
        raise ValueError("mái một dốc chỉ dựng được trên một chữ nhật")

    angle = math.radians(rects.angle_deg)
    cos, sin = math.cos(angle), math.sin(angle)
    framed = [(r.cx_mm * cos + r.cy_mm * sin, -r.cx_mm * sin + r.cy_mm * cos, r) for r in rects.rects]
    mid_u = (min(u - r.along_mm / 2 for u, _, r in framed) + max(u + r.along_mm / 2 for u, _, r in framed)) / 2
    mid_v = (min(v - r.across_mm / 2 for _, v, r in framed) + max(v + r.across_mm / 2 for _, v, r in framed)) / 2
    pitch = pitch_deg if sloped else FLAT_PITCH_DEG
    slope_cos = math.cos(math.radians(pitch)) if sloped else 1.0

    roof = head_node(
        roof_id,
        (mid_u * cos - mid_v * sin, eave_above_floor_mm, mid_u * sin + mid_v * cos),
        rotation=-angle + 0.0,
    )
    segments: list[dict[str, JsonValue]] = []
    for index, (u, v, rect) in enumerate(framed):
        turns = (quarter_turns + int(rect.along_mm < rect.across_mm)) % 4
        width, depth = (rect.across_mm, rect.along_mm) if turns % 2 else (rect.along_mm, rect.across_mm)
        segment = segment_node(
            f"rseg_{roof_id}_{index}",
            form,
            at_mm=(u - mid_u, 0.0, v - mid_v),
            size_mm=(width, depth),
            rotation=turns * _QUARTER_TURN,
            pitch_deg=pitch,
            wall_thickness_mm=wall_thickness_mm,
            overhang_mm=overhang_mm / slope_cos,
        )
        if form == "mansard":
            segment |= _mansard_ratios(min(width, depth), mansard_run_mm, pitch_deg, mansard_top_deg)
        segments.append(segment)
    return (roof, *segments)
