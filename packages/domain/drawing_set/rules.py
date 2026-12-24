"""Luật ghép của bộ hồ sơ viết dạng dữ liệu (NHA-05a, thiết kế §2.E và §3): bảng `RULES` và mỗi mã một hàm kiểm thuần.

Nhóm T (tầng) kiểm lúc đề xuất, khi mới có chữ và cốt. Hàm kiểm nhận số liệu trần, trả `RuleHit` (hoặc không gì); FE
viết câu tiếng Việt theo mã. Mức `error` chặn xác nhận; `warning` chặn cho tới khi người duyệt chọn nguồn hoặc bấm
"Đã xem"; `hint` chỉ hiển thị. Dung sai là số đề xuất của thiết kế, chưa hiệu chỉnh bằng số đo.

Nhóm M (mái, NHA-05b) gồm các luật kiểm lúc đề xuất, cộng M-04 kiểm lúc ráp (NHA-07a, cần kích thước mái đã dựng)
và M-14 kiểm lúc ráp mái tầng thấp (NHA-12).
Các luật M lúc ráp còn lại không có hàm ở đây: M-08 nằm trong `roof_rects`, M-11/M-16 trong `assembly.settle`.

Nhóm X (chồng tầng, NHA-11a) kiểm lúc ráp trên số đo của `stacking.check_pair`. X-04, X-05 chưa có hàm: chưa kiểm được
(`stacking.UNCHECKABLE`).
"""

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from packages.domain.drawing_set.slope import MAX_PITCH_DEG
from packages.domain.spatial.model import DomainModel

type RuleLevel = Literal["error", "warning", "hint"]

HEIGHT_OK_MM: Final = (2400, 4600)  # chiều cao một tầng "còn hợp lý"; cùng dải với `heights._LOOSE`
ASSUMED_SOURCES: Final = frozenset({"default", "convention"})
"""Nguồn không đọc từ bản vẽ (mặc định, quy ước): luật T-07 đòi người duyệt xem, đề xuất coi là đoán."""
FLAT_MAX_DEG: Final = math.degrees(math.atan(0.05))  # dưới 5 % là dốc thoát nước của mái bằng, không phải mái dốc
# Độ dốc tối thiểu theo vật liệu (cao/ngang), IRC chương 9; tôn chưa có ngưỡng xác minh được nên không kiểm.
_MIN_SLOPE: Final[Mapping[str, float]] = {"tile": 2.5 / 12, "shingle": 2 / 12}
TUM_LABELS: Final = frozenset({"tum", "attic"})
EXISTING_FLOOR: Final = "existingFloor"  # dấu cuối của T-05 so với tầng có sẵn (`t05_existing_floor`)


@dataclass(frozen=True, slots=True)
class Rule:
    """Một luật ghép: mã, mức khi vi phạm, dung sai (mm) nếu luật có."""

    code: str
    level: RuleLevel
    tolerance: int | None = None


class RuleHit(DomainModel):
    """Một lần vi phạm: mã luật, mức, các hình liên quan và số liệu để FE viết câu."""

    code: str
    level: RuleLevel
    floor_refs: tuple[str, ...]
    values: tuple[int | float | str, ...]  # mm giữ nguyên số nguyên; số thực chỉ dùng cho độ dốc (độ)


RULES: Final[Mapping[str, Rule]] = {
    rule.code: rule
    for rule in (
        Rule("T-01", "error", 50),  # chồng lấn là lỗi; hở cùng dung sai chỉ là cảnh báo
        Rule("T-02", "warning"),
        Rule("T-03", "warning"),
        Rule("T-04", "error"),  # không có hàm ở đây: N60 (`confirm._plan`) trả 422 khi hai hình cùng một tầng đích
        Rule("T-05", "warning", 250),
        Rule("T-06", "warning"),
        Rule("T-07", "warning"),
        Rule("M-02", "warning", 100),  # diềm không cao hơn sàn là lỗi
        Rule("M-03", "warning", 3),  # độ
        Rule("M-04", "warning", 300),
        Rule("M-05", "warning"),
        Rule("M-06", "warning"),
        Rule("M-07", "hint"),
        Rule("M-09", "hint"),
        Rule("M-14", "hint", 1500),  # mm: phần tầng dưới hở rộng hơn mức này mới là mái tầng thấp (NHA-12)
        Rule("M-17", "error"),
        Rule("M-18", "warning"),
        Rule("M-19", "warning"),
        Rule("M-20", "warning"),
        Rule("M-21", "warning", 1500),  # mm: mép mái chính cách đỉnh tường gần nhất
        Rule("X-01", "warning", 1500),  # mm: ban công/console nhô ra tới mức này không phải lệch chồng tầng
        Rule("X-02", "warning", 150),  # mm: tường dưới cách đường tâm tường trên không quá mức này là gối đỡ
        Rule("X-03", "warning"),
        Rule("X-06", "warning"),
    )
}
X02_MIN_PERCENT: Final = 70  # % chiều dài tường chịu lực tầng trên phải có gối đỡ
X03_MIN_IOU: Final = 0.5
X06_MIN_CONFIDENCE: Final = 0.7


