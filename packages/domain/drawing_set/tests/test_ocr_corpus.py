"""Bộ kiểm chữ OCR thật (K-30c): `solve_house` trên `text.json` của pipeline f14, không phải chữ DXF.

Mỗi tệp `data/ocr/<bộ>.json` là một bộ DM- (bộ kiểm thứ ba): mặt bằng theo thứ tự sàn, mặt cắt, chữ OCR từng hình
([chữ, x0, y0, x1, y1, độ tin]) và đáp án rút gọn. Chữ đọc bằng đúng đường của pipeline (`prepare_page` đường iii +
`apps.ml.text.tasks.read_page`, model ghim `rapidocrRec`), trùng từng byte với `text.json` của lượt thật (DN-602).
Ở đây vài bộ nhỏ làm hồi quy: đổi bộ OCR, phông, bước nắn trang mà tụt thì test đỏ.

Bộ đầy đủ (20 bộ) **không vào repo** (NO-459, chủ dự án quyết 05/12/2026: repo công khai, chữ OCR của bản vẽ bên
thứ ba). Đặt `OCR_CORPUS_DIR` trỏ vào thư mục các tệp cùng khuôn (`export.py <ra> <bộ>…` của
`F:/runs/dwglab/muc3/ocr_corpus`) thì mọi bộ ở đó cũng qua kiểm lỗi im lặng, cộng tiêu chí K-30c trên cả bộ kiểm. Vắng
biến (CI) → các ca đó thành tham số rỗng: pytest bỏ với lý do "empty parameter set", ca trong repo vẫn chạy đủ.
"""

import json
import os
from functools import cache
from pathlib import Path
from typing import Any, Final

import pytest

from packages.domain.drawing_set import HouseProposal, HouseView, SectionView, solve_house

_DATA: Final = Path(__file__).parent / "data" / "ocr"
_SETS: Final = tuple(sorted(_DATA.glob("*.json")))
_EXTERNAL_ENV: Final = "OCR_CORPUS_DIR"
_MIN_EXTERNAL_SETS: Final = 8  # tiêu chí plan K-30c: >= 8 bộ / >= 40 mặt bằng
_MIN_EXTERNAL_PLANS: Final = 40
_HIGH: Final = 0.9  # nhóm "Nhận tất cả" (muc-3-ke-hoach-trien-khai §7: sai trong nhóm >= 0,9 <= 5 %)
_TOL_MM: Final = 50  # lệch cốt/chiều cao tối đa coi là đúng (cùng bộ chấm `score_all.py` của nghiên cứu)
_MIN_STOREY_RATE: Final = 0.9  # tiêu chí K-30c: số tầng đúng >= 90 % trên mặt bằng có đáp án


class _Text:
    """Một dòng chữ OCR theo `OcrText`."""

    def __init__(self, row: list[Any]) -> None:
        self.text, self.box, self.confidence = row[0], (row[1], row[2], row[3], row[4]), row[5]


def _views(rows: list[dict[str, Any]]) -> list[tuple[str, tuple[_Text, ...], tuple[int, int]]]:
    """(mã, chữ, khổ) của các hình theo thứ tự trong tệp."""
    return [(r["id"], tuple(_Text(t) for t in r["texts"]), (r["size"][0], r["size"][1])) for r in rows]


def _external_sets() -> tuple[Path, ...]:
    """Mọi tệp `.json` ở `OCR_CORPUS_DIR`, kể cả bộ trùng tên trong repo (`_EXTERNAL_ONLY` bỏ chúng); vắng biến → rỗng.

    Biến đặt mà thư mục không có tệp `.json` nào → `RuntimeError` lúc thu thập test: trỏ sai đường
    phải đỏ, không được im lặng thành "không có gì để kiểm".
    """
    root = os.environ.get(_EXTERNAL_ENV)
    if not root:
        return ()
    found = tuple(sorted(Path(root).glob("*.json")))
    if not found:
        raise RuntimeError(f"{_EXTERNAL_ENV}={root!r} không có tệp .json nào của bộ kiểm OCR")
    return found


_EXTERNAL: Final = _external_sets()
_EXTERNAL_ONLY: Final = tuple(p for p in _EXTERNAL if p.name not in {q.name for q in _SETS})


