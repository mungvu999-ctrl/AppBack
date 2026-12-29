"""Quyết định của người duyệt trên đề xuất ngôi nhà (NHA-06b, thiết kế §2.E): mô hình lưu, cách áp, lý do chặn.

`Decisions` là phần `decisions` của cột JSONB `drawing_sets.building`: số người duyệt nhập cho từng tầng và từng mái
(khoá là `levelRef` = mã hình mặt bằng), nguồn đã chọn cho từng mâu thuẫn, các cảnh báo đã xem. `decide` tính đề xuất
kèm quyết định; `blockers` liệt kê những gì còn chặn xác nhận (N60). Dải hợp lệ của từng con số do tầng API kiểm lúc
nhận (N59); ở đây chỉ giữ kiểu dữ liệu để JSONB hỏng bị từ chối ngay lúc đọc.
"""

import hashlib
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from typing import Final

from pydantic import Field

from packages.core.text import nfc
from packages.domain.drawing_set.building import BuildingProposal, Source, UnitCounts, propose_building
from packages.domain.drawing_set.proposal import HouseView, SectionView
from packages.domain.drawing_set.roof_sheet import SheetCheck
from packages.domain.drawing_set.rules import RuleHit
from packages.domain.drawing_set.titles import OcrText
from packages.domain.spatial.model import DomainModel
from packages.domain.spatial.roof_build import RoofForm

ROOF_FIELDS: Final = (
    "form",
    "pitch_deg",
    "upper_pitch_deg",
    "quarter_turns",
    "eave_elevation_mm",
    "ridge_elevation_mm",
    "overhang_mm",
    "parapet_mm",
    "material",
)
"""Các trường của `RoofSpec` người duyệt sửa được; tên trùng tên trường của `RoofDecision`."""


class LevelDecision(DomainModel):
    """Cốt và chiều cao người duyệt nhập cho tầng của hình `level_ref`; trường rỗng = giữ giá trị đang đề xuất."""

    level_ref: str
    elevation_mm: int | None = None
    height_mm: int | None = None


class RoofDecision(DomainModel):
    """Mái của tầng có hình `level_ref`: các trường người duyệt nhập, hoặc `skip` = "không dựng mái, tôi tự vẽ"."""

    level_ref: str
    skip: bool = False
    form: RoofForm | None = None
    pitch_deg: float | None = None
    upper_pitch_deg: float | None = None
    quarter_turns: int | None = None
    eave_elevation_mm: int | None = None
    ridge_elevation_mm: int | None = None
    overhang_mm: int | None = None
    parapet_mm: int | None = None
    material: str | None = None


class Decisions(DomainModel):
    """Mọi quyết định của người duyệt cho một bộ. `picks`: khoá mâu thuẫn → nguồn đã chọn. `seen`: khoá (`hit_key`)
    của các cảnh báo người duyệt đã bấm "Đã xem"."""

    levels: tuple[LevelDecision, ...] = ()
    roofs: tuple[RoofDecision, ...] = ()
    picks: dict[str, Source] = Field(default_factory=dict)
    seen: tuple[str, ...] = ()


def decide(
    decisions: Decisions | None,
    views: Sequence[HouseView],
    sections: Sequence[SectionView] = (),
    *,
    roofs: Sequence[HouseView] = (),
    storey_nos: Mapping[str, int] | None = None,
    existing: Mapping[str, int] | None = None,
    units: UnitCounts | None = None,
    targeted: Collection[str] = (),
    hip_views: Sequence[str] = (),
    roof_sheets: Mapping[str, Sequence[OcrText]] | None = None,
    roof_check: SheetCheck | None = None,
) -> BuildingProposal:
    """Đề xuất cho cả nhà tính kèm quyết định của người duyệt (`None` = chưa có quyết định nào: đề xuất của máy).

    `storey_nos`: số tầng người duyệt đặt cho từng hình ở N59 (cột của hình, không thuộc `Decisions`; NHA-20).
    `existing`: hình → cốt đang lưu của tầng có sẵn mà hình được gán; `units`: bằng chứng hệ đơn vị của cả bộ đã lưu
    lúc phân tích (NO-702); `targeted`: mặt bằng đã có đích tầng (BUG-67); `hip_views`: hình mái có nét hip;
    `roof_sheets`: chữ cả tờ của hình mái (độ vươn, NO-996); `roof_check`: khối mái chưa chắc. Tất cả như
    ở `propose_building`.

    Quyết định trỏ tới hình không còn trong `views` bị bỏ qua ở đây; `blockers` báo nó để N60 từ chối.
    """
    chosen = decisions or Decisions()
    edits = {
        roof.level_ref: {name: value for name in ROOF_FIELDS if (value := getattr(roof, name)) is not None}
        for roof in chosen.roofs
    }
    return propose_building(
        views,
        sections,
        roofs=roofs,
        storey_nos=storey_nos,
        picks=chosen.picks,
        levels={level.level_ref: (level.elevation_mm, level.height_mm) for level in chosen.levels},
        roof_edits=edits,
        skip_roofs={roof.level_ref for roof in chosen.roofs if roof.skip},
        existing=existing,
        units=units,
        targeted=targeted,
        hip_views=hip_views,
        roof_sheets=roof_sheets,
        roof_check=roof_check,
    )


