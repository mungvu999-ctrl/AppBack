"""Vẻ ngoài đọc từ chữ OCR và ghép với màu ảnh (MAU-01). Chữ mẫu là dòng OCR thật, còn nguyên lỗi đọc."""

from typing import Any

import pytest

from packages.domain.drawing_set.appearance import house_look, text_look

PHOTO: dict[str, Any] = {
    "wall": "#e2c9ac",
    "wall_kind": "plaster",
    "roof": "#6b6a6f",
    "wood": "#966841",
    "wood_share": 0.23,
}
LEGEND = (
    "OP DA CHAN TRONG",
    "ỐP ĐÁ CHÂN TƯỜNG",
    "SÀN GỖ / ỐP GỖ",
    "CIRA SO I VACH KINH CO DINH",
    "TUONG CHAN MAI / LAN CAN",
)


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (LEGEND, {}),
        (("MAI NGOI XAM TEN 25",), {"roofColor": "#45474a"}),
        (("MÁI NGÓI ĐẤT NUNG ĐỎ", "MAI NGOI D6 30"), {"roofColor": "#a85a3c"}),
        (("MAI NANG TON SEAM NAU XAM 3",), {"roofColor": "#6b5d52"}),
        (("TƯỜNG SƠN GIẢ ĐÁ KEM",), {"wallColor": "#eadfc8"}),
        (("OP DA XE XAM DEN TANG 1",), {"baseMaterial": "stone", "baseColor": "#45474a"}),
        (("TANG 1 OP DA CHE NUI LUA",), {"baseMaterial": "stone", "baseColor": "#55514d"}),
        (("OP BE TONG GIA XAM TANG 1",), {"baseMaterial": "concrete", "baseColor": "#7b7d80"}),
        (("COT OP BE TONG GIA XAM", "COT HIEN OP DA"), {}),
        (("CHOP GO NAU SAM", "CHOP GO 2 TANG"), {"woodColor": "#5a3a26", "shutters": True}),
        (("VACH LAM GO",), {}),
        (("LAM GO DUNG", "OP GO + LAM GO DUNG TANG 2"), {"woodSlats": True}),
        (("CUA NHOM KINH KHUNG DEN", "PERGOLA KHUNG THEP DEN", "CUA GO KINH"), {"frame": "dark"}),
        (("CUA 4 CANH GO PANO KINH",), {"frame": "wood"}),
        (("BAN CONG KINH", "LAN CAN KINH H = 1100", "LAN CAN SAT"), {"railing": "glass"}),
        (("LAN CAN CON TIEN",), {"railing": "baluster"}),
        (("BIET THU BALI 2 TANG",), {"style": "go-am"}),
        (("BIET THU HIEN DAL 2 TANG",), {"style": "hien-dai-sang"}),
        (("AP MAI MANSARD", "MAI BANG"), {"style": "sang-trong-toi"}),
        (("HIÊN VÒM 4 NHỊP",), {"style": "dong-duong"}),
    ],
)
def test_text_look(lines: tuple[str, ...], expected: dict[str, Any]) -> None:
    """Mỗi cách ghi vật liệu → đúng một nhóm khoá; ghi chú chuẩn có ở mọi bộ và chi tiết ghi một lần không ra gì."""
    assert text_look((*lines, "", *LEGEND)) == expected


def test_house_look_prefers_the_picture_for_colour() -> None:
    """Màu tường và mái của ảnh thắng tên màu; loại (chớp, ốp đá) lấy từ chữ; gỗ theo tên màu nếu hồ sơ ghi."""
    texts = ["MAI NGOI XAM DEN", "TUONG SON TRANG NGA", "OP DA XE XAM DEN TANG 1", "CHOP GO NAU SAM", "CHOP GO"]
    assert house_look(texts, PHOTO) == {
        "roofColor": "#6b6a6f",
        "wallColor": "#e2c9ac",
        "wallMaterial": "plaster",
        "woodColor": "#5a3a26",
        "baseMaterial": "stone",
        "baseColor": "#45474a",
        "shutters": True,
        "source": "both",
    }


def test_house_look_drops_what_the_picture_cannot_tell() -> None:
    """Mái bằng: "màu mái" của ảnh là trần gỗ chìa ra → bỏ. Gỗ quá ít → bỏ. Nhà đá thì khỏi ốp đá chân."""
    flat = house_look(["MAI BANG BTCT"], PHOTO | {"wood_share": 0.02})
    assert flat == {"style": "hien-dai-sang", "wallColor": "#e2c9ac", "wallMaterial": "plaster", "source": "both"}
    stone = house_look(["TANG 1 OP DA CHE", "MAI NGOI NAU TRO"], PHOTO | {"wall_kind": "stone", "roof": None})
    assert stone is not None
    assert "baseMaterial" not in stone
    assert stone["roofColor"] == "#6a5a54"


def test_house_look_single_source() -> None:
    """Chỉ ảnh (không OCR) → tin cả màu mái; chỉ chữ → `text`; không có gì → `None`."""
    only_photo = house_look([], PHOTO | {"wood": None})
    assert only_photo is not None
    assert (only_photo["source"], only_photo["roofColor"]) == ("image", "#6b6a6f")
    assert "woodColor" not in only_photo
    assert house_look(["LAN CAN KINH"], None) == {"railing": "glass", "source": "text"}
    assert house_look(list(LEGEND), None) is None
