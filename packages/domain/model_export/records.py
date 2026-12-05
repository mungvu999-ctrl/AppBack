"""Sổ dựng: thực thể nào được dựng, dựng giảm hay bỏ qua, và vì sao.

Sổ đi vào `plan.json`, `report.json` và mục `issues` của lượt xuất; `reason` là câu tiếng Việt FE hiện nguyên văn.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Status = Literal["built", "degraded", "skipped"]
Severity = Literal["info", "minor", "major", "critical"]


@dataclass(frozen=True)
class Record:
    """Kết quả của một thực thể trên một tầng; `reason` rỗng khi dựng đúng như tài liệu."""

    level: str
    kind: str
    id: str
    status: Status
    severity: Severity
    reason: str = ""


@dataclass
class RecordBook:
    """Danh sách bản ghi chỉ thêm, kèm bộ đếm `kind:status`."""

    records: list[Record] = field(default_factory=list)

    def add(self, level: str, kind: str, id: str, status: Status, severity: Severity, reason: str = "") -> Record:
        """Thêm một bản ghi và trả lại nó (người gọi đọc lại `reason` khi cần)."""
        rec = Record(level, kind, id, status, severity, reason)
        self.records.append(rec)
        return rec

    def counts(self) -> dict[str, int]:
        """`{"wall:built": n, …}` xếp theo khoá, để `report.json` tất định."""
        return dict(sorted(Counter(f"{r.kind}:{r.status}" for r in self.records).items()))

    def to_dicts(self) -> list[dict[str, Any]]:
        """Bản ghi dạng dict thuần (dạng của `report.json`/`plan.json`)."""
        return [asdict(r) for r in self.records]
