"""Đọc chữ mái của cả bộ (NHA-05b, thiết kế §2.C Câu 6): độ dốc, vật liệu, độ vươn, mái Mansard và chữ thoát nước.

Nguồn là chữ OCR của các hình mặt bằng mái và các mặt cắt. Mỗi nguồn cho nhiều nhất một trị số dốc; hai nguồn lệch nhau
là việc của lớp trên (`building`, luật M-03). Trị số dốc là cả dòng chữ (`i=30%`), hoặc số độ / phần trăm nằm trong một
ghi chú có từ mái ("MÁI HIÊN NGÓI TRƯỚC, DỐC 25°", ROOF-HIP): OCR hay sót nhãn `i = 25°` nhỏ. Chưa đọc cốt đỉnh mái
hay cốt parapet: muốn ghép từ khoá với con số phải biết vị trí trên hình, và chưa có bộ thật nào để đo cách ghép (nợ
ghi ở `changes/NHA-05b.md`).
"""

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from packages.domain.drawing_set.level_words import level_role
from packages.domain.drawing_set.levels import levels_from_texts
from packages.domain.drawing_set.proposal import SectionView
from packages.domain.drawing_set.slope import Slope, parse_slope
from packages.domain.drawing_set.titles import OcrText, fold

type RoofSource = Literal["roofPlan", "section"]
type Material = Literal["tile", "metal", "shingle"]

# Phải có "MÁI"/"LỢP" đứng trước: bỏ dấu thì "ngồi" trùng "ngói", "tồn" trùng "tôn". Bỏ sót đỡ hại hơn nhận nhầm.
_MATERIALS: Final[tuple[tuple[Material, re.Pattern[str]], ...]] = (
    ("tile", re.compile(r"\b(?:MAI|LOP) NGOI\b|\bROOF(?:ING)? TILES?\b|\bTILE ROOF(?:ING)?\b")),
    ("metal", re.compile(r"\b(?:MAI|LOP) TON\b|\bMETAL ROOF(?:ING)?\b")),
    ("shingle", re.compile(r"\bSHINGLES?\b")),
)
_ROOF_WORD: Final = re.compile(r"\b(?:MAI|NGOI|ROOF(?:ING)?)\b")
# Chỉ độ và phần trăm: `1:12` trong ghi chú thường là dốc của ram, không phải mái.
# Biên hai đầu: "GÓC 135°" không phải 35°, "60°C" không phải 60°.
_NOTED_SLOPE: Final = re.compile(r"(?<![\d.,])\d{1,2}(?:[.,]\d{1,2})?\s*[%°º](?!\w)")
_DRAIN: Final = re.compile(r"\bDRAINS?\b|\bSCUPPERS?\b")
# "ĐUA 900", "vươn mái 1000 mm": số mm ngay sau từ. "MÁI ĐUA +7.500" là cốt (dấu +, phần lẻ) nên không khớp.
_OVERHANG: Final = re.compile(r"\b(?:DUA|VUON)(?: MAI)?(?: RA)? ?(\d{3,4})(?: ?MM)?(?!\d|[.,]\d)")
_OVERHANG_MM: Final = (100, 2500)
"""Dải độ vươn mái nhận được (mm): ngoài dải là số khác ghi cạnh chữ "đua" (cốt, kích thước tổng)."""
_DRAIN_ROLES: Final = frozenset({"parapet", "gutter"})
_DRAIN_FALL: Final = math.tan(math.radians(5))
"""Dốc tới 5° là dốc thoát nước (`i = 2%`) hay mái gần bằng: chỉ dùng khi nguồn không ghi độ dốc mái nào lớn hơn."""
_SLAB: Final = re.compile(r"\s*(?:SAN )?MAI (?:BTCT|BANG)\b")
_CANOPY: Final = 0.15
"""Tờ mái ghi "MÁI BTCT", "MÁI BẰNG" thì dốc tới 15 %, ghi không nhiều hơn số nhãn ấy cùng dốc thoát nước, là của mái
nhựa, mái tôn che sân phơi, không phải của mái chính."""
_MAX_PITCH: Final = math.tan(math.radians(60))
"""Dốc trên 60° là mặt dưới của mái Mansard (72°), không phải độ dốc của mái hai hay bốn dốc."""
_STEEP_DEG: Final = (60.0, 85.0)  # sườn Mansard: trên `_MAX_PITCH`, dưới trần độ dốc của Pascal (trên đó là nét đứng)
_MANSARD: Final = re.compile(r"\bMANSARD\b")  # "chân mái Mansard" trên mặt cắt, ghi chú hình mái hay tờ mái
# Nhãn sườn Mansard `i = 72°` OCR đọc méo ở cỡ chữ nhỏ (NO-998, can03: "=72*", "1= 72"): còn dấu "=", mất "i" hay dấu
# độ. Chỉ dùng khi bộ có chữ Mansard và trị số nằm trong `_STEEP_DEG`: một mình "= 72" có thể là số khác.
_STEEP_MARK: Final = re.compile(r"[I1L|]?\s*=\s*(\d{2})(?:[.,]\d)?\s*[°º*O]?")
_SOURCES: Final[tuple[RoofSource, ...]] = ("roofPlan", "section")  # thứ tự trả về: hình mái trước


