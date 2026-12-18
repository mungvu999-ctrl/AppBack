"""ocr_speed.compare: phép kiểm F(x)=G(x) của bước chữ — chuỗi/hộp giống hệt, tin cậy lệch ≤ `conf_eps`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tools.bench.ocr_speed import compare

ITEM = ["9", 10, 20, 30, 40, 0.98]


def _out(path: Path, pages: dict[str, list[list[Any]]]) -> Path:
    """Ghi một tệp đầu ra tối giản như `run` ghi: chỉ phần `pages.*.items` mà `compare` đọc."""
    path.write_text(json.dumps({"pages": {name: {"items": items} for name, items in pages.items()}}), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("b_pages", "conf_eps", "expected"),
    [
        ({"p1.png": [ITEM]}, 0.0, 0),
        ({"p1.png": [[*ITEM[:5], 0.98 + 1e-5]]}, 1e-4, 0),
        ({"p1.png": [[*ITEM[:5], 0.98 + 1e-3]]}, 1e-4, 1),
        ({"p1.png": [["09", *ITEM[1:]]]}, 1.0, 1),
        ({"p1.png": [[ITEM[0], 11, *ITEM[2:]]]}, 1.0, 1),
        ({"p1.png": [ITEM, ITEM]}, 1.0, 1),
        ({"p1.png": []}, 1.0, 1),
        ({"p2.png": [ITEM]}, 1.0, 1),
    ],
    ids=[
        "giống hệt",
        "tin cậy trong eps",
        "tin cậy vượt eps",
        "khác chuỗi",
        "khác hộp",
        "thừa mục",
        "thiếu mục",
        "khác trang",
    ],
)
def test_compare__exit_code_per_difference(
    tmp_path: Path, b_pages: dict[str, list[list[Any]]], conf_eps: float, expected: int
) -> None:
    """Thoát 0 chỉ khi mọi trang có mặt hai bên, chuỗi + hộp giống hệt và tin cậy lệch ≤ `conf_eps`."""
    a = _out(tmp_path / "a.json", {"p1.png": [ITEM]})
    b = _out(tmp_path / "b.json", b_pages)
    assert compare(a, b, conf_eps) == expected
