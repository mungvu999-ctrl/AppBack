"""Tra mẫu đồ đạc của tài liệu trong gói xuất → instance cho plan.json.

Gói: `models.json` `{id: {file, license, author, source, sizeMm: {w, d, h} | [x, y, z]}}`,
`furniture-defaults.json` `{"kind|variant" | "kind": modelId}`.
Giả định: `boundingBox` là hộp chân đồ trước khi xoay (rộng theo x, sâu theo y, mm); `rotationDeg` quay trong hệ
Y-xuống của editor nên đổi dấu trong hệ Y-lên của bản xuất; z của `at` tính từ cốt sàn tầng (`liftMm`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any, Final

from packages.domain.model_export.records import RecordBook, Status
from packages.domain.model_export.units import to_m

_SRC: Final = re.compile(r"^/items/([a-z0-9_-]+)/model\.glb$")
SCALE_TOLERANCE: Final = 0.3
"""Tỉ lệ đều lệch quá ±30 % → `degraded minor` (không bao giờ kẹp âm thầm)."""


def _size_mm(size: Any) -> tuple[float, float, float] | None:
    """`sizeMm` của gói thành (x, y, z) mm: dict `{w, d, h}` (rộng, sâu, cao) hay danh sách 3 số; khác → `None`."""
    if isinstance(size, Mapping) and {"w", "d", "h"} & size.keys():
        return (size.get("w", 0), size.get("d", 0), size.get("h", 0))
    if isinstance(size, (list, tuple)) and len(size) == 3:
        return (size[0], size[1], size[2])
    return None


class AssetResolver:
    """Ánh xạ đồ đạc của tài liệu sang instance của plan.json theo bảng mẫu của gói."""

    def __init__(self, models_json: Mapping[str, Mapping[str, Any]], furniture_defaults: Mapping[str, str]) -> None:
        """Giữ hai bảng của gói: mẫu theo id và mẫu mặc định theo `kind|variant`/`kind`."""
        self._models = models_json
        self._defaults = furniture_defaults

    def _pick(self, f: Mapping[str, Any]) -> tuple[str | None, str]:
        """(id mẫu, `prov_model`): từ `model.src` của tài liệu, không có thì mặc định editor theo `kind|variant` rồi
        theo `kind`."""
        m = _SRC.match((f.get("model") or {}).get("src", ""))
        if m:
            return m.group(1), "document"
        kind = f.get("kind")
        return self._defaults.get(f"{kind}|{f.get('variant')}") or self._defaults.get(str(kind)), "editor-default"

    def _skip(self, f: Mapping[str, Any], mid: str | None, level: str, book: RecordBook) -> bool:
        """Ghi sổ và trả True khi đồ không dựng được bằng mẫu riêng (gợi ý chưa nhận, không mẫu, mẫu ngoài gói)."""
        if f.get("suggested"):
            book.add(level, "furniture", f["id"], "skipped", "info", "gợi ý chưa được nhận, không dựng")
        elif mid is None:
            book.add(level, "furniture", f["id"], "skipped", "major", f"chưa có mẫu mặc định cho loại {f.get('kind')}")
        elif mid not in self._models:
            book.add(level, "furniture", f["id"], "skipped", "major", f"mẫu {mid} chưa có trong gói xuất")
        else:
            return False
        return True

    @staticmethod
    def _scale(
        f: Mapping[str, Any], mid: str, meta: Mapping[str, Any], level: str, book: RecordBook
    ) -> tuple[float, Status]:
        """Tỉ lệ đều để mẫu vừa hộp bao (chiều nhỏ nhất quyết định) và trạng thái đã ghi sổ.

        Lệch quá `SCALE_TOLERANCE` → `degraded minor` kèm con số; mẫu thiếu `sizeMm` → tỉ lệ 1, `degraded minor`.
        """
        bb = f["boundingBox"]
        target = (bb["max"]["x"] - bb["min"]["x"], bb["max"]["y"] - bb["min"]["y"], f.get("heightMm") or 0)
        size = _size_mm(meta.get("sizeMm"))
        ratios = [t / s for t, s in zip(target, size or (), strict=False) if t > 0 and s > 0]
        if not ratios:
            book.add(level, "furniture", f["id"], "degraded", "minor", f"mẫu {mid} thiếu kích thước, giữ tỉ lệ 1")
            return 1.0, "degraded"
        scale = round(min(ratios), 4)
        if abs(scale - 1) > SCALE_TOLERANCE:
            pct = f"{scale * 100:.0f}"
            book.add(level, "furniture", f["id"], "degraded", "minor", f"mẫu {mid} phải co giãn {pct} % để vừa hộp bao")
            return scale, "degraded"
        book.add(level, "furniture", f["id"], "built", "info")
        return scale, "built"

    def resolve_furniture(self, f: Mapping[str, Any], level: str, book: RecordBook) -> dict[str, Any] | None:
        """Instance của một đồ đạc, hay `None` (đã ghi sổ) khi không đặt được bằng mẫu riêng."""
        mid, prov = self._pick(f)
        if self._skip(f, mid, level, book) or mid is None:
            return None
        meta = self._models[mid]
        scale, status = self._scale(f, mid, meta, level, book)
        x, y = to_m(f["centre"])
        return {
            "name": f"Furniture_{f['id']}",
            "level": level,
            "model": f"models/{mid}.glb",
            "at": [x, y, (f.get("liftMm") or 0) / 1000],
            "rotZ": round(-math.radians(f.get("rotationDeg") or 0), 6),
            "scale": [scale, scale, scale],
            "props": {
                "license": meta.get("license", ""),
                "author": meta.get("author", ""),
                "source": meta.get("source", ""),
                "prov_model": prov,
                "status": status,
            },
        }