@dataclass(frozen=True, slots=True)
class PitchRead:
    """Trị số dốc của một nguồn, kèm các hình đọc ra nó (mặt cắt chưa mang id nên để rỗng)."""

    slope: Slope
    source: RoofSource
    view_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MaterialRead:
    """Vật liệu mái đọc bằng từ khoá, kèm nguồn và hình."""

    material: Material
    source: RoofSource
    view_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OverhangRead:
    """Độ vươn mái (mm) ghi bằng chữ trên một nguồn ("ĐUA 900"), kèm nguồn và hình."""

    mm: int
    source: RoofSource
    view_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MansardRead:
    """Chữ "Mansard" trên một nguồn, kèm độ dốc sườn dưới (độ) khi bộ ghi một dốc trên 60° (`None` khi không ghi) và
    nguồn, hình của nhãn dốc đó (`pitch_from`), và dốc phần trên: dốc chính của nguồn đầu tiên trong các dốc tới 60°,
    kể cả dốc thoát nước của mái bằng trên đỉnh."""

    pitch_deg: float | None
    source: RoofSource
    view_ids: tuple[str, ...]
    upper: PitchRead | None = None
    pitch_from: tuple[RoofSource, tuple[str, ...]] | None = None


@dataclass(frozen=True, slots=True)
class RoofReading:
    """Những gì chữ của bộ nói về mái: độ dốc theo nguồn, vật liệu, có chữ thoát nước không, và các hình mái."""

    pitches: tuple[PitchRead, ...]
    material: MaterialRead | None
    drains: bool
    roof_view_ids: tuple[str, ...]
    overhang: OverhangRead | None = None
    mansard: MansardRead | None = None


def _rank(slope: Slope) -> tuple[bool, float]:
    """Khoá chọn trị số của một nguồn: rõ thắng nhập nhằng, rồi dốc hơn thắng."""
    return (not slope.ambiguous, slope.rise_over_run)


def _slope(text: str, folded: str) -> Slope | None:
    """Trị số dốc của một dòng chữ: cả dòng là độ dốc (`parse_slope`), hoặc ghi chú có từ mái kèm số độ / phần trăm
    (lấy trị số dốc nhất). Ghi chú không có từ mái ("polycarbonate, dốc 2% ra trước", "ram dốc 10%") không tính."""
    whole = parse_slope(text)
    if whole is not None or _ROOF_WORD.search(folded) is None:
        return whole
    noted = [slope for found in _NOTED_SLOPE.finditer(text) if (slope := parse_slope(found[0])) is not None]
    return max(noted, key=_rank, default=None)


def _main_slope(reads: Sequence[PitchRead]) -> PitchRead | None:
    """Độ dốc của mái chính trong một nguồn: trị số ghi nhiều lần nhất (mỗi mặt mái một nhãn), hoà thì dốc nhất.

    Không lấy thẳng trị số dốc nhất: hồi nhà 49° hay mái chòi 37° chỉ ghi một hai lần cạnh mái chính 30°. Trị số chắc
    (không `ambiguous`) luôn thắng; không có dốc nào trên `_DRAIN_FALL` thì lấy dốc thoát nước. Nguồn chỉ ghi mặt
    Mansard và dốc thoát nước thì trả `None`: sườn Mansard đọc riêng (`MansardRead`), không lấy 2% làm dốc mái.
    """
    sloped = [read for read in reads if read.slope.rise_over_run > _DRAIN_FALL]
    pitched = [read for read in sloped if read.slope.rise_over_run <= _MAX_PITCH] if sloped else reads
    times = Counter(round(read.slope.rise_over_run, 3) for read in pitched)
    return max(
        pitched,
        key=lambda read: (not read.slope.ambiguous, times[round(read.slope.rise_over_run, 3)], _rank(read.slope)),
        default=None,
    )


def _degrees(slope: Slope) -> float:
    """Góc (độ) của một độ dốc."""
    return math.degrees(math.atan(slope.rise_over_run))


def _overhang(folded: str) -> int | None:
    """Số mm của độ vươn ghi trong một dòng chữ đã bỏ dấu, trong dải `_OVERHANG_MM`; không có → `None`."""
    found = _OVERHANG.search(folded)
    mm = None if found is None else int(found[1])
    return mm if mm is not None and _OVERHANG_MM[0] <= mm <= _OVERHANG_MM[1] else None


def _of_slab(reads: list[PitchRead], labels: int) -> list[PitchRead]:
    """Nguồn có `labels` nhãn mái bằng bê tông mà dốc còn lại chỉ là mái che nhẹ (`_CANOPY`) → chỉ các dốc thoát nước;
    không thì giữ nguyên."""
    drains = [read for read in reads if read.slope.rise_over_run <= _DRAIN_FALL]
    steepest = max((read.slope.rise_over_run for read in reads), default=0.0)
    return drains if steepest <= _CANOPY and 0 < labels >= len(reads) - 2 * len(drains) else reads


