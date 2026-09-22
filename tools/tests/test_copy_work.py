"""`tools/verify/copy_work.sh`: chép nội dung nguồn vào đích, bỏ .git/.cache/… ở mọi cấp
(FIX-072 §2 mục 2 — cp chiếm phần lớn thời gian khởi động container vì bind mount Windows
chậm với nhiều file nhỏ trong `.cache` cũ, đo được ở `changes/FIX-072.md`)."""

import shutil
import subprocess
from pathlib import Path

import pytest

COPY_WORK_SH = Path(__file__).resolve().parents[2] / "tools" / "verify" / "copy_work.sh"
BASH = shutil.which("bash") or "bash"

EXCLUDED_DIR_NAMES = (".git", ".cache", "node_modules", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache")


def _copy(src: Path, dest: Path) -> None:
    result = subprocess.run(  # noqa: S603 — bash + script cố định, đường dẫn cục bộ tmp_path
        [BASH, str(COPY_WORK_SH), str(src), str(dest)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("excluded", EXCLUDED_DIR_NAMES)
def test_bo_thu_muc_loai_tru_o_moi_cap(tmp_path: Path, excluded: str) -> None:
    """Mỗi tên trong danh sách loại trừ bị bỏ dù nằm ở gốc hay lồng sâu (khớp phạm vi `.gitignore`)."""
    src = tmp_path / "src"
    (src / excluded).mkdir(parents=True)
    (src / excluded / "f").write_text("bỏ\n", encoding="utf-8")
    (src / "apps" / "x" / excluded).mkdir(parents=True)
    (src / "apps" / "x" / excluded / "f").write_text("bỏ\n", encoding="utf-8")
    (src / "apps" / "x" / "keep.py").write_text("giữ\n", encoding="utf-8")
    dest = tmp_path / "dest"

    _copy(src, dest)

    kept = sorted(p.relative_to(dest) for p in dest.rglob("*") if p.is_file())
    assert kept == [Path("apps/x/keep.py")]


def test_giu_file_thuong_va_thu_muc_rong(tmp_path: Path) -> None:
    """Case thường: cây file/thư mục bình thường (kể cả thư mục rỗng) chép nguyên vẹn."""
    src = tmp_path / "src"
    (src / "packages" / "y").mkdir(parents=True)
    (src / "packages" / "y" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (src / "empty-dir").mkdir()
    dest = tmp_path / "dest"

    _copy(src, dest)

    assert (dest / "packages" / "y" / "mod.py").read_text(encoding="utf-8") == "x = 1\n"
    assert (dest / "empty-dir").is_dir()


def test_nguon_rong_khong_hong(tmp_path: Path) -> None:
    """Biên: nguồn rỗng → đích được tạo, rỗng, không lỗi."""
    src = tmp_path / "src"
    src.mkdir()
    dest = tmp_path / "dest"

    _copy(src, dest)

    assert dest.is_dir()
    assert list(dest.iterdir()) == []
