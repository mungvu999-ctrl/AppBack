"""Luật hậu xử lý đầu ra AI: thiết bị áp tường (luật 1), cửa sổ chỉ trên tường ngoài (luật 2, kèm cửa lùa ra lô
gia), tường mép ngoài là tường bao (luật 3), hướng đồ (luật 4, `orient.py`).

Gương `FIXTURE-OFF-WALL` và `WINDOW-ON-INNER-WALL` của FE (`fitout/index.ts`) để luật QC
không bắn trên đầu ra AI. Chỉ đụng thực thể `source="ai"` và `reviewed=False` (K21);
không đặt `reviewed`, không đổi `source`, không tạo id. Hàm thuần và idempotent.

Trang thật có tới 20.000 tường và 5.000 phòng, nên cả hai luật tra qua lưới ô
`GRID_CELL_MM`. Chỉ mục chỉ cắt ứng viên xa chắc chắn không đổi quyết định: kết quả
bằng hệt bản quét hết (test đối chiếu với bản tham chiếu).
"""

import math
from collections.abc import Iterator, Sequence
from typing import Final

from packages.domain.rules_ai.constants import (
    EXTERIOR_PROBE_MM,
    FIXTURE_SNAP_REACH_MM,
    GRID_CELL_MM,
    LOW_CONFIDENCE_CAP,
    SLIDING_DOOR_HEIGHT_MM,
    SLIDING_DOOR_MIN_WIDTH_MM,
    SLIDING_LOGGIA_MIN_DEPTH_MM,
    SLIDING_PANE_GAP_MM,
    SLIDING_PANE_TOLERANCE,
    WALL_HUGGING_KINDS,
    WALL_HUGGING_TOLERANCE_MM,
)
from packages.domain.rules_ai.geometry import (
    CellKey,
    Nearest,
    WallSide,
    bounds_of,
    cell_keys,
    in_bounds,
    nearest_probe,
    outline_contains,
    wall_side_by,
)
from packages.domain.rules_ai.orient import BACK_TO_WALL_MM, orient_furniture, world_box
from packages.domain.spatial import BoundingBox, Furniture, Opening, Point, Room, SpatialLayer, Wall, js_round


def _editable(entity: Wall | Opening | Furniture) -> bool:
    """Chỉ mục AI chưa duyệt được đổi; mục của người hay đã duyệt đi ra nguyên vẹn (K21)."""
    return entity.source == "ai" and not entity.reviewed


def _capped[T: (Wall, Opening, Furniture)](entity: T) -> T:
    """Hạ `confidence` xuống trần `LOW_CONFIDENCE_CAP` bằng `min`, nên lượt thứ hai không hạ thêm."""
    if entity.confidence <= LOW_CONFIDENCE_CAP:
        return entity
    return entity.model_copy(update={"confidence": LOW_CONFIDENCE_CAP})


_SLACK_MM: Final = 1
"""Nở thêm khi nội suy `y` trên đường tim: sai số số thực ở biên ô chỉ được làm **thừa** ô, không thiếu."""


