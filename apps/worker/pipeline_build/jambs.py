"""Má cửa: đối chiếu tường và hộp ô mở của mô hình với **mực đậm** của trang trước khi dựng (CUA-01).

Bản vẽ xây dựng tô tường bằng nét bao đậm hay mảng đen, còn kính, cánh lùa, mép hồ bơi, gạch lát là nét mảnh. Mô
hình không dùng chênh lệch đó nên hộp cửa rộng chỉ ôm một phần khe, có cửa lùa bị bỏ trống, mẩu tường giữa hai cửa lùa
bị sót (cửa bên cạnh mất chỗ gắn), và mép hồ bơi, lan can thành tường có cửa sổ. Ở đây mặt nạ mực đậm (`_solid_ink`)
cho biết khe thật nằm giữa hai má nào; nhãn cửa in cạnh ô ("D2", "S1", "K1") sửa loại.

Chỉ chạy trên bản vẽ nét mà mực đậm **tách được** tường với ô mở (đo trên chính tường và hộp của trang): ảnh phối
màu, tường vẽ hai nét mảnh, cửa sổ tô đặc → trả nguyên đầu vào. Chỉ xét hướng ngang/dọc. Hàm thuần, đơn vị px trang.
"""

import itertools
import math
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final, Literal

import cv2
import numpy as np
from numpy.typing import NDArray

from apps.worker.pipeline_build.balcony_rails import PEN_GRAY, balcony_rails
from apps.worker.pipeline_build.constants import OPENING_GAP_MAX_MM, OPENING_WALL_REACH_MM
from apps.worker.pipeline_build.edge_rails import REAL_WALL_MM, edge_rails
from apps.worker.pipeline_build.lost_walls import lost_walls, without_filled
from apps.worker.pipeline_build.low_walls import is_ground
from apps.worker.pipeline_build.residual import PageRaster
from apps.worker.pipeline_build.round_corners import round_corners, tie_ends
from apps.worker.pipeline_build.slanted import slanted_walls
from apps.worker.pipeline_build.swing import read_leaf
from packages.ml_contracts.artifacts import BoxPx, DetectionPx, PointPx, TextPx, WallPx

__all__ = ["settle_openings"]

Mask = NDArray[np.bool_]

_DARK_GRAY: Final = 128
"""Điểm xám < 128 là mực đen; gạch lát, đường trục vẽ nhạt hơn."""
_FAINT_GRAY: Final = 200
"""Nét gạch chéo mảnh bị khử răng cưa còn xám 130-200."""
_STROKES_PX: Final = (3, 4, 5)
"""Cỡ nét đậm thử lần lượt: nét mảnh hơn bị phép mở xoá. Lấy cỡ đầu tiên tách được tường với ô mở."""
_FINE_PX: Final = 2
"""Mặt trong của lan can 60 mm vẽ mảnh hơn nét tường một cỡ (`lost_walls`)."""
_WALL_SOLID_MIN: Final = 0.9
_OPENING_SOLID_MAX: Final = 0.1
"""Trang dùng được: trung vị (theo độ dài) phần tường có mực đậm ≥ 90 %, và 90 % số hộp ô mở có ≤ 10 % ở giữa."""
_MIN_BOXES: Final = 3
"""Ít hộp hơn thì không đủ căn cứ nói ô mở của trang này là nét mảnh."""

_MIDTONE_MAX: Final = 0.15
"""Bản vẽ nét: ≤ 15 % điểm trong khung tường có sắc xám 128-230. Đo 108 trang: bản vẽ nét ≤ 0,10, ảnh phối màu (hoạ tiết
gạch, gỗ cũng ra mực đậm) ≥ 0,20."""

_JAMB_MIN_MM: Final = 60.0
"""Má tường: mực đậm liền ≥ 60 mm dọc tường (vách mỏng nhất 100); ngắn hơn là chữ, mũi tên, chấm."""
_GAP_MIN_MM: Final = 600.0
_GAP_MAX_MM: Final = 6500.0
"""Khe cửa đọc được: hẹp nhất một cánh 600, rộng nhất cửa lùa bốn cánh 6,5 m."""
_GLASS_MAX_MM: Final = 13000.0
"""Dãy kính đủ nét chạy suốt mặt nhà thì được dài hơn (tt005: 7 m và 12 m)."""
_HINGED_MAX_MM: Final = 2600.0
"""Cửa hai cánh mở rộng nhất; rộng hơn mà "đọc được cung" là hoa văn gạch, đồ đạc."""
_SINGLE_MAX_MM: Final = 1500.0
"""Khe đủ nét kính rộng hơn ngần này mà "đọc được một cánh" là cạnh bàn sát cửa sổ (`geometry._SLIDING_MIN_MM`)."""
_DRAWN_MIN: Final = 0.9
"""Khe có kính/cánh lùa: ≥ 90 % số cột dọc khe có nét trong bề dày tường. Đường trục gạch chấm chỉ phủ 70-85 %."""
_PANEL_CLEAR_MAX: Final = 0.35
"""Hàng nét của một tấm lùa để trống nửa khe bên kia (≤ 35 % có nét)."""
_LAP: Final = 0.01
"""Quanh tim khe xét 1 % khe về mỗi phía."""
_LAP_DRAWN: Final = 0.4
"""Nét của tấm lùa chạm tới tim khe: phủ ≥ 40 % quãng ấy (hai tấm chỉ vừa chạm nhau thì mỗi tấm một nửa)."""
_LAP_MAX: Final = 0.2
"""Chỗ hai cánh lùa gối nhau dài nhất một phần năm khe."""
_GLASS_RAILS: Final = 3
"""Cửa sổ vẽ ≥ 3 nét liền (khung và kính); lan can, bậc thềm chỉ hai nét."""
_EDGE_PX: Final = 2
"""Hộp mô hình hay ôm hụt mép tường 1-2 px, đúng chỗ nét ngoài cùng của cửa sổ chạy."""
_SWING_BOX_MM: Final = 600.0
"""Hộp cửa đi đủ tin dày hơn ngần này ôm cả cánh mở: nét ngang trong đó là bậc thềm, đồ đạc, không phải kính."""
_BESIDE_MM: Final = 1200.0
"""Ban công hẹp nhất 0,5-1 m: lan can của nó đứng gần cửa ban công chừng này."""
_LOOSE: Final = 1.1
"""Khe dài hơn hộp quá 10 % là hộp ôm thiếu."""
_MULLION_MM: Final = 70.0
"""Đố giữa hai bộ cửa; phải hơn `geometry._SPLIT_GAP_MM` (60), không thì bước gộp nhập lại thành một."""
_LAP_BLOCK_MM: Final = 200.0
_JAMB_FILL_MIN: Final = 0.6
"""Vệt đậm ngắn hơn 200 mm mà không lấp ≥ 60 % bề dày tường là chỗ hai cánh lùa gối nhau, không phải má tường."""
_POST_MIN: Final = 0.7
"""Đố hay nét bịt đầu ô kính cắt ngang ≥ 70 % bề dày tường; đầu tấm lùa chỉ cắt bề dày của chính tấm (nửa khung)."""
_FRAME_ROW_MIN: Final = 0.1
"""Hàng có nét ở ≥ 10 % khe là nét của khung cửa; nét gạch lát cắt ngang chỉ vài phần trăm."""
_CUT_STEP_MM: Final = 5.0
"""Bước dò điểm giữa hai cặp cánh lùa: khe 1 m chỉ chịu lệch 12 mm (tt073); tính theo mm để trang mịn không chậm."""
_POST_OVER_TRACKS: Final = 1.5
"""Đố giữa hai bộ cửa lùa dài ≥ 1,5 lần quãng hai ray (tt073: 2,0); mép hai cánh giáp nhau ≤ 1,1 lần (tt016, tt046)."""
_POST_WHOLE: Final = 0.95
_TRACKS_WIDE: Final = 0.85
"""Hai ray chiếm gần hết bề dày thì 1,5 lần là quá tường: đố cắt trọn tường (≥ 95 %) là đủ, trừ khi ray đã ≥ 85 %."""
_PART_MIN_MM: Final = 250.0
"""Ô hẹp nhất giữa hai đố (ô kính cố định cạnh cửa ban công); hẹp hơn là mép khung."""
_LEAF_MIN_MM: Final = 500.0
"""Cánh mở hẹp nhất của một cửa riêng (cửa kho, tủ kỹ thuật)."""
_SWEPT_MIN: Final = 0.9
"""Hộp nằm ≥ 90 % trong ô cánh cửa khác quét qua thì là cung hay cánh của cửa ấy, không phải cửa thứ hai."""
_CRUMB_MM: Final = 300.0
"""Hộp cửa đi có cạnh dài dưới ngần này là đầu tường, góc đồ đạc: cửa hẹp nhất 500 mm."""
_WALL_THIN_MAX: Final = 0.1
"""Tường của mô hình có mực đậm ≤ 10 % chiều dài (không kể khe đã biết) là nét mảnh, không phải tường."""
_HATCH_PITCH_MM: Final = 400.0
_HATCH_MIN: Final = 5
"""Gạch chéo: hàng giữa cắt ≥ 5 nét và mau hơn một nét mỗi 400 mm; kính và cánh lùa chạy dọc nên hầu như không cắt."""

