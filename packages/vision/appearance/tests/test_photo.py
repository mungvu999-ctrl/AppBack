"""Đọc màu nhà trên ảnh phối cảnh (MAU-01): tìm ảnh trên tờ, tách khối nhà, màu tường/mái/gỗ, khi nào không đoán."""

import cv2
import numpy as np
import pytest
from numpy.typing import NDArray

from packages.vision.appearance import find_photo, house_colours, page_colours, photo_jpeg
from packages.vision.appearance.tests.synthetic import CREAM, SKY, cover_page_png, house_photo
from packages.vision.preprocess import VisionError


def _near(colour: str | None, bgr: tuple[int, int, int], tolerance: int = 14) -> bool:
    """`#rrggbb` lệch mỗi kênh không quá `tolerance` so với màu BGR đã vẽ."""
    assert colour is not None
    rgb = [int(colour[i : i + 2], 16) for i in (1, 3, 5)]
    return all(abs(a - b) <= tolerance for a, b in zip(rgb, reversed(bgr), strict=True))


def test_page_colours_reads_the_cover_picture() -> None:
    """Tờ bìa có ảnh phối cảnh giữa chữ và khung tên → đúng màu tường kem, mái xám, gỗ nâu đã vẽ."""
    colours = page_colours(cover_page_png())
    assert colours is not None
    assert colours.wall_kind == "plaster"
    assert _near(colours.wall, (170, 201, 226))
    assert _near(colours.roof, (80, 70, 62))
    assert _near(colours.wood, (60, 100, 150))
    assert colours.wood_share > 0.06


def test_photo_jpeg_is_the_cover_picture() -> None:
    """JPEG đúng khung ảnh trên tờ bìa; tờ trắng, hay ảnh không đọc được màu nhà → `None`."""
    data = photo_jpeg(cover_page_png())
    assert data is not None
    picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert picture is not None
    assert np.allclose(picture.shape[:2], (736, 1300), atol=8)
    blank = np.full((2339, 3307, 3), 255, np.uint8)
    sky = np.full((736, 1300, 3), SKY, np.uint8)
    sky[::7] = (40, 160, 60)
    for page in (blank, sky):
        assert photo_jpeg(cv2.imencode(".png", page)[1].tobytes()) is None


def test_find_photo_box_and_whole_page() -> None:
    """Khung tìm được trùng chỗ đặt ảnh (sai số bước lấy thưa); tệp phối cảnh rời thì khung là cả ảnh."""
    page = cv2.imdecode(np.frombuffer(cover_page_png(), np.uint8), cv2.IMREAD_COLOR)
    found = find_photo(np.asarray(page, np.uint8))
    assert found is not None
    assert np.allclose(found, (900, 300, 1300, 736), atol=8)
    assert find_photo(house_photo()) == (0, 0, 1300, 736)


@pytest.mark.parametrize(
    ("page", "why"),
    [
        (np.full((2339, 3307, 3), 255, np.uint8), "tờ trắng"),
        (np.full((2339, 3307, 3), (90, 140, 200), np.uint8), "mảng tô phẳng"),
        (np.tile(np.linspace(0, 240, 3307).astype(np.uint8)[None, :, None], (2339, 1, 3)), "ảnh xám"),
    ],
)
def test_page_without_a_colour_picture(page: NDArray[np.uint8], why: str) -> None:
    """Trang không có ảnh màu → `None`, không đoán."""
    assert page_colours(cv2.imencode(".png", page)[1].tobytes()) is None, why


def test_page_colours_corrupt_png() -> None:
    """Bytes không phải ảnh → `VisionError` như các bộ đọc khác."""
    with pytest.raises(VisionError):
        page_colours(b"not a png")


def test_dark_stone_house() -> None:
    """Không có mặt tường sáng → tường là mảng xám tối hay gặp nhất, chất `stone`."""
    colours = house_colours(house_photo(wall=(72, 75, 84), roof=(110, 120, 130)))
    assert colours is not None
    assert colours.wall_kind == "stone"
    assert _near(colours.wall, (72, 75, 84))


def test_concrete_is_dull_in_the_shade() -> None:
    """Cùng mặt nắng kem, nửa khuất nắng xám tối là bê tông, xám sáng là vữa trắng."""
    dull = house_colours(house_photo(shade=(112, 118, 120)))
    bright = house_colours(house_photo(shade=(165, 168, 170)))
    assert dull is not None
    assert bright is not None
    assert (dull.wall_kind, bright.wall_kind) == ("concrete", "plaster")


@pytest.mark.parametrize("wall", [CREAM, (72, 75, 84)])
@pytest.mark.parametrize("ridge", [0.63, 0.67])
def test_low_house_shows_only_its_roof(wall: tuple[int, int, int], ridge: float) -> None:
    """Nhà nằm thấp, phần trên vùng đọc chỉ còn mái → `None`: từng ra màu mái (nóc 63 %) hay trắng tinh (67 %)."""
    photo = house_photo(wall=wall)[4:-4, 4:-4]
    drop = round(ridge * len(photo)) - 126
    low = np.full_like(photo, SKY)
    low[drop:] = photo[:-drop]
    assert house_colours(low) is None


def test_concrete_without_a_flat_warm_face() -> None:
    """Mặt nắng toàn vân, mặt khuất xám ngả lam → bê tông mang màu mặt nắng, không phải trắng."""
    photo = house_photo(shade=(118, 112, 110), roof=(20, 40, 160), wood=None)
    for x in range(760, 950, 16):
        photo[230:560, x : x + 8] = (120, 150, 178)
    colours = house_colours(photo)
    assert colours is not None
    assert colours.wall_kind == "concrete"
    assert _near(colours.wall, (145, 175, 202), 32)


def test_nothing_to_read() -> None:
    """Chỉ có trời, ảnh quá nhỏ, hay nhà không có mặt tường đọc được → `None`."""
    assert house_colours(np.full((736, 1300, 3), SKY, np.uint8)) is None
    assert house_colours(np.zeros((20, 30, 3), np.uint8)) is None
    assert house_colours(house_photo(wall=(20, 40, 160), roof=(20, 40, 160), wood=None)) is None


def test_house_without_wood() -> None:
    """Không có mảng gỗ → `wood` vắng, phần gỗ bằng 0."""
    colours = house_colours(house_photo(wood=None))
    assert colours is not None
    assert (colours.wood, colours.wood_share) == (None, 0.0)