def _band_cells(start: Point, end: Point, reach: float) -> Iterator[CellKey]:
    """Mọi ô lưới chứa điểm cách đoạn `start-end` ≤ `reach` (siêu tập), số ô tuyến tính theo chiều dài đoạn.

    Duyệt từng cột ô: điểm `p` trong cột `[cx·C, (cx+1)·C)` cách đoạn ≤ `reach` thì có `q` trên đoạn
    với `|p - q|∞ ≤ reach`, nên `q.x` nằm trong cột nở `reach` và `p.y` lệch ≤ `reach` khỏi khoảng `y`
    của đường tim trên đó. Hộp bao nở (cách cũ) cho tường chéo dài L tới (L/C)² ô (NO-252).
    """
    (low_x, low_y), (high_x, high_y) = sorted(((start.x, start.y), (end.x, end.y)))
    run_x = high_x - low_x
    for cell_x in range(math.floor((low_x - reach) // GRID_CELL_MM), math.floor((high_x + reach) // GRID_CELL_MM) + 1):
        if run_x == 0:
            y_from, y_to = float(low_y), float(high_y)
        else:
            left = max(low_x, cell_x * GRID_CELL_MM - reach)
            right = min(high_x, (cell_x + 1) * GRID_CELL_MM + reach)
            y_from = low_y + (high_y - low_y) * (left - low_x) / run_x
            y_to = low_y + (high_y - low_y) * (right - low_x) / run_x
        bottom = min(y_from, y_to) - reach - _SLACK_MM
        top = max(y_from, y_to) + reach + _SLACK_MM
        for cell_y in range(math.floor(bottom // GRID_CELL_MM), math.floor(top // GRID_CELL_MM) + 1):
            yield cell_x, cell_y


class _WallIndex:
    """Lưới ô các tường, mỗi tường vào các ô của dải quanh đường tim nở `thicknessMm / 2 + FIXTURE_SNAP_REACH_MM`.

    Tường ngoài các ô mà hộp đồ chạm có `gap > FIXTURE_SNAP_REACH_MM` (mọi điểm dò cách
    đường tim quá tầm), nên bỏ chúng không đổi quyết định.
    """

    def __init__(self, walls: Sequence[Wall]) -> None:
        """Dựng lưới một lần cho cả lượt `apply_post_rules`."""
        self.walls = walls
        self._cells: dict[CellKey, list[int]] = {}
        for position, wall in enumerate(walls):
            line = wall.centreline
            # Tường cong phồng khỏi dây tới |sagitta|: nở dải thêm chừng ấy để lưới vẫn phủ cả cung.
            reach = wall.thickness_mm / 2 + FIXTURE_SNAP_REACH_MM + abs(wall.curve_offset_mm)
            for key in _band_cells(line.start, line.end, reach):
                self._cells.setdefault(key, []).append(position)

    def candidates(self, box: BoundingBox) -> list[int]:
        """Vị trí các tường có thể trong tầm với của hộp, theo thứ tự `walls` (giữ luật hoà)."""
        found: set[int] = set()
        for key in cell_keys((box.min.x, box.min.y, box.max.x, box.max.y), GRID_CELL_MM):
            found.update(self._cells.get(key, ()))
        return sorted(found)

    def nearest(self, box: BoundingBox) -> tuple[float, Nearest] | None:
        """Khe tới mặt tường gần nhất và điểm dò tương ứng, hoà thì tường đứng trước; `None` khi không có ứng viên."""
        best: tuple[float, Nearest] | None = None
        for position in self.candidates(box):
            wall = self.walls[position]
            near = nearest_probe(box, wall)
            gap = max(0.0, near.distance - wall.thickness_mm / 2)
            if best is None or gap < best[0]:
                best = gap, near
        return best


def _shifted(box: BoundingBox, dx: int, dy: int) -> BoundingBox:
    """Hộp dời `(dx, dy)`."""
    return BoundingBox(min=Point(x=box.min.x + dx, y=box.min.y + dy), max=Point(x=box.max.x + dx, y=box.max.y + dy))


def _snap_fixture(item: Furniture, index: _WallIndex) -> Furniture:
    """Luật 1 cho một đồ đạc: dời sát mặt tường gần nhất khi khe trong `(50, 300]` mm, kèm hạ tin cậy.

    Vector dời `(f - p) x gap / d` với `p` là điểm dò gần nhất (khoảng cách `d`), `f` chân
    đường vuông góc; làm tròn từng thành phần bằng `js_round`. Ngoài khoảng đó giữ nguyên:
    ≤ 50 là đã áp tường, > 300 là sai phòng, việc của người duyệt.
    """
    found = index.nearest(world_box(item))
    if found is None or not WALL_HUGGING_TOLERANCE_MM < found[0] <= FIXTURE_SNAP_REACH_MM:
        return item
    gap, near = found
    dx = js_round((near.foot[0] - near.probe[0]) * gap / near.distance)
    dy = js_round((near.foot[1] - near.probe[1]) * gap / near.distance)
    moved = item.model_copy(
        update={
            "centre": Point(x=item.centre.x + dx, y=item.centre.y + dy),
            "bounding_box": _shifted(item.bounding_box, dx, dy),
        }
    )
    return _capped(moved)


def _snap_fixtures(layer: SpatialLayer) -> tuple[Furniture, ...]:
    """Luật 1 cho cả lớp; thứ tự đồ đạc giữ nguyên. Không dựng chỉ mục khi không có đồ nào đủ điều kiện."""
    eligible = [_editable(item) and item.kind in WALL_HUGGING_KINDS for item in layer.furniture]
    if not any(eligible):
        return layer.furniture
    index = _WallIndex(layer.walls)
    return tuple(
        _snap_fixture(item, index) if flag else item for item, flag in zip(layer.furniture, eligible, strict=True)
    )


class _RoomIndex:
    """Lưới ô các phòng theo hộp bao (tính một lần); điểm chỉ thử `outline_contains` với phòng có hộp chứa điểm.

    Điểm ngoài hộp bao chắc chắn ngoài đường bao, nên kết quả bằng hệt quét mọi phòng.
    """

    def __init__(self, rooms: Sequence[Room]) -> None:
        """Dựng lưới: mỗi phòng vào mọi ô chạm hộp bao của nó."""
        self._entries = [(room.outline, bounds_of(room.outline)) for room in rooms]
        self._cells: dict[CellKey, list[int]] = {}
        for position, (_, bounds) in enumerate(self._entries):
            for key in cell_keys(bounds, GRID_CELL_MM):
                self._cells.setdefault(key, []).append(position)

    def at(self, x: float, y: float) -> int | None:
        """Vị trí (trong `rooms`) của phòng đầu tiên chứa điểm `(x, y)`; `None` khi điểm ngoài mọi phòng."""
        key = math.floor(x // GRID_CELL_MM), math.floor(y // GRID_CELL_MM)
        for position in self._cells.get(key, ()):
            outline, bounds = self._entries[position]
            if in_bounds(bounds, x, y) and outline_contains(outline, x, y):
                return position
        return None

    def contains(self, x: float, y: float) -> bool:
        """Có phòng nào chứa điểm `(x, y)` không."""
        return self.at(x, y) is not None


def _envelope(wall: Wall) -> Wall:
    """Tường được phân loại lại thành `envelope`, tin cậy hạ về trần (không lật im lặng)."""
    return _capped(wall.model_copy(update={"kind": "envelope"}))


def _is_target(opening: Opening, host: Wall) -> bool:
    """Cửa sổ AI chưa duyệt trên tường chưa phải `envelope`: đối tượng của luật 2."""
    return opening.kind == "window" and _editable(opening) and host.kind != "envelope"


def _rooms_beside(
    opening: Opening, host: Wall, rooms: _RoomIndex, reach: float | None = None
) -> tuple[int | None, int | None]:
    """Phòng hai bên ô mở, dò tại tâm ô mở cách mặt tường `EXTERIOR_PROBE_MM` (cùng tầm với `wall_side_by`), hay cách
    tim tường `reach` mm nếu có.

    Dò ở tâm ô mở chứ không ở giữa tường: tường dài có thể chỉ kề lô gia một đoạn.
    """
    line = host.centreline
    run_x, run_y = line.end.x - line.start.x, line.end.y - line.start.y
    length = math.hypot(run_x, run_y)
    along = (opening.offset_mm + opening.width_mm / 2) / length
    reach = host.thickness_mm / 2 + EXTERIOR_PROBE_MM if reach is None else reach
    mid_x, mid_y = line.start.x + run_x * along, line.start.y + run_y * along
    shift_x, shift_y = -run_y / length * reach, run_x / length * reach
    return rooms.at(mid_x + shift_x, mid_y + shift_y), rooms.at(mid_x - shift_x, mid_y - shift_y)


def _entered_rooms(layer: SpatialLayer, walls: dict[str, Wall], rooms: _RoomIndex) -> set[int]:
    """Phòng đã có cửa đi nối sang phòng khác (hai bên cửa đều là phòng), mọi nguồn, tính trên lớp vào."""
    entered: set[int] = set()
    for opening in layer.openings:
        host = walls.get(opening.wall_id)
        if opening.kind == "door" and host is not None and host.curve_offset_mm == 0:
            sides = _rooms_beside(opening, host, rooms)
            if None not in sides:
                entered.update(side for side in sides if side is not None)
    return entered


def _sliding_door(
    opening: Opening, host: Wall, rooms: _RoomIndex, usages: Sequence[str], entered: set[int]
) -> Opening | None:
    """Cửa sổ rộng giữa một phòng và lô gia chưa có lối vào → cửa đi lùa (BENCH3D-12); không khớp → `None`.

    Bộ dò gán `window` cho vách kính lùa ra lô gia (nét đôi, không cung). Lô gia phải vào được từ trong nhà:
    chưa có cửa đi nào nối nó với phòng khác thì ô kính rộng ≥ `SLIDING_DOOR_MIN_WIDTH_MM` là lối vào. Lô gia đã
    có cửa đi thì ô kính là cửa sổ thật, giữ. Lô gia phải sâu quá `SLIDING_LOGGIA_MIN_DEPTH_MM` trước ô kính (dải
    hẹp là phòng ảo, không phải chỗ bước ra). Tường cong bỏ qua (`offsetMm` đo theo cung, không theo dây).
    """
    if opening.width_mm < SLIDING_DOOR_MIN_WIDTH_MM or host.curve_offset_mm != 0:
        return None
    sides = _rooms_beside(opening, host, rooms)
    if None in sides:
        return None
    loggias = [
        k for k, side in enumerate(sides) if side is not None and side not in entered and usages[side] == "loggia"
    ]
    if not loggias:
        return None
    deep = _rooms_beside(
        opening, host, rooms, max(SLIDING_LOGGIA_MIN_DEPTH_MM, host.thickness_mm / 2 + EXTERIOR_PROBE_MM)
    )
    if all(deep[k] != sides[k] for k in loggias):
        return None
    update = {"kind": "door", "swing": "sliding", "height_mm": SLIDING_DOOR_HEIGHT_MM, "sill_height_mm": 0}
    return _capped(opening.model_copy(update=update))


def _pane_runs(row: Sequence[Opening], host: Wall) -> list[list[Opening]]:
    """Các nhóm ≥ 2 hộp cửa sổ liền nhau trên `host` (`row` xếp theo `offset_mm`) là cánh của cùng một vách kính.

    Liền nhau: cách ≤ `SLIDING_PANE_GAP_MM`. Hoặc tường chỉ có đúng hai hộp và chúng là hai cánh ngoài của vách bốn
    cánh (`SLIDING_PANE_TOLERANCE`). Cách xa hơn là có trụ tường, và ô mở khác xen giữa cũng tách nhóm.
    """

    def gap(left: Opening, right: Opening) -> int:
        """Khoảng tường (mm) giữa hai ô mở."""
        return right.offset_mm - left.offset_mm - left.width_mm

    runs: list[list[Opening]] = []
    for opening in row:
        last = runs[-1][-1] if runs else None
        if last and _is_target(last, host) and _is_target(opening, host) and gap(last, opening) <= SLIDING_PANE_GAP_MM:
            runs[-1].append(opening)
        else:
            runs.append([opening])
    if len(row) == len(runs) == 2 and all(_is_target(o, host) for o in row):
        pane = (row[0].width_mm + row[1].width_mm) / 2
        off = max(abs(row[0].width_mm - row[1].width_mm), abs(gap(*row) - 2 * pane) / 2)
        if off <= SLIDING_PANE_TOLERANCE * pane:
            return [list(row)]
    return [run for run in runs if len(run) > 1]


def _glazed_doors(
    layer: SpatialLayer, walls: dict[str, Wall], rooms: _RoomIndex, usages: Sequence[str], entered: set[int]
) -> tuple[dict[str, Opening], set[str]]:
    """Vách kính lùa bị dò thành nhiều cửa sổ hẹp → `(cửa đi theo id cánh đầu, id các cánh đã nhập vào nó)`.

    Từng cánh hẹp hơn `SLIDING_DOOR_MIN_WIDTH_MM` nên `_sliding_door` bỏ qua, lô gia không có lối vào. Ghép các cánh
    của cùng một vách (`_pane_runs`), mọi cánh kề cùng hai phòng, rồi hỏi chính `_sliding_door` trên cả vách.
    """
    rows: dict[str, list[Opening]] = {}
    for opening in layer.openings:
        rows.setdefault(opening.wall_id, []).append(opening)
    doors: dict[str, Opening] = {}
    absorbed: set[str] = set()
    for wall_id, row in rows.items():
        host = walls.get(wall_id)
        if host is None or len(row) < 2:
            continue
        for run in _pane_runs(sorted(row, key=lambda o: o.offset_mm), host):
            start = run[0].offset_mm
            width = max(o.offset_mm + o.width_mm for o in run) - start
            whole = run[0].model_copy(update={"width_mm": width, "confidence": min(o.confidence for o in run)})
            door = _sliding_door(whole, host, rooms, usages, entered)
            if door is not None and len({_rooms_beside(o, host, rooms) for o in run}) == 1:
                doors[door.id] = door
                absorbed.update(o.id for o in run[1:])
    return doors, absorbed


def _fix_windows(layer: SpatialLayer) -> tuple[tuple[Wall, ...], tuple[Opening, ...]]:
    """Luật 2: cửa sổ AI chưa duyệt trên tường chưa phải `envelope`, quyết một lần cho mỗi tường chủ.

    Trước hết cửa sổ rộng giữa một phòng và lô gia chưa có lối vào thành cửa đi lùa, hạ tin cậy (`_sliding_door`); vách
    kính bị dò thành nhiều cánh thì ghép lại thành một cửa, các cánh sau bị bỏ (`_glazed_doors`).
    Còn lại: `exterior` mà tường chủ AI chưa duyệt → tường thành `envelope`. `interior`, hoặc
    tường chủ không được đổi → giữ cửa sổ, hạ tin cậy của nó; không xoá, không đổi thành
    cửa đi (việc của người duyệt). `unknown` (chưa có phòng) → giữ nguyên.
    """
    walls: dict[str, Wall] = {}
    for wall in layer.walls:
        walls.setdefault(wall.id, wall)
    rooms = _RoomIndex(layer.rooms)
    usages = [room.usage for room in layer.rooms]
    entered = _entered_rooms(layer, walls, rooms)
    doors, absorbed = _glazed_doors(layer, walls, rooms, usages, entered)
    sides: dict[str, WallSide] = {}
    promoted: set[str] = set()
    openings: list[Opening] = []
    for opening in layer.openings:
        if opening.id in absorbed:
            continue
        host = walls.get(opening.wall_id)
        if host is None or not _is_target(opening, host):
            openings.append(opening)
            continue
        door = doors.get(opening.id) or _sliding_door(opening, host, rooms, usages, entered)
        if door is not None:
            openings.append(door)
            continue
        if host.id not in sides:
            sides[host.id] = wall_side_by(host, rooms.contains)
        side = sides[host.id]
        if side == "exterior" and _editable(host):
            promoted.add(host.id)
            openings.append(opening)
        else:
            openings.append(opening if side == "unknown" else _capped(opening))
    kept = [
        w.model_copy(update={"opening_ids": tuple(i for i in w.opening_ids if i not in absorbed)})
        if not absorbed.isdisjoint(w.opening_ids)
        else w
        for w in layer.walls
    ]
    return tuple(_envelope(w) if w.id in promoted and _editable(w) else w for w in kept), tuple(openings)


def apply_post_rules(layer: SpatialLayer) -> SpatialLayer:
    """Áp luật 1, luật 2 rồi luật 3 lên lớp vừa dựng từ pipeline; trả lớp mới, không sửa `layer`.

    Idempotent: `f(f(x)) == f(x)`, vì luật 1 đưa khe về ≤ 50 và hạ tin cậy bằng `min`,
    luật 2 chỉ đổi tường thành `envelope` (bị bỏ qua từ lượt sau), hạ tin cậy bằng `min`, hoặc đổi cửa sổ thành
    cửa đi (lượt sau không còn là cửa sổ; tập phòng có lối vào chỉ lớn thêm nên cửa sổ còn lại vẫn giữ).
    Luật 1 chỉ dời đồ và luật 2 không đổi hình học nên hai luật độc lập về chỉ mục. Luật 4 chỉ quay
    đồ còn 0° và luật 1 đo theo hộp thế giới, nên lượt hai không đổi gì.
    """
    furniture = _orient(_snap_fixtures(layer), layer.walls)
    walls, openings = _fix_windows(layer)
    walls = _envelope_exterior(walls, layer.rooms)
    return SpatialLayer(walls=walls, openings=openings, rooms=layer.rooms, furniture=furniture, roofs=layer.roofs)


def _envelope_exterior(walls: tuple[Wall, ...], rooms: Sequence[Room]) -> tuple[Wall, ...]:
    """Luật 3: tường `partition` AI chưa duyệt có đúng một bên là phòng → `envelope`, giữ tin cậy.

    Bước dựng gán mọi tường `partition`; thiếu luật này tường bao không có cửa sổ hiện "vách ngăn" (P04).
    Bản trùng id quyết theo bản đứng đầu như luật 2: bản đầu không được đổi thì không bản nào đổi.
    Chạy sau luật 2 nên tường bao có cửa sổ vẫn hạ tin cậy ở luật 2; lượt sau bỏ qua `envelope` → idempotent.
    """
    if not rooms:
        return walls
    index = _RoomIndex(rooms)
    first: dict[str, Wall] = {}
    for wall in walls:
        first.setdefault(wall.id, wall)

    def promoted(wall: Wall) -> bool:
        """Tường AI `partition` (và bản đầu cùng id) được đổi, nằm ở mép ngoài các phòng."""
        if wall.kind != "partition" or not (_editable(wall) and _editable(first[wall.id])):
            return False
        return wall_side_by(wall, index.contains) == "exterior"

    return tuple(wall.model_copy(update={"kind": "envelope"}) if promoted(wall) else wall for wall in walls)


def _orient(furniture: tuple[Furniture, ...], walls: Sequence[Wall]) -> tuple[Furniture, ...]:
    """Luật 4 trên đồ đã qua luật 1; tường tra qua `_WallIndex` với hộp nở đủ để không sót tường trong 600 mm.

    Lưới giữ ô của mọi điểm đường tim, nên nở hộp thêm 600 mm + nửa bề dày + nửa độ lệch trục lớn nhất
    là đủ phủ mọi tường mà `orient` có thể chọn.
    """
    if not any(_editable(item) and item.rotation_deg == 0 for item in furniture):
        return furniture
    index = _WallIndex(walls)
    reach = max(
        (
            w.thickness_mm / 2
            + min(abs(w.centreline.end.x - w.centreline.start.x), abs(w.centreline.end.y - w.centreline.start.y)) / 2
            for w in walls
        ),
        default=0,
    )
    pad = BACK_TO_WALL_MM + math.ceil(reach)

    def near(box: BoundingBox) -> list[Wall]:
        """Tường có thể trong tầm 600 mm của hộp, theo thứ tự `walls`."""
        grown = BoundingBox(
            min=Point(x=box.min.x - pad, y=box.min.y - pad), max=Point(x=box.max.x + pad, y=box.max.y + pad)
        )
        return [walls[position] for position in index.candidates(grown)]

    return orient_furniture(furniture, near, _editable)
