"""Model dây của N5/N6 (B2-02 [2]): thân ghi `ProjectSettingsBodyIn` và response `ProjectSettingsOut`.

Số thập phân **vào** dưới dạng số JSON (bool và chuỗi bị từ chối), đổi qua `Decimal(str(x))` rồi
kiểm dải trên số thô rồi làm tròn `ROUND_HALF_UP` (NO-214); **ra** là `float` (số JSON, không chuỗi, W3).
"""

import logging
import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Final, Literal

from pydantic import AfterValidator, BeforeValidator, Field, StrictBool, StringConstraints, ValidationError

from apps.api.core.wire import WireModel, WireRequest
from apps.api.project_settings.read import ProjectSettingsValue
from packages.core.text import clean_text

BuildingType = Literal["residential", "commercial", "industrial", "office", "mixed", "other"]  # office: BUG-58
LengthUnit = Literal["mm", "m"]
SceneStyle = Literal["am-ap", "hien-dai-sang", "go-am", "toi-gian", "sang-trong-toi", "dong-duong"]
HouseType = Literal["nha-pho", "biet-thu", "nha-cap-4", "can-ho", "khac"]  # K19: loại nhà, khác BuildingType

_log: Final = logging.getLogger(__name__)

NOTES_MAX: Final = 500
_ALLOWED_CONTROLS: Final = "\n\t"


def _clean_notes(value: Any) -> Any:
    """Trim + NFC; ký tự điều khiển (trừ xuống dòng và tab) hay định hướng → `ValueError` (422 `field`)."""
    if not isinstance(value, str):
        return value
    try:
        return clean_text(value, bidi_marks=True, allow_controls=_ALLOWED_CONTROLS)
    except ValueError as exc:
        raise ValueError(f"ghi chú: {exc}") from exc


