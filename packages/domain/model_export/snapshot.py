"""Ảnh chụp bất biến của dự án để xuất, sha của nó và dấu vân cache. Thuần, không DB.

Dấu vân quyết định N62 dùng lại job hay mở job mới: chỉ đọc siêu dữ liệu tầng + `revision`, không đọc tài liệu
(mọi lượt ghi tài liệu đều tăng `revision`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any, Final

SCHEMA_VERSION: Final = 1


def canonical_json(obj: Any) -> bytes:
    """JSON chuẩn tắc UTF-8: khoá xếp thứ tự, không khoảng trắng, giữ ký tự ngoài ASCII."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha(obj: Any) -> str:
    """sha256 hex của JSON chuẩn tắc."""
    return hashlib.sha256(canonical_json(obj)).hexdigest()


def snapshot_sha(snapshot: Mapping[str, Any]) -> str:
    """sha256 của cả ảnh chụp chuẩn tắc (ghi vào dòng `model_exports`)."""
    return _sha(snapshot)


def fingerprint(
    floors_meta: Iterable[Mapping[str, Any]],
    versions: Mapping[str, Any],
    fmt: str = "glb",
    scene_style: str | None = None,
) -> str:
    """sha256 của `[levelId, order, elevationMm, heightMm, hiddenIn3d, revision]` mỗi tầng (xếp theo `order`)
    + phiên bản (bộ biên dịch, gói) + định dạng + phong cách dự án.

    `scene_style=None` bỏ hẳn khoá, nên dấu vân của dự án không đặt phong cách giữ nguyên. Tên tầng không vào dấu
    vân: đổi tên không làm lượt cũ `stale`.
    """
    rows = sorted(
        (
            [f["levelId"], f["order"], f["elevationMm"], f["heightMm"], f["hiddenIn3d"], f["revision"]]
            for f in floors_meta
        ),
        key=lambda r: (r[1], r[0]),
    )
    payload: dict[str, Any] = {"floors": rows, "versions": dict(versions), "format": fmt}
    if scene_style is not None:
        payload["sceneStyle"] = scene_style
    return _sha(payload)


def build_snapshot(
    project_id: str,
    floors: Iterable[Mapping[str, Any]],
    versions: Mapping[str, Any],
    scene_style: str | None = None,
) -> dict[str, Any]:
    """Ảnh chụp `schemaVersion` 1; tầng đã mang `layer`, xếp theo `order` rồi `levelId`.

    Chép nông (`dict(f)`): `layer` lồng vẫn chung tham chiếu với người gọi. "Bất biến" là sau khi ghi `snapshot.json`
    — người gọi không sửa đầu vào giữa lúc dựng và lúc ghi.

    `sceneStyle` = phong cách dự án trong cài đặt (`None` = phong cách mặc định của editor).
    """
    return {
        "schemaVersion": SCHEMA_VERSION,
        "projectId": project_id,
        "floors": sorted((dict(f) for f in floors), key=lambda f: (f["order"], f["levelId"])),
        "versions": dict(versions),
        "sceneStyle": scene_style,
    }
