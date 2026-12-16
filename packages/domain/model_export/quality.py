"""Chất lượng kết quả (`ready|degraded|blocked`) từ sổ dựng và phép kiểm hình sau dựng.

Tách khỏi `status` của job: một lượt `done` vẫn có thể `blocked` (N64 khi đó không phục vụ `model.glb`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

from packages.domain.model_export.records import Record

Quality = Literal["ready", "degraded", "blocked"]


def quality_of(records: Iterable[Record | Mapping[str, Any]], geometry_issues: Iterable[Any] = ()) -> Quality:
    """`blocked` khi có bản ghi `critical` hoặc bất kỳ lỗi hình nào (kiến trúc hở/suy biến là nghiêm trọng);
    `degraded` khi có `major`; còn lại `ready`. Nhận cả `Record` lẫn dict đọc lại từ `report.json`."""
    sev = {r.severity if isinstance(r, Record) else r["severity"] for r in records}
    if "critical" in sev or any(True for _ in geometry_issues):
        return "blocked"
    return "degraded" if "major" in sev else "ready"
