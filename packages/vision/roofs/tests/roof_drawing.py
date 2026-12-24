"""Tờ mái vẽ bằng cv2 cho test (MAI-01): đúng quy ước nét của bản vẽ thật (mái đậm, khuất mảnh đứt, gạch lợp nhạt, trục
chấm gạch đỏ, mũi tên chỉ hướng nước, tam giác dấu cốt) ở cỡ trang A3 200 dpi, tỉ lệ 1:100."""

import math
from itertools import pairwise
from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray

MM: Final = 12.7
"""mm mỗi px: 1:100 ở 200 dpi."""
WIDTH: Final = 3308
HEIGHT: Final = 2339
FULL: Final = (0.0, 0.0, 1.0, 1.0)
AXES_X: Final = (1000.0, 5000.0, 9000.0, 14000.0)
AXES_Y: Final = (1000.0, 5500.0, 9000.0)

type XY = tuple[float, float]
type RawText = tuple[str, tuple[float, float, float, float]]


class RoofDrawing:
    """Trang trắng và chữ của nó; toạ độ vào là mm, gốc đặt ở px `(700, 500)` của trang."""

    def __init__(self) -> None:
        """Trang trống chưa có chữ."""
        self.image: NDArray[np.uint8] = np.full((HEIGHT, WIDTH, 3), 255, dtype=np.uint8)
        self.texts: list[RawText] = []

    def px(self, point: XY) -> XY:
        """mm → px trang."""
        return point[0] / MM + 700, point[1] / MM + 500

    def page_mm(self, point: XY) -> XY:
        """mm bản vẽ → mm tính từ góc trang (hệ của `roof_sheet`)."""
        x, y = self.px(point)
        return x * MM, y * MM

    def _stroke(self, a: XY, b: XY, colour: tuple[int, int, int], thick: int) -> None:
        """Một nét (px, nội suy dưới px)."""
        ends = [(round(x * 16), round(y * 16)) for x, y in (a, b)]
        cv2.line(self.image, ends[0], ends[1], colour, thick, cv2.LINE_AA, 4)

    def line(self, a: XY, b: XY) -> None:
        """Nét mái đậm giữa hai điểm (mm)."""
        self._stroke(self.px(a), self.px(b), (0, 0, 0), 3)

    def ring(self, *points: XY) -> None:
        """Vòng kín nét mái."""
        for a, b in zip(points, (*points[1:], points[0]), strict=True):
            self.line(a, b)

    def tiles(self, box: tuple[float, float, float, float], down: tuple[int, int]) -> None:
        """Gạch lợp nhạt chạy theo chiều dốc trong một chữ nhật (mm)."""
        x0, y0, x1, y1 = box
        across = np.arange((y0 if down[0] else x0) + 100, y1 if down[0] else x1, 200.0)
        for at in across.tolist():
            ends = ((x0, at), (x1, at)) if down[0] else ((at, y0), (at, y1))
            self._stroke(self.px(ends[0]), self.px(ends[1]), (205, 205, 205), 1)

    def arrow(self, at: XY, down: tuple[int, int], label: str = "") -> None:
        """Mũi tên chỉ hướng nước có mũi ở `at` (mm), nhãn dốc trên cuống."""
        x, y = self.px(at)
        self._stroke((x - 60 * down[0], y - 60 * down[1]), (x - 14 * down[0], y - 14 * down[1]), (0, 0, 0), 2)
        base = x - 18 * down[0], y - 18 * down[1]
        head = [(x, y), *((base[0] + s * 8 * down[1], base[1] + s * 8 * down[0]) for s in (-1, 1))]
        cv2.fillPoly(self.image, [np.round(np.array(head)).astype(np.int32)], (0, 0, 0))
        if label:
            self.write(label, (at[0] - 500 * down[0] + 250 * down[1], at[1] - 500 * down[1] - 250 * abs(down[0])))

    def write(self, text: str, at: XY) -> None:
        """Hộp chữ OCR quanh `at` (mm), không vẽ nét chữ."""
        x, y = self.px(at)
        half = 6 * len(text)
        self.texts.append((text, ((x - half) / WIDTH, (y - 10) / HEIGHT, (x + half) / WIDTH, (y + 10) / HEIGHT)))

    def level(self, text: str, at: XY) -> None:
        """Dấu cốt: tam giác đặc có mũi ở `at` (mm), số ghi bên phải."""
        x, y = self.px(at)
        cv2.fillPoly(
            self.image, [np.round(np.array([(x, y), (x - 8, y - 14), (x + 8, y - 14)])).astype(np.int32)], (0, 0, 0)
        )
        self.texts.append((text, ((x + 12) / WIDTH, (y - 18) / HEIGHT, (x + 84) / WIDTH, y / HEIGHT)))

    def grid(self, *, numbers: bool = True) -> None:
        """Lưới trục chấm gạch đỏ hết trang, số bước trục ghi giữa hai trục."""
        for k, axes in enumerate((AXES_X, AXES_Y)):
            for at in axes:
                self._axis(k, self.px((at, at))[k])
            for low, high in pairwise(axes) if numbers else ():
                middle = (low + high) / 2
                self.write(str(round(high - low)), (middle, -4000.0) if k == 0 else (-6000.0, middle))
        if numbers:  # chữ đo dọc xoay đứng: hộp cao hơn rộng
            self.texts = [(t, _upright(b)) if b[0] * WIDTH < 400 else (t, b) for t, b in self.texts]

    def _axis(self, way: int, at: float) -> None:
        """Một trục: gạch 30 px, khe 6, chấm 3, khe 6."""
        size = HEIGHT if way == 0 else WIDTH
        for start in range(20, size - 60, 45):
            for a, b in ((start, start + 30), (start + 36, start + 39)):
                ends = ((at, a), (at, b)) if way == 0 else ((a, at), (b, at))
                self._stroke(ends[0], ends[1], (214, 60, 60), 1)

    def png(self) -> bytes:
        """Trang thành PNG."""
        done, data = cv2.imencode(".png", cv2.cvtColor(self.image, cv2.COLOR_RGB2BGR))
        assert done
        return bytes(data)


