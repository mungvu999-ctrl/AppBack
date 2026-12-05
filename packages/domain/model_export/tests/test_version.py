"""Phiên bản bộ biên dịch suy từ mã (M1-01)."""

import re
from pathlib import Path

from packages.domain.model_export import version


def test_compiler_version__format_and_stable() -> None:
    """Dạng `m1-01.<12 hex>`, gọi lại cho cùng kết quả."""
    first = version.compiler_version()
    assert re.fullmatch(r"m1-01\.[0-9a-f]{12}", first)
    assert version.compiler_version() == first


def test_normalized_bytes__crlf_becomes_lf(tmp_path: Path) -> None:
    """CRLF và LF cho cùng nội dung băm."""
    crlf, lf = tmp_path / "a.py", tmp_path / "b.py"
    crlf.write_bytes(b"x = 1\r\ny = 2\r\n")
    lf.write_bytes(b"x = 1\ny = 2\n")
    assert version.normalized_bytes(crlf) == version.normalized_bytes(lf)


def _tree(root: Path, files: dict[str, bytes]) -> Path:
    """Dựng cây `.py` giả dưới `root`."""
    for rel, body in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(body)
    return root


def test_digest__code_and_executor_change_it_tests_do_not(tmp_path: Path) -> None:
    """Đổi mã gói hay `executor_sha` → băm đổi; đổi tệp dưới `tests/` hay tệp không `.py` → băm giữ nguyên."""
    root = _tree(tmp_path, {"a.py": b"x = 1\n", "plan/b.py": b"y = 2\n", "tests/t.py": b"z = 3\n"})
    base = version._digest(root, "e1")
    (root / "tests" / "t.py").write_bytes(b"z = 4\n")
    (root / "notes.txt").write_bytes(b"ghi chu")
    assert version._digest(root, "e1") == base
    assert version._digest(root, "e2") != base
    (root / "plan" / "b.py").write_bytes(b"y = 3\n")
    assert version._digest(root, "e1") != base
