"""Phiên bản bộ biên dịch (M1-01): đổi mã miền hoặc bộ thực thi Blender thì phiên bản đổi, cache cũ hết hiệu lực.

Ảnh api không chứa `apps/worker` (chỉ có `packages`), nên mã thực thi Blender đi vào phiên bản qua hằng
`EXECUTOR_SHA`; test của worker (`apps/worker/model_export/tests/test_version.py`, đến cùng `compile_plan.bpy`) hỏng
khi tệp đó đổi mà hằng này chưa đổi. Xuống dòng được chuẩn hoá về LF trước khi băm, để checkout Windows (CRLF)
và ảnh dựng từ `git archive` (LF) cho cùng một phiên bản.
"""

from __future__ import annotations

import hashlib
from functools import cache
from pathlib import Path
from typing import Final

PREFIX: Final = "m1-01"
EXECUTOR_SHA: Final = "087dcd89d09c100670827d9944edaae149f939e757ac67a8bb14c06a348e6837"
"""sha256 (xuống dòng LF) của `apps/worker/model_export/compile_plan.bpy`."""


def normalized_bytes(path: Path) -> bytes:
    """Nội dung tệp với CRLF đổi thành LF."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def _digest(root: Path, executor_sha: str) -> str:
    """sha256 hex của mọi `.py` dưới `root` (trừ `tests/`) theo đường tương đối đã sắp, cộng `executor_sha`."""
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith("tests/"):
            continue
        digest.update(rel.encode("utf-8") + b"\0" + normalized_bytes(path) + b"\0")
    digest.update(executor_sha.encode("ascii"))
    return digest.hexdigest()


@cache
def compiler_version() -> str:
    """`m1-01.<sha12>` của `_digest` gói này với `EXECUTOR_SHA`.

    Đọc đĩa một lần mỗi tiến trình (`@cache`): mã không đổi khi tiến trình đang chạy.
    """
    return f"{PREFIX}.{_digest(Path(__file__).parent, EXECUTOR_SHA)[:12]}"