def read_roof(
    roof_views: Mapping[str, Sequence[OcrText]],
    sections: Sequence[SectionView],
    sheets: Mapping[str, Sequence[OcrText]] | None = None,
) -> RoofReading:
    """Đọc chữ mái từ các hình mặt bằng mái (`mã hình → chữ`) và các mặt cắt; `sheets` (`mã hình → chữ cả tờ`) chỉ để
    tìm độ vươn khi hình mái không ghi: "đua 900" hay nằm ở cột ghi chú của tờ, ngoài khung hình (NO-996), và chữ
    Mansard (NO-995). Mansard lấy nguồn đầu tiên ghi chữ đó, độ dốc sườn là dốc lớn nhất trong (60°, 85°) của mọi nguồn,
    kể cả nhãn sườn OCR đọc méo ("=72*", NO-998).

    shortcut: mỗi nguồn lấy một độ dốc (`_main_slope`), và vật liệu là từ khoá gặp đầu tiên; nhà có hai mái khác độ
    dốc hoặc khác vật liệu sẽ bị gộp. Tách theo từng mái khi có mái nhiều cấp (NHA-11).
    """
    pages: list[tuple[RoofSource, tuple[str, ...], Sequence[OcrText]]] = [
        ("roofPlan", (view_id,), texts) for view_id, texts in roof_views.items()
    ]
    pages += [("section", (), section.texts) for section in sections]
    found: dict[RoofSource, list[PitchRead]] = {source: [] for source in _SOURCES}
    material: MaterialRead | None = None
    overhang: OverhangRead | None = None
    mansard: tuple[RoofSource, tuple[str, ...]] | None = None
    steep: list[tuple[float, RoofSource, tuple[str, ...]]] = []  # nhãn sườn méo (`_STEEP_MARK`), rồi dốc đọc được
    drains = False
    slabs: Counter[RoofSource] = Counter()  # số nhãn mái bằng bê tông của mỗi nguồn
    for source, view_ids, texts in pages:
        ground = max((mark.y for mark in levels_from_texts(texts)), default=math.inf)
        for item in texts:
            folded = fold(item.text)
            slope = _slope(item.text, folded)
            if slope is not None and source == "section" and slope.ambiguous:
                slope = None  # `1:2`, `1:5` trên mặt cắt thường là tỉ lệ của chi tiết
            if slope is not None and source == "section" and slope.notation == "in_12" and item.box[1] > ground:
                slope = None  # dưới cốt thấp nhất là khung tên: "12 / 12" là số tờ, không phải dốc 45°
            if slope is not None:
                found[source].append(PitchRead(slope, source, view_ids))
            name = next((name for name, pattern in _MATERIALS if pattern.search(folded)), None)
            if material is None and name is not None:
                material = MaterialRead(name, source, view_ids)
            if overhang is None and (mm := _overhang(folded)) is not None:
                overhang = OverhangRead(mm, source, view_ids)
            if mansard is None and _MANSARD.search(folded) is not None:
                mansard = source, view_ids
            if slope is None and (mark := _STEEP_MARK.fullmatch(folded.strip())) is not None:
                steep.append((float(mark[1]), source, view_ids))
            slabs[source] += _SLAB.match(folded) is not None
            drains = drains or level_role(item.text) in _DRAIN_ROLES or _DRAIN.search(folded) is not None
    for view_id, texts in (sheets or {}).items():
        folded_sheet = [fold(item.text) for item in texts]
        sheet_mm = next((mm for folded in folded_sheet if (mm := _overhang(folded)) is not None), None)
        if overhang is None and sheet_mm is not None:
            overhang = OverhangRead(sheet_mm, "roofPlan", (view_id,))
        if mansard is None and any(_MANSARD.search(folded) is not None for folded in folded_sheet):
            mansard = "roofPlan", (view_id,)
    found = {source: _of_slab(reads, slabs[source]) for source, reads in found.items()}
    pitches = tuple(main for source in _SOURCES if (main := _main_slope(found[source])) is not None)
    steep += [(_degrees(read.slope), read.source, read.view_ids) for reads in found.values() for read in reads]
    best = max(
        (item for item in steep if _STEEP_DEG[0] < item[0] < _STEEP_DEG[1]), key=lambda item: item[0], default=None
    )
    gentle = ([read for read in found[source] if read.slope.rise_over_run <= _MAX_PITCH] for source in _SOURCES)
    upper = next((main for reads in gentle if (main := _main_slope(reads)) is not None), None)
    read = None
    if mansard is not None:
        pitch_deg, pitch_from = (None, None) if best is None else (round(best[0], 1), (best[1], best[2]))
        read = MansardRead(pitch_deg, *mansard, upper=upper, pitch_from=pitch_from)
    return RoofReading(pitches, material, drains, tuple(roof_views), overhang, read)
