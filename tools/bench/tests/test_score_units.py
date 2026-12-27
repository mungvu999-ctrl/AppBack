"""Đơn vị nhỏ của bộ chấm: hình học, mức Đ/C/T, đọc đáp án, báo cáo, CLI. Dữ liệu tổng hợp."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from tools.bench.score import __main__ as score_cli
from tools.bench.score import io as score_io
from tools.bench.score import report
from tools.bench.score.case import build_case
from tools.bench.score.engine import score_case
from tools.bench.score.geometry import band, count_crit, inside, sample, seg_dist, self_cross
from tools.bench.score.openings import _host_length
from tools.bench.score.reliability import _broken, has_nonfinite
from tools.bench.score.verdict import finalize, is_silent, verdict_of
from tools.bench.score.walls import wall_marks

# Fixture `synth_root` dùng chung (luật cổng: chỉ một conftest.py ở gốc repo).
pytest_plugins = ["tools.bench.tests.fixtures"]


def test_band_thresholds() -> None:
    """Đ trong ngưỡng tốt, C trong ngưỡng cảnh báo, T ngoài; None = không đo được."""
    assert [band(v, 1, 2) for v in (0.5, 1, 1.5, 2, 3)] == ["Đ", "Đ", "C", "C", "T"]
    assert band(None, 1, 2) == "—"


def test_count_crit() -> None:
    """Lệch ≤ 1 và ≥ 70 % -> Đ; đáp án không chắc nới thêm 1; không đáp án -> "—"."""
    assert count_crit(3, None, True) == "—"
    assert count_crit(3, 3, True) == "Đ"
    assert count_crit(1, 3, True) == "C"  # lệch 2: quá 1 nhưng chưa quá 2
    assert count_crit(0, 4, True) == "T"
    assert count_crit(4, 3, True) == "Đ"
    assert count_crit(5, 3, True) == "C"
    assert count_crit(2, 3, False) == "C"  # đáp án không chắc nới ngưỡng nhưng thiếu quá 30 %
    assert count_crit(8, 3, True) == "T"


def test_seg_dist_and_sample() -> None:
    """Khoảng cách điểm-đoạn; không có đoạn -> vô cực; lấy mẫu cách ≤ step."""
    segs = np.array([[0.0, 0.0, 10.0, 0.0]])
    d = seg_dist(np.array([[5.0, 3.0], [-4.0, 0.0]]), segs)
    assert d.tolist() == [3.0, 4.0]
    assert np.isinf(seg_dist(np.array([[1.0, 1.0]]), np.zeros((0, 4)))).all()
    assert len(sample(segs, 5)) == 3
    assert sample(np.zeros((0, 4))).shape == (0, 2)


def test_polygon_helpers() -> None:
    """Điểm trong đa giác, đa giác tự cắt hay không."""
    sq = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]
    assert inside((2, 2), sq)
    assert not inside((5, 2), sq)
    assert not self_cross(sq)
    assert self_cross([(0.0, 0.0), (4.0, 4.0), (4.0, 0.0), (0.0, 4.0)])


@pytest.mark.parametrize(
    ("kind", "height", "mark"),
    [
        ("envelope", 3300, "Đ"),
        ("partition", 300, "Đ"),
        ("partition", 1800, "Đ"),
        ("partition", 299, "T"),
        ("partition", 1801, "T"),
        ("envelope", 1100, "T"),
        (None, 1100, "T"),
    ],
)
def test_w3_accepts_low_partitions(synth_root: Path, kind: str | None, height: int, mark: str) -> None:
    """W3 qua `wall_marks`: chỉ tường ngăn cao 300-1800 được thấp hơn tầng, tường bao thấp vẫn trượt (NO-1088)."""
    case = build_case(score_io.Bench(synth_root, synth_root / "run"), "v-base", cal=False)
    case.walls = [{**case.walls[0], "heightMm": height, "kind": kind}, *case.walls[1:]]
    marks: dict[str, str] = {}
    wall_marks(case, marks)
    assert marks["W3"] == mark


def test_verdict_rules() -> None:
    """ĐẠT khi không T và ≤ 2 C."""
    assert verdict_of(["Đ", "C", "C"]) == "ĐẠT"
    assert verdict_of(["C", "C", "C"]) == "TRƯỢT"
    assert verdict_of(["Đ", "T"]) == "TRƯỢT"


def test_finalize_outcomes() -> None:
    """Outcome: tự động / 1 bước / trượt / "?"; chỉ ca có bước 1 mang `auto`."""
    ok, unknown = {"verdict": "ĐẠT"}, {"verdict": "?"}
    bad = {"verdict": "TRƯỢT", "c": {}, "silent": True, "silent_old": False}
    assert finalize(ok, ok)["outcome"] == "tự động"
    assert "auto" not in finalize(ok, ok)
    assert finalize(bad, dict(ok))["outcome"] == "1 bước"
    assert finalize(bad, dict(ok))["auto"] == {"c": {}, "silent": True, "silent_old": False}
    assert finalize(bad, dict(bad))["outcome"] == "trượt"
    assert finalize(bad, dict(unknown))["outcome"] == "?"


@pytest.mark.parametrize(
    ("verdict", "readiness", "silent"),
    [
        ("TRƯỢT", {"state": "ready", "reasons": []}, True),  # trượt (vd vì 3 mốc C) mà báo "Sẵn sàng"
        ("TRƯỢT", {"state": "needsReview", "reasons": ["geometrySuspect"]}, False),
        ("TRƯỢT", {"state": "notEvaluated", "reasons": []}, False),
        ("TRƯỢT", {}, False),  # lượt thất bại: không có readiness
        ("ĐẠT", {"state": "ready", "reasons": []}, False),
        ("?", {"state": "ready", "reasons": []}, False),
    ],
)
def test_silent_follows_readiness_state(verdict: str, readiness: dict[str, Any], silent: bool) -> None:
    """K-11 A1: im lặng = TRƯỢT mà `readiness.state == "ready"`; không suy từ finding hay lý do."""
    assert is_silent(verdict, cast(Any, SimpleNamespace(ready=readiness))) is silent


def test_three_warnings_ready_is_silent() -> None:
    """Ca TRƯỢT chỉ vì 3 mốc C (không T) trên tầng "ready": luật cũ bỏ sót, luật K-11 tính là im lặng."""
    marks = ["Đ", "C", "C", "C"]
    assert verdict_of(marks) == "TRƯỢT"
    assert is_silent(verdict_of(marks), cast(Any, SimpleNamespace(ready={"state": "ready"})))


def test_nonfinite_covers_thickness_and_openings() -> None:
    """Số NaN/vô cực ở bề dày tường hay ô mở cũng là R2 hỏng (NO-467)."""
    wall = {"thicknessMm": float("nan")}
    case: Any = SimpleNamespace(ops=[], walls=[wall], rooms=[], wsegs=np.zeros((1, 4)))
    assert has_nonfinite(case)
    wall["thicknessMm"] = 200.0
    case.ops = [{"offsetMm": 0.0, "widthMm": float("inf")}]
    assert has_nonfinite(case)
    case.ops = [{"offsetMm": 0.0, "widthMm": 900.0}]
    assert not has_nonfinite(case)


def test_broken_detects_non_finite_numbers() -> None:
    """R2: số không hữu hạn trong viền phòng là hỏng."""
    case: Any = SimpleNamespace(
        ops=[], walls=[], rooms=[{"wallIds": [], "outline": [{"x": float("nan"), "y": 0.0}]}], wsegs=np.zeros((0, 4))
    )
    assert _broken(case)
    case.rooms = [{"wallIds": [], "outline": [{"x": 1.0, "y": 0.0}]}]
    assert not _broken(case)


def test_host_length_without_host_wall() -> None:
    """Ô mở không có tường chủ: chiều dài 0."""
    case: Any = SimpleNamespace(wall_by={}, k=1.0)
    assert _host_length(case, {"wallId": "x"}) == 0.0


def test_scaled_helpers_skip_missing_centres() -> None:
    """Đổi pixel bỏ qua phòng/ô mở không có tâm và đáp án tổng thiếu px."""
    key: dict[str, Any] = {
        "mm_per_px": 2.0, "plan_bbox_px": None, "rooms": [{"center_px": None}], "openings": [{"center_px": [2, 4]}],
        "overall": [{"axis": "x", "px0": None, "px1": 4}],
    }  # fmt: skip
    score_io._scaled(key, 2.0)
    assert key["mm_per_px"] == 1.0
    assert key["openings"][0]["center_px"] == [4, 8]
    assert key["overall"][0] == {"axis": "x", "px0": None, "px1": 8}
    base: dict[str, Any] = {"mm_per_px": None, "plan_bbox_px": None, "rooms": [{"center_px": None}], "openings": []}
    score_io._scaled_base(base, 2.0)
    assert base["rooms"] == [{"center_px": None}]


def test_match_offset_edge_cases() -> None:
    """Ảnh trang lớn hơn ảnh gốc -> None; cùng cỡ -> (0, 0); mẩu khớp -> đúng độ lệch; không khớp -> None."""
    rs = np.random.RandomState(3)
    big = rs.randint(0, 255, (120, 140)).astype(np.float32)
    assert score_io.match_offset(big, big[:100, :100]) is None
    assert score_io.match_offset(big, big) == (0, 0)
    assert score_io.match_offset(big[7:107, 5:125], big) == (5, 7)
    other = rs.randint(0, 255, (100, 120)).astype(np.float32)
    assert score_io.match_offset(other, big) is None


def test_group_rows_skip_empty_groups() -> None:
    """Bảng nhóm chỉ in nhóm có ca."""
    res = [{"group": "A", "outcome": "tự động", "silent": False}, {"group": "A", "outcome": "trượt", "silent": True}]
    rows = report._group_rows(res)
    assert len(rows) == 1
    assert rows[0].startswith("| A | 2 | 1 | 0 | 1 | 1 | 1 |")


def test_cli_writes_outputs(synth_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI chấm: ghi score.md/json và phiếu thẩm mỹ (không ghi đè phiếu đã có), in bảng ra stdout."""
    run = tmp_path / "run"
    run.mkdir()
    ids = ["v-base", "v-no-walls"]
    for cid in ids:
        (run / cid).mkdir()
        for f in (synth_root / "run" / cid).iterdir():
            (run / cid / f.name).write_bytes(f.read_bytes())
    offsets = tmp_path / "off.json"
    offsets.write_text(json.dumps({"v-base": [12, 9]}), encoding="utf-8")
    assert score_cli.main([str(run), "--root", str(synth_root), "--offsets", str(offsets)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Chấm run")
    res = json.loads((run / "score.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in res] == ids
    sheet = run / "tham-my.csv"
    assert "v-base" in sheet.read_text(encoding="utf-8-sig")
    sheet.write_text("giữ nguyên", encoding="utf-8")
    assert score_cli.main([str(run), "--root", str(synth_root)]) == 0
    assert sheet.read_text(encoding="utf-8") == "giữ nguyên"


def test_cli_requires_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Không có `--root` lẫn BENCH_ROOT: báo lỗi cấu hình rõ ràng."""
    from tools.bench.config import ConfigError

    monkeypatch.delenv("BENCH_ROOT", raising=False)
    with pytest.raises(ConfigError, match="BENCH_ROOT"):
        score_cli.main([str(tmp_path)])


def test_nonfinite_case_scores_without_crash(synth_root: Path) -> None:
    """NaN/vô cực trong layer: ca ra R2 T, TRƯỢT, chỉ chấm R1-R3, không sập cả lượt (NO-467)."""
    bench = score_io.Bench(synth_root, synth_root / "run")
    for cid in ("v-nan-wall", "v-inf-opening"):
        r = score_case(bench, cid)
        assert r["c"] == {"R1": "Đ", "R2": "T", "R3": "—"}, cid
        assert r["verdict"] == "TRƯỢT"
        assert r["info"]["nonfinite"] is True
        assert r["silent"] is True  # readiness vẫn "ready"


def test_leaked_point_matches_its_cell(synth_root: Path) -> None:
    """Nhãn phòng ngoài lưới không làm lệch điểm bị lũ của phòng khác (NO-466)."""
    bench = score_io.Bench(synth_root, synth_root / "run")
    plain = score_case(bench, "v-half-open")["info"]["W1_leaked_mm"]
    shifted = score_case(bench, "v-half-open-offgrid")["info"]["W1_leaked_mm"]
    assert plain
    assert shifted == plain


def test_review_wrong_place_is_not_silent(synth_root: Path) -> None:
    """TRƯỢT mà tầng đã "Cần xem lại": luật K-11 không im lặng; cột `silent_old` giữ kết quả luật cũ."""
    r = score_case(score_io.Bench(synth_root, synth_root / "run"), "v-review-wrong-place")
    assert r["verdict"] == "TRƯỢT"
    assert (r["silent"], r["silent_old"]) == (False, True)
