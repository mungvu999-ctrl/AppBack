"""Mặt bằng tổng hợp cho test chồng tầng (NHA-11a): một căn nhà 12 x 9 m không đều, dời được theo (dx, dy).

Một bộ dữ liệu cho cả bộ chuyển (`packages/vision/stacking/floors.py`), luật nhóm X
(`packages/domain/drawing_set/stacking.py`) lẫn tác vụ ráp: số đo của mọi tầng test giống nhau, chỉ khác độ dời và
chỗ cố ý làm sai. Tường đặt lệch nhau không theo chu kỳ để phép chồng có một đáp án rõ.

Quy ước dời: tầng trên dựng bằng `house(dx=-sx, dy=-sy)` thì độ dời đúng "dưới = trên + dịch" là `(sx, sy)`.
`suffix` nối vào thân mọi id vì id thực thể là duy nhất trong cả dự án (W4).
"""

from collections.abc import Sequence
from typing import Final, Literal

from packages.domain.spatial.model import Axis, BoundingBox, Furniture, Point, Room, Segment, SpatialLayer, Wall

XY = tuple[int, int]
WallKind = Literal["loadBearing", "partition", "envelope"]

_REVIEW: Final = {"confidence": 0.8, "source": "ai", "reviewed": False}
# (đầu, cuối, loại, bề dày): khung bao, một tường chịu lực dọc, vách ngăn đặt lệch, hai vách của buồng thang.
HOUSE_WALLS: Final[tuple[tuple[XY, XY, WallKind, int], ...]] = (
    ((0, 0), (12000, 0), "envelope", 200),
    ((12000, 0), (12000, 9000), "envelope", 200),
    ((12000, 9000), (0, 9000), "envelope", 200),
    ((0, 9000), (0, 0), "envelope", 200),
    ((4700, 0), (4700, 9000), "loadBearing", 200),
    ((0, 3800), (4700, 3800), "partition", 100),
    ((2100, 3800), (2100, 9000), "partition", 100),
    ((4700, 5200), (12000, 5200), "partition", 100),
    ((8300, 5200), (8300, 9000), "partition", 100),
    ((4700, 3000), (7000, 3000), "partition", 100),
    ((7000, 0), (7000, 3000), "partition", 100),
)
HOUSE_ROOMS: Final[tuple[tuple[tuple[XY, XY], str], ...]] = (
    (((0, 0), (4700, 3800)), "bedroom"),
    (((0, 3800), (4700, 9000)), "livingRoom"),
    (((7000, 0), (12000, 5200)), "kitchen"),
    (((4700, 5200), (12000, 9000)), "bedroom"),
    (((4700, 0), (7000, 3000)), "stairwell"),
    (((4700, 3000), (7000, 5200)), "corridor"),
)
_AXES_V: Final = (("A", 0), ("B", 4700), ("C", 12000))
_AXES_H: Final = (("1", 0), ("2", 5200), ("3", 9000))


def _id(prefix: str, number: int, suffix: str) -> str:
    """Id W4 `<tiền tố>-T<9 chữ số><hậu tố>`: thân luôn ≥ 10 ký tự; hậu tố chỉ chữ số/chữ HOA."""
    return f"{prefix}-T{number:09d}{suffix}"


def _pt(xy: XY, dx: int, dy: int) -> dict[str, int]:
    """Một điểm đã dời, dạng dây."""
    return {"x": xy[0] + dx, "y": xy[1] + dy}


def wall(
    level_id: str,
    number: int,
    start: XY,
    end: XY,
    kind: WallKind = "partition",
    thickness: int = 200,
    *,
    suffix: str = "",
) -> Wall:
    """Một tường AI chưa duyệt từ `start` tới `end` (mm)."""
    return Wall.model_validate(
        {
            "id": _id("W", number, suffix),
            "levelId": level_id,
            "centreline": {"start": _pt(start, 0, 0), "end": _pt(end, 0, 0)},
            "thicknessMm": thickness,
            "heightMm": 3000,
            "kind": kind,
            "openingIds": [],
            **_REVIEW,
        }
    )


