"""Bước 1 và 2 của `build_layer` (B5-05 [6]): lọc đầu vào, chốt tỉ lệ, `s_dựng`, dựng lại."""

import json
import logging
import math
import statistics
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

import pytest

from apps.api.project_settings.read import DEFAULT_SETTINGS
from apps.worker.pipeline_build import build as build_module
from apps.worker.pipeline_build.build import BuiltLayer, build_layer
from apps.worker.pipeline_build.tests.helpers import build_wrapped
from packages.domain.scale import RescaleError, ScaleSample
from packages.ml_contracts.artifacts import (
    BoxPx,
    DetectionPx,
    ObjectsResult,
    PointPx,
    TextPx,
    TextResult,
    WallPx,
    WallsResult,
)
from packages.ml_contracts.synthetic import render_plan
from packages.testing.fixtures.clock import FakeClock

LEVEL_ID = "L-0000000000000000000000001"
SIZE: dict[str, Any] = {"width_px": 1600, "height_px": 1200}
_Q = Decimal("0.000001")


def _wall(x0: float, y0: float, x1: float, y1: float, thickness_px: float = 20.0) -> WallPx:
    """Tường px ngang hay dọc, tin cậy cố định 0,9 để `confidence` của đầu ra dễ đoán."""
    return WallPx(start=PointPx(x=x0, y=y0), end=PointPx(x=x1, y=y1), thickness_px=thickness_px, confidence=0.9)


def _run(
    walls: Sequence[WallPx],
    texts: Sequence[TextPx],
    clock: FakeClock,
    *,
    detections: Sequence[DetectionPx] = (),
    fallback: str = "5",
    px_per_paper_mm: float | None = None,
    vector_page: bool = True,
) -> BuiltLayer:
    """Gọi `build_layer` trên khổ 1600x1200 mặc định; tham số còn lại giữ nguyên giữa các ca."""
    return build_wrapped(
        walls=walls,
        detections=detections,
        texts=texts,
        fallback_mm_per_px=Decimal(fallback),
        clock=clock,
        level_id=LEVEL_ID,
        px_per_paper_mm=px_per_paper_mm,
        vector_page=vector_page,
        **SIZE,
    )


def test_build_layer__scale_from_pipeline_matches_answer(fake_clock: FakeClock) -> None:
    """Seed 100 tổng hợp → `pipeline`, lệch `mm_per_px` đáp án ≤ 2 % (K19: không đoán tỉ lệ)."""
    plan = render_plan(100)
    built = _run(plan.walls, plan.texts, fake_clock, detections=plan.detections)
    assert built.scale_source == "pipeline"
    assert abs(float(built.scale_mm_per_px) - plan.mm_per_px) / plan.mm_per_px <= 0.02


