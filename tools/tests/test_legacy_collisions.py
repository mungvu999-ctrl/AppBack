"""`tools.legacy_collisions` (NO-855): liệt kê va chạm, đọc DXF, chọn bảng — trên DXF tổng hợp, không dữ liệu thật."""

import importlib.util
import unicodedata
from functools import cache
from pathlib import Path

import pytest

from packages.domain.drawing_set.legacy_collisions import LEGACY_PREFERRED
from packages.domain.drawing_set.legacy_text import is_syllable
from tools import legacy_collisions as tool


@cache
def _keys() -> frozenset[str]:
    """Tập va chạm thật của bộ luật hiện tại; dựng một lần (~2 s) cho mọi test."""
    return tool.collisions(tool.syllables())


def _dxf(path: Path, texts: list[str], *, version: str = "AC1015") -> Path:
    """Một DXF tối thiểu: phần HEADER (phiên bản) rồi mỗi chuỗi là một TEXT (mã nhóm 1); trang mã theo phiên bản."""
    pairs = ["0", "SECTION", "9", "$ACADVER", "1", version, "0", "ENDSEC"]
    for text in texts:
        pairs += ["0", "TEXT", "1", text]
    codec = "utf-8" if version >= "AC1021" else "cp1252"
    path.write_bytes("\r\n".join([*pairs, "0", "EOF", ""]).encode(codec))
    return path


def test_syllables_cover_the_spelling_rules() -> None:
    """Bộ sinh âm tiết khớp `is_syllable`: có từ thường, từ có dấu, vần ba nguyên âm; không có chuỗi sai luật."""
    found = tool.syllables()
    assert {"tốt", "người", "khuya", "nghiêng", "hoá", "a"} <= found
    assert not {"tèt", "ka", "ngi"} & found
    assert all(is_syllable(word) for word in found)


def test_collisions_are_valid_both_ways() -> None:
    """`cã` (= có TCVN3), `soá` (= số VNI), `sôn` (= sơn VNI) va chạm; chữ ASCII, giải ra chính nó hay chỉ khác
    hoa/thường, `y`/`i` (`Lý` → `LÝ`, `QUÝ` → `QUÍ`) thì không."""
    keys = _keys()
    assert {"cã", "soá", "sôn", "toái", "dùng"} <= keys
    assert "co" not in keys
    assert "ư" not in keys
    assert not {"lý", "quý"} & keys


def test_committed_table_holds_only_collisions() -> None:
    """Bảng đã commit chỉ chứa va chạm của bộ luật hiện tại (chữ thường NFC): đổi luật âm tiết thì phải sinh lại."""
    table = LEGACY_PREFERRED
    assert table
    assert table <= _keys()
    assert all(word == unicodedata.normalize("NFC", word.lower()) for word in table)


def test_dxf_texts_reads_both_codepages(tmp_path: Path) -> None:
    """DXF cũ (cp1252, thoát `\\U+`) và DXF 2007+ (UTF-8); bỏ mã định dạng MTEXT, bỏ chuỗi chỉ ASCII."""
    old = _dxf(tmp_path / "old.dxf", ["C\xe3 \\U+0111\xe2y", "{\\fVNI-Times|b0;SO\xc1}\\P", "ASCII"])
    new = _dxf(tmp_path / "new.dxf", ["tường"], version="AC1027")
    assert tool.dxf_texts(old) == ["Cã đây", "  SOÁ  "]
    assert tool.dxf_texts(new) == ["tường"]


def test_count_labels_each_string_by_the_file_vote(tmp_path: Path) -> None:
    """Tệp TCVN3 đa số: `cã` trong đó cần giải mã (= có); `hoà` (va chạm VNI) giải TCVN3 ra chính nó nên không
    tính; tệp Unicode: `cã` giữ nguyên. Tổng từ tách theo nhãn."""
    legacy = _dxf(tmp_path / "a.dxf", ["c\xf1a nh\xb5", "ph\xdfng ng\xf1", "c\xe3", "c\xf1a ho\xe0"])
    unicode = _dxf(tmp_path / "b.dxf", ["có cã", "tường"], version="AC1027")
    counts = tool.count([legacy, unicode], _keys())
    assert counts.legacy["cã"] == 1
    assert counts.unicode["cã"] == 1
    assert counts.legacy["hoà"] == 0
    assert (counts.legacy_words, counts.unicode_words) == (7, 3)


@pytest.mark.parametrize(
    ("legacy_hits", "unicode_hits", "expected"),
    [(5, 0, True), (5, 3, True), (1, 0, False), (5, 50, False), (0, 0, False)],
    ids=["legacy_only", "rarer_in_unicode", "below_min_hits", "unicode_more_often", "unseen"],
)
def test_preferred_by_likelihood_ratio(legacy_hits: int, unicode_hits: int, expected: bool) -> None:
    """Vào bảng khi đủ `MIN_LEGACY_HITS` và tỉ lệ ở chữ mã cũ lớn hơn tỉ lệ (làm trơn) ở chữ Unicode."""
    counts = tool.Counts(legacy_words=1000, unicode_words=1000)
    counts.legacy["cã"], counts.unicode["cã"] = legacy_hits, unicode_hits
    assert ("cã" in tool.preferred(counts)) is expected


def test_errors_split_leaks_and_false_alarms() -> None:
    """Lọt = va chạm trong chữ mã cũ ngoài bảng; báo nhầm = va chạm trong chữ Unicode trong bảng."""
    counts = tool.Counts()
    counts.legacy.update({"cã": 3, "toái": 2})
    counts.unicode.update({"cã": 1, "mã": 4})
    assert tool.errors(frozenset({"cã"}), counts) == (2, 5, 1, 5)


def test_main_writes_an_importable_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Đường chính: nguồn + bộ giữ riêng → tệp bảng nhập được, in số lọt/báo nhầm."""
    source = tmp_path / "src"
    source.mkdir()
    _dxf(source / "a.dxf", ["c\xf1a nh\xb5", "c\xe3", "c\xe3 ph\xdfng"])
    _dxf(source / "u.dxf", ["tường cửa đường xưởng bếp ngủ mới được người nước"], version="AC1027")
    held = tmp_path / "held"
    held.mkdir()
    _dxf(held / "b.dxf", ["có cã"], version="AC1027")
    out = tmp_path / "table.py"

    assert tool.main(["--out", str(out), str(source), "--eval", str(held)]) == 0

    spec = importlib.util.spec_from_file_location("table", out)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    table = module.LEGACY_PREFERRED
    assert table == frozenset({"cã"})
    assert "/src" in out.read_text(encoding="utf-8")
    report = capsys.readouterr().out
    assert "nguồn: lọt 0/2, báo nhầm 0/0" in report
    assert "giữ riêng: lọt 0/0, báo nhầm 1/2" in report