def _hit(
    code: str, refs: Sequence[str], values: Sequence[int | float | str], level: RuleLevel | None = None
) -> RuleHit:
    """`RuleHit` của một mã, mức lấy từ bảng trừ khi luật có hai mức."""
    return RuleHit(code=code, level=level or RULES[code].level, floor_refs=tuple(refs), values=tuple(values))


def t01_stack(floors: Sequence[tuple[str, int, int]]) -> list[RuleHit]:
    """T-01: cốt tầng trên = cốt tầng dưới + chiều cao tầng dưới. `floors`: `(hình, cốt, chiều cao)` mm, từ dưới lên.

    Mỗi cặp liền nhau lệch quá dung sai sinh một vi phạm kèm độ lệch (âm = tầng trên thấp hơn đỉnh tầng dưới: lỗi;
    dương = hở: cảnh báo). Không tự sửa số nào.
    """
    tolerance = RULES["T-01"].tolerance or 0
    hits: list[RuleHit] = []
    for (lower, base, height), (upper, level, _) in itertools.pairwise(floors):
        gap = level - (base + height)
        if abs(gap) > tolerance:
            hits.append(_hit("T-01", (lower, upper), (gap,), "error" if gap < 0 else "warning"))
    return hits


def t02_storey_count(plans: int, sections: int | None) -> RuleHit | None:
    """T-02: số tầng có mặt bằng khớp số tầng đọc trên thang cốt của mặt cắt (`None` = mặt cắt không nói gì)."""
    return None if sections is None or sections == plans else _hit("T-02", (), (plans, sections))


def t03_height(ref: str, height_mm: int) -> RuleHit | None:
    """T-03: chiều cao tầng nằm trong 2,4-4,6 m."""
    low, high = HEIGHT_OK_MM
    return None if low <= height_mm <= high else _hit("T-03", (ref,), (height_mm,))


def t05_sources(ref: str, values_mm: Sequence[int]) -> RuleHit | None:
    """T-05: cốt của cùng một tầng từ các nguồn cách nhau không quá 250 mm (không có giá trị nào thì không vi phạm)."""
    tolerance = RULES["T-05"].tolerance or 0
    spread = max(values_mm, default=0) - min(values_mm, default=0)
    return None if spread <= tolerance else _hit("T-05", (ref,), values_mm)


def t05_existing_floor(ref: str, drawn_mm: int, stored_mm: int) -> RuleHit | None:
    """T-05 với tầng có sẵn (NO-593): cốt đang hiệu lực của hình `ref` khớp cốt đang lưu của tầng có sẵn nó được gán
    (≤ 250 mm). Máy không tự đổi cốt tầng có sẵn (thiết kế §2.E): người duyệt bấm "Đã xem" hoặc sửa ở màn Quản lý
    tầng. Vi phạm kèm cốt bản vẽ, cốt tầng có sẵn, rồi dấu `existingFloor` để FE viết câu riêng (không bảo chọn nguồn).
    """
    clash = t05_sources(ref, (drawn_mm, stored_mm))
    return None if clash is None else _hit("T-05", (ref,), (drawn_mm, stored_mm, EXISTING_FLOOR))


def t06_units(metric: int, imperial: int) -> RuleHit | None:
    """T-06: hệ đơn vị xác định và nhất quán. Nhận số chữ đọc được của mỗi hệ; lẫn hai hệ hoặc không có gì thì hỏi."""
    return None if (metric > 0) != (imperial > 0) else _hit("T-06", (), (metric, imperial))


def t07_assumed(ref: str, field: str, source: str | None) -> RuleHit | None:
    """T-07: giá trị lấy từ mặc định/quy ước (cốt, chiều cao tầng, dạng mái, độ dốc) phải được người duyệt xem."""
    if source is None or source not in ASSUMED_SOURCES:
        return None
    return _hit("T-07", (ref,), (field, source))