def test_build_layer__no_text_falls_back_to_project_default(
    fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """Không chữ nào → không suy được tỉ lệ: `s` là `fallback`, log mang `SCALE_UNRESOLVED`."""
    caplog.set_level(logging.INFO, logger=build_module.__name__)
    built = _run([_wall(100, 100, 1100, 100)], (), fake_clock)
    assert (built.scale_source, built.scale_basis) == ("project_default", "default")
    assert built.scale_mm_per_px == Decimal("5")
    assert any(getattr(record, "code", None) == "SCALE_UNRESOLVED" for record in caplog.records)


def test_build_layer__unset_project_scale_uses_wall_estimate(fake_clock: FakeClock) -> None:
    """U01: dự án chưa đặt tỉ lệ (1 mm/px) → tỉ lệ tạm từ bề dày tường (150 mm / 15 px = 10), không `Dimension`."""
    walls = [_wall(100, 100, 1100, 100, 15.0), _wall(100, 100, 100, 900, 15.0)]
    built = _run(walls, (), fake_clock, fallback="1")
    assert (built.scale_source, built.scale_mm_per_px) == ("pipeline", Decimal("10.000000"))
    assert built.scale_basis == "wallThickness"
    assert built.dimensions == ()
    assert built.layer.walls[0].thickness_mm >= 100  # không còn tường 15 mm của tỉ lệ 1 mm/px


def _door(x: float, length: float, y: float = 95) -> DetectionPx:
    """Hộp cửa đi đứng, cạnh dài `length` px, góc trên ở `(x, y)`; mặc định chạm tường ngang y = 100."""
    return DetectionPx(label="door", box=BoxPx(x_min=x, y_min=y, x_max=x + 10, y_max=y + length), confidence=0.9)


def test_build_layer__unset_project_scale_uses_door_estimate(fake_clock: FakeClock) -> None:
    """DOOR-SCALE: cửa 40/50/60 + cửa đôi 120 (> 1,6 x trung vị 55) bị bỏ → 745 / 50 = 14,9; không bỏ thì 745 / 55."""
    walls = [_wall(100, 100, 1100, 100, 15.0), _wall(100, 100, 100, 900, 15.0)]
    doors = [_door(300, 40), _door(340, 50), _door(380, 60), _door(600, 120)]
    built = _run(walls, (), fake_clock, detections=doors, fallback="1")
    assert (built.scale_source, built.scale_mm_per_px, built.scale_basis) == ("pipeline", Decimal("14.900000"), "door")
    assert built.dimensions == ()


def test_build_layer__door_estimate_ignores_doors_away_from_walls(fake_clock: FakeClock) -> None:
    """DOOR-SCALE: cửa ở sơ đồ thu nhỏ (cách mọi tường > bề dày dày nhất) không tính → vẫn 745 / 50 = 14,9."""
    walls = [_wall(100, 100, 1100, 100, 15.0), _wall(100, 100, 100, 900, 15.0)]
    near = [_door(300 + 40 * k, 50) for k in range(3)]
    far = [_door(1300 + 20 * k, 12, y=1000) for k in range(4)]
    built = _run(walls, (), fake_clock, detections=near + far, fallback="1")
    assert built.scale_mm_per_px == Decimal("14.900000")


def test_build_layer__door_estimate_needs_three_doors_by_walls(fake_clock: FakeClock) -> None:
    """DOOR-SCALE: 5 hộp cửa nhưng chỉ 2 sát tường → không đủ, ước từ bề dày tường (150 / 15 = 10)."""
    walls = [_wall(100, 100, 1100, 100, 15.0), _wall(100, 100, 100, 900, 15.0)]
    doors = [_door(300, 50), _door(400, 50)] + [_door(1300 + 20 * k, 12, y=1000) for k in range(3)]
    built = _run(walls, (), fake_clock, detections=doors, fallback="1")
    assert built.scale_mm_per_px == Decimal("10.000000")


def test_build_layer__unset_project_scale_two_doors_uses_wall_estimate(fake_clock: FakeClock) -> None:
    """DOOR-SCALE: dưới 3 cửa đi (cửa sổ không tính) → vẫn ước từ bề dày tường (150 / 15 = 10)."""
    walls = [_wall(100, 100, 1100, 100, 15.0), _wall(100, 100, 100, 900, 15.0)]
    window = DetectionPx(label="window", box=BoxPx(x_min=700, y_min=300, x_max=710, y_max=350), confidence=0.9)
    built = _run(walls, (), fake_clock, detections=[_door(300, 50), _door(400, 50), window], fallback="1")
    assert built.scale_mm_per_px == Decimal("10.000000")


def test_build_layer__unset_project_scale_without_walls_keeps_default(fake_clock: FakeClock) -> None:
    """Không tường nào để ước → giữ `project_default` như cũ."""
    built = _run([], (), fake_clock, fallback="1")
    assert (built.scale_source, built.scale_mm_per_px) == ("project_default", Decimal("1"))


def test_unset_project_scale_matches_settings_default() -> None:
    """Hằng "chưa đặt" của bước dựng phải đúng mặc định `project_settings`."""
    assert DEFAULT_SETTINGS.default_scale_mm_per_px == build_module._UNSET_PROJECT_SCALE


@pytest.mark.parametrize("fallback", ["0", "-1", "NaN"])
def test_build_layer__rejects_bad_fallback(fallback: str, fake_clock: FakeClock) -> None:
    """`fallback_mm_per_px` không dương hay không hữu hạn là sai hợp đồng → `ValueError`."""
    with pytest.raises(ValueError, match="fallback_mm_per_px"):
        _run([_wall(100, 100, 1100, 100)], (), fake_clock, fallback=fallback)


@pytest.mark.parametrize(("width", "height"), [(0, 1200), (1600, 0)])
def test_build_layer__rejects_empty_image(width: int, height: int, fake_clock: FakeClock) -> None:
    """Ảnh nhỏ hơn 1 px không có hệ toạ độ để kẹp đầu vào → `ValueError`."""
    with pytest.raises(ValueError, match="không hợp lệ"):
        build_wrapped(
            width_px=width, height_px=height, fallback_mm_per_px=Decimal("5"), clock=fake_clock, level_id=LEVEL_ID
        )


def test_build_layer__scale_out_of_range_falls_back(fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mẫu 500 mm/px (ngoài khoảng) → đếm `scaleOutOfRange` rồi dùng `fallback`, không áp 500."""
    samples = tuple(ScaleSample(id=f"t{i}-w0-s0", pixel_length=10.0, real_length_mm=5000.0) for i in range(4))
    monkeypatch.setattr(build_module, "pair_dimension_lines", lambda texts, walls: samples)
    built = _run([_wall(100, 100, 1100, 100)], (), fake_clock)
    assert built.scale_source == "project_default"
    assert built.dropped["scaleOutOfRange"] == 1


def test_build_layer__rescale_error_rebuilds_at_final_scale(
    fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """`RescaleError` khi đổi `s_dựng → s` → dựng lại thẳng ở `s`, không ném, có log riêng."""

    def _explode(layer: object, old: float, new: float) -> object:
        """Bản vá của `rescale_unreviewed`: luôn báo một thực thể hỏng (K23, phụ thuộc ngoài module)."""
        raise RescaleError("W-0000000000000000000000001")

    caplog.set_level(logging.WARNING, logger=build_module.__name__)
    monkeypatch.setattr(build_module, "rescale_unreviewed", _explode)
    built = _run([_wall(100, 100, 1100, 100)], (), fake_clock)
    assert built.scale_source == "project_default"
    assert any(record.getMessage() == "pipeline_build_rescale_fallback" for record in caplog.records)


def test_build_layer__rejects_non_finite_coordinate(fake_clock: FakeClock) -> None:
    """Toạ độ NaN dựng lén bằng `model_construct` vẫn bị bước 1 chặn → `ValueError`."""
    wall = WallPx.model_construct(
        start=PointPx.model_construct(x=float("nan"), y=100.0),
        end=PointPx(x=1100.0, y=100.0),
        thickness_px=20.0,
        confidence=0.9,
    )
    with pytest.raises(ValueError, match="NaN"):
        _run([wall], (), fake_clock)


def test_build_layer__rejects_confidence_out_of_unit_range(fake_clock: FakeClock) -> None:
    """`confidence` 1,5 là đầu ra sai hợp đồng B5-01, không phải đầu ra xấu → `ValueError`."""
    detection = DetectionPx.model_construct(
        label="door", box=BoxPx(x_min=400, y_min=90, x_max=500, y_max=110), confidence=1.5
    )
    with pytest.raises(ValueError, match="confidence"):
        _run([_wall(100, 100, 1100, 100)], (), fake_clock, detections=[detection])


def test_build_layer__drops_entities_outside_image(fake_clock: FakeClock) -> None:
    """Tường nằm ngoài `[-1, w+1] x [-1, h+1]` bị bỏ và đếm `outOfImage`, không làm hỏng lượt."""
    built = _run([_wall(100, 100, 1100, 100), _wall(5000, 5000, 6000, 5000)], (), fake_clock)
    assert built.dropped["outOfImage"] == 1
    assert len(built.layer.walls) == 1


def test_build_layer__post_rules_snap_fixture_to_wall(fake_clock: FakeClock) -> None:
    """Luật hậu xử lý B3-06 chạy: lavabo cách mặt tường 120 mm bị dời sát (`apply_post_rules`)."""
    fixture = DetectionPx(
        label="sanitary_fixture",
        box=BoxPx(x_min=300.0, y_min=134.0, x_max=400.0, y_max=174.0),
        confidence=0.8,
    )
    built = _run([_wall(100, 100, 1100, 100)], (), fake_clock, detections=[fixture])
    assert len(built.layer.furniture) == 1
    assert built.layer.furniture[0].centre.y < 770


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"thickness_px": 0.0}, "thickness_px"),
        ({"thickness_px": -5.0}, "thickness_px"),
        ({"end": PointPx(x=100.0, y=100.0)}, "hai đầu trùng"),
    ],
)
def test_build_layer__rejects_degenerate_wall(overrides: dict[str, Any], match: str, fake_clock: FakeClock) -> None:
    """Tường suy biến dựng lén bằng `model_construct` → `ValueError`, không `ZeroDivisionError`.

    `_build_scale` chia cho bề dày trung vị; bề dày 0 lọt qua bước 1 sẽ ném `ZeroDivisionError`
    mà `tasks._build_and_write` (`except ValueError`) không bắt được, nên thông điệp rơi vào
    đường thử lại thay vì `step_done failed` (review lượt 1, F1). `WallsResult` cũng dựng bằng
    `model_construct`: qua hàm dựng thường thì pydantic chặn trước, không tới được bước 1.
    """
    fields: dict[str, Any] = {
        "start": PointPx(x=100.0, y=100.0),
        "end": PointPx(x=1100.0, y=100.0),
        "thickness_px": 20.0,
        "confidence": 0.9,
        **overrides,
    }
    wall = WallPx.model_construct(None, **fields)
    with pytest.raises(ValueError, match=match):
        build_layer(
            level_id=LEVEL_ID,
            walls=WallsResult.model_construct(walls=(wall,)),
            objects=ObjectsResult(detections=()),
            text=TextResult(items=()),
            fallback_mm_per_px=Decimal("5"),
            clock=fake_clock,
            **SIZE,
        )


def _chain_text(value: str, cx: float, span_px: float, y: float = 1100) -> TextPx:
    """Chữ kích thước ngoài căn (xa mọi tường) mà bước đọc chữ đã đo `span_px`."""
    return TextPx(
        text=value, box=BoxPx(x_min=cx - 15, y_min=y, x_max=cx + 15, y_max=y + 14), confidence=0.9, span_px=span_px
    )


def test_build_layer__scale_from_dimension_chains(fake_clock: FakeClock) -> None:
    """Ba chữ chuỗi ở 20 mm/px + một chữ đọc sai: chuỗi quyết `s` = 20, `pipeline`, dù không ghép được tường nào."""
    texts = [_chain_text("3000", 200, 150), _chain_text("2000", 500, 100), _chain_text("4000", 800, 200)]
    texts.append(_chain_text("5.202", 1100, 60))  # nhãn diện tích đọc thành 5202 mm: ngoài cụm
    texts.append(_chain_text("9000", 1300, 30))  # 300 mm/px: ngoài dải 1-200, không thành mẫu
    built = _run([_wall(100, 100, 1100, 100)], texts, fake_clock)
    assert (built.scale_source, built.scale_mm_per_px, built.scale_basis) == ("pipeline", Decimal("20"), "chain")
    # UX-02: ba chữ trong cụm thành `Dimension` không gắn tường, dài đúng số đọc; chữ ngoài cụm thì không.
    assert sorted(dim.value_mm for dim in built.dimensions) == [2000, 3000, 4000]
    for dim in built.dimensions:
        length = math.dist((dim.line.start.x, dim.line.start.y), (dim.line.end.x, dim.line.end.y))
        assert (dim.reference_ids, round(length)) == ((), dim.value_mm)


def test_build_layer__few_chain_samples_fall_back_to_wall_pairing(fake_clock: FakeClock) -> None:
    """Hai mẫu chuỗi (< 3) lệch nhau 5 % (ngoài nhánh `paired`) không đủ: tỉ lệ lấy từ ghép chữ-tường."""
    plan = render_plan(100)
    texts = [*plan.texts, _chain_text("3000", 200, 30), _chain_text("2000", 500, 21)]
    built = _run(plan.walls, texts, fake_clock, detections=plan.detections)
    assert built.scale_source == "pipeline"
    assert abs(float(built.scale_mm_per_px) - plan.mm_per_px) / plan.mm_per_px <= 0.02


def _note(value: str) -> TextPx:
    """Ghi chú tỉ lệ ở khung tên (xa mọi tường), không có `span_px`."""
    return TextPx(text=value, box=BoxPx(x_min=1300, y_min=1150, x_max=1500, y_max=1170), confidence=0.9)


def test_build_layer__scale_note_with_paper_size(fake_clock: FakeClock) -> None:
    """U01: PDF 150 DPI (≈ 5,9 px/mm giấy) + `TL 1/100` → `s` = 100 / 5,9 ≈ 16,9 mm/px, `pipeline`, thắng ước lượng."""
    px_per_paper_mm = 150 / 25.4
    walls = [_wall(100, 100, 1100, 100, 12.0), _wall(100, 100, 100, 900, 12.0)]
    note = _note("MẶT BẰNG TẦNG 1 - TL 1/100")
    built = _run(walls, [note], fake_clock, fallback="1", px_per_paper_mm=px_per_paper_mm)
    assert (built.scale_source, built.scale_basis) == ("pipeline", "note")
    assert built.scale_mm_per_px == Decimal(repr(100 / px_per_paper_mm)).quantize(Decimal("0.000001"))


def test_build_layer__note_scale_keeps_two_chain_dimensions(fake_clock: FakeClock) -> None:
    """UX-02: hai chữ chuỗi (< 3, có số < 1 m: không `paired`) khớp `s` của ghi chú `TL 1/100` ra hai `Dimension`."""
    texts = [_chain_text("3000", 200, 150), _chain_text("900", 500, 45), _note("TL 1/100")]
    built = _run([_wall(100, 100, 1100, 100, 10.0)], texts, fake_clock, fallback="1", px_per_paper_mm=5.0)
    assert (built.scale_source, built.scale_mm_per_px, built.scale_basis) == ("pipeline", Decimal("20"), "note")
    assert sorted(dim.value_mm for dim in built.dimensions) == [900, 3000]


def test_build_layer__two_agreeing_chains_resolve_as_paired(fake_clock: FakeClock) -> None:
    """B1 (ch-09): chỉ hai chữ chuỗi 12130/491,5 và 11310/458 (lệch 0,06 %) → `s` ≈ 24,69, gốc `paired`."""
    texts = [_chain_text("12130", 200, 491.5), _chain_text("11310", 500, 458)]
    built = _run([_wall(100, 100, 1100, 100, 10.0)], texts, fake_clock)
    assert (built.scale_source, built.scale_basis) == ("pipeline", "paired")
    assert abs(float(built.scale_mm_per_px) - 24.687) < 0.001


@pytest.mark.parametrize(
    ("note", "px_per_paper_mm", "thickness_px"),
    [
        ("TL 1/100", None, 12.0),  # ảnh raster: không biết khổ giấy
        ("PHÒNG KHÁCH", 150 / 25.4, 12.0),  # không có ghi chú
        ("TL 1/10", 150 / 25.4, 12.0),  # tường trung vị 20 mm: ghi chú đọc hỏng
        ("TL 1/5000", 1.0, 12.0),  # 5000 mm/px: ngoài dải 1-200
    ],
)
def test_build_layer__scale_note_ignored(
    note: str, px_per_paper_mm: float | None, thickness_px: float, fake_clock: FakeClock
) -> None:
    """Thiếu khổ giấy, thiếu ghi chú hay ghi chú vô lý → giữ `project_default` như cũ."""
    walls = [_wall(100, 100, 1100, 100, thickness_px), _wall(100, 100, 100, 900, thickness_px)]
    built = _run(walls, [_note(note)], fake_clock, px_per_paper_mm=px_per_paper_mm)
    assert (built.scale_source, built.scale_mm_per_px) == ("project_default", Decimal("5"))


def test_build_layer__scale_note_without_walls(fake_clock: FakeClock) -> None:
    """Không tường nào để soát bề dày → nhận ghi chú `TL 1:100` với 5 px/mm giấy = 20 mm/px."""
    built = _run([], [_note("TL 1/100")], fake_clock, fallback="1", px_per_paper_mm=5.0)
    assert (built.scale_source, built.scale_mm_per_px) == ("pipeline", Decimal("20.000000"))


def _vertical_chain_text(value: str, cy: float, span_px: float, x: float = 20) -> TextPx:
    """Chữ kích thước dọc (hộp cao hơn 1,3 lần rộng) ở mép trái, xa mọi tường."""
    return TextPx(
        text=value, box=BoxPx(x_min=x, y_min=cy - 15, x_max=x + 14, y_max=cy + 15), confidence=0.9, span_px=span_px
    )


_SHELL: Final = (
    _wall(100, 100, 1100, 100),
    _wall(1100, 100, 1100, 1100),
    _wall(1100, 1100, 100, 1100),
    _wall(100, 1100, 100, 100),
)
"""Vỏ căn vuông 1000 px: khung tường chính (100, 100)-(1100, 1100), biên nới 250 px."""


def test_build_layer__axes_13_percent_apart_use_geometric_mean(fake_clock: FakeClock) -> None:
    """ch-13: chuỗi ngang chỉ ở cạnh dưới 20 mm/px, chuỗi dọc chỉ ở cạnh trái 22,6 mm/px (lệch 13 %, hai hộp chữ
    không cắt nhau) sát khung tường → `scaleChecks.anisotropic` và tỉ lệ √(20 · 22,6)."""
    across = [_chain_text("3000", 200, 150, 1150), _chain_text("2000", 500, 100, 1150)]
    across += [_chain_text("4000", 800, 200, 1150), _chain_text("2500", 1000, 125, 1150)]  # ngang đông hơn
    down = [_vertical_chain_text("2260", 300, 100), _vertical_chain_text("4520", 500, 200)]
    down.append(_vertical_chain_text("3390", 800, 150))
    built = _run(_SHELL, [*across, *down], fake_clock)
    alone = _run(_SHELL, across, fake_clock)
    assert (alone.scale_mm_per_px, alone.scale_basis) == (Decimal("20.000000"), "chain")
    assert (built.scale_mm_per_px, built.scale_basis) == (Decimal(repr(math.sqrt(20 * 22.6))).quantize(_Q), "chain")
    assert built.scale_checks == {"anisotropic": {"x": 20.0, "y": 22.6}}
    assert json.loads(built.to_json())["scaleChecks"] == {"anisotropic": {"x": 20.0, "y": 22.6}}
    assert alone.scale_checks == {}


def test_build_layer__door_and_wall_estimates_combine_or_are_recorded(fake_clock: FakeClock) -> None:
    """Cửa 745 / 50 = 14,9 vs tường 150 / 15 = 10 (lệch 49 %) → giữ cửa, ghi `estimateSpread`; tường 150 / 10,5
    ≈ 14,29 (lệch 4 %) → trung bình nhân √(14,9 · 14,29), không ghi."""
    doors = [_door(300, 40), _door(340, 50), _door(380, 60)]
    walls = [_wall(100, 100, 1100, 100, 15.0), _wall(100, 100, 100, 900, 15.0)]
    built = _run(walls, (), fake_clock, detections=doors, fallback="1")
    assert (built.scale_mm_per_px, built.scale_basis) == (Decimal("14.900000"), "door")
    assert built.scale_checks == {"estimateSpread": {"door": 14.9, "wallThickness": 10.0}}
    walls = [_wall(100, 100, 1100, 100, 10.5), _wall(100, 100, 100, 900, 10.5)]
    built = _run(walls, (), fake_clock, detections=doors, fallback="1")
    expected = Decimal(repr(math.sqrt(14.9 * 150 / 10.5))).quantize(Decimal("0.000001"))
    assert (built.scale_mm_per_px, built.scale_basis, built.scale_checks) == (expected, "door", {})


@pytest.mark.parametrize("walls", [_SHELL, ()], ids=["shell", "no-walls"])
def test_build_layer__detail_at_other_scale_keeps_main_plan_scale(
    walls: Sequence[WallPx], fake_clock: FakeClock
) -> None:
    """Mặt bằng 1:100 (6 chữ ngang 10 mm/px, hai phía) + chi tiết 1:50 ngoài khung tường nới (3 chữ dọc 5 mm/px), hay
    không có tường để dựng khung → giữ 10 mm/px, chỉ ghi `scaleChecks.anisotropic`."""
    across = [_chain_text(str(1000 * k), 200 * k, 100 * k, y) for k in (1, 2, 3) for y in (40, 1100)]
    detail = [_vertical_chain_text(str(500 * k), 300 + 60 * k, 100 * k, 1500) for k in (1, 2, 3)]
    built = _run(walls, [*across, *detail], fake_clock)
    assert (built.scale_mm_per_px, built.scale_basis) == (Decimal("10.000000"), "chain")
    assert built.scale_checks == {"anisotropic": {"x": 10.0, "y": 5.0}}


@pytest.mark.parametrize(
    ("door_px", "basis", "scale"),
    [
        pytest.param(45, "note", Decimal(repr(100 / (150 / 25.4))).quantize(_Q), id="door-agrees-2pct"),
        pytest.param(50, "door", Decimal("14.900000"), id="door-off-14pct"),
        pytest.param(None, "wallThickness", Decimal("12.500000"), id="no-door"),
    ],
)
def test_build_layer__raster_pdf_note_needs_door_agreement(
    door_px: int | None, basis: str, scale: Decimal, fake_clock: FakeClock
) -> None:
    """PDF chỉ chứa ảnh: `TL 1/100` ở 150 DPI (16,93 mm/px) chỉ nhận khi ước cửa lệch ≤ 10 %, không thì về ước lượng."""
    walls = [_wall(100, 100, 1100, 100, 12.0), _wall(100, 100, 100, 900, 12.0)]
    doors = [] if door_px is None else [_door(300 + 40 * k, door_px) for k in range(3)]
    note = [_note("TL 1/100")]
    built = _run(walls, note, fake_clock, detections=doors, fallback="1", px_per_paper_mm=150 / 25.4, vector_page=False)
    assert (built.scale_basis, built.scale_mm_per_px) == (basis, scale)


@pytest.mark.parametrize(
    ("down_ratio", "basis"),
    [
        pytest.param(21.4, "chain", id="axes-7pct"),
        pytest.param(30.0, "default", id="axes-50pct"),
    ],
)
def test_build_layer__tied_axis_clusters_use_geometric_mean(
    down_ratio: float, basis: str, fake_clock: FakeClock
) -> None:
    """BENCH3D-21 T3 (f-23): 3 chữ ngang 20 mm/px và 3 chữ dọc 21,4 (lệch 7 %) → cụm chung hoà rỗng; hai trục lệch
    <= 15 % → √(20 · 21,4), gốc `chain`, kèm `anisotropic`. Lệch 50 % (hai hình khác tỉ lệ) → không đoán."""
    across = [_chain_text(str(20 * span), 200 + 300 * k, span) for k, span in enumerate((100, 150, 200))]
    spans = (100, 150, 200)
    down = [_vertical_chain_text(str(round(down_ratio * span)), 300 + 250 * k, span) for k, span in enumerate(spans)]
    built = _run([_wall(100, 100, 1100, 100, 10.0)], [*across, *down], fake_clock)
    assert built.scale_basis == basis
    if basis == "chain":
        assert built.scale_mm_per_px == Decimal(repr(math.sqrt(20 * down_ratio))).quantize(_Q)
        assert built.scale_checks["anisotropic"] == {"x": 20.0, "y": down_ratio}
    else:
        assert built.scale_mm_per_px == Decimal("5")


def test_build_layer__axis_rescue_flagged_even_when_axes_agree(fake_clock: FakeClock) -> None:
    """Codex P1: cụm 20 mm/px (ngang 20, dọc 20,4: lệch 2 % < ngưỡng `_anisotropy`) hoà với cụm 50 cùng 14 mẫu → T3
    cứu bằng hai trục nhưng cụm 50 vẫn cạnh tranh: phải ghi `scaleChecks.anisotropic` để readiness báo."""

    def texts(ratios: Sequence[float], vertical: bool) -> list[TextPx]:
        make = _vertical_chain_text if vertical else _chain_text
        return [make(str(round(r * 100)), 100 + 40 * k, 100) for k, r in enumerate(ratios)]

    across = texts([19.41] * 2 + [20.0] * 4 + [20.59] * 2 + [50.0] * 7, vertical=False)
    down = texts([19.81] * 2 + [20.4] * 4 + [20.99] * 2 + [50.0] * 7, vertical=True)
    built = _run([_wall(100, 100, 1100, 100, 10.0)], [*across, *down], fake_clock)
    assert built.scale_basis == "chain"
    assert 19.9 < float(built.scale_mm_per_px) < 20.5
    assert set(built.scale_checks) == {"anisotropic"}


_R6_CASES: Final = json.loads((Path(__file__).parent / "data" / "r6_scale_cases.json").read_text(encoding="utf-8"))
"""R6-S: tường mask baseline + hộp `door` của detector B (vòng 5) cắt từ ca thật; prod lấy trung vị mọi hộp nên tỉ lệ
sập một nửa (cửa lùa/cửa đôi/hộp gộp là đa số); PL0720 là đối chứng (cửa một cánh đa số)."""


def _r6_case(name: str, fake_clock: FakeClock) -> tuple[BuiltLayer, float, list[float]]:
    """Dựng ca R6 thật ở dự án chưa đặt tỉ lệ: (lớp, ước bề dày tường, cạnh dài các hộp cửa)."""
    rows, boxes = _R6_CASES[name]["walls"], _R6_CASES[name]["doors"]
    walls = [_wall(*row) for row in rows]
    doors = [
        DetectionPx(label="door", box=BoxPx(x_min=a, y_min=b, x_max=c, y_max=d), confidence=0.8) for a, b, c, d in boxes
    ]
    built = build_wrapped(
        walls=walls, detections=doors, fallback_mm_per_px=Decimal(1), clock=fake_clock, width_px=2500, height_px=2500
    )
    return built, build_module._build_scale(walls, 1.0), [max(c - a, d - b) for a, b, c, d in boxes]


def test_build_layer__majority_sliding_doors_use_single_leaf_cluster(fake_clock: FakeClock) -> None:
    """R6-S cis-000: 5 hộp cửa lùa ~107 px là đa số → trung vị cho tỉ lệ một nửa (lệch tường > 1,7 lần); cụm 3 hộp cửa
    một cánh 51 px (cụm lùa rộng gấp ~2,1 lần, không hộp nào là mảnh của hộp khác) → `745 / 51`."""
    built, wall, sides = _r6_case("cis-000", fake_clock)
    assert 745 / statistics.median(sides) * build_module._DOOR_WALL_LIMIT < wall  # tái hiện điều kiện sập của prod
    assert built.scale_basis == "door"
    assert abs(float(built.scale_mm_per_px) / (745 / 51) - 1) <= 0.03
    assert set(built.scale_checks) == {"estimateSpread"}


def test_build_layer__two_leaf_cluster_inside_merged_box_keeps_median(fake_clock: FakeClock) -> None:
    """R6-S cis-014 (sửa sau phản biện): cụm hẹp chỉ 2 hộp (74 px nằm trong hộp gộp 150 px) < 3 → không đủ căn cứ
    chọn cụm: giữ trung vị như prod, `estimateSpread` ghi tỉ số > `_DOOR_WALL_LIMIT`."""
    built, _, sides = _r6_case("cis-014", fake_clock)
    spread = built.scale_checks["estimateSpread"]
    assert built.scale_basis == "door"
    assert spread["wallThickness"] / spread["door"] > build_module._DOOR_WALL_LIMIT
    expected = 745 / statistics.median([side for side in sides if side <= 1.6 * statistics.median(sides)])
    assert abs(float(built.scale_mm_per_px) - expected) <= 1e-6


def test_build_layer__door_cluster_without_wall_support_is_flagged(fake_clock: FakeClock) -> None:
    """R6-S cis-351: một cụm duy nhất (83-96 px), lệch tường 1,9 lần, không cụm nào khớp → không đủ bằng chứng: giữ
    ước cửa như prod, `estimateSpread` ghi tỉ số > `_DOOR_WALL_LIMIT`."""
    built, wall, sides = _r6_case("cis-351", fake_clock)
    spread = built.scale_checks["estimateSpread"]
    assert built.scale_basis == "door"
    assert spread["wallThickness"] == pytest.approx(wall, rel=0.01)
    assert spread["wallThickness"] / spread["door"] > build_module._DOOR_WALL_LIMIT
    assert abs(float(built.scale_mm_per_px) - 745 / statistics.median(sides)) <= 1e-6


_HALF_LEAF_BOXES: Final = {
    "two-loose": [(600, 1688, 644, 1696), (650, 1688, 694, 1696)],
    "three-inside-doors": [(1040, 1689, 1084, 1695), (713, 1689, 757, 1695), (1247, 1690, 1291, 1695)],
}


@pytest.mark.parametrize("extra", sorted(_HALF_LEAF_BOXES))
def test_build_layer__thin_walls_with_half_leaf_boxes_keep_door_scale(extra: str, fake_clock: FakeClock) -> None:
    """R6-S ca biên phản biện X1: cvcfp tường mỏng (ước tường lệch cửa 2,2 lần) + hộp vụn nửa cánh ~44 px (khớp tường
    hơn) — 2 hộp rời (< 3) hay 3 mảnh nằm trong hộp cửa thật — không được kéo tỉ lệ lên gấp đôi: giữ trung vị prod."""
    rows, boxes = _R6_CASES["PL0720"]["walls"], [*_R6_CASES["PL0720"]["doors"], *_HALF_LEAF_BOXES[extra]]
    doors = [
        DetectionPx(label="door", box=BoxPx(x_min=a, y_min=b, x_max=c, y_max=d), confidence=0.8) for a, b, c, d in boxes
    ]
    built = build_wrapped(
        walls=[_wall(*row) for row in rows],
        detections=doors,
        fallback_mm_per_px=Decimal(1),
        clock=fake_clock,
        width_px=2500,
        height_px=2500,
    )
    sides = [max(c - a, d - b) for a, b, c, d in boxes]
    prod = 745 / statistics.median([side for side in sides if side <= 1.6 * statistics.median(sides)])
    assert abs(prod / (745 / 88) - 1) <= 0.03
    assert (built.scale_mm_per_px, built.scale_basis) == (Decimal(repr(prod)).quantize(_Q), "door")


def test_build_layer__single_leaf_majority_keeps_prod_door_scale(fake_clock: FakeClock) -> None:
    """R6-S đối chứng PL0720: cửa một cánh là đa số → vẫn đúng ước prod (745 / trung vị sau khi bỏ hộp > 1,6 lần trung
    vị, ~88 px) dù tường lệch 2,2 lần."""
    built, wall, sides = _r6_case("PL0720", fake_clock)
    prod = 745 / statistics.median([side for side in sides if side <= 1.6 * statistics.median(sides)])
    assert wall / prod > 2
    assert (built.scale_mm_per_px, built.scale_basis) == (Decimal(repr(prod)).quantize(_Q), "door")


_R8_CASES: Final = json.loads((Path(__file__).parent / "data" / "r8_scale_cases.json").read_text(encoding="utf-8"))
"""R8-S: cvcfp-2 thật (bản vẽ Pháp không ghi đơn vị: `2.25` là mét, `80` là cm) — prod đọc số cm thành mm, bỏ số mét."""


def test_build_layer__unitless_metre_centimetre_chain_reads_metric(fake_clock: FakeClock) -> None:
    """R8-S cvcfp-2: prod ra 1,79 mm/px (sai 10 lần, cụm "70/60/80/90" đọc là mm); đọc "mét-cm" cho cụm đông hơn hẳn →
    ~18,2 (tham chiếu hai AI 18,19). Ước cửa khớp, chỉ ước tường (25) lệch → `conflictInfo`, không chặn."""
    case = _R8_CASES["cvcfp-2"]
    texts = [
        TextPx(text=t, box=BoxPx(x_min=a, y_min=b, x_max=c, y_max=d), confidence=0.9, span_px=span)
        for t, a, b, c, d, span in case["texts"]
    ]
    doors = [
        DetectionPx(label="door", box=BoxPx(x_min=a, y_min=b, x_max=c, y_max=d), confidence=0.8)
        for a, b, c, d in case["doors"]
    ]
    built = build_wrapped(
        walls=[_wall(*row) for row in case["walls"]],
        detections=doors,
        texts=texts,
        fallback_mm_per_px=Decimal(1),
        clock=fake_clock,
        width_px=1318,
        height_px=1229,
    )
    assert built.scale_basis == "chain"
    assert abs(float(built.scale_mm_per_px) / 18.19 - 1) <= 0.01
    assert built.scale_checks == {}
    decision = built.scale_decision
    assert (decision["status"], decision["reason"]) == ("conflictInfo", "measuredOverEstimates")
    assert set(decision["sources"]) == {"chain", "door", "wallThickness"}


def test_chain_samples__metric_reading_needs_a_larger_cluster() -> None:
    """Số mm trần (VN) giữ cách đọc prod: hoà cụm giữa mm và "mét-cm" → mm; chữ có đơn vị đọc như nhau."""

    def text(value: str, span: float) -> TextPx:
        return TextPx(text=value, box=BoxPx(x_min=0, y_min=0, x_max=30, y_max=10), confidence=0.9, span_px=span)

    plain = [text("3300", 330), text("1200", 120), text("4500", 450)]
    assert [s.real_length_mm for s in build_module._chain_samples(plain)] == [3300, 1200, 4500]
    mixed = [text("3.30", 330), text("1.20", 120), text("45", 45)]
    assert [s.real_length_mm for s in build_module._chain_samples(mixed)] == [3300, 1200, 450]
    assert build_module._metric_mm("3,5 m") == 3500


@pytest.mark.parametrize(
    ("basis", "chosen", "door", "wall", "expected"),
    [
        ("chain", 10.0, 10.5, 13.0, ("conflictInfo", "measuredOverEstimates")),
        ("chain", 10.0, None, 20.0, ("conflictInfo", "measuredOverEstimates")),
        ("chain", 1.8, 18.8, 19.5, ("conflictBlocking", "estimatesAgainstMeasured")),
        ("chain", 10.0, 10.5, 11.0, None),
        ("chain", 13.9, 12.7, 15.2, ("conflictInfo", "measuredOverEstimates")),
        ("door", 7.0, 7.0, 17.0, ("insufficientEvidence", "doorOverWall")),
        ("door", 10.0, 10.0, 11.0, None),
        ("wallThickness", 15.0, None, 15.0, None),
        ("default", 5.0, 1.0, 50.0, None),
    ],
)
def test_decision__flags_every_source_spread_over_15_percent(
    basis: Any, chosen: float, door: float | None, wall: float, expected: tuple[str, str] | None
) -> None:
    """R8 1b: nguồn lệch > 15 % luôn có trạng thái; chặn chỉ khi hai ước khớp nhau mà cùng chống tỉ lệ đo."""
    decision = build_module._decision(basis, chosen, door, wall, (), ())
    assert (None if not decision else (decision["status"], decision["reason"])) == expected


def test_build_layer__estimate_conflicts_say_insufficient_evidence(fake_clock: FakeClock) -> None:
    """R8 1b: ba ca B sập — ước cửa lệch ước tường > 15 % → `insufficientEvidence` (cis-000: cụm một cánh; cis-014,
    cis-351: giữ ước cửa) và vẫn chặn qua `estimateSpread`."""
    reasons = {name: _r6_case(name, fake_clock)[0] for name in ("cis-000", "cis-014", "cis-351")}
    assert {name: built.scale_decision["reason"] for name, built in reasons.items()} == {
        "cis-000": "singleLeafCluster",
        "cis-014": "doorOverWall",
        "cis-351": "doorOverWall",
    }
    assert all(built.scale_decision["status"] == "insufficientEvidence" for built in reasons.values())
    assert all("estimateSpread" in built.scale_checks for built in reasons.values())
