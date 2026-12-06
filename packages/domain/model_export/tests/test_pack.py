"""Định dạng gói vật liệu/mẫu: `parse_manifest`, `file_sha256`, `table_missing`."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from packages.domain.model_export.pack import MANIFEST, file_sha256, parse_manifest, table_missing

SHA = "a" * 64


def _raw(**over: Any) -> bytes:
    """Manifest dạng thật của `scripts/export-pack` (§8), ghi đè các khoá `over`."""
    body = {"version": "v1", "createdAt": "2026-11-07T00:00:00Z", "sources": [], "files": {"textures/a.jpg": SHA}}
    return json.dumps({**body, **over}).encode()


def test_parse_manifest__ok() -> None:
    """Đủ trường → `Manifest`; `missing` tuỳ chọn, vắng thì rỗng."""
    m = parse_manifest(_raw(missing=["models/sofa.glb"]))
    assert (m.version, dict(m.files), m.missing) == ("v1", {"textures/a.jpg": SHA}, ("models/sofa.glb",))
    assert parse_manifest(_raw()).missing == ()


@pytest.mark.parametrize(
    ("data", "msg"),
    [
        (b"{", "không phải JSON"),
        (b"\xff", "không phải JSON"),
        (b"[]", "object JSON"),
        (_raw(version=""), "thiếu version"),
        (_raw(version=3), "thiếu version"),
        (_raw(files=[]), "files phải là dict"),
        (_raw(missing="x"), "missing phải là danh sách"),
        (_raw(files={"textures/a.jpg": "A" * 64}), "textures/a.jpg"),
        (_raw(files={"textures/a.jpg": 1}), "textures/a.jpg"),
        (_raw(files={"../x.jpg": SHA}), r"\.\./x\.jpg"),
        (_raw(files={"/abs.jpg": SHA}), "/abs.jpg"),
        (_raw(files={"//srv/x.jpg": SHA}), "//srv/x.jpg"),
        (_raw(files={MANIFEST: SHA}), MANIFEST),
    ],
)
def test_parse_manifest__rejects(data: bytes, msg: str) -> None:
    """Manifest sai dạng → `ValueError` nêu chỗ sai."""
    with pytest.raises(ValueError, match=msg):
        parse_manifest(data)


def test_file_sha256__matches_hashlib(tmp_path: Path) -> None:
    """sha256 theo khúc trùng với băm cả tệp một lần."""
    path = tmp_path / "x.bin"
    path.write_bytes(b"abc" * 1000)
    assert file_sha256(path) == hashlib.sha256(b"abc" * 1000).hexdigest()


def test_table_missing__major_record() -> None:
    """Bảng thiếu → bản ghi `pack` degraded major nêu phiên bản và tên bảng."""
    rec = table_missing("v1", "models.json")
    assert (rec.kind, rec.id, rec.status, rec.severity) == ("pack", "models.json", "degraded", "major")
    assert rec.reason == "gói xuất v1 thiếu bảng models.json"