def m02_eave(ref: str, eave_mm: int, wall_top_mm: int | None, *, floor_mm: int) -> RuleHit | None:
    """M-02: cốt diềm mái = đỉnh tường của tầng nó che (± 100 mm). Vi phạm kèm cốt diềm rồi đỉnh tường.

    Lệch là cảnh báo; diềm không cao hơn cốt sàn `floor_mm` của tầng đó là lỗi, vì mái sẽ nằm dưới sàn (NO-604).
    Tầng chưa có chiều cao (`wall_top_mm` rỗng) chỉ còn kiểm lỗi dưới sàn, số liệu là cốt diềm rồi cốt sàn (NO-701).
    """
    if wall_top_mm is None:
        return _hit("M-02", (ref,), (eave_mm, floor_mm), "error") if eave_mm <= floor_mm else None
    tolerance = RULES["M-02"].tolerance or 0
    if abs(eave_mm - wall_top_mm) <= tolerance:
        return None
    return _hit("M-02", (ref,), (eave_mm, wall_top_mm), "error" if eave_mm <= floor_mm else None)


def m20_orphan_roof(ref: str, fields: Sequence[str]) -> RuleHit | None:
    """M-20: số mái người duyệt nhập cho hình `ref` không được đề xuất mái thì không dùng được (NO-603).

    Hình vẫn là mặt bằng nhưng mái đã sang hình khác (tầng trên cùng đổi, hình đại diện đổi, mái tum đổi dạng): báo
    kèm tên các trường bị bỏ, cảnh báo để người duyệt "Đã xem" được — chặn hẳn thì AppFront không có ô nào để xoá số.
    """
    return _hit("M-20", (ref,), tuple(fields)) if fields else None


def m03_pitch(ref: str, degs: Sequence[float]) -> RuleHit | None:
    """M-03: độ dốc từ các nguồn (mặt bằng mái, mặt cắt) cách nhau không quá 3°."""
    tolerance = RULES["M-03"].tolerance or 0
    spread = round(max(degs, default=0) - min(degs, default=0), 1)  # 4,4 trừ 1,4 ra 3,0000000000000004
    return None if spread <= tolerance else _hit("M-03", (ref,), degs)


def m04_ridge(ref: str, ridge_mm: int, computed_mm: int) -> RuleHit | None:
    """M-04 (kiểm lúc ráp): cốt đỉnh đọc được khớp cốt đỉnh tính từ độ dốc (± 300 mm). Vi phạm kèm cốt đọc, cốt tính."""
    tolerance = RULES["M-04"].tolerance or 0
    return None if abs(ridge_mm - computed_mm) <= tolerance else _hit("M-04", (ref,), (ridge_mm, computed_mm))


def m05_form(ref: str, forms: Sequence[str]) -> RuleHit | None:
    """M-05: các nguồn nói cùng một dạng mái."""
    return None if len(set(forms)) <= 1 else _hit("M-05", (ref,), forms)


def m06_rooftop(refs: Sequence[str], label: str | None, *, sloped: bool = False) -> RuleHit | None:
    """M-06: tầng cao nhất là tum/áp mái thì hỏi về mái của nó và tấm phủ tầng dưới. `refs`: tum, rồi tầng dưới.

    `sloped`: chữ ghi mái dốc trên nhà có tum nên không mái nào được đề xuất; vi phạm kèm thêm chữ `sloped`.
    """
    if label is None or label not in TUM_LABELS:
        return None
    return _hit("M-06", refs, (label, "sloped") if sloped else (label,))


def m07_flat_drain(ref: str, form: str, *, drains: bool) -> RuleHit | None:
    """M-07: mái bằng nên có parapet hoặc thoát nước; `drains` = bộ có chữ sê nô, parapet, drain hay scupper."""
    return None if form != "flat" or drains else _hit("M-07", (ref,), ())


def m09_min_pitch(ref: str, pitch_deg: float, material: str | None) -> RuleHit | None:
    """M-09: độ dốc không thấp hơn ngưỡng tối thiểu của vật liệu. Vi phạm kèm độ dốc, ngưỡng (độ) và vật liệu."""
    minimum = _MIN_SLOPE.get(material or "")
    if material is None or minimum is None or math.tan(math.radians(pitch_deg)) >= minimum:
        return None
    return _hit("M-09", (ref,), (pitch_deg, round(math.degrees(math.atan(minimum)), 1), material))


