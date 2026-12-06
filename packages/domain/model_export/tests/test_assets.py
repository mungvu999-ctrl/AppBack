"""Tra mẫu đồ đạc trong gói xuất → instance của plan.json."""

import math
from typing import Any

import pytest

from packages.domain.model_export.assets import AssetResolver
from packages.domain.model_export.records import RecordBook

MODELS: dict[str, dict[str, Any]] = {
    "sofa": {"file": "models/sofa.glb", "license": "CC0", "author": "A", "source": "s", "sizeMm": [2000, 900, 800]},
    "bed": {"sizeMm": {"w": 1600, "d": 2000, "h": 500}},
    "odd": {"sizeMm": "?"},
    "xyz": {"sizeMm": {"x": 1600, "y": 2000, "z": 500}},
    "pack-bed": {"file": "models/pack-bed.glb", "license": "MIT (Pascal)", "sizeMm": {"w": 1520, "d": 2000, "h": 710}},
}
DEFAULTS = {"bed|bed": "bed", "table": "sofa", "chair": "ghost"}


def _f(**kw: Any) -> dict[str, Any]:
    """Đồ đạc chân 2000 x 900 mm, tâm (1000, 2000) mm, xoay 90°."""
    base = {
        "id": "F-1",
        "kind": "other",
        "centre": {"x": 1000, "y": 2000},
        "rotationDeg": 90,
        "boundingBox": {"min": {"x": 0, "y": 0}, "max": {"x": 2000, "y": 900}},
    }
    return {**base, **kw}


def _box(x: int, y: int) -> dict[str, Any]:
    """Hộp bao `x` x `y` mm từ gốc."""
    return {"min": {"x": 0, "y": 0}, "max": {"x": x, "y": y}}


def test_resolve__document_model_exact_fit() -> None:
    """`model.src` → id mẫu, tỉ lệ 1, lật Y, đổi dấu góc xoay, props giấy phép, ghi `built info`."""
    book = RecordBook()
    inst = AssetResolver(MODELS, DEFAULTS).resolve_furniture(
        _f(model={"id": "sofa", "src": "/items/sofa/model.glb"}, heightMm=800, liftMm=100), "L", book
    )
    assert inst is not None
    assert inst["model"] == "models/sofa.glb"
    assert inst["at"] == [1.0, -2.0, 0.1]
    assert inst["rotZ"] == round(-math.pi / 2, 6)
    assert inst["scale"] == [1.0, 1.0, 1.0]
    assert inst["props"] == {
        "license": "CC0",
        "author": "A",
        "source": "s",
        "prov_model": "document",
        "status": "built",
    }
    assert book.counts() == {"furniture:built": 1}


def test_resolve__editor_default_kind_variant_then_kind() -> None:
    """Không có `model` → mặc định editor theo `kind|variant`, rồi theo `kind`."""
    r, book = AssetResolver(MODELS, DEFAULTS), RecordBook()
    a = r.resolve_furniture(_f(kind="bed", variant="bed", boundingBox=_box(1600, 2000)), "L", book)
    assert a is not None
    assert (a["model"], a["props"]["prov_model"]) == ("models/bed.glb", "editor-default")
    b = r.resolve_furniture(_f(kind="table", variant="x"), "L", book)
    assert b is not None
    assert b["model"] == "models/sofa.glb"


@pytest.mark.parametrize(("box", "scale", "pct"), [(_box(1000, 450), 0.5, "50"), (_box(3000, 1400), 1.5, "150")])
def test_resolve__scale_off_records_minor(box: dict[str, Any], scale: float, pct: str) -> None:
    """Lệch quá ±30 % → giữ tỉ lệ thật (không kẹp), `degraded minor` kèm con số."""
    book = RecordBook()
    inst = AssetResolver(MODELS, DEFAULTS).resolve_furniture(
        _f(model={"src": "/items/sofa/model.glb"}, boundingBox=box), "L", book
    )
    assert inst is not None
    assert inst["scale"] == [scale] * 3
    assert inst["props"]["status"] == "degraded"
    [record] = book.records
    assert (record.status, record.severity) == ("degraded", "minor")
    assert record.reason == f"mẫu sofa phải co giãn {pct} % để vừa hộp bao"


def test_resolve__skips() -> None:
    """Gợi ý chưa nhận → `skipped info`; không mẫu mặc định / mẫu ngoài gói → `skipped major`."""
    r, book = AssetResolver(MODELS, DEFAULTS), RecordBook()
    assert r.resolve_furniture(_f(suggested=True), "L", book) is None
    assert r.resolve_furniture(_f(kind="wardrobe"), "L", book) is None
    assert r.resolve_furniture(_f(kind="chair"), "L", book) is None
    assert [(x.status, x.severity, x.reason) for x in book.records] == [
        ("skipped", "info", "gợi ý chưa được nhận, không dựng"),
        ("skipped", "major", "chưa có mẫu mặc định cho loại wardrobe"),
        ("skipped", "major", "mẫu ghost chưa có trong gói xuất"),
    ]


@pytest.mark.parametrize("model", ["odd", "xyz"])
def test_resolve__unreadable_size_keeps_scale_one_degraded(model: str) -> None:
    """`sizeMm` không đọc được (chuỗi, khoá `{x, y, z}` cũ) → tỉ lệ 1, `degraded minor` nêu tên mẫu."""
    book = RecordBook()
    inst = AssetResolver(MODELS, DEFAULTS).resolve_furniture(_f(model={"src": f"/items/{model}/model.glb"}), "L", book)
    assert inst is not None
    assert inst["scale"] == [1.0, 1.0, 1.0]
    assert inst["props"]["status"] == "degraded"
    assert [(x.severity, x.reason) for x in book.records] == [("minor", f"mẫu {model} thiếu kích thước, giữ tỉ lệ 1")]


def test_resolve__pack_size_w_d_h_smallest_ratio_wins() -> None:
    """`sizeMm` `{w, d, h}`: vừa khít → 1; hộp nhỏ một nửa → 0,5; cao bằng 0 thì chỉ rộng/sâu quyết định."""
    r, book = AssetResolver(MODELS, DEFAULTS), RecordBook()
    src = {"src": "/items/pack-bed/model.glb"}
    fits = r.resolve_furniture(_f(model=src, boundingBox=_box(1520, 2000), heightMm=710), "L", book)
    small = r.resolve_furniture(_f(model=src, boundingBox=_box(760, 1000)), "L", book)
    assert fits is not None
    assert small is not None
    assert (fits["scale"], small["scale"]) == ([1.0] * 3, [0.5] * 3)
    assert [x.status for x in book.records] == ["built", "degraded"]
