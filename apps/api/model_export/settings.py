"""Cấu hình bộ xuất GLB phía API (N62-N64) và lịch quét (mẫu `apps/api/lighting_bake/settings.py`).

"Hàm worker nhập": lịch `sweep_model_exports` chạy trong beat của worker đọc module này, nên chỉ `pydantic_settings`.
"""

from functools import cache

from pydantic import PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelExportSettings(BaseSettings):
    """Phiên bản gói/bộ biên dịch và trần snapshot của N62; mốc tuổi, số bản giữ của lịch quét."""

    model_config = SettingsConfigDict(extra="ignore", env_file=None)

    model_export_pack_version: str = "m1-01-pack-r1"
    """Gói vật liệu/mẫu worker dựng bằng (nạp bằng `python -m apps.api.model_export.cli import-pack`); vào dấu vân."""
    model_export_compiler_version: str | None = None
    """`None` → suy từ mã (`compiler_version()` + băm `snapshot_source.py`); chỉ đặt khi cần ghim tay."""
    model_export_snapshot_max_bytes: PositiveInt = 64 * 1024 * 1024
    """Trần `snapshot.json` N62 ghi; khớp `MODEL_EXPORT_SNAPSHOT_MAX_BYTES` của worker (worker đọc với cùng trần)."""

    model_export_resend_after_s: PositiveInt = 600
    """Lượt `queued` im quá chừng này → gửi lại task (broker mất tin nhắn)."""
    model_export_queued_max_age_s: PositiveInt = 2 * 3600
    """Lượt `queued` cũ hơn → `failed` `MODEL_EXPORT_STALLED` (worker `bake` không chạy)."""
    model_export_running_max_age_s: PositiveInt = 15 * 60
    """Lượt `running` nhận lần cuối (`started_at`) cũ hơn → `MODEL_EXPORT_STALLED` (worker chết). Phải lớn hơn trần một
    lượt dựng của worker (`MODEL_EXPORT_TIMEOUT_S`, 270 s) cộng thời gian tải gói và ghi kho: hai trần chỉnh cùng nhau,
    nâng trần Blender gần mức này thì lịch quét chốt nhầm lượt đang chạy."""
    model_export_keep_done: PositiveInt = 5
    """Mỗi dự án giữ object của chừng này lượt `done` mới nhất."""


@cache
def get_model_export_settings() -> ModelExportSettings:
    """Cấu hình của tiến trình, đọc biến môi trường một lần."""
    return ModelExportSettings()


def reset_model_export_settings_cache() -> None:
    """Chỉ cho test: đọc lại biến môi trường ở lần gọi sau."""
    get_model_export_settings.cache_clear()