_TAG: Final = re.compile(r"(?:^|[ (])(?:(DT|D)|(S|VK|K|CS))\d{1,2}[A-Z]?\)?$")
"""Nhãn cửa của bản vẽ Việt Nam: D/Đ cửa đi; S cửa sổ, K/VK vách kính."""
_TAG_REACH_MM: Final = 1000.0
_TAG_MIN: Final = 4
_TAG_AGREE: Final = 0.8
"""Chỉ tin nhãn khi trang có ≥ 4 nhãn cạnh ô mở và ≥ 80 % khớp loại mô hình đọc: bản vẽ khác quy ước không bị đổi."""
_SURE: Final = 0.8
"""Hộp từ ngưỡng tin này trở lên giữ loại của mô hình dù nhãn bên cạnh nói khác (nhãn của ô kề)."""
_SLIDE_SURE: Final = 0.6
"""Hộp cửa đi đọc được hai tấm lùa so le thì tin từ ngưỡng này dù hai đầu không gặp má tường."""
_PEN_PALEST: Final = 75
"""Trang tô kính xám thì một phần hộp ô mở vẫn dính nét đen của tường: lấy nhóm nhạt, không lấy trung vị."""
_INKED_MIN: Final = 0.5
"""Hộp cửa sổ có mực đậm từ nửa diện tích là cửa sổ tô đặc; hộp thường ≤ 13 % (`geometry._walled_up`)."""
_ADJOIN_MM: Final = 500.0
"""Hai hộp ô mở hở hay lấn nhau ≤ ngần này là hai ô liền nhau trong một khe: hộp hay ôm hụt mép (tt058 hở 420 mm).
Khe cửa hẹp nhất 600 mm nên hai ô kính hai bên một cửa không bị coi là liền nhau."""
_UNTAGGED_MIN: Final = 0.8
_UNTAGGED_SNUG_MIN: Final = 0.6
"""Trang gắn nhãn mọi cửa: ô không nhãn, không cánh phải tin từ ngần này (OCR bỏ sót khoảng một phần tư số nhãn). Hộp
vừa khít hai má, hay khe trống không nét liền, dễ là cửa hơn hộp nằm trên lan can, đường kích thước nên đòi thấp hơn."""
_SQUARE_MIN: Final = 0.6
"""Hộp gần vuông (ôm cả cung mở) không đo được khe nên chỉ bỏ khi tin dưới ngần này."""
_DOOR_INSIDE: Final = 0.8
"""Hộp cửa gần vuông nằm trong khe từ 80 % bề rộng của nó trở lên thì là cửa của khe ấy."""
_NOT_OPENING: Final = re.compile(r"LAM ?(?:G|NHOM|DUNG|CHE|BE)|LAN ?CAN")
"""Chữ ghi ngay trên nét: lam che nắng, lan can — không phải cửa."""

_OPENING_LABELS: Final = frozenset({"door", "double_door", "window"})
_NEW_CONFIDENCE: Final = 0.5
"""Ô mở và mẩu tường suy từ mực đậm: tin vừa, để người duyệt thấy."""


@dataclass(frozen=True, slots=True)
class _Band:
    """Dải tường thẳng trục: `axis` 0 ngang / 1 dọc, tim ở `across`, nửa bề dày `half`, khoảng dọc `[low, high]`."""

    axis: Literal[0, 1]
    across: float
    half: float
    low: float
    high: float

    @property
    def length(self) -> float:
        """Chiều dài dọc tường."""
        return self.high - self.low

    def at(self, along: float) -> tuple[float, float]:
        """Điểm trên tim ở toạ độ dọc `along`."""
        return (along, self.across) if self.axis == 0 else (self.across, along)

    def trimmed(self, share: float) -> "_Band":
        """Dải bỏ `share` chiều dài ở mỗi đầu."""
        cut = self.length * share
        return _Band(self.axis, self.across, self.half, self.low + cut, self.high - cut)

    def halves(self, apart: float = 0.0) -> tuple["_Band", "_Band"]:
        """Hai nửa dải, cách nhau `apart` px ở giữa."""
        middle = (self.low + self.high) / 2
        return replace(self, high=middle - apart / 2), replace(self, low=middle + apart / 2)

    def box(self) -> BoxPx:
        """Hộp phủ dải."""
        x0, y0 = self.at(self.low)
        x1, y1 = self.at(self.high)
        dx, dy = (0.0, self.half) if self.axis == 0 else (self.half, 0.0)
        return BoxPx(x_min=max(0.0, x0 - dx), y_min=max(0.0, y0 - dy), x_max=x1 + dx, y_max=y1 + dy)


def _box_band(box: BoxPx) -> _Band | None:
    """Dải của hộp ô mở dẹt; hộp gần vuông (ôm cả cung mở, hay cửa trên tường chéo) không rõ hướng → `None`."""
    width, height = box.x_max - box.x_min, box.y_max - box.y_min
    if max(width, height) < 2 * min(width, height):
        return None
    if width >= height:
        return _Band(0, (box.y_min + box.y_max) / 2, height / 2, box.x_min, box.x_max)
    return _Band(1, (box.x_min + box.x_max) / 2, width / 2, box.y_min, box.y_max)


def _square_band(det: DetectionPx, reader: "_Reader") -> _Band | None:
    """Dải của hộp ô mở gần vuông mà nét kính hay tấm lùa chỉ chạy dọc **một** trục: ô hẹp trong tường dày.

    Hai má tường nằm ở trục kia, trục này không má nào (tt033, tt098) thì má tường mới nói đúng hướng.
    """
    box = det.box
    if det.label not in _OPENING_LABELS or _box_band(box) is not None:
        return None
    x, y = (box.x_min + box.x_max) / 2, (box.y_min + box.y_max) / 2
    bands = (
        _Band(0, y, (box.y_max - box.y_min) / 2, box.x_min, box.x_max),
        _Band(1, x, (box.x_max - box.x_min) / 2, box.y_min, box.y_max),
    )
    drawn = [band for band in bands if reader.pane(band) or reader.lapped(band)]
    if len(drawn) != 1:
        return None
    other = bands[1] if drawn[0] is bands[0] else bands[0]
    turned = _gap_of(reader, drawn[0])[1] == 0 and _gap_of(reader, other)[1] == 2
    return other if turned else drawn[0]


def _wall_band(wall: WallPx) -> _Band | None:
    """Dải của tường thẳng lệch trục ≤ nửa bề dày; tường chéo/cong → `None` (không đụng tới)."""
    dx, dy = abs(wall.end.x - wall.start.x), abs(wall.end.y - wall.start.y)
    if wall.sagitta_px or min(dx, dy) > wall.thickness_px / 2:
        return None
    if dx >= dy:
        low, high = sorted((wall.start.x, wall.end.x))
        return _Band(0, (wall.start.y + wall.end.y) / 2, wall.thickness_px / 2, low, high)
    low, high = sorted((wall.start.y, wall.end.y))
    return _Band(1, (wall.start.x + wall.end.x) / 2, wall.thickness_px / 2, low, high)


def _strip[T: np.generic](mask: NDArray[T], band: _Band, low: float, high: float, share: float = 0.8) -> NDArray[T]:
    """Mặt nạ cắt theo dải, hàng = ngang tường, cột = dọc tường từ `low` tới `high`; chỉ lấy `share` giữa bề dày."""
    view = mask if band.axis == 0 else mask.T
    reach = max(1.0, band.half * share)
    top, left = max(0, round(band.across - reach)), max(0, round(low))
    # Dải ngoài trang ra đầu mút âm: kẹp về `top`/`left` để cắt rỗng, không quét ngược từ cuối mảng.
    bottom, right = max(top, round(band.across + reach) + 1), max(left, round(high) + 1)
    return view[top:bottom, left:right]


def _tallest(columns: Mask) -> NDArray[np.int64]:
    """Nét liền dài nhất cắt ngang tường ở từng cột của dải cắt (px)."""
    run = tallest = np.zeros(columns.shape[1], dtype=np.int64)
    for row in columns:
        run = (run + 1) * row
        tallest = np.maximum(tallest, run)
    return tallest


def _solid_share(solid: Mask, band: _Band, share: float = 0.8) -> float:
    """Phần chiều dài dải có mực đậm."""
    strip = _strip(solid, band, band.low, band.high, share)
    return float(strip.any(axis=0).mean()) if strip.size else 0.0


def _line_drawing(page: PageRaster, walls: Sequence[_Band]) -> bool:
    """Trang là nét trên giấy trắng (`_MIDTONE_MAX`), đo trong khung bao mọi tường."""
    spots = [spot for wall in walls for spot in (wall.at(wall.low), wall.at(wall.high))]
    xs, ys = [x for x, _ in spots], [y for _, y in spots]
    plan = page.gray[max(0, round(min(ys))) : round(max(ys)) + 1, max(0, round(min(xs))) : round(max(xs)) + 1]
    return bool(plan.size) and float(((plan >= _DARK_GRAY) & (plan < 230)).mean()) <= _MIDTONE_MAX


def _median_share(shares: list[tuple[float, int]]) -> float:
    """Trung vị phần mực đậm, trọng số = số cột đo được."""
    half, reached = sum(count for _, count in shares) / 2, 0
    for share, count in sorted(shares):
        reached += count
        if reached >= half:
            return share
    return 0.0


def pen_ink(page: PageRaster, size: int = _STROKES_PX[0]) -> Mask:
    """Mực đậm ở cỡ nét `size`, mặc định cỡ nhỏ nhất của tường: bỏ nét bút mảnh (đồ đạc, gạch lát)."""
    dark = (page.gray < _DARK_GRAY).astype(np.uint8)
    return np.asarray(cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((size, size), np.uint8)) > 0)