def test_external_sets_reads_the_env_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Vắng biến → rỗng; có `.json` → đúng các tệp đó theo thứ tự tên; không có `.json` → `RuntimeError`."""
    monkeypatch.delenv(_EXTERNAL_ENV, raising=False)
    assert _external_sets() == ()
    monkeypatch.setenv(_EXTERNAL_ENV, str(tmp_path))
    with pytest.raises(RuntimeError, match=_EXTERNAL_ENV):
        _external_sets()
    for name in ("DM-2.json", "DM-1.json", "note.txt"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert _external_sets() == (tmp_path / "DM-1.json", tmp_path / "DM-2.json")


@cache
def _solved(path: Path) -> tuple[dict[str, Any], HouseProposal]:
    """(đáp án, đề xuất) của một bộ; giải một lần cho mọi test."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    plans = [HouseView(vid, texts, size, i) for i, (vid, texts, size) in enumerate(_views(doc["plans"]))]
    sections = [SectionView(texts, size) for _, texts, size in _views(doc["sections"])]
    return doc["truth"], solve_house(plans, order_known=True, sections=sections)


def test_corpus_present() -> None:
    """Bộ kiểm có dữ liệu (glob rỗng thì các test tham số hoá dưới đây không chạy gì)."""
    assert len(_SETS) >= 3


@pytest.mark.parametrize("path", _SETS + _EXTERNAL_ONLY, ids=lambda p: p.stem)
def test_no_silent_error_in_high_band(path: Path) -> None:
    """Không số tầng, cốt hay chiều cao nào ở >= 0,9 mà sai (lỗi im lặng: người dùng bấm "Nhận tất cả")."""
    truth, got = _solved(path)
    floors = {f.floor_id: f for f in got.floors}
    for vid, number in truth["storeys"].items():
        f = floors[vid]
        assert not (f.storey_confidence >= _HIGH and f.storey_no != number), (vid, f.storey_no, number)
    for vid, mm in truth["levels_mm"].items():
        f = floors[vid]
        if f.elevation_mm is not None and (f.elevation_confidence or 0) >= _HIGH:
            assert abs(f.elevation_mm - mm) <= _TOL_MM, (vid, f.elevation_mm, mm)
    by_no = {f.storey_no: f for f in got.floors if f.kind == "plan" and f.storey_no is not None}
    for low, mm in truth["heights_mm"].items():
        plan = by_no.get(int(low))
        if plan is not None and plan.height_mm is not None and (plan.height_confidence or 0) >= _HIGH:
            assert abs(plan.height_mm - mm) <= _TOL_MM, (low, plan.height_mm, mm)


def _storeys_right(paths: tuple[Path, ...]) -> tuple[int, int]:
    """(số mặt bằng đúng số tầng, số mặt bằng có đáp án) trên các bộ."""
    right = total = 0
    for path in paths:
        truth, got = _solved(path)
        floors = {f.floor_id: f for f in got.floors}
        total += len(truth["storeys"])
        right += sum(floors[vid].storey_no == n for vid, n in truth["storeys"].items())
    return right, total


def test_storey_numbers_mostly_right() -> None:
    """Số tầng đúng >= `_MIN_STOREY_RATE` trên mọi mặt bằng có đáp án của các bộ trong repo."""
    right, total = _storeys_right(_SETS)
    assert right >= _MIN_STOREY_RATE * total, (right, total)


@pytest.mark.parametrize("corpus", [_EXTERNAL] if _EXTERNAL else [], ids=["external"] if _EXTERNAL else [])
def test_external_corpus_meets_k30c(corpus: tuple[Path, ...]) -> None:
    """Tiêu chí K-30c trên bộ kiểm đầy đủ ngoài repo: đủ cỡ, số tầng đúng >= 90 %.

    Chỉ có tham số khi `OCR_CORPUS_DIR` đặt (NO-459); CI không có dữ liệu nên ca này là tham số rỗng.
    """
    right, total = _storeys_right(corpus)
    assert len(corpus) >= _MIN_EXTERNAL_SETS, len(corpus)
    assert total >= _MIN_EXTERNAL_PLANS, total
    assert right >= _MIN_STOREY_RATE * total, (right, total)
