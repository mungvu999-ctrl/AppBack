"""Nhãn phòng: bảng ca, `room_label_key` so với `roomNameKey` của FE, tên và đặt tên phòng."""

import unicodedata
from typing import get_args

import pytest

from packages.domain.spatial import Room
from packages.vision.dimensions import ROOM_USAGE_NAMES, RoomLabel, match_room_label, name_rooms, room_label_key
from packages.vision.dimensions.rooms import _KEYS, _USAGE_BY_SQUASHED_KEY

# `src/domain/rules/registry.ts:418-427`.
FE_NAMES = {
    "livingRoom": "phòng khách",
    "bedroom": "phòng ngủ",
    "kitchen": "bếp",
    "bathroom": "phòng tắm",
    "corridor": "hành lang",
    "stairwell": "buồng thang",
    "utility": "phòng kỹ thuật",
    "loggia": "lô gia",
    "other": "phòng chưa rõ tên",
}
# Dựng tay từ `roomNameKey` (roomLabelReviewGateway.ts:1007-1016): trim, thường, bỏ số cuối, NFD bỏ dấu, `đ` → `d`.
FE_KEYS = {
    "phòng khách": "phong khach",
    "phòng ngủ": "phong ngu",
    "bếp": "bep",
    "phòng tắm": "phong tam",
    "hành lang": "hanh lang",
    "buồng thang": "buong thang",
    "phòng kỹ thuật": "phong ky thuat",
    "lô gia": "lo gia",
    "phòng khác": "phong khac",
    "phòng chưa rõ tên": "phong chua ro ten",
}


def test_usage_names_equal_registry() -> None:
    """Chín tên bằng `ROOM_USAGE_LABELS` của FE và khoá bằng tập giá trị `Room.usage`."""
    assert dict(ROOM_USAGE_NAMES) == FE_NAMES
    assert set(ROOM_USAGE_NAMES) == set(get_args(Room.model_fields["usage"].annotation))


def test_dictionary_keys_do_not_collide_when_squashed() -> None:
    """Bỏ khoảng trắng không làm hai khoá khác công năng trùng nhau."""
    assert len(_USAGE_BY_SQUASHED_KEY) == sum(len(keys) for keys in _KEYS.values())