def _solid_ink(page: PageRaster, walls: Sequence[_Band], boxes: Sequence[_Band]) -> Mask | None:
    """Mực đậm của trang ở cỡ nét đầu tiên tách được tường với ô mở; không cỡ nào tách được → `None`.

    Tường phủ lên hộp ô mở (mặt nạ mô hình gồm cả cửa sổ) không tính vào phần tường.
    """
    if len(boxes) < _MIN_BOXES or not walls or not _line_drawing(page, walls):
        return None
    dark = (page.gray < _DARK_GRAY).astype(np.uint8)
    free = np.ones(page.gray.shape, dtype=np.bool_)
    for band in boxes:
        view = free if band.axis == 0 else free.T
        top, left = max(0, round(band.across - band.half)), max(0, round(band.low))
        view[top : max(top, round(band.across + band.half) + 1), left : max(left, round(band.high) + 1)] = False
    for size in _STROKES_PX:
        solid = np.asarray(cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((size, size), np.uint8)) > 0)
        shares: list[tuple[float, int]] = []
        for band in walls:
            columns = _strip(free, band, band.low, band.high, 0.0).all(axis=0)
            if columns.any():
                thick = _strip(solid, band, band.low, band.high).any(axis=0)
                shares.append((float(thick[columns].mean()), int(columns.sum())))
        middles = [_solid_share(solid, band.trimmed(0.15)) for band in boxes]
        if _median_share(shares) >= _WALL_SOLID_MIN and float(np.percentile(middles, 90)) <= _OPENING_SOLID_MAX:
            return solid
    return None