def room(level_id: str, number: int, corners: tuple[XY, XY], usage: str = "bedroom", *, suffix: str = "") -> Room:
    """Một phòng chữ nhật theo hai góc đối nhau (mm)."""
    (x0, y0), (x1, y1) = corners
    return Room.model_validate(
        {
            "id": _id("R", number, suffix),
            "levelId": level_id,
            "name": "Phòng",
            "usage": usage,
            "outline": [{"x": x, "y": y} for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))],
            "areaM2": 0.0,
            "wallIds": [],
            **_REVIEW,
        }
    )


def stair(level_id: str, number: int, corners: tuple[XY, XY], *, suffix: str = "") -> Furniture:
    """Một đồ `stair` chiếm khung hai góc đối nhau (mm)."""
    (x0, y0), (x1, y1) = corners
    return Furniture(
        id=_id("F", number, suffix),
        level_id=level_id,
        kind="stair",
        centre=Point(x=(x0 + x1) // 2, y=(y0 + y1) // 2),
        bounding_box=BoundingBox(min=Point(x=x0, y=y0), max=Point(x=x1, y=y1)),
        rotation_deg=0.0,
        confidence=0.8,
        source="ai",
        reviewed=False,
    )


def _axis(level_id: str, number: int, label: str, line: tuple[XY, XY], *, suffix: str) -> Axis:
    """Một trục có nhãn; hướng suy từ đoạn (cùng x là trục đứng)."""
    (x0, y0), (x1, y1) = line
    return Axis(
        id=_id("A", number, suffix),
        level_id=level_id,
        label=label,
        direction="vertical" if x0 == x1 else "horizontal",
        line=Segment(start=Point(x=x0, y=y0), end=Point(x=x1, y=y1)),
        confidence=0.8,
        source="ai",
        reviewed=False,
    )


def shifted(xy: XY, dx: int, dy: int) -> XY:
    """Một điểm dời (dx, dy)."""
    return xy[0] + dx, xy[1] + dy


def house(
    level_id: str,
    *,
    dx: int = 0,
    dy: int = 0,
    suffix: str = "",
    walls: Sequence[tuple[XY, XY, WallKind, int]] = HOUSE_WALLS,
    rooms: Sequence[tuple[tuple[XY, XY], str]] = HOUSE_ROOMS,
    with_axes: bool = True,
) -> tuple[SpatialLayer, tuple[Axis, ...]]:
    """Lớp tầng (tường, phòng) và trục có nhãn của căn nhà mẫu, mọi toạ độ dời (dx, dy) mm.

    `walls`/`rooms` thay danh sách mẫu (ca vi phạm); `with_axes=False` bỏ trục (tầng không có lưới).
    """
    wall_items = tuple(
        wall(level_id, i, shifted(a, dx, dy), shifted(b, dx, dy), kind, t, suffix=suffix)
        for i, (a, b, kind, t) in enumerate(walls)
    )
    room_items = tuple(
        room(level_id, i, (shifted(a, dx, dy), shifted(b, dx, dy)), usage, suffix=suffix)
        for i, ((a, b), usage) in enumerate(rooms)
    )
    layer = SpatialLayer(walls=wall_items, openings=(), rooms=room_items, furniture=())
    if not with_axes:
        return layer, ()
    lines = [(lab, ((x, -1500), (x, 10500))) for lab, x in _AXES_V] + [
        (lab, ((-1500, y), (13500, y))) for lab, y in _AXES_H
    ]
    axes = tuple(
        _axis(level_id, i, lab, (shifted(a, dx, dy), shifted(b, dx, dy)), suffix=suffix)
        for i, (lab, (a, b)) in enumerate(lines)
    )
    return layer, axes