@pytest.mark.parametrize(("name", "key"), FE_KEYS.items())
def test_room_label_key_matches_fe(name: str, key: str) -> None:
    """Cùng khoá như `roomNameKey` trên tên FE, bản viết hoa, bản có số, bản NFD."""
    assert room_label_key(name) == key
    assert room_label_key(name.upper()) == key
    assert room_label_key(f"{name.upper()} 12") == key
    assert room_label_key(unicodedata.normalize("NFD", name)) == key


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("P.KHACH", "p khach"),
        ("  PHONG-NGU:1 ", "phong ngu 1"),
        ("Đ/A", "d a"),
        ("", ""),
        ("12", "12"),
        ("PHONG NGU 3 ", "phong ngu"),
    ],
)
def test_room_label_key_separators(text: str, key: str) -> None:
    """`[._:/-]` thành khoảng trắng, gom khoảng trắng, số đứng một mình không phải số thứ tự."""
    assert room_label_key(text) == key


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("PHONG NGU 1", RoomLabel("bedroom", "phòng ngủ 1")),
        ("P.KHACH", RoomLabel("livingRoom", "phòng khách")),
        ("WC", RoomLabel("bathroom", "WC")),
        ("BẾP", RoomLabel("kitchen", "bếp")),
        ("Phòng ngủ", RoomLabel("bedroom", "phòng ngủ")),
        (unicodedata.normalize("NFD", "Phòng ngủ"), RoomLabel("bedroom", "phòng ngủ")),
        ("PHONGNGU", RoomLabel("bedroom", "phòng ngủ")),
        ("HANH LANG", RoomLabel("corridor", "hành lang")),
        ("CAU THANG 02", RoomLabel("stairwell", "buồng thang 02")),
        ("PHONG KY THUAT", RoomLabel("utility", "phòng kỹ thuật")),
        ("SAN VUON", None),
        ("NGON", None),
        ("", None),
        ("   ", None),
        ("3", None),
        ("PHONG KHAC", None),
    ],
)
def test_match_room_label_table(text: str, expected: RoomLabel | None) -> None:
    """Khớp nguyên khoá hoặc khoá bỏ khoảng trắng; không khớp chuỗi con; tên lấy từ bảng, không chép chữ OCR."""
    assert match_room_label(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Chữ OCR thật của bench căn hộ (F:/runs/bench-can-ho/ocr, 27/10/2026).
        ("PHONG NCU", RoomLabel("bedroom", "phòng ngủ")),
        ("FHONG NOU", RoomLabel("bedroom", "phòng ngủ")),
        ("PHONG NO MRSFER", RoomLabel("bedroom", "phòng ngủ")),
        ("PHONG NGU MASTER", RoomLabel("bedroom", "phòng ngủ master")),
        ("PHONG CON GA", RoomLabel("bedroom", "phòng ngủ con gái")),
        ("P.Ngi 1", RoomLabel("bedroom", "phòng ngủ 1")),
        ("NGU01", RoomLabel("bedroom", "phòng ngủ 01")),
        ("Phong ngu 1 + WC", RoomLabel("bedroom", "phòng ngủ 1 + WC")),
        ("FHONG KHICH", RoomLabel("livingRoom", "phòng khách")),
        ("PHONG KHACH, BEP & AN", RoomLabel("livingRoom", "phòng khách + bếp + ăn")),
        ("KHACH BEP", RoomLabel("livingRoom", "phòng khách")),
        ("Phong bep + an", RoomLabel("kitchen", "bếp + ăn")),
        ("WC02", RoomLabel("bathroom", "WC 02")),
        ("Phong ve sinh", RoomLabel("bathroom", "phòng vệ sinh")),
        ("TEN SANH", RoomLabel("corridor", "tiền sảnh")),
        ("TIEN SAN", RoomLabel("corridor", "tiền sảnh")),
        ("LOGOA", RoomLabel("loggia", "lô gia")),
        ("Logis 2", RoomLabel("loggia", "lô gia 2")),
        ("BAN CONG", RoomLabel("loggia", "lô gia")),
        ("Son Phoi", RoomLabel("loggia", "sân phơi")),
        ("SAN PHOI", RoomLabel("loggia", "sân phơi")),
        ("Giat phoi 2", RoomLabel("loggia", "giặt + phơi 2")),
        ("HONG THAY BO", RoomLabel("utility", "phòng thay đồ")),
        # Không phải nhãn phòng: đồ đạc, khung tên, chú thích diện tích.
        ("Tu lanh", None),
        ("Ban an 1. 4m", None),
        ("HO SO THIET KE THI CONG", None),
        ("Dion tich tim tuong", None),
        ("TEN DU AN- PROJECT NAME", None),
        ("Dien tich phu + KT", None),
        ("Dibn tich thong thuy", None),
        ("TeHSINH", None),
        ("Mat bang can ho tang 4-20", None),
    ],
)
def test_match_room_label_ocr_misreads(text: str, expected: RoomLabel | None) -> None:
    """Chữ không dấu, sai 1-2 ký tự, nhãn ghép, số dính chữ vẫn ra công năng; chữ thường gặp khác không thành phòng."""
    assert match_room_label(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Chữ OCR thật của tám bộ bản vẽ nhà ở (F:/App/AppBack/changes/KIEM-8-CAN, 15/12/2026).
        ("PHONG THO", RoomLabel("other", "phòng thờ")),
        ("PHONG THO'", RoomLabel("other", "phòng thờ")),
        ("P. THU' GIAN", RoomLabel("other", "phòng thư giãn")),
        ("P. CHOI / GYM", RoomLabel("other", "phòng chơi / gym")),
        ("THU VIEN", RoomLabel("other", "thư viện")),
        ("P. LAM VIEC 2", RoomLabel("other", "phòng làm việc 2")),
        ("SANH NOI", RoomLabel("corridor", "sảnh nối")),
        ("GIAT - KHO", RoomLabel("utility", "giặt + kho")),
        ("P. GIAT", RoomLabel("utility", "phòng giặt")),
        ("SINH HOAT GIA DINH", RoomLabel("livingRoom", "sinh hoạt gia đình")),
        ("SINH HO CHUNG", RoomLabel("livingRoom", "sinh hoạt chung")),
        ("P. GIUP VIEC", RoomLabel("bedroom", "phòng giúp việc")),
        ("XAY THO", None),
        ("TAP", None),
        ("MAY GIAT", None),
        ("CHO MAY GIAT", None),
        ("GIẬT CẤP", None),
        ("TRẦN GIẬT CẤP 50", None),
        ("SÂN GIẬT CẤP", None),
        ("SÂN GIẶT PHƠI", RoomLabel("loggia", "sân phơi")),
        ("SÂN THƯỢNG", RoomLabel("loggia", "sân thượng")),
        ("SAN THUONG 2", RoomLabel("loggia", "sân thượng 2")),
        ("SANTHUONG", RoomLabel("loggia", "sân thượng")),
        ("SAN THUrONG", RoomLabel("loggia", "sân thượng")),
        ("SAN THU'O'NG", RoomLabel("loggia", "sân thượng")),
        ("san thupong", RoomLabel("loggia", "sân thượng")),
        ("san thugng sanh xe", RoomLabel("loggia", "sân thượng")),
        ("SÀN THÔNG TẦNG", None),
        ("SAN THE THAO", None),
        (unicodedata.normalize("NFD", "Sân thượng sảnh xe"), RoomLabel("loggia", "sân thượng")),
        ("SÂN THƯỢNG GIẶT PHƠI", RoomLabel("loggia", "sân thượng")),
        ("SÀN THƯƠNG MẠI", None),
        ("RA SÂN THƯỢNG", None),
        ("MẶT BẰNG SÂN THƯỢNG", None),
        ("MẶT BẰNG TUM & SÂN THƯỢNG", None),
        ("SÂN GIẶT", RoomLabel("loggia", "sân phơi")),
        ("GIẶT, PHƠI", RoomLabel("loggia", "giặt + phơi")),
        (unicodedata.normalize("NFD", "GIẶT + PHƠI"), RoomLabel("loggia", "giặt + phơi")),
        ("GIAT PHO", RoomLabel("loggia", "giặt + phơi")),
        ("SANH PHƠI", RoomLabel("loggia", "sân phơi")),
        ("HANGSAT", None),
        ("P. ĐA NĂNG", RoomLabel("other", "phòng đa năng")),
        ("ĐÀ NẴNG, VIỆT NAM", None),
        ("GOC DOC", RoomLabel("other", "góc đọc")),
        ("P. DOC SACH", RoomLabel("other", "phòng đọc sách")),
        ("DOC 3% RA SAN", None),
        ("P. GIAl TRi GIA DiNH", RoomLabel("other", "phòng giải trí gia đình")),
        ("P. SINH HOaT - TrA", RoomLabel("livingRoom", "phòng sinh hoạt - trà")),
        ("SANH - P. KHACH", RoomLabel("livingRoom", "sảnh - phòng khách")),
        ("SANH SAU - KHO", RoomLabel("corridor", "sảnh sau + kho")),
        ("KHO - PANTRY", RoomLabel("utility", "kho pantry")),
        ("WQ RIENG", RoomLabel("bathroom", "WC riêng")),
        ("Cauthang2bac6=2h1chstgy", None),
        ("'", None),
    ],
)
def test_match_room_label_house_rooms(text: str, expected: RoomLabel | None) -> None:
    """Phòng nhà ở ngoài chín công năng giữ tên thật; chữ đúng ("sanh", "giat") thắng cụm sai 2 của lô gia; ghi chú
    giật cấp, máy giặt không thành phòng; chỗ giặt phơi ngoài trời là lô gia, sân thượng là lô gia giữ tên mình."""
    assert match_room_label(text) == expected