@dataclass(frozen=True, slots=True)
class _Reader:
    """Mọi thứ cần để đọc nét quanh một dải: các mặt nạ mực của trang và tỉ lệ mm/px.

    `lines` là trang chỉ còn mực đen: gạch lát nhạt làm `read_leaf` thấy cung cửa ở cả hai phía. `black` là mực đậm
    ngang nét của các ô mở đã biết trên trang, bỏ nét xám hơn của đồ đạc.
    """

    lines: PageRaster
    dark: Mask
    faint: Mask
    solid: Mask
    black: Mask
    mm_per_px: float

    def runs(self, band: _Band, low: float, high: float) -> list[tuple[int, int, bool]]:
        """Các đoạn `(đầu, cuối, có mực đậm)` nối tiếp dọc dải trong `[low, high]`; mực ngắn hơn má tường tính là hở."""
        strip = _strip(self.solid, band, low, high)
        columns = strip.any(axis=0)
        start = max(0, round(low))
        shortest = max(2.0, _JAMB_MIN_MM / self.mm_per_px)
        edges = [0, *(np.flatnonzero(columns[1:] != columns[:-1]) + 1).tolist(), len(columns)]
        merged: list[tuple[int, int, bool]] = []
        for left, right in itertools.pairwise(edges):
            if right == left:
                continue
            thick = bool(columns[left]) and right - left >= shortest
            if thick and (right - left) * self.mm_per_px <= _LAP_BLOCK_MM:
                thick = float(strip[:, left:right].mean()) >= _JAMB_FILL_MIN
            if merged and merged[-1][2] == thick:
                merged[-1] = (merged[-1][0], start + right, thick)
            else:
                merged.append((start + left, start + right, thick))
        return self._rejoined(band, merged)

    def _rejoined(self, band: _Band, runs: list[tuple[int, int, bool]]) -> list[tuple[int, int, bool]]:
        """Nối lại khe cửa lùa bị cắt đôi: chỗ hai cánh gối nhau ra một vệt đậm giữa khe, không phải má tường."""
        joined: list[tuple[int, int, bool]] = []
        for low, high, thick in runs:
            if len(joined) >= 2 and not thick:
                whole = replace(band, low=joined[-2][0], high=high)
                lap = joined[-1][1] - joined[-1][0]
                if lap <= _LAP_MAX * whole.length and self.lapped(whole) and not self.glazed(whole):
                    joined[-2:] = [(joined[-2][0], high, False)]
                    continue
            joined.append((low, high, thick))
        return joined

    def drawn(self, band: _Band) -> float:
        """Phần số cột dọc dải có nét đen trong bề dày tường (bỏ 5 % hai đầu)."""
        trim = band.length * 0.05
        strip = _strip(self.dark, band, band.low + trim, band.high - trim, 1.0)
        return float(strip.any(axis=0).mean()) if strip.size else 0.0

    def rails(self, band: _Band) -> int:
        """Số nét liền chạy suốt khe trong bề dày tường (kính, khung cửa sổ)."""
        trim = band.length * 0.1
        strip = _strip(self.dark, band, band.low + trim, band.high - trim, 1.0)
        rows = np.concatenate(([False], strip.mean(axis=1) >= _DRAWN_MIN)) if strip.size else np.zeros(1, np.bool_)
        return int(np.count_nonzero(rows[1:] & ~rows[:-1]))

    def fits(self, gap: _Band) -> bool:
        """Khe không rộng hơn mọi ô mở: `_GAP_MAX_MM`, riêng dãy kính đủ nét tới `_GLASS_MAX_MM`."""
        width = gap.length * self.mm_per_px
        return width <= _GAP_MAX_MM or (width <= _GLASS_MAX_MM and self.glazed(gap))

    def pale(self, band: _Band) -> bool:
        """Nét trong khe nhạt hơn hẳn nét các ô mở của trang: bếp, bồn tắm, sofa vẽ xám, không phải kính, cánh cửa."""
        drawn, black = (
            float(_strip(ink, band, band.low, band.high, 1.0).any(axis=0).mean()) for ink in (self.dark, self.black)
        )
        return black < drawn / 2

    def lined(self, band: _Band) -> bool:
        """Có nét chạy dọc khe dài hơn `_PANEL_CLEAR_MAX` khe (kính, tấm lùa); cung và cánh cửa bên cạnh thì không."""
        strip = _strip(self.dark, band, band.low, band.high, 1.0)
        return bool(strip.size) and float(strip.mean(axis=1).max()) > _PANEL_CLEAR_MAX

    def glazed(self, band: _Band) -> bool:
        """Khe đủ nét kính của cửa sổ, kể cả nét ngoài cùng chạy ngay mép hộp."""
        return self.rails(replace(band, half=band.half + _EDGE_PX)) >= _GLASS_RAILS

    def pane(self, band: _Band) -> bool:
        """Khe chỉ có nét kính: đủ nét (`glazed`) mà không đọc ra cánh mở (cửa có ngưỡng) hay hai tấm lùa."""
        if not self.glazed(band) or self.sliding(band):
            return False
        widest = {"single": _SINGLE_MAX_MM, "double": _HINGED_MAX_MM}.get(self.leaf(band) or "", 0.0)
        return band.length * self.mm_per_px > widest

    def hatched(self, band: _Band) -> bool:
        """Lòng dải tô gạch chéo (lan can xây, bồn cây, mảng tường): hàng giữa cắt đều nhiều nét."""
        trim = band.length * 0.1
        strip = _strip(self.faint, band, band.low + trim, band.high - trim, 0.5)
        if strip.shape[1] < 2:
            return False
        inner = strip[strip.mean(axis=1) < _DRAWN_MIN]
        if not len(inner):
            return False
        crossings = float(np.median(np.count_nonzero(inner[:, 1:] & ~inner[:, :-1], axis=1)))
        return bool(crossings >= max(_HATCH_MIN, strip.shape[1] * self.mm_per_px / _HATCH_PITCH_MM))

    def leaf(self, band: _Band) -> str | None:
        """Kiểu cánh đọc được trong khe (`swing.read_leaf`): `single`, `double`, `sliding` hay `None`."""
        found = read_leaf(self.lines, band.at(band.low), band.at(band.high), band.half)
        return None if found is None else found.kind

    def _panels(self, band: _Band) -> tuple[Mask, Mask]:
        """Hàng nét chỉ phủ nửa khe đầu, và hàng nét chỉ phủ nửa khe cuối."""
        trim, middle = band.length * 0.05, (band.low + band.high) / 2
        first = _strip(self.dark, band, band.low + trim, middle - trim, 1.0)
        last = _strip(self.dark, band, middle + trim, band.high - trim, 1.0)
        if not first.size or not last.size:
            return np.zeros(0, np.bool_), np.zeros(0, np.bool_)
        ahead, behind = first.mean(axis=1), last.mean(axis=1)
        # Nét kính suốt khe vẽ hơi nghiêng nhảy sang hàng kề ở giữa khe: trông như hai tấm so le nếu chỉ xét đúng hàng.
        beyond, before = (np.convolve(half, np.ones(3), "same") for half in (behind, ahead))
        front = (ahead >= _DRAWN_MIN) & (beyond <= _PANEL_CLEAR_MAX)
        return front, (behind >= _DRAWN_MIN) & (before <= _PANEL_CLEAR_MAX)

    def sliding(self, band: _Band) -> bool:
        """Hai tấm lùa so le: một hàng nét phủ nửa khe đầu mà trống nửa cuối, và một hàng ngược lại."""
        return all(rows.any() for rows in self._panels(band))

    def lapped(self, band: _Band) -> bool:
        """Hai tấm lùa so le mà nét của cả hai cùng qua tim khe; mép vế thang hết trước lan can giếng thì không."""
        lap, middle = max(1.0, band.length * _LAP), (band.low + band.high) / 2
        across = _strip(self.dark, band, middle - lap, middle + lap, 1.0)
        return self.sliding(band) and all(bool(across[rows].mean() >= _LAP_DRAWN) for rows in self._panels(band))

    def twin(self, band: _Band) -> bool:
        """Hai bộ cửa hai cánh liền nhau (cửa bức bàn): mỗi nửa khe đọc được đủ hai cánh, không có nét kính suốt khe."""
        return self.rails(band) < 2 and all(self.leaf(half) == "double" for half in band.halves())

    def parts(self, gap: _Band) -> list[tuple[_Band, str]]:
        """Các ô mở vẽ liền nhau trong một khe, chia tại đố hay nét bịt đầu; một ô, hay có ô không đọc ra loại → rỗng.

        Ô kính kề nhau chung một cửa sổ (đố chia ô kính không tách cửa sổ thành hai).
        """
        columns = _strip(self.dark, gap, gap.low, gap.high, 1.0)
        post = np.concatenate(([True], _tallest(columns) >= _POST_MIN * len(columns), [True]))
        edges, origin = np.flatnonzero(post[1:] != post[:-1]), max(0, round(gap.low))
        found: list[tuple[_Band, str]] = []
        for low, high in zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True):
            if (high - low) * self.mm_per_px < _PART_MIN_MM:
                continue
            part = replace(gap, low=float(origin + low), high=float(origin + high))
            label = self._part_label(part)
            read = [(part, label)] if label else self._pair(part)
            if not read:
                return []
            if label == "window":
                low_edge = found.pop()[0].low if found and found[-1][1] == label else part.low - _EDGE_PX
                read = [(replace(part, low=low_edge, high=part.high + _EDGE_PX), label)]
            if found and label == found[-1][1] == "door" and self._one_door(found[-1][0], part):
                read = [(replace(part, low=found.pop()[0].low), label)]
            found += read
        return found if len(found) > 1 and self.leaf(gap) != "double" else []

    def shared(self, gap: _Band) -> list[tuple[_Band, str]]:
        """`parts` của khe; không chia được thì đọc lại trong đúng bề dày khung cửa: khung mỏng hơn tường (tt058)."""
        strip = _strip(self.dark, gap, gap.low, gap.high, 1.0)
        rows = np.flatnonzero(strip.mean(axis=1) >= _FRAME_ROW_MIN) if strip.size else np.zeros(0, np.int64)
        if (found := self.parts(gap)) or not rows.size:
            return found
        top = max(0, round(gap.across - gap.half))
        low, high = top + int(rows[0]), top + int(rows[-1]) + 1
        frame = replace(gap, across=(low + high) / 2, half=(high - low) / 2)
        return [(replace(part, across=gap.across, half=gap.half), label) for part, label in self.parts(frame)]

    def capped(self, band: _Band) -> bool:
        """Hai đầu dải đều có nét cắt ngang (má, đố, nét bịt đầu): dải là trọn một ô, không phải mảnh của dãy kính."""
        reach = _JAMB_MIN_MM / self.mm_per_px
        ends = (_strip(self.dark, band, tip - reach, tip + reach, 1.0) for tip in (band.low, band.high))
        return all(end.size and float(end.mean(axis=0).max()) >= _POST_MIN for end in ends)

    def _part_label(self, part: _Band) -> str | None:
        """Loại của một ô giữa hai đố: đủ nét kính → cửa sổ, cánh lùa hay cánh mở → cửa đi; không rõ → `None`."""
        if self.pane(part):
            return "window"
        return "door" if self.lapped(part) or self.hinged(part) else None

    def _pair(self, gap: _Band) -> list[tuple[_Band, str]]:
        """Khe có hai cặp cánh lùa: đố giữa nhô ra khỏi cả hai ray → hai cửa (tt073), không thì một cửa bốn cánh."""
        least, step = _LEAF_MIN_MM / self.mm_per_px, max(1.0, _CUT_STEP_MM / self.mm_per_px)
        if self.glazed(gap) or self.lapped(gap):
            return []
        cuts = []
        for cut in np.arange(gap.low + least, gap.high - least + 1, step).tolist():
            if self.lapped(replace(gap, high=cut)) and self.lapped(replace(gap, low=cut)):
                cuts.append(cut)
        if not cuts:
            return []
        cut = cuts[len(cuts) // 2]
        halves = replace(gap, high=cut), replace(gap, low=cut)
        return [(gap, "door")] if self._one_door(*halves) else [(half, "door") for half in halves]

    def _one_door(self, first: _Band, last: _Band) -> bool:
        """Hai cặp cánh lùa liền nhau là một cửa bốn cánh: chỗ giáp nhau không có đố nhô ra khỏi cả hai ray."""
        if not (self.lapped(first) and self.lapped(last)):
            return False
        tracks = np.flatnonzero(np.any([rows for half in (first, last) for rows in self._panels(half)], axis=0))
        reach = _JAMB_MIN_MM / self.mm_per_px
        ends = _strip(self.dark, first, first.high - reach, last.low + reach, 1.0)
        span, thick = int(tracks[-1] - tracks[0] + 1), len(ends)
        enough = _POST_OVER_TRACKS * span
        if span < _TRACKS_WIDE * thick:
            enough = min(enough, _POST_WHOLE * thick)
        return bool(_tallest(ends).max() < enough)

    def hinged(self, band: _Band) -> bool:
        """Cửa có cánh mở: đọc được cung và cánh, lòng khe không có nét kính chạy suốt."""
        if band.length * self.mm_per_px <= _HINGED_MAX_MM and self.leaf(band) in ("single", "double"):
            return self.rails(band) < 2
        return self.twin(band)


def _gap_of(reader: _Reader, band: _Band) -> tuple[_Band, int]:
    """Khe hở giữa hai má tường quanh hộp, và số má nằm **sát** hộp (0, 1, 2; cách mép ≤ ¼ rộng + 200 mm).

    Quá nửa hộp nằm trên mực đậm (tường, lan can xây) → 0 má: không phải ô mở.
    """
    reach = _GLASS_MAX_MM / reader.mm_per_px
    runs = reader.runs(band, band.low - reach, band.high + reach)
    free = [(low, high) for low, high, thick in runs if not thick]
    inside = [min(high, band.high) - max(low, band.low) for low, high in free]
    if sum(part for part in inside if part > 0) < band.length / 2:
        return band, 0
    low, high = free[inside.index(max(inside))]
    slack = band.length / 4 + 200 / reader.mm_per_px
    near = int(low > runs[0][0] and band.low - low <= slack) + int(high < runs[-1][1] and high - band.high <= slack)
    if low <= runs[0][0] or high >= runs[-1][1]:
        return band, near
    return _Band(band.axis, band.across, band.half, low, high), near


def _same_line(a: _Band, b: _Band) -> bool:
    """Hai dải cùng hướng, tim cách nhau ≤ nửa bề dày lớn hơn, khoảng dọc giao nhau."""
    near = a.axis == b.axis and abs(a.across - b.across) <= max(a.half, b.half)
    return near and min(a.high, b.high) > max(a.low, b.low)


def _overlap(a: _Band, b: _Band) -> float:
    """Phần chồng dọc tường so với dải ngắn hơn; khác đường tường → 0."""
    return (min(a.high, b.high) - max(a.low, b.low)) / max(1.0, min(a.length, b.length)) if _same_line(a, b) else 0.0


@dataclass(frozen=True, slots=True)
class _Hole:
    """Một ô mở đang xét: dải, nhãn, độ tin, đã biết hai má tường hay chưa, hộp mô hình có vừa khít hai má không.

    `adrift`: hộp kém tin ở đầu tường hở, hay trên cung và cánh của cửa bên cạnh (không nét nào chạy dọc hộp); chỉ giữ
    khi có nhãn cửa cạnh nó.
    """

    band: _Band
    label: str
    confidence: float
    jambs: bool
    snug: bool = False
    adrift: bool = False

    def detection(self) -> DetectionPx:
        """Hộp đưa vào bước dựng."""
        return DetectionPx.model_validate({"label": self.label, "box": self.band.box(), "confidence": self.confidence})


_Note = tuple[Literal["door", "window", "none"], float, float]
"""Chữ nói về ô mở và tâm hộp chữ (px)."""


def _fold(text: str) -> str:
    """Chữ hoa không dấu (`LAM GỖ` → `LAM GO`)."""
    plain = "".join(ch for ch in unicodedata.normalize("NFD", text) if not unicodedata.combining(ch))
    return plain.upper().replace("Đ", "D").strip()


def _notes(texts: Sequence[TextPx]) -> list[_Note]:
    """Chữ nói về ô mở: nhãn cửa đi, nhãn cửa sổ/vách kính, hay chữ "không phải cửa"; kèm tâm hộp chữ (px)."""
    found: list[_Note] = []
    for item in texts:
        text = _fold(item.text)
        box, tag = item.box, _TAG.search(text)
        if tag is None and _NOT_OPENING.match(text) is None:
            continue
        kind: Literal["door", "window", "none"] = "none" if tag is None else "door" if tag.group(1) else "window"
        # OCR hay dính nhãn vào chữ bên trái ("BAN CONG (D2"): nhãn nằm ở cuối hộp chữ, rộng cỡ chiều cao chữ.
        x = (box.x_min + box.x_max) / 2 if tag is None or tag.start() == 0 else box.x_max - (box.y_max - box.y_min) / 2
        found.append((kind, x, (box.y_min + box.y_max) / 2))
    return found


def _away(band: _Band, x: float, y: float) -> float:
    """Khoảng cách từ điểm tới hộp của dải (px)."""
    along, across = (x, y) if band.axis == 0 else (y, x)
    return math.hypot(max(band.low - along, along - band.high, 0.0), max(abs(across - band.across) - band.half, 0.0))


def _claims(holes: Sequence[_Hole], notes: Sequence[_Note], mm_per_px: float) -> dict[int, str]:
    """Ô mở → loại mà chữ gần nhất nói; mỗi chữ chỉ nói về **một** ô (ô gần nó nhất, ≤ `_TAG_REACH_MM`)."""
    best: dict[int, tuple[float, str]] = {}
    for kind, x, y in notes if holes else ():
        away, index = min((_away(hole.band, x, y), index) for index, hole in enumerate(holes))
        if away <= _TAG_REACH_MM / mm_per_px and (index not in best or away < best[index][0]):
            best[index] = (away, kind)
    return {index: kind for index, (_, kind) in best.items()}


def _kind(label: str) -> str:
    """`door`/`window` của nhãn hộp."""
    return "window" if label == "window" else "door"


def _tagged_page(holes: Sequence[_Hole], notes: Sequence[_Note], mm_per_px: float) -> bool:
    """Trang ghi nhãn D/S cạnh mỗi ô mở theo quy ước Việt Nam (`_TAG_MIN`, `_TAG_AGREE`)."""
    tagged = {index: kind for index, kind in _claims(holes, notes, mm_per_px).items() if kind != "none"}
    agree = sum(_kind(holes[index].label) == kind for index, kind in tagged.items())
    return len(tagged) >= _TAG_MIN and agree >= _TAG_AGREE * len(tagged)


def _tagged_label(hole: _Hole, kind: str | None, tagged: bool, reader: _Reader) -> str | None:
    """Nhãn của ô kém tin sau khi đọc chữ `kind` cạnh nó và nét trong khe; `None` = không phải ô mở.

    Trang gắn nhãn cho mọi cửa (`tagged`) mà ô không có nhãn, không đọc được cánh hay kính nào → lan can, bậc thềm.
    Chữ chỉ đổi loại khi nét trong khe không trái: kính ≥ `_GLASS_RAILS` nét, cửa đi ít hơn (nhãn hay là của ô kề).
    Không chữ nào nói thì nét quyết: đủ nét kính, không tấm lùa so le → cửa sổ (mô hình hay cho hai hộp chồng nhau).
    """
    if kind == "none":
        return None
    sliding, glazed, rails = reader.sliding(hole.band), reader.glazed(hole.band), reader.rails(hole.band)
    enough = _UNTAGGED_SNUG_MIN if hole.snug or (hole.jambs and not rails) else _UNTAGGED_MIN
    if tagged and kind is None and not sliding and not glazed and hole.confidence < enough:
        return None
    if tagged and kind == ("window" if glazed else "door"):
        return hole.label if kind == _kind(hole.label) else kind
    # Nét kính hơi nghiêng nhảy hàng giữa khe cũng ra hai "tấm": nét nói cả hai đằng thì giữ loại của mô hình.
    if glazed and kind != "door" and (hole.label == "window" or reader.pane(hole.band)):
        return "window"
    return "door" if sliding and hole.label == "window" else hole.label


def _follow_tags(holes: Sequence[_Hole], notes: Sequence[_Note], tagged: bool, reader: _Reader) -> list[_Hole]:
    """Sửa loại và bỏ ô theo chữ in cạnh ô (`_tagged_label`); cửa có cánh mở và hộp từ `_SURE` trở lên giữ nguyên.

    Trừ khi nét vẽ nói rõ hơn mô hình: hộp cửa đi mà khe đủ nét kính (`glazed`), không đọc ra cánh mở hay cánh lùa nào
    (cửa có ngưỡng cũng ba nét); hay hộp cửa sổ không nhãn cửa sổ mà khe chỉ có hai cánh lùa gối nhau. Khi ấy chỉ sửa
    loại: chữ "lam", "lan can" bên cạnh không bỏ được hộp đủ tin.
    """
    claims = _claims(holes, notes, reader.mm_per_px)
    settled = []
    for index, hole in enumerate(holes):
        door, kind = _kind(hole.label) == "door", claims.get(index)
        if hole.adrift and kind not in ("door", "window"):
            continue
        sure = hole.confidence >= _SURE
        if sure and kind == "none":
            kind = None
        slid = not door and kind != "window" and reader.lapped(hole.band) and reader.rails(hole.band) < 2
        glass = door and 2 * hole.band.half * reader.mm_per_px <= _SWING_BOX_MM and reader.pane(hole.band)
        keep = (sure and not slid and not glass) or (door and reader.hinged(hole.band))
        label = hole.label if keep else _tagged_label(hole, kind, tagged, reader)
        if label is not None:
            settled.append(replace(hole, label=label))
    return settled


def _framed_gap(gap: _Band, walls: Sequence[_Band], reader: _Reader) -> bool:
    """Khe rộng hơn hộp là ô mở thật: có nét chạy gần suốt, và má nào không phải tường đã thấy thì phải có nét kính hay
    tấm lùa; đường trục gạch chấm tới chữ kích thước cũng "phủ" cả khe (anh06)."""
    if reader.drawn(gap) < _DRAWN_MIN:
        return False
    return all(_backed(gap, tip, walls, reader) for tip in (gap.low, gap.high)) or bool(
        reader.rails(gap) or reader.sliding(gap)
    )


def _sure_bands(detections: Sequence[DetectionPx]) -> list[_Band]:
    """Dải của hộp ô mở đủ tin; ô kính gần vuông (tt095) không biết chạy hướng nào nên cho cả hai."""
    found = []
    for det in detections:
        if det.label not in _OPENING_LABELS or det.confidence < _SLIDE_SURE:
            continue
        box, band = det.box, _box_band(det.box)
        if band is not None:
            found.append(band)
        elif det.label == "window":
            x, y = (box.x_min + box.x_max) / 2, (box.y_min + box.y_max) / 2
            found.append(_Band(0, y, (box.y_max - box.y_min) / 2, box.x_min, box.x_max))
            found.append(_Band(1, x, (box.x_max - box.x_min) / 2, box.y_min, box.y_max))
    return found


def _adjoins(other: _Band, band: _Band, mm_per_px: float) -> bool:
    """`other` nối ngay vào một đầu `band`: hở hay lấn ≤ `_ADJOIN_MM`."""
    return min(abs(other.high - band.low), abs(band.high - other.low)) * mm_per_px <= _ADJOIN_MM


def _inked(det: DetectionPx, band: _Band, reader: _Reader) -> bool:
    """Hộp cửa sổ đủ tin nằm trọn trên mực đậm: cửa sổ tô đặc như tường, không đo được khe."""
    ink = _strip(reader.solid, band, band.low, band.high)
    return det.label == "window" and det.confidence >= _SLIDE_SURE and ink.size > 0 and float(ink.mean()) >= _INKED_MIN


def _settle_boxes(
    boxes: Sequence[tuple[_Band, DetectionPx]], sure: Sequence[_Band], walls: Sequence[_Band], reader: _Reader
) -> list[_Hole]:
    """Mỗi hộp: nới tới hai má tường, bỏ hộp nằm trên gạch chéo hay lơ lửng ngoài tường; hộp cùng khe gộp một.

    `sure` (`_sure_bands`): hộp đủ tin đứng sát cạnh thì khe không nới trùm lên nó.
    """
    holes: dict[int, _Hole] = {}
    for order, (band, det) in sorted(enumerate(boxes), key=lambda item: -item[1][1].confidence):
        hinged = det.label != "window" and reader.hinged(band)
        gap, near = _gap_of(reader, band)
        # Khe hai má mà hộp chỉ ôm một phần (`gap` khác `band`) vẫn là ô mở; một má và bên kia trống thì phải có nét.
        # Cửa lùa giữa hai ô kính không chạm tường nào (tt095): hai tấm so le trong hộp là đủ.
        # Hai tấm gối nhau, hai đầu bịt thì không cần tin: mô hình hay gọi cửa lùa mảnh là cửa sổ (tt037, tt042).
        slid = (reader.lapped(band) and reader.capped(band)) or (
            det.label != "window" and det.confidence >= _SLIDE_SURE and reader.sliding(band)
        )
        framed = slid or _inked(det, band, reader) or (det.confidence >= _SURE and reader.rails(band) >= _GLASS_RAILS)
        loose = (near == 0 and not framed) or (near == 1 and gap is band and reader.drawn(band) < _DRAWN_MIN)
        if not hinged and (loose or reader.hatched(band)):
            continue
        adrift = near <= 1 and det.confidence < _SURE and not (hinged or reader.lined(band))
        # Khe có hộp khác đứng cạnh (cửa giữa hai ô kính) thì không nới trùm lên nó.
        if any(
            other != band and _overlap(other, gap) > 0.5 and _adjoins(other, band, reader.mm_per_px) for other in sure
        ):
            gap = band
        grown = gap.length > band.length * _LOOSE
        fits = 0.5 * band.length <= gap.length and reader.fits(gap)
        jambs = gap is not band and fits and not (grown and (hinged or not _framed_gap(gap, walls, reader)))
        # Khít sẵn thì giữ mép của mô hình: nét má tường dày vài px làm khe đo hụt mỗi bên 20-40 mm.
        settled = gap if jambs and grown else band
        if any(other.jambs and _overlap(other.band, settled) > 0.5 for other in holes.values()):
            continue
        holes[order] = _Hole(settled, det.label, det.confidence, jambs, jambs and near == 2, adrift)
    return [part for order in sorted(holes) for part in _split_pair(holes[order], reader)]


def _split_pair(hole: _Hole, reader: _Reader) -> list[_Hole]:
    """Hai bộ cửa hai cánh liền nhau trong một khe (`_Reader.twin`) → hai ô, cách nhau một đố."""
    if hole.label == "window" or not reader.twin(hole.band):
        return [hole]
    return [replace(hole, band=half) for half in hole.band.halves(_MULLION_MM / reader.mm_per_px)]


def _share_gaps(holes: Sequence[_Hole], reader: _Reader) -> tuple[list[_Hole], list[_Hole]]:
    """Khe chứa nhiều ô mở liền nhau (`_Reader.parts`) → mỗi ô một `_Hole`, thay mọi hộp mô hình cho khe đó.

    Trả thêm các khe trọn vẹn để nối tường qua cả khe: từng ô đều hẹp hơn nửa khe nên bước 3b không coi đó là khe cửa.
    """
    wholes: list[_Hole] = []
    kept = list(holes)
    for hole in holes:
        gap = _gap_of(reader, hole.band)[0]
        if gap is hole.band or not reader.fits(gap):
            continue
        if any(_overlap(gap, whole.band) > 0.5 for whole in wholes) or not (parts := reader.shared(gap)):
            continue
        inside = [other for other in kept if _overlap(other.band, gap) > 0.5]
        kept = [other for other in kept if other not in inside]
        wholes.append(replace(hole, band=gap, jambs=True))
        half = _MULLION_MM / reader.mm_per_px / 2
        for part, label in parts:
            seen = [o.confidence for o in inside if _kind(o.label) == label and _overlap(o.band, part) > 0.5]
            band = replace(part, low=part.low + half, high=part.high - half) if label == "door" else part
            kept.append(_Hole(band, label, max(seen, default=_NEW_CONFIDENCE), jambs=False))
    return wholes, kept


def _to_jambs(walls: Sequence[WallPx], reader: _Reader) -> tuple[WallPx, ...]:
    """Đầu tường tự do nhìn ra một khe cửa kéo tới má khe, xa nhất một bề dày.

    Vector hoá bằng xương để đầu tường hụt chừng nửa bề dày; tường dày 400 mm thì khe trông rộng thêm 400 mm và má
    không còn "có tường". Đầu đã chạm tường khác (góc nhà, chữ T) giữ nguyên.
    """
    bands = [_wall_band(wall) for wall in walls]
    pulled: list[WallPx] = []
    for wall, band in zip(walls, bands, strict=True):
        if band is not None:
            others = [other for other in bands if other is not None and other is not band]
            low, high = (_jamb_tip(band, others, reader, low=low) for low in (True, False))
            if (low, high) != (band.low, band.high):
                wall = _stretched(wall, band, low, high)
        pulled.append(wall)
    return tuple(pulled)


def _stretched(wall: WallPx, band: _Band, low: float, high: float) -> WallPx:
    """`wall` chạy từ `low` tới `high` trên tim của `band`, giữ chiều vẽ."""
    tips = [PointPx(x=x, y=y) for x, y in (band.at(low), band.at(high))]
    if (wall.start.x, wall.start.y) > (wall.end.x, wall.end.y):
        tips.reverse()
    return wall.model_copy(update={"start": tips[0], "end": tips[1]})


def _jamb_tip(band: _Band, others: Sequence[_Band], reader: _Reader, *, low: bool) -> float:
    """Má khe liền với đầu `low` (hay đầu kia) của tường: hết mực đậm trong một bề dày, sau đó là khe cỡ ô mở rồi lại
    mực đậm. Hụt trong tầm gắn ô mở (`OPENING_WALL_REACH_MM`), hay đầu đã chạm tường khác → đầu cũ."""
    tip = band.low if low else band.high
    reach = _GAP_MAX_MM / reader.mm_per_px
    runs = reader.runs(band, band.low - reach, band.high + reach)
    at = next((k for k, (start, end, thick) in enumerate(runs) if thick and start - 1 <= tip <= end + 1), None)
    gap = None if at is None else at - 1 if low else at + 1
    if at is None or gap is None or not 0 < gap < len(runs) - 1:
        return tip
    edge = runs[at][0 if low else 1]
    short = tip - edge if low else edge - tip
    wide = (runs[gap][1] - runs[gap][0]) * reader.mm_per_px >= _GAP_MIN_MM
    if not wide or not OPENING_WALL_REACH_MM / reader.mm_per_px < short <= 2 * band.half:
        return tip
    touched = any(_away(other, *band.at(spot)) <= 1 for other in others for spot in (tip, edge))
    return tip if touched else edge


def _backed(gap: _Band, tip: float, walls: Sequence[_Band], reader: _Reader) -> bool:
    """Má khe ở `tip` là tường mô hình đã thấy: ngay sau má là thân tường; đầu tường mô hình hay hụt so với nét bao."""
    step = _JAMB_MIN_MM / reader.mm_per_px
    point = gap.at(tip - step if tip <= gap.low else tip + step)
    return any(_away(wall, *point) <= step for wall in walls)


def _missed_label(gap: _Band, kind: str | None, tagged: bool, walls: Sequence[_Band], reader: _Reader) -> str | None:
    """Loại của khe mô hình bỏ sót: chữ cạnh khe `kind`, hai tấm lùa so le, hay nét kính suốt khe; không rõ → `None`.

    Hai má phải là tường mô hình đã thấy; có nhãn cửa cạnh khe, hay hai tấm lùa gối nhau thì một má là đủ. Trang gắn
    nhãn đòi `_GLASS_RAILS` nét kính: ở đó khe hai nét không nhãn là lan can.
    """
    backed = sum(_backed(gap, tip, walls, reader) for tip in (gap.low, gap.high))
    if kind in ("door", "window") and backed and gap.length * reader.mm_per_px <= _HINGED_MAX_MM:
        return kind
    if backed and reader.lapped(gap):  # má kia là cột mà mô hình tường không thấy (anh32)
        return "door"
    if backed < 2:
        return None
    if reader.twin(gap):
        return "door"
    return "window" if reader.rails(gap) >= (_GLASS_RAILS if tagged else 2) else None


def _missed(
    walls: Sequence[_Band],
    holes: Sequence[_Hole],
    sure: Sequence[_Band],
    notes: Sequence[_Note],
    tagged: bool,
    reader: _Reader,
) -> list[_Hole]:
    """Khe giữa hai má tường trên đường của một tường mà mô hình không cho hộp nào, có nét liền vẽ suốt khe,
    hai tấm lùa so le (mỗi tấm chỉ nửa khe) hay hai bộ cửa hai cánh.

    Không có nét, hay không đọc ra loại (`_missed_label`) → để khe như cũ (ô thông phòng, sân trong). Khe rộng hơn
    `_GAP_MAX_MM` phải có một hộp đủ tin (`sure`) nằm trong: bậc thềm, lan can dài cũng vẽ ba nét.
    """
    found: list[_Hole] = []
    reach = _GLASS_MAX_MM / reader.mm_per_px
    for wall in walls:
        for low, high, thick in reader.runs(wall, wall.low - reach, wall.high + reach)[1:-1]:
            gap = replace(wall, low=low, high=high)
            width = gap.length * reader.mm_per_px
            if thick or width < _GAP_MIN_MM or not reader.fits(gap):
                continue
            if width > _GAP_MAX_MM and not any(_overlap(gap, seen) > 0.5 for seen in sure):
                continue
            # Hai dải chạm nhau theo bề dày là cùng một ô: sofa kê sát cửa sổ từng ra cửa sổ thứ hai (tt045).
            taken = any(
                _overlap(gap, replace(other.band, half=gap.half + other.band.half)) > 0.2 for other in (*holes, *found)
            )
            if taken or reader.hatched(gap) or reader.pale(gap):
                continue
            if not (reader.rails(gap) or reader.lapped(gap) or reader.twin(gap)):
                continue
            hole = _Hole(gap, "window", _NEW_CONFIDENCE, True)
            kind = _claims([hole, *holes], notes, reader.mm_per_px).get(0) if tagged else None
            if (label := _missed_label(gap, kind, tagged, walls, reader)) is not None:
                found += _split_pair(replace(hole, label=label), reader)
    return found


def _wall_px(band: _Band, thickness_px: float) -> WallPx:
    """Tường mới chạy hết chiều dài dải."""
    (x0, y0), (x1, y1) = band.at(band.low), band.at(band.high)
    start, end = PointPx(x=x0, y=y0), PointPx(x=x1, y=y1)
    return WallPx(start=start, end=end, thickness_px=thickness_px, confidence=_NEW_CONFIDENCE)


def _stubs(holes: Sequence[_Hole], walls: list[_Band], reader: _Reader) -> list[WallPx]:
    """Mẩu tường đậm sát hai má khe mà mô hình tường bỏ sót: mỗi mẩu một tường dọc theo khe."""
    added: list[WallPx] = []
    known = list(walls)
    reach, step = _GAP_MAX_MM / reader.mm_per_px, _JAMB_MIN_MM / reader.mm_per_px
    for hole in holes:
        if not hole.jambs:
            continue
        band = hole.band
        for low, high, thick in reader.runs(band, band.low - reach, band.high + reach):
            if not thick or min(abs(high - band.low), abs(low - band.high)) > 2:
                continue
            stub = _Band(band.axis, band.across, band.half, low, high)
            middle = stub.at((low + high) / 2)
            # Nét bao bồn cây nối liền mẩu tường làm "mẩu" dài ra cả bồn: ngay má khe đã có tường thì không thiếu gì.
            # Vệt mỏng của vách kính lấn qua má (anh32) thì chưa phải tường của má ấy.
            nearby = stub.at(low + step if low >= band.high - 2 else high - step)
            solid = [wall for wall in known if wall.half >= band.half / 2]
            if any(_away(wall, *middle) <= wall.half for wall in known) or any(
                _away(wall, *nearby) <= wall.half for wall in solid
            ):
                continue
            rows = np.flatnonzero(_strip(reader.solid, stub, low, high, 1.5).any(axis=1))
            added.append(_wall_px(stub, float(rows[-1] - rows[0] + 1)))
            known.append(stub)
    return added


def _clear_gap(walls: Sequence[WallPx], hole: _Hole) -> list[WallPx]:
    """Tường mô hình đứt giữa khe (nét kính vector hoá thành vụn) → bỏ vụn trong khe, rút đầu tường về má.

    Đứt giữa khe thì ô mở bị kẹp vào nửa khe ở bước gắn; hai má trống thì bước 3b/3c nối một tường qua cả khe. Tường
    chạy suốt khe (mặt nạ mô hình gồm cả cửa sổ) không có đầu nào trong khe nên giữ nguyên.
    """
    band = hole.band
    edge = min(band.half, band.length / 4)

    def inside(point: PointPx, slack: float) -> bool:
        """Điểm nằm trong khe, cách mỗi má hơn `slack` px (âm: tính cả điểm ngay trên má)."""
        along, across = (point.x, point.y) if band.axis == 0 else (point.y, point.x)
        return band.low + slack < along < band.high - slack and abs(across - band.across) <= band.half + 1

    if not hole.jambs or not any(inside(tip, edge) for wall in walls for tip in (wall.start, wall.end)):
        return list(walls)
    kept: list[WallPx] = []
    for wall in walls:
        start, end = inside(wall.start, -1), inside(wall.end, -1)
        if start and end:
            continue
        line = _wall_band(wall)
        if start != end and line is not None and _same_line(line, band):
            low = min(wall.start.x, wall.end.x) if band.axis == 0 else min(wall.start.y, wall.end.y)
            x, y = _Band(band.axis, line.across, 0.0, band.low, band.high).at(band.low if low < band.low else band.high)
            wall = wall.model_copy(update={"start" if start else "end": PointPx(x=x, y=y)})
        kept.append(wall)
    return kept


def _beside(line: _Band, gap: _Band, mm_per_px: float) -> bool:
    """`line` là tường khác chạy song song suốt khe, trong tầm `_BESIDE_MM`: ô mở của khe dễ bị gắn nhầm sang nó."""
    away = abs(line.across - gap.across)
    near = line.axis == gap.axis and max(line.half, gap.half) < away <= _BESIDE_MM / mm_per_px
    return near and min(line.high, gap.high) - max(line.low, gap.low) >= gap.length / 2


def _bridge_gap(walls: list[WallPx], hole: _Hole, mm_per_px: float, *, shared: bool = False) -> list[WallPx]:
    """Khe hai má rộng hơn tầm nối của bước 3b mà không tường nào chạy qua → thêm một tường cho ô mở gắn vào.

    Bước 3b chỉ nối khe ≤ `OPENING_GAP_MAX_MM`; cửa lùa 5 m vì thế từng bị gắn sang lan can ban
    công song song cách hơn một mét. Khe hẹp hơn mà ngay cạnh có lan can chạy song song (`_beside`), hay khe chia
    cho nhiều ô mở (`shared`, `_share_gaps`), cũng vậy.
    """
    bands = [line for wall in walls if (line := _wall_band(wall)) is not None]
    # Vách kính mô hình cho mỏng hơn nửa bề dày khe (tt069: 30 mm) thì bước 3 bỏ như nét mảnh: chưa phải tường qua khe.
    lines = [line for line in bands if _same_line(line, hole.band) and (not shared or line.half >= hole.band.half / 2)]
    wide = hole.band.length * mm_per_px > OPENING_GAP_MAX_MM
    beside = any(_beside(line, hole.band, mm_per_px) for line in bands)
    crossed = any(_overlap(line, hole.band) > 0.5 and line.length > hole.band.length / 2 for line in lines)
    if not hole.jambs or not (wide or beside or shared) or crossed:
        return walls
    return [*walls, _wall_px(hole.band, 2 * hole.band.half)]


def _is_wall(band: _Band | None, holes: Sequence[_Hole], reader: _Reader) -> bool:
    """Tường mô hình có mực đậm hay gạch chéo đỡ; phần nằm trong khe đã biết không tính. Tường chéo/cong luôn giữ."""
    if band is None:
        return True
    strip = _strip(reader.solid, band, band.low, band.high, 1.0)
    columns = strip.any(axis=0)
    if not columns.size:
        return True
    outside = np.ones(len(columns), dtype=np.bool_)
    start = max(0, round(band.low))
    for hole in holes:
        if _same_line(hole.band, band):
            outside[max(0, round(hole.band.low) - start) : max(0, round(hole.band.high) - start + 1)] = False
    if outside.sum() < 0.3 * len(columns):
        return True
    return float(columns[outside].mean()) > _WALL_THIN_MAX or reader.hatched(band)


def _swing_boxes(holes: Sequence[_Hole], reader: _Reader) -> list[tuple[float, BoxPx]]:
    """Ô vuông mà cánh của mỗi cửa một cánh quét qua, kèm độ tin của cửa ấy."""
    swept = []
    for hole in holes:
        band = hole.band
        leaf = (
            read_leaf(reader.lines, band.at(band.low), band.at(band.high), band.half) if reader.hinged(band) else None
        )
        if leaf is None or leaf.kind != "single":
            continue
        side = leaf.side if band.axis == 0 else -leaf.side  # pháp tuyến trái của trục dọc chỉ về -x
        middle = band.across + side * (band.half + band.length / 2)
        swept.append((hole.confidence, replace(band, across=middle, half=band.length / 2).box()))
    return swept


def _swept(box: BoxPx, confidence: float, swept: Sequence[tuple[float, BoxPx]]) -> bool:
    """Hộp nằm gần trọn trong ô cánh cửa khác quét qua mà kém tin hơn cửa ấy: mô hình đọc cung, cánh thành cửa."""
    area = (box.x_max - box.x_min) * (box.y_max - box.y_min)
    return any(
        confidence < sure
        and max(0.0, min(box.x_max, other.x_max) - max(box.x_min, other.x_min))
        * max(0.0, min(box.y_max, other.y_max) - max(box.y_min, other.y_min))
        >= _SWEPT_MIN * area
        for sure, other in swept
    )


def _slides(holes: Sequence[_Hole], reader: _Reader) -> list[tuple[float, BoxPx]]:
    """Hộp của mỗi cửa lùa hai tấm gối nhau, tin tuyệt đối: hộp khác nằm trọn trong đó chỉ là một cánh của nó."""
    return [(math.inf, hole.band.box()) for hole in holes if reader.lapped(hole.band)]


def _crumb(det: DetectionPx, mm_per_px: float) -> bool:
    """Hộp cửa đi gần vuông nhỏ hơn mọi cửa thật (`_CRUMB_MM`)."""
    long_side = max(det.box.x_max - det.box.x_min, det.box.y_max - det.box.y_min)
    return det.label in ("door", "double_door") and long_side * mm_per_px < _CRUMB_MM


def _bare_square(det: DetectionPx, notes: Sequence[_Note], reader: _Reader) -> bool:
    """Hộp ô mở gần vuông, kém tin, không nhãn nào quanh nó: trên trang gắn nhãn là góc cột, bàn ghế."""
    if det.label not in _OPENING_LABELS or det.confidence >= _SQUARE_MIN:
        return False
    box, reach = det.box, _TAG_REACH_MM / reader.mm_per_px
    band = _Band(0, (box.y_min + box.y_max) / 2, (box.y_max - box.y_min) / 2, box.x_min, box.x_max)
    return all(kind == "none" or _away(band, x, y) > reach for kind, x, y in notes)


def _door_inside(hole: _Hole, det: DetectionPx) -> bool:
    """Hộp cửa gần vuông (ôm cả cung mở) đủ tin, đứng trên tim ô `hole` và nằm trong khe của nó."""
    if det.label not in ("door", "double_door") or det.confidence < _SQUARE_MIN or _box_band(det.box) is not None:
        return False
    box, band = det.box, hole.band
    along, across = ((box.x_min, box.x_max), (box.y_min, box.y_max))[:: 1 if band.axis == 0 else -1]
    inside = min(along[1], band.high) - max(along[0], band.low)
    return across[0] <= band.across <= across[1] and inside >= _DOOR_INSIDE * (along[1] - along[0])


def _missed_walls(
    walls: tuple[WallPx, ...],
    solid: Mask,
    page: PageRaster,
    detections: Sequence[DetectionPx],
    texts: Sequence[TextPx],
    mm_per_px: float,
    *,
    ground: bool,
) -> tuple[tuple[WallPx, ...], list[WallPx], list[DetectionPx]]:
    """`walls` kèm tường mô hình bỏ sót, chắc trước ngờ sau: cặp nét đậm, góc bo; và lan can nét mảnh mép tầng trên;
    kèm cửa ban công mô hình không thấy (`balcony_rails`)."""
    openings = [det for det in detections if det.label in _OPENING_LABELS]
    boxes = [det.box for det in openings if _box_band(det.box)]
    swings = [det.box for det in openings if det.label != "window" and not _box_band(det.box)]
    found = lost_walls(solid, pen_ink(page, _FINE_PX), walls, boxes, mm_per_px)
    walls = (*without_filled(walls, found, mm_per_px), *found)
    dark = page.gray < _DARK_GRAY
    kept, corners = round_corners(dark, walls, mm_per_px)
    pen = page.gray < PEN_GRAY
    named, doors = balcony_rails(pen | page.walls, (*kept, *corners), boxes, texts, mm_per_px, swings)
    rails = [] if ground else edge_rails(pen, (*kept, *corners, *named), mm_per_px, boxes)
    real = [wall for wall in kept if wall.thickness_px * mm_per_px >= REAL_WALL_MM]
    return (
        (*kept, *tie_ends(corners, (*real, *rails))),
        [*named, *tie_ends(rails, [*real, *named], aligned=True)],
        doors,
    )


def _named_by_doors(holes: Sequence[_Hole], detections: Sequence[DetectionPx]) -> list[_Hole]:
    """Bộ cửa chính có ô kính hai bên: hộp kính nới ra cả khe, hộp cửa ở giữa (`_door_inside`) mới nói đúng loại."""
    named = []
    for hole in holes:
        leaf = next((det for det in detections if hole.label == "window" and _door_inside(hole, det)), None)
        named.append(hole if leaf is None else replace(hole, label=leaf.label, confidence=leaf.confidence))
    return named


def _open_walls(
    walls: list[WallPx], holes: Sequence[_Hole], wholes: Sequence[_Hole], squares: set[_Band], mm_per_px: float
) -> list[WallPx]:
    """Tường đã dọn khe (`_clear_gap`) và nối qua khe (`_bridge_gap`) cho mọi ô mở có hai má.

    Khe nhiều ô (`wholes`) và ô gần vuông (`squares`) luôn cần tường chạy dọc nó: hộp vuông vẫn vuông khi ra khỏi
    đây, không có tường ấy thì bước gắn chọn vách vuông góc.
    """
    short = [replace(hole, jambs=True) for hole in holes if hole.band in squares]
    for hole in (*wholes, *short):
        walls = _bridge_gap(_clear_gap(walls, hole), hole, mm_per_px, shared=True)
    for hole in holes:
        walls = _bridge_gap(_clear_gap(walls, hole), hole, mm_per_px)
    return walls


def _settle_squares(
    boxes: Sequence[tuple[_Band, DetectionPx]],
    squares: Sequence[tuple[_Band, DetectionPx]],
    sure: Sequence[_Band],
    walls: Sequence[_Band],
    reader: _Reader,
) -> tuple[list[_Hole], set[_Band]]:
    """`_settle_boxes` cho hộp dẹt lẫn hộp gần vuông; trả thêm dải của các hộp vuông là trọn một ô.

    Hộp vuông không nới ra được khe nào mà cũng không trọn ô (tt005: mảnh của dãy kính 12 m) thì không thành ô ở đây.
    """
    holes = _settle_boxes([*boxes, *squares], sure, walls, reader)
    bands = {band for band, _ in squares}
    whole = {hole.band for hole in holes if hole.band in bands and reader.capped(hole.band)}
    return [hole for hole in holes if hole.band in whole or hole.band not in bands], whole


def _pen_tone(page: PageRaster, dark: Mask, solid: Mask, boxes: Sequence[_Band]) -> float:
    """Sắc xám của nét kính, nét cánh trong các hộp ô mở `boxes` (phân vị `_PEN_PALEST`); không đọc được → 0 (đen)."""
    pens = []
    for band in boxes:
        ink = _strip(page.gray, band, band.low, band.high)[_strip(dark & ~solid, band, band.low, band.high)]
        if ink.size:
            pens.append(float(np.median(ink)))
    return float(np.percentile(pens, _PEN_PALEST)) if pens else 0.0


def _reader_of(page: PageRaster, solid: Mask, boxes: Sequence[_Band], mm_per_px: float) -> _Reader:
    """Bộ đọc nét của trang đã tách được mực đậm `solid`; `boxes` là các hộp ô mở, cho biết trang vẽ kính màu gì."""
    dark = page.gray < _DARK_GRAY
    lines = PageRaster(gray=np.where(dark, 0, 255).astype(np.uint8), walls=page.walls, solid=solid)
    black = page.gray < (_pen_tone(page, dark, solid, boxes) + _DARK_GRAY) / 2
    return _Reader(lines, dark, page.gray < _FAINT_GRAY, solid, black, mm_per_px)


def _unread(detections: Sequence[DetectionPx], read: Sequence[tuple[_Band, DetectionPx]]) -> list[DetectionPx]:
    """Các hộp chưa thành ô mở nào trong `read`, giữ thứ tự."""
    done = {id(det) for _, det in read}
    return [det for det in detections if id(det) not in done]


def _covered(band: _Band, holes: Sequence[_Hole]) -> bool:
    """Dải nằm trên một ô đã xét: mảnh của ô ấy, giữ lại thì tranh chỗ với chính nó (tt094)."""
    return any(_overlap(hole.band, band) > 0.5 for hole in holes)


def _stray(
    det: DetectionPx,
    swept: Sequence[tuple[float, BoxPx]],
    notes: Sequence[_Note],
    tagged: bool,
    reader: _Reader,
) -> bool:
    """Hộp ô mở không đo được khe mà quá nhỏ (`_crumb`), nằm trên cánh cửa khác (`_swept`), hay trơ trọi trên trang
    gắn nhãn (`_bare_square`)."""
    if det.label not in _OPENING_LABELS:
        return False
    dropped = _crumb(det, reader.mm_per_px) or _swept(det.box, det.confidence, swept)
    return dropped or (tagged and _bare_square(det, notes, reader))


def settle_openings(
    walls: tuple[WallPx, ...],
    detections: tuple[DetectionPx, ...],
    texts: Sequence[TextPx],
    page: PageRaster | None,
    mm_per_px: float,
    *,
    ground: bool = False,
) -> tuple[tuple[WallPx, ...], tuple[DetectionPx, ...], PageRaster | None]:
    """Tường và hộp đã đối chiếu với mực đậm của trang (docstring module); trang không đọc được → trả nguyên đầu vào.

    Hộp không phải ô mở, hộp gần vuông, tường chéo và tường cong đi qua không đổi. Thứ tự: hộp → khe giữa hai má, khe bị
    bỏ sót, nhãn cửa, rồi mới xét tường, kể cả tường đọc bù `_missed_walls` (tường chỉ gồm một vách kính có hai má thì
    giữ). Kèm trang cho các bước dựng đọc nét: chỉ còn mực đen, vì đường trục và gạch lát nhạt từng bị đếm thành nét
    kính của khe. `ground`: dự án đã biết đây là tầng trệt, khỏi cần đọc chữ ±0.000.
    """
    ground = ground or is_ground(texts)
    if page is None or page.gray.shape != page.walls.shape or not mm_per_px > 0:
        return walls, detections, page
    boxes = [(band, det) for det in detections if det.label in _OPENING_LABELS and (band := _box_band(det.box))]
    drawn = [b for w in walls if (b := _wall_band(w))]
    solid = _solid_ink(page, drawn, [band for band, _ in boxes])
    if solid is None:
        if drawn and _line_drawing(page, drawn):  # sân thượng: mọi tường vẽ nhạt nên không cỡ nét nào tách được
            walls, rails, doors = _missed_walls(walls, pen_ink(page), page, detections, texts, mm_per_px, ground=ground)
            walls, detections = (*walls, *rails), (*detections, *doors)
        return walls, detections, page
    walls, rails, doors = _missed_walls(walls, solid, page, detections, texts, mm_per_px, ground=ground)
    reader = _reader_of(page, solid, [band for band, _ in boxes], mm_per_px)
    walls = _to_jambs(walls, reader)
    bands = [_wall_band(wall) for wall in walls]
    straight = [band for band in bands if band is not None]
    squares = [(band, det) for det in detections if (band := _square_band(det, reader))]
    sure = _sure_bands(detections)
    holes, whole = _settle_squares(boxes, squares, sure, straight, reader)
    holes = _named_by_doors(holes, detections)
    kept = [band for band in straight if _is_wall(band, holes, reader)]
    notes = _notes(texts)
    tagged = _tagged_page(holes, notes, mm_per_px)
    swept = _swing_boxes(holes, reader)
    holes = [hole for hole in holes if hole.jambs or not _swept(hole.band.box(), hole.confidence, swept)]
    holes += _missed(kept, holes, sure, notes, tagged, reader)
    slides = _slides(holes, reader)
    holes = [hole for hole in holes if reader.lapped(hole.band) or not _swept(hole.band.box(), hole.confidence, slides)]
    wholes, holes = _share_gaps(holes, reader)
    holes = _follow_tags(holes, notes, tagged, reader)
    settled = [wall for wall, band in zip(walls, bands, strict=True) if _is_wall(band, holes, reader)]
    settled = _open_walls(settled, holes, wholes, whole, mm_per_px)
    others = _unread(detections, [*boxes, *(item for item in squares if item[0] in whole or _covered(item[0], holes))])
    others = [det for det in others if not _stray(det, [*swept, *slides], notes, tagged, reader)]
    found = (*(hole.detection() for hole in holes), *others, *doors)
    slanted = slanted_walls(solid, others, mm_per_px)
    # Lan can đọc bù chỉ có nét mảnh: không qua `_is_wall`, vì ở đó tường không mực đậm bị coi là vách kính.
    return (*settled, *rails, *slanted, *_stubs(holes, kept, reader)), found, reader.lines
