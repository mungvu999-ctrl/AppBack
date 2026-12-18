"""Kết quả ráp nhà của từng tầng và luật không ghi đè mái (NHA-07a, thiết kế §2.E; luật M-11, M-16).

Phần thuần của tác vụ `drawing_set.assemble`: hình dạng lưu ở `drawing_sets.building.assembly`, id tất định của mái
máy dựng, dấu vân của nó, và `settle` — quyết định danh sách mái của tầng sau một lượt ráp. Tầng API
(`apps/api/drawing_sets/assembly.py`) gọi `settle` dưới khoá dòng tài liệu tầng, nên mọi điều kiện ở đây đọc đúng
trạng thái đang ghi. Dựng hình (đường bao, chữ nhật) không nằm ở đây vì cần shapely.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import ConfigDict, JsonValue

from packages.domain.drawing_set.building import LevelSpec, RoofSpec
from packages.domain.drawing_set.rules import RuleHit
from packages.domain.drawing_set.titles import fold
from packages.domain.spatial.model import DomainModel, Roof

type AssemblyCode = Literal[
    "BUILT",
    "NO_WALLS",
    "ROOF_SHAPE_COMPLEX",
    "ROOF_KEPT",
    "ROOF_STALE",
    "USER_REMOVED",
    "SHIFT_UNTRUSTED",
    "NO_LOWER_ROOF",
    "MAIN_ROOF_PRESENT",
    "OUT_OF_SCOPE",
    "FAILED",
]
"""`BUILT`: tầng mang mái máy dựng còn khớp tường. `NO_WALLS`: lượt chạy hỏng hoặc tầng chưa có phòng/tường.
`ROOF_SHAPE_COMPLEX`: hình không dựng nổi, mời vẽ tay. `ROOF_KEPT`: tầng có mái của người nên máy không ghi (M-11).
`ROOF_STALE`: mái máy dựng đã được sửa/duyệt mà tường đổi sau đó (M-16). `USER_REMOVED`: người đã xoá mái máy dựng.
`FAILED`: mục đánh dấu hỏng — lượt ráp ném lỗi, tầng chỉ tới lượt lại khi khoá đổi (NO-599 cho mái chính).
Chỉ mái tầng thấp (NHA-12): `SHIFT_UNTRUSTED` — cặp tầng mang X-06; `NO_LOWER_ROOF` — tầng trên phủ hết tầng dưới;
`MAIN_ROOF_PRESENT` — tầng đã có mái khác của máy. `OUT_OF_SCOPE`: mục cũ được dọn — mái tầng thấp không còn cặp, hay
mái chính của bộ cũ khi một bộ mới hơn nhắm tầng đó mà không mang mái (NO-602)."""
type Refusal = Literal[
    "NO_WALLS", "ROOF_SHAPE_COMPLEX", "SHIFT_UNTRUSTED", "NO_LOWER_ROOF", "MAIN_ROOF_PRESENT", "OUT_OF_SCOPE"
]

_BASE36: Final = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_ID_CHARS: Final = 16
_ID_BYTES: Final = 10  # 80 bit < 36^16, nên 16 ký tự base36 luôn chứa đủ
# Thiết kế §2.C Câu 5 bước 1. Chỉ khớp danh từ chính của tên: tiếng Việt đứng đầu ("Ban công 2"), tiếng Anh đứng cuối
# ("Roof terrace"); "Phòng ngủ có ban công" vẫn là phòng trong nhà.
_OPEN_AIR: Final = re.compile(r"^\s*(?:SAN THUONG|BAN CONG)\b|\b(?:TERRACE|BALCONY|PATIO)(?:\s*\d+)?\s*$")


class FloorAssembly(DomainModel):
    """Kết quả ráp của một tầng, lưu ở `building.assembly[<levelRef>]`.

    `run_id`, `revision`, `height_mm` là bộ ba dấu vân của lượt ráp: cả ba không đổi thì lượt quét sau bỏ qua tầng mà
    không đọc lớp. `fingerprint` là dấu vân của mái máy dựng **lần gần nhất nó ghi**; mái đã sửa/duyệt lệch dấu vân này
    là `ROOF_STALE`. `hits` là vi phạm luật kiểm lúc ráp (M-04), chỉ có khi `code` là `BUILT`. Mái Mansard đặt chân ở
    tầng dưới nên ghi thêm `below_floor_pk` và `below_revision` của tài liệu tầng đó: tầng dưới đổi thì mái ráp lại
    (NO-999). Dạng khác để rỗng.

    Khoá lạ bị bỏ qua (không cấm như `DomainModel`, NO-600): mục do mã mới hơn ghi vẫn đọc được khi mã lùi phiên bản,
    và route đọc không phải bỏ cả mục vì một trường nó không biết. Trường mới thêm về sau phải có mặc định.
    """

    model_config = ConfigDict(extra="ignore")

    level_id: str
    run_id: str
    revision: int
    height_mm: int
    code: AssemblyCode
    fingerprint: str | None = None
    roof_ids: tuple[str, ...] = ()
    user_removed: bool = False
    hits: tuple[RuleHit, ...] = ()
    below_floor_pk: int | None = None
    below_revision: int | None = None


class LowerRoof(FloorAssembly):
    """Kết quả ráp mái tầng thấp của một tầng (NHA-12), lưu ở `building.lowerRoofs[<levelRef tầng dưới>]`.

    Ngoài bộ ba của `FloorAssembly` còn khoá của mục chồng tầng đã dùng: `upper_ref` (tầng trên che nó),
    `stack_revisions` (`revisions` của mục đó) và `shift_mm`; đổi một trong số đó thì tầng tới lượt lại. `hits` mang
    gợi ý M-14 khi máy không dựng (X-06, hình không dựng nổi), không chỉ khi `BUILT`. `error`: tên lỗi khi lượt ráp hỏng
    (`code` `FAILED`) — mục đánh dấu hỏng chỉ được ráp lại khi khoá đổi.
    """

    upper_ref: str
    stack_revisions: tuple[int, int]
    shift_mm: tuple[int, int] | None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Settled:
    """Danh sách mái của tầng sau một lượt ráp (bằng đầu vào khi máy không được ghi) và phần kết quả để lưu."""

    roofs: tuple[Roof, ...]
    code: AssemblyCode
    fingerprint: str | None
    roof_ids: tuple[str, ...]
    user_removed: bool


def roof_id(floor_pk: int, *, lower: bool = False) -> str:
    """Id mái máy dựng của một tầng: `RF-` + 16 ký tự base36 của băm, tất định theo **tầng** chứ không theo bộ.

    Nhờ vậy bộ mới thay được mái AI chưa sửa của bộ cũ trên cùng tầng thay vì chồng thêm mái, và mái vắng khỏi lớp
    nhận ra được là "người đã xoá". Mỗi tầng một mái chính và tối đa một mái tầng thấp (`lower`, NHA-12, băm khác
    tiền tố) nên không có số thứ tự trong băm.
    """
    salt = "drawing_set.lower_roof" if lower else "drawing_set.assemble"
    value = int.from_bytes(hashlib.sha256(f"{salt}:{floor_pk}".encode()).digest()[:_ID_BYTES], "big")
    chars: list[str] = []
    for _ in range(_ID_CHARS):
        value, digit = divmod(value, 36)
        chars.append(_BASE36[digit])
    return "RF-" + "".join(reversed(chars))


def open_air_room(name: str) -> bool:
    """Phòng mang tên sân thượng/ban công: không có mái che dù `usage` không phải `loggia` (so trên tên đã gấp chữ).

    Tên chỉ nhắc tới ban công ("Phòng ngủ có ban công", "Balcony door lobby") không tính: bỏ nhầm một phòng trong nhà
    làm mái co lại, nặng hơn lợp thừa một ban công.
    """
    return _OPEN_AIR.search(fold(name)) is not None


def fingerprint(nodes: Sequence[dict[str, JsonValue]]) -> str:
    """Dấu vân của một mái: băm JSON chuẩn của các node. Đường bao, chiều cao tầng hay thông số mái đổi thì nó đổi."""
    canonical = json.dumps(list(nodes), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()[:32]


def eave_above_floor_mm(spec: RoofSpec, level: LevelSpec | None, floor_height_mm: int) -> int:
    """Cốt diềm so với sàn của tầng mái che.

    Diềm mặc định nằm ở đỉnh tường, tức chiều cao **hiện tại** của tầng: người dùng sửa chiều cao tầng thì mái đi theo
    tường (M-16). Chỉ khi người duyệt tự nhập cốt diềm mới lấy khoảng cách từ cốt tầng đã duyệt tới cốt đó.

    Nguồn `reviewer` chưa đủ để nói "tự nhập": `building._wall_top` cho diềm thừa kế nguồn của chiều cao, nên người
    duyệt chỉ nhập chiều cao tầng thì diềm cũng mang `reviewer`. Diềm trùng đỉnh tường đã duyệt (cốt + chiều cao đang
    hiệu lực) là diềm suy ra, vẫn đi theo tường hiện tại.
    """
    eave = spec.eave_elevation_mm
    if eave is None or eave.source != "reviewer" or level is None or level.elevation_mm is None:
        return floor_height_mm
    above = int(eave.value) - int(level.elevation_mm.value)
    derived = level.height_mm is not None and above == int(level.height_mm.value)
    return floor_height_mm if derived else above


def _touched(roof: Roof) -> bool:
    """Mái mà người đã đụng tới: do người vẽ, đã duyệt hoặc đã sửa — máy không bao giờ ghi đè hay gỡ nó (M-11)."""
    return roof.source != "ai" or roof.reviewed or roof.edited


def settle(roofs: Sequence[Roof], own_id: str, built: Roof | Refusal, previous: FloorAssembly | None) -> Settled:
    """Danh sách mái của tầng sau lượt ráp này, theo luật M-11 (không ghi đè) và M-16 (mái lệch tường).

    `roofs`: mái đang có trong lớp (đọc dưới khoá). `own_id`: `roof_id` của tầng. `built`: mái vừa dựng từ tường hiện
    tại, hoặc lý do không dựng được. `previous`: kết quả lượt ráp trước của tầng. Theo thứ tự:

    1. Mái máy dựng từng có mà nay vắng → người đã xoá: không bao giờ tạo lại (cờ dính, kể cả khi tường đổi sau đó).
       Mái vắng vì phục hồi phiên bản không phải người xoá: tầng API quên lịch sử đó trước khi gọi (NO-601).
    2. Dọn (`OUT_OF_SCOPE`) mà mái máy dựng của tầng chưa ai chạm → gỡ nó, kể cả khi tầng có mái khác của người
       (NO-664): gỡ mái AI chưa sửa không đụng việc của ai.
    3. Tầng có bất kỳ mái nào do người vẽ, đã duyệt hoặc đã sửa → không ghi gì. Mái của máy còn đó mà dấu vân lệch
       mái vừa dựng thì `ROOF_STALE`; còn khớp thì `BUILT`; máy chưa từng có mái ở tầng này thì `ROOF_KEPT`. Chưa có
       dấu vân lần ghi trước (bộ chưa từng ráp tầng này) mà mái chưa bị sửa → hình của nó chính là cái máy đã ghi
       (NO-600); mái đã sửa thì không biết, giữ `ROOF_STALE`.
    4. Còn lại: thay mái máy dựng chưa sửa bằng mái mới; không dựng được thì gỡ nó (mái cũ không còn khớp tường).
    """
    current = tuple(roofs)
    present = any(roof.id == own_id for roof in current)
    last = None if previous is None else previous.fingerprint
    if previous is not None and (previous.user_removed or (own_id in previous.roof_ids and not present)):
        return Settled(current, "USER_REMOVED", last, (), True)
    mark = fingerprint(built.nodes) if isinstance(built, Roof) else None
    if built == "OUT_OF_SCOPE" and not any(roof.id == own_id and _touched(roof) for roof in current):
        return Settled(tuple(roof for roof in current if roof.id != own_id), built, None, (), False)
    if any(_touched(roof) for roof in current):
        if not present:
            return Settled(current, "ROOF_KEPT", None, (), False)
        own = next(roof for roof in current if roof.id == own_id)
        if last is None and not own.edited:
            last = fingerprint(own.nodes)
        return Settled(current, "BUILT" if mark is not None and mark == last else "ROOF_STALE", last, (own_id,), False)
    if not isinstance(built, Roof):
        return Settled(tuple(roof for roof in current if roof.id != own_id), built, None, (), False)
    replaced = tuple(built if roof.id == own_id else roof for roof in current) if present else (*current, built)
    return Settled(replaced, "BUILT", mark, (own_id,), False)
