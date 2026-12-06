"""Mã lỗi riêng của bộ xuất GLB (N62-N64); mã hỏng của job (`failureCode`) ở `state.py`."""

from typing import Final

from packages.core.error_codes import NOT_FOUND
from packages.core.errors import ERRORS, AppError

MODEL_EXPORT_NOT_READY = ERRORS.define("MODEL_EXPORT_NOT_READY", 409)
"""N64: tệp xin tải chưa có — lượt chưa `done`, hoặc `model.glb` của lượt `blocked` (không lưu GLB)."""

MODEL_EXPORT_RESOURCE: Final = "modelExport"


def export_not_found() -> AppError:
    """404 `NOT_FOUND` `resource:"modelExport"` — chưa có lượt, id sai mẫu, lượt của dự án khác."""
    return NOT_FOUND.error(resource=MODEL_EXPORT_RESOURCE)