def _upright(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Hộp chữ nằm ngang → hộp cùng tâm xoay 90°."""
    cx, cy = (box[0] + box[2]) / 2 * WIDTH, (box[1] + box[3]) / 2 * HEIGHT
    half = (box[2] - box[0]) / 2 * WIDTH
    return (cx - 10) / WIDTH, (cy - half) / HEIGHT, (cx + 10) / WIDTH, (cy + half) / HEIGHT


def gable(pitch: float = 30.0, *, levels: bool = True) -> RoofDrawing:
    """Mái hai dốc 14 x 9 m (nóc ngang) trên lưới trục, mép +3.300."""
    page = RoofDrawing()
    page.grid()
    page.tiles((500, 500, 14500, 5000), (0, -1))
    page.tiles((500, 5000, 14500, 9500), (0, 1))
    page.ring((500, 500), (14500, 500), (14500, 9500), (500, 9500))
    page.line((500, 5000), (14500, 5000))
    page.arrow((7000, 2000), (0, -1), f"i = {pitch:g}°")
    page.arrow((7000, 8000), (0, 1), f"i = {pitch:g}°")
    if levels:
        page.level("+3.300", (11000, 9500))
        page.level(f"+{3.3 + 4.5 * math.tan(math.radians(pitch)):.3f}", (11000, 5000))
    return page


def hip() -> RoofDrawing:
    """Mái bốn dốc 14 x 9 m, 25°, mép +3.300."""
    page = RoofDrawing()
    page.grid()
    page.ring((500, 500), (14500, 500), (14500, 9500), (500, 9500))
    page.line((5000, 5000), (10000, 5000))
    for corner, end in (((500, 500), 5000), ((500, 9500), 5000), ((14500, 500), 10000), ((14500, 9500), 10000)):
        page.line(corner, (end, 5000))
    page.arrow((7500, 2000), (0, -1), "i = 25°")
    page.arrow((7500, 8000), (0, 1), "i = 25°")
    page.arrow((2000, 5000), (-1, 0), "i = 25°")
    page.arrow((13000, 5000), (1, 0), "i = 25°")
    page.level("+3.300", (11000, 9500))
    page.level(f"+{3.3 + 4.5 * math.tan(math.radians(25)):.3f}", (6500, 5000))
    return page
