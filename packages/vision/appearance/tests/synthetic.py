"""Ảnh phối cảnh vẽ tay cho test của `packages.vision.appearance`: màu biết trước, không cần ảnh thật."""

from typing import Final

import cv2
import numpy as np
from numpy.typing import NDArray

SKY: Final = (235, 215, 190)
GRASS: Final = (60, 130, 80)
CREAM: Final = (170, 201, 226)
SLATE: Final = (80, 70, 62)
WOOD: Final = (60, 100, 150)
SIZE: Final = (736, 1300)


def house_photo(
    *,
    wall: tuple[int, int, int] = CREAM,
    roof: tuple[int, int, int] = SLATE,
    shade: tuple[int, int, int] | None = None,
    wood: tuple[int, int, int] | None = WOOD,
) -> NDArray[np.uint8]:
    """Ảnh BGR 1300 x 736 viền đen: trời, cỏ, nhà giữa ảnh có mái, tường, cửa gỗ và (nếu có) mảng tường khuất nắng."""
    image = np.empty((*SIZE, 3), np.uint8)
    image[:], image[520:] = SKY, GRASS
    image[230:560, 350:950] = wall
    if shade is not None:
        image[230:560, 350:760] = shade
    if wood is not None:
        image[330:480, 480:600] = wood
    cv2.fillPoly(image, [np.array([(300, 240), (450, 130), (850, 130), (1000, 240)])], roof)
    cv2.rectangle(image, (0, 0), (SIZE[1] - 1, SIZE[0] - 1), (0, 0, 0), 4)
    return image


def cover_page_png(photo: NDArray[np.uint8] | None = None) -> bytes:
    """Tờ bìa A3 trắng (PNG 3307 x 2339): ảnh phối cảnh ở trên, khung tên và vài dòng chữ ở dưới."""
    page = np.full((2339, 3307, 3), 255, np.uint8)
    picture = house_photo() if photo is None else photo
    height, width = picture.shape[:2]
    page[300 : 300 + height, 900 : 900 + width] = picture
    cv2.rectangle(page, (60, 60), (3240, 2280), (0, 0, 0), 5)
    cv2.putText(page, "BIET THU 2 TANG", (900, 1500), cv2.FONT_HERSHEY_SIMPLEX, 4, (0, 0, 0), 9)
    encoded: bytes = cv2.imencode(".png", page)[1].tobytes()
    return encoded