def test_every_dictionary_key_matches_its_usage() -> None:
    """Mọi khoá trong từ điển khớp về đúng công năng (tên: `test_real_room_names`)."""
    for usage, keys in _KEYS.items():
        for key in keys:
            label = match_room_label(key)
            assert label is not None
            assert label.usage == usage


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Chữ OCR thật của 12 bộ bản vẽ nhà ở (PHONG-01, 23/12/2026).
        ("PHONG AN", RoomLabel("kitchen", "phòng ăn")),
        ("BEP + AN", RoomLabel("kitchen", "bếp + ăn")),
        ("BEP PHU + GlAT", RoomLabel("kitchen", "bếp phụ + giặt")),
        ("SINH HOAT CHUNG", RoomLabel("livingRoom", "sinh hoạt chung")),
        ("P. SINH HOAT", RoomLabel("livingRoom", "phòng sinh hoạt")),
        ("PHoNG KHACH + SANH", RoomLabel("livingRoom", "phòng khách + sảnh")),
        ("P. NGU ONG BA", RoomLabel("bedroom", "phòng ngủ ông bà")),
        ("NGU KHACH", RoomLabel("bedroom", "phòng ngủ khách")),
        ("P. GIURVIEC", RoomLabel("bedroom", "phòng giúp việc")),
        ("WC CHUNG", RoomLabel("bathroom", "WC chung")),
        ("WC ONG BAO", RoomLabel("bathroom", "WC ông bà")),
        ("WC GV", RoomLabel("bathroom", "WC giúp việc")),
        ("WCKHACH", RoomLabel("bathroom", "WC khách")),
        ("WGRIENG", RoomLabel("bathroom", "WC riêng")),
        ("WD", RoomLabel("bathroom", "WC")),
        ("VVC 2", RoomLabel("bathroom", "WC 2")),
        ("VWC", RoomLabel("bathroom", "WC")),
        ("HEP", RoomLabel("kitchen", "bếp")),
        ("F: LAM VIEC", RoomLabel("other", "phòng làm việc")),
        ("O THONG TANG", RoomLabel("other", "thông tầng")),
        ("WC P.N 3", RoomLabel("bathroom", "WC phòng ngủ 3")),
        ("WC P2", RoomLabel("bathroom", "WC phòng ngủ 2")),
        ("WC P.LV", RoomLabel("bathroom", "WC phòng làm việc")),
        ("SANH", RoomLabel("corridor", "sảnh")),
        ("SANH PHU", RoomLabel("corridor", "sảnh phụ")),
        ("SANH - SINH HOAT", RoomLabel("corridor", "sảnh - sinh hoạt")),
        ("THAY DO", RoomLabel("utility", "phòng thay đồ")),
        ("KHO DO THO", RoomLabel("utility", "kho đồ thờ")),
        ("KHO + HKT", RoomLabel("utility", "kho")),
        ("SAN PHO1", RoomLabel("loggia", "sân phơi")),
        ("SAN PHOI + KY THUAT", RoomLabel("loggia", "sân phơi + kỹ thuật")),
        ("NHA XE", RoomLabel("other", "nhà xe")),
        ("GARAGE", RoomLabel("other", "nhà xe")),
        ("KHU THO", RoomLabel("other", "khu thờ")),
        ("GIENG TROI", RoomLabel("other", "giếng trời")),
        ("P. CHOl / GYM", RoomLabel("other", "phòng chơi / gym")),
        ("KHO1", RoomLabel("utility", "kho 1")),
        # Đợt hai (PHONG-02).
        ("P.AN", RoomLabel("kitchen", "phòng ăn")),
        ("P. NGU / LAM VIEC", RoomLabel("bedroom", "phòng ngủ / làm việc")),
        ("SANH TUM", RoomLabel("corridor", "sảnh tum")),
        ("SANH - GIAT", RoomLabel("corridor", "sảnh + giặt")),
        ("SANH THANG - HANH LANG", RoomLabel("corridor", "sảnh thang - hành lang")),
        ("GIAN THO", RoomLabel("other", "gian thờ")),
        ("CUA HANG", RoomLabel("other", "cửa hàng")),
        ("THONG TANG", RoomLabel("other", "thông tầng")),
        ("THONGTANG", RoomLabel("other", "thông tầng")),
        ("THU VIEN - SINH HOAT", RoomLabel("other", "thư viện - sinh hoạt")),
        ("HANH LANG LO GIA", RoomLabel("loggia", "hành lang lô gia")),
        ("GIAT - PHOI", RoomLabel("loggia", "giặt + phơi")),
        ("SAN PHOI (CO MAI CHE)", RoomLabel("loggia", "sân phơi")),
        ("SAN THUONG VUON", RoomLabel("loggia", "sân thượng vườn")),
        ("SAN PERGOLA", RoomLabel("loggia", "sân pergola")),
        ("SÂN TRỜI", RoomLabel("loggia", "sân trời")),
        ("SAN TROI", RoomLabel("loggia", "sân trời")),
        ("VUON TREN MAI", RoomLabel("loggia", "vườn trên mái")),
        ("MA1 KINH", RoomLabel("loggia", "mái kính")),
        ("(xuong P. khach)", None),
        ("GIAN PHOI", None),
        ("PHONG NGU|2", RoomLabel("bedroom", "phòng ngủ 2")),
        # Tên "ban công" làm bước ráp mái bỏ phòng khỏi mái dốc nên giữ "lô gia".
        ("BAN CONG", RoomLabel("loggia", "lô gia")),
        # Đồ đạc, ghi chú có chữ của phòng.
        ("BAN THO", None),
        ("GHE TAM NANG", None),
        ("CHOT BAO VE", None),
        ("AN", None),
    ],
)
def test_real_room_names(text: str, expected: RoomLabel | None) -> None:
    """Phòng mang tên bản vẽ ghi ("PHÒNG ĂN" không thành "bếp"), công năng giữ nguyên."""
    assert match_room_label(text) == expected


