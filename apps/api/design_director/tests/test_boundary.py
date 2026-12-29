"""Ranh giới nhập của `state`, `jobs`, `settings`: worker và beat nhập chúng (BE-00 §7).

Mẫu `apps/worker/datasets/tests/test_boundary.py`: nhập module trong tiến trình con mà các gói
web/crypto (`WORKER_BLOCKED`) bị đặt `None`, nên mọi lượt nhập `apps.api.core` kéo theo
`fastapi`/`starlette` đều vỡ ngay.
"""

import subprocess
import sys
from pathlib import Path
from typing import Final

import pytest

from apps.api.project_settings.schemas import DocumentLookOut
from packages.domain.design_director.answer import LOOK_COLOURS, LOOK_FLAGS, LOOK_OPTIONS
from packages.testing.boundary import WORKER_BLOCKED

REPO_ROOT: Final = Path(__file__).resolve().parents[4]
IMPORT_TIMEOUT_S: Final = 120.0


@pytest.mark.parametrize(
    "module",
    ["apps.api.design_director.state", "apps.api.design_director.jobs", "apps.api.design_director.settings"],
)
def test_imports_without_web_or_crypto_packages(module: str) -> None:
    """Nhập được khi `fastapi`, `starlette`, `uvicorn`, `jwt`, `argon2` bị chặn, và không kéo `apps.api.core`."""
    blocked = "; ".join(f"sys.modules[{name!r}] = None" for name in WORKER_BLOCKED)
    check = "assert not [m for m in sys.modules if m.startswith('apps.api.core')]"
    result = subprocess.run(  # noqa: S603 — trình thông dịch của chính tiến trình test, mã cố định
        [sys.executable, "-c", f"import sys; {blocked}; import {module}; {check}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=IMPORT_TIMEOUT_S,
    )

    assert result.returncode == 0, result.stderr


def test_look_uses_the_document_look_wire_shape() -> None:
    """Tên trường và giá trị của `result.look` khớp `documentLook` của N5 (trừ `source`, `style`), để web dùng chung."""
    schema = DocumentLookOut.model_json_schema()["properties"]
    assert {*LOOK_COLOURS, *LOOK_FLAGS, *LOOK_OPTIONS} == set(schema) - {"source", "style"}
    for name, values in LOOK_OPTIONS.items():
        enum = next(option["enum"] for option in schema[name]["anyOf"] if "enum" in option)
        assert set(values) == set(enum), name
