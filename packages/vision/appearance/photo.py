"""Màu tường ngoài, mái, gỗ của ngôi nhà trong ảnh phối cảnh màu ở tờ bìa (MAU-01).

Kỹ thuật cổ điển, không mô hình: tách trời (vùng mịn, sáng, dính mép trên), cây (sắc lục), lấy khối nhà là mảng còn lại
lớn nhất quanh giữa ảnh, rồi đọc màu theo vị trí trong khối: mái là dải ngay dưới đường trời, tường là phần sáng nhất
của thân nhà. Màu ra là màu **mặt được chiếu sáng** trong ảnh, `#rrggbb`.

Mọi ngưỡng là tỉ lệ của ảnh hoặc bậc Lab nên không phụ thuộc độ phân giải. Kết quả chỉ để tô mô hình 3D, người dùng
tắt được; không đọc nổi thì trả `None`, không đoán.

shortcut: ảnh chụp mặt đứng nhà liền kề (hai nhà bên cao ngang) có thể lẫn màu nhà bên; cần thì thay bước tách khối nhà
bằng mô hình phân đoạn (ADE20K), phần đọc màu giữ nguyên.
"""

from dataclasses import dataclass
from typing import Final, Literal

import cv2
import numpy as np
from numpy.typing import NDArray

from packages.vision.preprocess import VisionError

__all__ = ["PhotoColours", "find_photo", "house_colours", "page_colours", "photo_jpeg"]

type WallKind = Literal["plaster", "stone", "concrete"]
type _Floats = NDArray[np.float32]
type _Mask = NDArray[np.bool_]
type _Bgr = NDArray[np.uint8]

PAGE_STEP: Final = 4
"""Tìm ảnh trên trang lấy thưa 1/4: tờ A3 200 dpi còn ~830 px, khung chữ và nét vẽ tan dưới phép mở."""
PAPER: Final = 245
"""Điểm có kênh nhỏ nhất từ mức này là giấy trắng."""
MIN_PHOTO_AREA: Final = 0.03
"""Ảnh nhỏ hơn 3 % trang là ảnh minh hoạ vật liệu hay logo."""
MIN_PHOTO_FILL: Final = 0.85
"""Ảnh phối cảnh kín khung chữ nhật; mặt bằng tô màu và mặt đứng tô màu thì thủng lỗ chỗ."""
MIN_CHROMA_SHARE: Final = 0.25
"""Ảnh màu có ít nhất chừng này diện tích có sắc; ảnh xám hay bản vẽ quét nền ngả thì không."""
WIDTH: Final = 480
"""Bề rộng làm việc: đủ thấy cánh cửa, đủ mịn để vân ngói và vân gỗ tan vào màu trung bình."""
WALL_LIT: Final = 62.0
"""Độ sáng Lab của mặt tường sáng màu được chiếu; dưới mức này cả mảng lớn mới là đá, gạch tối."""
MIN_BODY: Final = 0.05
"""Thân nhà (dưới dải mái) nhỏ hơn 5 % ảnh thì không đọc màu tường: nhà nằm thấp chỉ còn lộ mái, "tường" đọc ra là màu
mái, hết hẳn thì ra trắng. 32 ảnh bìa thật nhỏ nhất 9,6 %; ảnh vẽ tay bắt đầu sai dưới 4 %."""

CONCRETE_SHADE: Final = 0.6
"""Tường khuất nắng tối hơn chừng này độ sáng của trời là bê tông trần (chia cho trời để không theo độ phơi sáng). Đo
trên 8 ảnh bìa: bê tông 0,51; vữa kem 0,63; vữa trắng từ 0,70; chỉ có một mẫu bê tông nên ngưỡng này yếu
nhất trong tệp."""


@dataclass(frozen=True, slots=True)
class PhotoColours:
    """Màu đọc được trên một ảnh; mỗi trường `None` khi ảnh không cho thấy đủ. `wood_share` là phần thân nhà có màu
    gỗ (gồm cả bóng ấm), chỉ dùng để biết gỗ có đáng kể không."""

    wall: str
    wall_kind: WallKind
    roof: str | None
    wood: str | None
    wood_share: float