KEY_MAX: Final = 200
"""Khoá dài hơn mức này (luật kèm nhiều hình, như M-18 với nhiều hình mái) được thay bằng băm, để luôn gửi lại được."""


def _printable(part: object) -> str:
    """`part` thành chuỗi NFC không còn ký tự điều khiển (Cc) — tập con của mẫu `PRINTABLE` ở tầng API."""
    return "".join(ch for ch in nfc(str(part)) if unicodedata.category(ch) != "Cc")


def hit_key(hit: RuleHit) -> str:
    """Khoá của một vi phạm: mã, các hình, các số liệu. Số liệu đổi thì khoá đổi, nên cảnh báo phải được xem lại.

    Máy chủ phát khoá này trên dây (`violations[].key`) và client gửi lại nguyên văn trong `seen`; client không tự
    ghép, vì số thực in ra khác nhau giữa các ngôn ngữ (`30.0` so với `30`). Khoá quá `KEY_MAX` ký tự thành
    `<mã>|sha256:<băm>`. Mỗi phần được NFC và bỏ ký tự điều khiển (Cc) trước khi ghép (NO-605): giá trị có thể là
    chữ OCR thô (M-19 giữ nguyên chữ độ dốc, kể cả xuống dòng ở cuối) mà `seen` của N59 từ chối Cc (mẫu
    `PRINTABLE`), và `seen` được NFC ở biên — khoá phát ra phải đi lại nguyên vẹn được. Ký tự vô hình không phải Cc
    (U+200B) giữ nguyên.
    """
    key = "|".join(_printable(part) for part in (hit.code, *hit.floor_refs, *hit.values))
    return key if len(key) <= KEY_MAX else f"{hit.code}|sha256:{hashlib.sha256(key.encode()).hexdigest()}"


def _unplaced_eave(roof: RoofDecision, proposal: BuildingProposal) -> bool:
    """Cốt diềm nhập cho một mái đang đề xuất mà tầng của nó chưa có cốt (NO-604): lúc ráp không đặt được diềm so với
    sàn và nó bị thay bằng chiều cao tầng, nên chặn tới khi người duyệt nhập cốt tầng (thẻ mái và dòng tầng đều hiện).

    Số mái cho hình không có mái không chặn ở đây mà là cảnh báo M-20 của đề xuất: AppFront không có ô để xoá số đó.
    """
    if roof.skip or roof.eave_elevation_mm is None or roof.level_ref not in {s.level_ref for s in proposal.roofs}:
        return False
    level = next((level for level in proposal.levels if level.level_ref == roof.level_ref), None)
    return level is None or level.elevation_mm is None


def blockers(proposal: BuildingProposal, decisions: Decisions | None) -> list[str]:
    """Những gì còn chặn xác nhận, theo thứ tự: quyết định trỏ tới hình không còn hay cốt diềm chưa đặt được
    (`decision:<hình>`, `_unplaced_eave`), mâu thuẫn chưa chọn nguồn (`conflict:<khoá>`), vi phạm mức lỗi
    (`error:<khoá>`), cảnh báo chưa xem (`warning:<khoá>`, kể cả M-20 số mái bị bỏ).

    `proposal` phải là kết quả của `decide` với chính `decisions` này. Gợi ý (`hint`) không bao giờ chặn.
    """
    chosen = decisions or Decisions()
    views = {floor.floor_id for floor in proposal.floors}
    seen = set(chosen.seen)
    refs = [level.level_ref for level in chosen.levels] + [roof.level_ref for roof in chosen.roofs]
    found = [f"decision:{ref}" for ref in refs if ref not in views]
    found += [
        f"decision:{roof.level_ref}"
        for roof in chosen.roofs
        if roof.level_ref in views and _unplaced_eave(roof, proposal)
    ]
    found += [f"conflict:{conflict.key}" for conflict in proposal.conflicts if conflict.chosen_source is None]
    found += [f"error:{hit_key(hit)}" for hit in proposal.violations if hit.level == "error"]
    found += [
        f"warning:{key}" for hit in proposal.violations if hit.level == "warning" and (key := hit_key(hit)) not in seen
    ]
    return found