def test_name_rooms_example() -> None:
    """`None` thành `phòng chưa rõ tên`, `phòng chưa rõ tên 2`…; tên trùng thêm số nhỏ nhất chưa dùng, giữ thứ tự."""
    bedroom = RoomLabel("bedroom", "phòng ngủ")
    assert name_rooms([bedroom, None, bedroom, None, None]) == (
        bedroom,
        RoomLabel("other", "phòng chưa rõ tên"),
        RoomLabel("bedroom", "phòng ngủ 2"),
        RoomLabel("other", "phòng chưa rõ tên 2"),
        RoomLabel("other", "phòng chưa rõ tên 3"),
    )


def test_generated_other_names_are_not_read_back_as_labels() -> None:
    """Tên sinh `phòng chưa rõ tên 2` (và tên cũ `phòng khác 2`, gần "phong khach") không đọc lại thành nhãn phòng."""
    assert match_room_label("phòng khác") is None
    assert match_room_label("phòng khác 2") is None
    assert match_room_label("phòng chưa rõ tên") is None
    assert match_room_label("phòng chưa rõ tên 2") is None


def test_name_rooms_skips_used_numbers_and_handles_empty() -> None:
    """Số ` n` bỏ qua tên đã có; rỗng → rỗng; nhãn đầu `None` → `phòng chưa rõ tên`."""
    one, two = RoomLabel("bedroom", "phòng ngủ 2"), RoomLabel("bedroom", "phòng ngủ")
    assert [label.name for label in name_rooms([two, one, two])] == ["phòng ngủ", "phòng ngủ 2", "phòng ngủ 3"]
    assert name_rooms([]) == ()
    assert name_rooms([None]) == (RoomLabel("other", "phòng chưa rõ tên"),)


