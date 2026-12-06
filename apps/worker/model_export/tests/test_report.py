"""Đầu ra của lượt xuất: `check_glb`, `read_geometry`, `geometry_records`, `build_report`, `credits_text`."""

import json
import struct
from pathlib import Path
from typing import Any

import pytest

from apps.api.model_export.state import MODEL_EXPORT_OUTPUT_INVALID
from apps.worker.model_export import report as report_module
from apps.worker.model_export.report import build_report, check_glb, credits_text, geometry_records, read_geometry
from apps.worker.model_export.tests.fake_blender import glb
from packages.messaging import PermanentError


def _glb_with(chunk: bytes, *, kind: bytes = b"JSON", length: int | None = None) -> bytes:
    """GLB một khúc `chunk` kiểu `kind`; `length` ghi đè độ dài khúc trong header."""
    body = struct.pack("<I4s", len(chunk) if length is None else length, kind) + chunk
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


@pytest.mark.parametrize(
    "data",
    [
        None,
        b"glTF",
        b"xxxx" + glb()[4:],
        glb(version=1),
        _glb_with(b"{}  ", kind=b"BIN\x00"),
        _glb_with(b"{}  ", length=999),
        _glb_with(b"{   "),
        _glb_with(b"\xff\xfe  "),
    ],
    ids=["missing", "short", "magic", "version", "chunk-type", "chunk-len", "bad-json", "bad-utf8"],
)
def test_check_glb__rejects(tmp_path: Path, data: bytes | None) -> None:
    """Tệp vắng, ngắn, sai magic/version/kiểu khúc/độ dài khúc, JSON hỏng → `MODEL_EXPORT_OUTPUT_INVALID`."""
    path = tmp_path / "model.glb"
    if data is not None:
        path.write_bytes(data)

    with pytest.raises(PermanentError, match=MODEL_EXPORT_OUTPUT_INVALID):
        check_glb(path, 1 << 20)


def test_check_glb__byte_cap(tmp_path: Path) -> None:
    """GLB hợp lệ trả đúng cỡ; vượt trần byte → `MODEL_EXPORT_OUTPUT_INVALID`."""
    path = tmp_path / "model.glb"
    path.write_bytes(glb())

    assert check_glb(path, len(glb())) == len(glb())
    with pytest.raises(PermanentError, match=MODEL_EXPORT_OUTPUT_INVALID):
        check_glb(path, len(glb()) - 1)


@pytest.mark.parametrize("data", [None, b"{", b"[]", b'{"open": {}}', b'{"records": 1}'])
def test_read_geometry__rejects(tmp_path: Path, data: bytes | None) -> None:
    """`geometry.json` vắng, hỏng, không phải object hay danh sách sai kiểu → `MODEL_EXPORT_OUTPUT_INVALID`."""
    path = tmp_path / "geometry.json"
    if data is not None:
        path.write_bytes(data)

    with pytest.raises(PermanentError, match=MODEL_EXPORT_OUTPUT_INVALID):
        read_geometry(path)


def test_geometry_records__severity_by_kind() -> None:
    """Tường hở → `critical` (tầng từ `levelId`); hộp cửa suy biến không `appId` → `major`, id = tên đối tượng."""
    geometry = {
        "open": [
            {"name": "Wall_W-1", "appId": "W-1", "kind": "wall", "levelId": "L-1", "boundary": 4, "nonManifold": 2}
        ],
        "degenerateObjects": [{"name": "Door_D-1_Leaf", "appId": None, "kind": "assembly-part", "faces": 2}],
    }

    recs = geometry_records(geometry)

    assert [(r.level, r.id, r.severity) for r in recs] == [("L-1", "W-1", "critical"), ("", "Door_D-1_Leaf", "major")]


def test_build_report__capped(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report vượt trần byte → cắt nửa danh sách bản ghi tới khi vừa, bộ đếm vẫn tính đủ."""
    rec: dict[str, Any] = {"level": "", "kind": "wall", "id": "W", "status": "built", "severity": "info", "reason": "x"}
    monkeypatch.setattr(report_module, "REPORT_MAX_BYTES", 2000)

    report = build_report({"stamps": {}}, [rec] * 64, {}, {})

    assert report["counts"] == {"wall:built": 64}
    assert 0 < len(report["records"]) < 64
    assert len(json.dumps(report, ensure_ascii=False).encode()) <= 2000


def test_credits_text__mit_only_when_mit_model_built() -> None:
    """Văn bản MIT chỉ nối khi có mẫu MIT được dựng; mẫu MIT bị bỏ → không nối."""
    inst = {"name": "Furniture_F-1", "model": "models/a.glb", "props": {"license": "MIT", "author": "P"}}
    plan = {"instances": [inst], "materials": {}}

    assert "Giấy phép MIT" in credits_text(plan, set(), "MIT text")
    assert "Giấy phép MIT" not in credits_text(plan, {"Furniture_F-1"}, "MIT text")
    assert "Giấy phép MIT" not in credits_text(plan, set(), None)