def _to_decimal(value: Any) -> Decimal:
    """`bool`/chuỗi/không hữu hạn → `ValueError`; còn lại `Decimal(str(x))` chưa làm tròn."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("phải là số")
    if not math.isfinite(value):
        raise ValueError("phải là số hữu hạn")
    return Decimal(str(value))


def _rounded(places: int) -> AfterValidator:
    """Làm tròn `places` chữ số `ROUND_HALF_UP` **sau** khi `Field(ge, le)` đã kiểm số thô (NO-214).

    `-0.0004` thô bị dải chặn 422 thay vì làm tròn ra `-0.000` rồi lọt; `-0.0` thô qua dải
    nhưng được chuẩn hoá thành `0` không dấu để dây và băm (`body_digest`) không phân biệt `-0.000`.
    """
    exponent = Decimal(1).scaleb(-places)

    def quantize(value: Decimal) -> Decimal:
        """Làm tròn về `exponent`; số không có dấu âm → `abs`."""
        rounded = value.quantize(exponent, rounding=ROUND_HALF_UP)
        return abs(rounded) if rounded.is_zero() else rounded

    return AfterValidator(quantize)


type Notes = Annotated[str, BeforeValidator(_clean_notes), StringConstraints(min_length=1, max_length=NOTES_MAX)]
type Confidence = Annotated[Decimal, BeforeValidator(_to_decimal), Field(ge=0, le=1), _rounded(3)]
type ScaleMmPerPx = Annotated[Decimal, BeforeValidator(_to_decimal), Field(ge=Decimal("0.01"), le=1000), _rounded(6)]


class ProjectSettingsBodyIn(WireRequest):
    """Thân của N6: mọi trường bắt buộc trừ `notes` (vắng = xoá ghi chú, PUT thay thế), `sceneStyle`, `separateUnits`.

    `sceneStyle` (FE3D-B2) khác `notes`: vắng = **giữ** giá trị đang lưu (client cũ không biết trường này
    không xoá mất phong cách người khác đã chọn); `null` = xoá về mặc định của FE.
    `detectFurniture` (QT-FURN-TOGGLE) cũng vắng = giữ; có hiệu lực từ lượt pipeline sau.
    `separateUnits` (UX-R2 K34) cũng vậy: vắng = giữ giá trị đang lưu; chỉ nhận `true`/`false`.
    `houseType` (K19) theo đúng luật của `sceneStyle`: vắng = giữ, `null` = xoá về "chưa chọn".
    `useDocumentLook` (MAU-01) theo luật của `separateUnits`: vắng = giữ, chỉ nhận `true`/`false`.
    """

    building_type: BuildingType
    notes: Notes | None = None
    length_unit: LengthUnit
    snap_tolerance_mm: Annotated[int, Field(strict=True, ge=1, le=120)]
    confidence_threshold: Confidence
    default_scale_mm_per_px: ScaleMmPerPx
    scene_style: SceneStyle | None = None
    detect_furniture: StrictBool | None = None
    separate_units: Annotated[bool, Field(strict=True)] = False
    house_type: HouseType | None = None
    use_document_look: Annotated[bool, Field(strict=True)] = True


class ProjectSettingsWriteIn(WireRequest):
    """`{baseVersion, body}` của N6 (W20) — cùng dạng `versioned(ProjectSettingsBodyIn)` nhưng có kiểu tĩnh.

    Thiếu `baseVersion` bị khung chặn 428 trước Pydantic; khoá lạ trong `body` → 422 `body.<khoá>` (C03).
    """

    base_version: Annotated[int, Field(strict=True, ge=0)]
    body: ProjectSettingsBodyIn


type Colour = Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$")]


class DocumentLookOut(WireModel):
    """Màu và vật liệu mặt ngoài đọc từ hồ sơ (MAU-01); trường vắng = hồ sơ không cho biết. Chỉ đọc."""

    source: Literal["image", "text", "both"]
    style: SceneStyle | None = None
    wall_color: Colour | None = None
    wall_material: Literal["plaster", "stone", "concrete"] | None = None
    roof_color: Colour | None = None
    base_color: Colour | None = None
    base_material: Literal["stone", "concrete"] | None = None
    wood_color: Colour | None = None
    wood_slats: bool = False
    shutters: bool = False
    frame: Literal["dark", "white", "wood"] | None = None
    railing: Literal["glass", "iron", "baluster", "wood"] | None = None


def _stored_look(look: dict[str, Any]) -> DocumentLookOut | None:
    """`documentLook` từ dữ liệu đã lưu: trường lạ hay có giá trị mã này không biết (do bản mới hơn ghi, rồi lùi bản) bị
    bỏ kèm một dòng log, không làm hỏng lượt đọc cài đặt (NO-1124). Hỏng `source` (bắt buộc) → `None`."""
    try:
        return DocumentLookOut.model_validate(look)
    except ValidationError as exc:
        bad = {str(error["loc"][0]) for error in exc.errors()}
    _log.warning("document_look_unknown_value", extra={"fields": sorted(bad)})
    kept = {key: value for key, value in look.items() if key not in bad}
    return None if "source" in bad else DocumentLookOut.model_validate(kept)


class ProjectSettingsOut(WireModel):
    """Cài đặt đã lưu kèm `revision`; `notes`, `sceneStyle`, `houseType`, `documentLook` NULL → vắng (W2)."""

    revision: int
    building_type: str
    notes: str | None = None
    length_unit: str
    snap_tolerance_mm: int
    confidence_threshold: float
    default_scale_mm_per_px: float
    scene_style: str | None = None
    detect_furniture: bool
    separate_units: bool = False
    house_type: str | None = None
    use_document_look: bool = True
    document_look: DocumentLookOut | None = None

    @classmethod
    def of(cls, value: ProjectSettingsValue, look: dict[str, Any] | None) -> "ProjectSettingsOut":
        """Dựng response từ giá trị đọc được và `look` (JSONB `drawing_sets.appearance`); `Decimal` → `float`."""
        return cls(
            revision=value.revision,
            building_type=value.building_type,
            notes=value.notes,
            length_unit=value.length_unit,
            snap_tolerance_mm=value.snap_tolerance_mm,
            confidence_threshold=float(value.confidence_threshold),
            default_scale_mm_per_px=float(value.default_scale_mm_per_px),
            scene_style=value.scene_style,
            detect_furniture=value.detect_furniture,
            separate_units=value.separate_units,
            house_type=value.house_type,
            use_document_look=value.use_document_look,
            document_look=None if look is None else _stored_look(look),
        )
