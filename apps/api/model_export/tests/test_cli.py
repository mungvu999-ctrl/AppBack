"""CLI `import-pack`: kiểm manifest, cỡ, sha256 rồi nạp gói vào kho."""

import hashlib
import json
from pathlib import Path
from typing import Any, Final

import pytest

from apps.api.model_export import cli
from packages.core.error_codes import DEPENDENCY_UNAVAILABLE
from packages.core.errors import AppError
from packages.domain.model_export.pack import MANIFEST
from packages.storage.keys import model_export_pack_object
from packages.storage.local import LocalDiskStorage

FILES: Final = {"textures/a.jpg": b"jpeg-bytes", "editor-defaults.json": b"{}"}


def _pack(root: Path, **over: Any) -> bytes:
    """Gói nhỏ dạng thật của `scripts/export-pack` (§8) trong `root`; `over` ghi đè khoá manifest. Trả manifest."""
    (root / "textures").mkdir()
    for rel, data in FILES.items():
        (root / rel).write_bytes(data)
    digests = {rel: hashlib.sha256(data).hexdigest() for rel, data in FILES.items()}
    body = {"version": "v1", "createdAt": "2026-11-07T00:00:00Z", "sources": [], "files": digests}
    data = json.dumps({**body, "missing": ["models/sofa.glb"], **over}).encode()
    (root / MANIFEST).write_bytes(data)
    return data


async def test_import_pack__ok(tmp_path: Path, local_storage: LocalDiskStorage) -> None:
    """sha khớp → ghi mọi tệp của `files` + manifest dưới `model-export-packs/v1/`; nạp lại gói trùng hệt vẫn qua."""
    data = _pack(tmp_path)

    for _ in range(2):
        manifest = await cli.import_pack(tmp_path, local_storage)
        assert (manifest.version, manifest.missing) == ("v1", ("models/sofa.glb",))

    for rel, body in [*FILES.items(), (MANIFEST, data)]:
        stored = b"".join([c async for c in local_storage.open_read(model_export_pack_object("v1", rel))])
        assert stored == body


async def test_import_pack__version_taken(tmp_path: Path, local_storage: LocalDiskStorage) -> None:
    """Kho đã có phiên bản này với manifest khác → `ValueError`, không ghi đè tệp nào."""
    await local_storage.put(
        model_export_pack_object("v1", MANIFEST), b'{"version": "v1"}', content_type="application/json", max_bytes=99
    )
    _pack(tmp_path)

    with pytest.raises(ValueError, match="manifest khác"):
        await cli.import_pack(tmp_path, local_storage)

    assert await local_storage.stat(model_export_pack_object("v1", "textures/a.jpg")) is None


async def test_import_pack__version_taken_larger(tmp_path: Path, local_storage: LocalDiskStorage) -> None:
    """Manifest trong kho dài hơn gói đang nạp → dừng ở trần đọc, cũng là `ValueError`."""
    _pack(tmp_path)
    big = b" " * 4096
    await local_storage.put(
        model_export_pack_object("v1", MANIFEST), big, content_type="application/json", max_bytes=1 << 13
    )

    with pytest.raises(ValueError, match="manifest trong kho khác"):
        await cli.import_pack(tmp_path, local_storage)


@pytest.mark.parametrize(
    ("over", "msg"),
    [
        ({"files": {"textures/a.jpg": "0" * 64}}, "textures/a.jpg"),
        ({"files": {"textures/none.jpg": "0" * 64}}, "textures/none.jpg"),
        ({"version": "v/1"}, "một đoạn"),
        ({"files": {"textures\\a.jpg": "0" * 64}}, "đoạn khoá chỉ nhận"),
    ],
)
def test_main__bad_pack(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    over: dict[str, Any],
    msg: str,
) -> None:
    """sha sai, thiếu tệp, phiên bản hay đường không làm khoá kho được → thoát 1 trước khi chạm kho."""
    _pack(tmp_path, **over)
    monkeypatch.setattr(cli, "open_worker_storage", lambda: None)

    assert cli.main(["import-pack", str(tmp_path)]) == cli.EXIT_FAIL
    assert msg in capsys.readouterr().err


def test_main__no_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Thư mục không có `manifest.json` → `OSError` thành thoát 1."""
    monkeypatch.setattr(cli, "open_worker_storage", lambda: None)

    assert cli.main(["import-pack", str(tmp_path)]) == cli.EXIT_FAIL
    assert "nạp gói thất bại" in capsys.readouterr().err


@pytest.mark.parametrize("missing", [["models/sofa.glb"], []])
def test_main__ok(
    tmp_path: Path,
    local_storage: LocalDiskStorage,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: list[str],
) -> None:
    """Thành công: in phiên bản và biến môi trường cần đặt; mục `missing` (nếu có) ra stderr."""
    _pack(tmp_path, missing=missing)
    monkeypatch.setattr(cli, "open_worker_storage", lambda: local_storage)

    assert cli.main(["import-pack", str(tmp_path)]) == cli.EXIT_OK
    out = capsys.readouterr()
    assert "MODEL_EXPORT_PACK_VERSION=v1" in out.out
    assert ("models/sofa.glb" in out.err) is bool(missing)


@pytest.mark.parametrize(
    ("limit", "msg"), [("MANIFEST_MAX_BYTES", "manifest lớn hơn"), ("PACK_MAX_FILE_BYTES", "a.jpg")]
)
def test_main__over_size_caps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], limit: str, msg: str
) -> None:
    """Manifest quá trần worker đọc, hay tệp quá trần ghi → thoát 1 trước khi chạm kho (lượt nạp không dừng giữa)."""
    _pack(tmp_path)
    monkeypatch.setattr(cli, limit, 5)
    monkeypatch.setattr(cli, "open_worker_storage", lambda: None)

    assert cli.main(["import-pack", str(tmp_path)]) == cli.EXIT_FAIL
    assert msg in capsys.readouterr().err


class _DownStorage:
    """Kho không với tới: mọi lần gọi ném `DEPENDENCY_UNAVAILABLE`."""

    async def stat(self, key: str) -> None:
        """Kho sập."""
        raise AppError(DEPENDENCY_UNAVAILABLE)


def test_main__storage_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Lỗi kho (`AppError`) → thoát 1 với thông báo gọn, không traceback."""
    _pack(tmp_path)
    monkeypatch.setattr(cli, "open_worker_storage", _DownStorage)

    assert cli.main(["import-pack", str(tmp_path)]) == cli.EXIT_FAIL
    assert "nạp gói thất bại" in capsys.readouterr().err