def find_photo(page: _Bgr) -> tuple[int, int, int, int] | None:
    """Khung `(x, y, rộng, cao)` của ảnh màu lớn nhất trên trang, hoặc `None`.

    Trang là chính tấm ảnh (tệp phối cảnh rời) cũng khớp: khung là cả trang."""
    small = page[::PAGE_STEP, ::PAGE_STEP]
    ink = (small.min(axis=2) < PAPER).astype(np.uint8)
    side = max(3, round(0.03 * min(ink.shape)))
    solid = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((side, side), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(solid)
    best: tuple[int, tuple[int, int, int, int]] | None = None
    for x, y, width, height, area in (tuple(int(v) for v in row) for row in stats[1:count]):
        box = small[y : y + height, x : x + width]
        fits = area >= MIN_PHOTO_AREA * ink.size and area >= MIN_PHOTO_FILL * width * height
        if fits and _is_colour(box) and (best is None or area > best[0]):
            best = area, (x * PAGE_STEP, y * PAGE_STEP, width * PAGE_STEP, height * PAGE_STEP)
    return None if best is None else best[1]


def _is_colour(box: _Bgr) -> bool:
    """Vùng có đủ sắc màu và đủ bậc sáng để là ảnh, không phải mảng tô phẳng."""
    lab = _lab(box)
    coloured = float((np.hypot(lab[..., 1], lab[..., 2]) > 8).mean())
    return coloured >= MIN_CHROMA_SHARE and float(lab[..., 0].std()) > 12


def _lab(bgr: _Bgr) -> _Floats:
    """Ảnh BGR 8 bit → CIE Lab thật (L 0-100)."""
    return np.asarray(cv2.cvtColor(bgr.astype(np.float32) / 255, cv2.COLOR_BGR2LAB), dtype=np.float32)


def _hex(lab: _Floats) -> str:
    """Một màu Lab → `#rrggbb`."""
    pixel = np.asarray(lab, dtype=np.float32).reshape(1, 1, 3)
    b, g, r = (round(float(np.clip(v, 0, 1)) * 255) for v in cv2.cvtColor(pixel, cv2.COLOR_LAB2BGR)[0, 0])
    return f"#{r:02x}{g:02x}{b:02x}"


def _sky(image: _Bgr, lab: _Floats) -> _Mask:
    """Trời: mảng mịn, sáng dính mép trên. Cạnh lấy ở kênh màu mạnh nhất: tường kem và trời xanh nhạt cùng độ xám.
    Nới một viền để đường trời không lẫn vào màu mái."""
    edge = cv2.magnitude(cv2.Sobel(image, cv2.CV_32F, 1, 0), cv2.Sobel(image, cv2.CV_32F, 0, 1)).max(axis=2)
    smooth = cv2.erode(((edge < 28) & (lab[..., 0] > 50)).astype(np.uint8), np.ones((3, 3), np.uint8))
    _, labels = cv2.connectedComponents(smooth, connectivity=4)
    touching = np.unique(labels[:2])
    sky = np.isin(labels, touching[touching > 0]).astype(np.uint8)
    return np.asarray(cv2.dilate(sky, np.ones((5, 5), np.uint8)) > 0)


def _house(free: _Mask) -> _Mask | None:
    """Khối nhà: mảng không trời không cây lớn nhất quanh giữa ảnh, bỏ 22 % dưới (sân, đường, tường rào).

    Bỏ cột có đỉnh thấp hơn hẳn nóc nhà: đó là nhà bên, cổng, nhà xe dính vào khối."""
    height, width = free.shape
    body = free.copy()
    body[round(0.78 * height) :] = False
    core = cv2.erode(body.astype(np.uint8), np.ones((3, 3), np.uint8))
    count, labels, stats, centres = cv2.connectedComponentsWithStats(core)
    if count < 2:
        return None
    middle = np.exp(-(((centres[1:, 0] / width - 0.5) / 0.22) ** 2))
    pick = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA] * middle))
    if stats[pick, cv2.CC_STAT_AREA] < 0.03 * free.size:
        return None
    house = np.asarray(cv2.dilate((labels == pick).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0) & body
    rows = np.flatnonzero(house.sum(axis=1) > 0.03 * width)
    top = int(rows[0])
    tops = np.where(house.any(axis=0), house.argmax(axis=0), height)
    house[:, tops > top + 0.4 * (0.78 * height - top)] = False
    return house


def _mode(pixels: _Floats, weights: _Floats) -> tuple[_Floats, float]:
    """Màu hay gặp nhất và tỉ trọng của nó: ô đông nhất của biểu đồ Lab, rồi trung vị các điểm quanh đó."""
    edges = [np.arange(0, 109, 9), np.arange(-126, 127, 7), np.arange(-126, 127, 7)]
    counts, _ = np.histogramdd(pixels, bins=edges, weights=weights)
    peak = np.unravel_index(int(counts.argmax()), counts.shape)
    centre = np.array([(edges[i][p] + edges[i][p + 1]) / 2 for i, p in enumerate(peak)], dtype=np.float32)
    for _ in range(2):
        near = np.linalg.norm((pixels - centre) * np.array([0.6, 1, 1], dtype=np.float32), axis=1) < 12
        centre = np.median(pixels[near], axis=0).astype(np.float32)
    return centre, float(weights[near].sum() / weights.sum())


def _flat(lab: _Floats) -> _Mask:
    """Mặt phẳng, xa mọi cạnh: tường trơn, tấm bê tông. Lá cây, vân đá, nan gỗ, khung cửa đều rớt."""
    light = lab[..., 0]
    edge = cv2.magnitude(cv2.Sobel(light, cv2.CV_32F, 1, 0), cv2.Sobel(light, cv2.CV_32F, 0, 1))
    return np.asarray(cv2.erode((edge < 14).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)


def _wall(lab: _Floats, chroma: _Floats, hue: _Floats, body: _Mask, weight: _Floats) -> tuple[_Floats, WallKind] | None:
    """Màu và chất tường. Có mặt sáng (`WALL_LIT`) không phải gỗ từ 5 % thân nhà → tường sơn/bê tông; không thì mảng
    xám đá hay gặp nhất → đá.

    Bê tông và vữa trắng cùng màu dưới nắng, chỉ khác trong bóng: vữa sáng còn L trên `CONCRETE_SHADE` của trời, bê tông
    thì không.
    """
    area = float(weight[body].sum())
    # Mặt ngả lam là ngói xanh, kính hay trời phản chiếu: từng thành màu tường ở 3 trong 21 ảnh bìa lạ (anh09, 10, 16).
    plain = ((chroma < 24) | (hue > 74)) & (chroma < 50) & (lab[..., 2] > -2)
    lit = body & (lab[..., 0] > WALL_LIT) & plain
    if float(weight[lit].sum()) < 0.05 * area:
        stone = body & (chroma < 14) & (lab[..., 0] > 22) & (lab[..., 0] <= WALL_LIT)
        if float(weight[stone].sum()) < 0.05 * area:
            return None
        return _mode(lab[stone], weight[stone])[0], "stone"
    flat = body & _flat(lab) & (lab[..., 0] > 38)
    grey = flat & (chroma < 14) & (lab[..., 2] > -4)  # xám ngả lam là ngói, kính phản chiếu trời
    shade = grey & (lab[..., 0] < 66)
    dull = float(weight[shade].sum()) > 0.6 * float(weight[grey].sum()) and shade.sum() > 0.01 * body.sum()
    if dull and float(np.median(lab[shade][:, 0]) / np.percentile(lab[..., 0], 98)) < CONCRETE_SHADE:
        tone = flat & plain  # rỗng khi mặt nắng toàn vân và mặt khuất ngả lam
        return np.median(lab[tone if tone.any() else lit], axis=0).astype(np.float32), "concrete"
    # Nửa sáng của mặt tường: mặt khuất nắng của tường trắng xám xanh, không phải màu sơn.
    bright = lit & (lab[..., 0] >= np.median(lab[lit][:, 0]))
    return np.median(lab[bright], axis=0).astype(np.float32), "plaster"


def house_colours(photo: _Bgr) -> PhotoColours | None:
    """Màu tường, mái, gỗ của ngôi nhà trong ảnh phối cảnh `photo` (BGR); `None` khi không tách được khối nhà hay
    thân nhà lộ ra quá ít."""
    margin = max(2, round(0.012 * photo.shape[1]))  # khung viền đen quanh ảnh, không thì trời không dính mép
    inner = photo[margin:-margin, margin:-margin]
    if min(inner.shape[:2], default=0) < WIDTH // 8:
        return None
    size = (WIDTH, max(1, round(WIDTH * inner.shape[0] / inner.shape[1])))
    image = np.asarray(cv2.bilateralFilter(cv2.resize(inner, size, interpolation=cv2.INTER_AREA), 7, 25, 5), np.uint8)
    lab = _lab(image)
    chroma = np.hypot(lab[..., 1], lab[..., 2])
    hue = np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360
    green = (hue > 95) & (hue < 190) & (chroma > 6)
    house = _house(~_sky(image, lab) & ~green)
    if house is None:
        return None
    height, width = house.shape
    rows, columns = np.mgrid[:height, :width]
    weight = np.exp(-(((columns / width - 0.5) / 0.25) ** 2)).astype(np.float32)
    depth = rows - np.where(house.any(axis=0), house.argmax(axis=0), height)[None]
    top = int(np.flatnonzero(house.any(axis=1))[0])
    body = house & (rows > top + 0.12 * height)
    if body.mean() < MIN_BODY:
        return None
    wall = _wall(lab, chroma, hue, body, weight)
    if wall is None:
        return None
    eaves = house & (depth >= 3) & (depth < 0.11 * height)
    roof, share = _mode(lab[eaves], weight[eaves]) if eaves.any() else (None, 0.0)
    wood = body & (chroma > 20) & (hue > 45) & (hue < 74) & (lab[..., 0] > 25) & (lab[..., 0] < 65)
    return PhotoColours(
        wall=_hex(wall[0]),
        wall_kind=wall[1],
        roof=_hex(roof) if roof is not None and share >= 0.25 else None,
        wood=_hex(np.median(lab[wood & (lab[..., 0] >= np.median(lab[wood][:, 0]))], axis=0)) if wood.any() else None,
        wood_share=float(wood.sum() / max(1, body.sum())),
    )


def _page_photo(png: bytes) -> _Bgr | None:
    """Ảnh màu cắt từ ảnh trang `png` đã dựng của bộ hồ sơ; trang không có ảnh màu → `None`.

    PNG hỏng → `VisionError("FILE_CORRUPT")` như các bộ đọc ảnh khác của gói."""
    decoded = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if decoded is None:
        raise VisionError("FILE_CORRUPT")
    page = np.asarray(decoded, np.uint8)
    found = find_photo(page)
    if found is None:
        return None
    x, y, width, height = found
    return page[y : y + height, x : x + width]


def page_colours(png: bytes) -> PhotoColours | None:
    """Màu ngôi nhà trên trang `png`; trang không có ảnh, hay ảnh không đọc được màu nhà → `None`."""
    photo = _page_photo(png)
    return None if photo is None else house_colours(photo)


def photo_jpeg(png: bytes) -> bytes | None:
    """JPEG của đúng tấm ảnh mà `page_colours` đọc được màu trên trang `png`; không có → `None`."""
    photo = _page_photo(png)
    if photo is None or house_colours(photo) is None:
        return None
    return bytes(cv2.imencode(".jpg", photo)[1].tobytes())