def test_name_rooms_generated_name_can_collide_with_a_label() -> None:
    """`phòng chưa rõ tên` sinh ra mà đã có nhãn cùng tên → vẫn không trùng."""
    label = RoomLabel("other", "phòng chưa rõ tên")
    assert [x.name for x in name_rooms([label, None])] == ["phòng chưa rõ tên", "phòng chưa rõ tên 2"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("KITCHEN", RoomLabel("kitchen", "bếp")),
        ("Bedroom", RoomLabel("bedroom", "phòng ngủ")),
        ("MASTER BEDROOM", RoomLabel("bedroom", "phòng ngủ master")),
        ("STORE", RoomLabel("utility", "kho")),
        ("LIVING ROOM", RoomLabel("livingRoom", "phòng khách")),
        ("DINING", RoomLabel("kitchen", "phòng ăn")),
        ("BALCONY 2", RoomLabel("loggia", "lô gia 2")),
        ("LOGGU", RoomLabel("loggia", "lô gia")),
        ("PHÒNG CON GÁI", RoomLabel("bedroom", "phòng ngủ con gái")),
        ("APARTMENT PLAN 2BEDROOMS-61M2", None),
        ("FLOOR PLAN", None),
        ("KITCHENETTE", None),
        ("DIỆN TÍCH SÀN 61 m²", None),
    ],
)
def test_match_room_label_english_and_titles(text: str, expected: RoomLabel | None) -> None:
    """B6: tên tiếng Anh khớp nguyên từ; dòng tiêu đề (plan, apartment, m2, > 4 từ) không là tên phòng."""
    assert match_room_label(text) == expected