def m17_consistent(ref: str, form: str, pitch_deg: float, eave_mm: int | None, ridge_mm: int | None) -> RuleHit | None:
    """M-17: thông số mái tự nhất quán. Vi phạm kèm tên từng điều sai.

    `ridgeBelowEave`: mái dốc mà cốt đỉnh không cao hơn cốt diềm. `pitchTooLow`: mái dốc mà độ dốc dưới 5 %.
    `pitchTooHigh`: độ dốc từ 85°.
    """
    sloped = form != "flat"
    checks = (
        ("ridgeBelowEave", sloped and eave_mm is not None and ridge_mm is not None and ridge_mm <= eave_mm),
        ("pitchTooLow", sloped and pitch_deg < FLAT_MAX_DEG),
        ("pitchTooHigh", pitch_deg >= MAX_PITCH_DEG),
    )
    failed = [name for name, bad in checks if bad]
    return _hit("M-17", (ref,), failed) if failed else None


def m18_roof_plan(roof_views: Sequence[str], form_source: str | None) -> RuleHit | None:
    """M-18: bộ có hình mặt bằng mái thì mái không được vắng (`form_source` rỗng) hay mang dạng giả định."""
    if not roof_views or (form_source is not None and form_source not in ASSUMED_SOURCES):
        return None
    return _hit("M-18", roof_views, (form_source or "none",))


def m19_ambiguous(ref: str, text: str | None) -> RuleHit | None:
    """M-19: độ dốc ghi dạng `a:b` nhập nhằng phải được người duyệt chọn cách đọc. `text`: chữ gốc, rỗng = ghi rõ."""
    return None if text is None else _hit("M-19", (ref,), (text,))


def m21_roof_sheet(
    refs: Sequence[str], doubts: Sequence[str], eave_mm: float | None = None, tops_mm: Sequence[int] = ()
) -> RuleHit | None:
    """M-21: khối mái đọc trên tờ mái có số tự khớp và được một số khác xác nhận. Vi phạm kèm tên từng điều chưa chắc.

    `level`: cao độ (không đọc được cốt, hay cốt chỉ đọc một lần, không chắc và không có trên mặt đứng, mặt cắt);
    `pitch`: độ dốc; `shape`: các khối không giải thích được hết mặt mái nhìn thấy; `unread`: tờ mái ghi mái dốc mà
    không dựng được khối nào từ nó; `eave`: mép mái chính `eave_mm` cách mọi đỉnh tường, sàn tầng trên
    `tops_mm` quá 1,5 m.
    """
    tolerance = RULES["M-21"].tolerance or 0
    far = eave_mm is not None and min((abs(eave_mm - top) for top in tops_mm), default=0) > tolerance
    found = (*doubts, *(("eave",) if far else ()))
    return _hit("M-21", refs, found) if found else None


def m14_lower_roof(refs: Sequence[str], reason: str) -> RuleHit:
    """M-14: tầng dưới rộng hơn tầng trên > 1,5 m mà máy không dựng mái tầng thấp → gợi ý vẽ tay.

    `refs`: tầng dưới, tầng trên. `reason`: vì sao máy không dựng (`SHIFT_UNTRUSTED` khi cặp mang X-06, hay mã từ chối
    hình học). Nơi gọi đã đo phần hở; hàm chỉ đóng gói vi phạm.
    """
    return _hit("M-14", refs, (reason,))


def x01_overhang(refs: Sequence[str], depth_mm: int) -> RuleHit | None:
    """X-01: tầng trên nằm trong đường bao tầng dưới, trừ phần nhô ≤ 1 500 mm. `refs`: tầng dưới, tầng trên."""
    tolerance = RULES["X-01"].tolerance or 0
    return None if depth_mm <= tolerance else _hit("X-01", refs, (depth_mm,))


def x02_support(refs: Sequence[str], percent: int, basis: str) -> RuleHit | None:
    """X-02: ≥ 70 % chiều dài tường chịu lực tầng trên có tường dưới. `basis`: loại tường tầng trên đã xét."""
    return None if percent >= X02_MIN_PERCENT else _hit("X-02", refs, (percent, basis))


def x03_stairs(refs: Sequence[str], iou: float) -> RuleHit | None:
    """X-03: ô thang hai tầng liền kề trùng nhau (IoU ≥ 0,5) sau khi áp độ dời."""
    return None if iou >= X03_MIN_IOU else _hit("X-03", refs, (iou,))


def x06_shift(refs: Sequence[str], confidence: float, conflicts: int) -> RuleHit | None:
    """X-06: độ dời chồng tầng đủ tin — độ tin ≥ 0,7 và không đầu mối độc lập nào xung đột (`StackResult.conflict`).

    Vi phạm thì người dùng tự căn tầng, và không được sinh mái tầng thấp từ độ dời này (NHA-12).
    """
    return None if confidence >= X06_MIN_CONFIDENCE and conflicts == 0 else _hit("X-06", refs, (confidence, conflicts))
