"""Cấu hình bộ xuất GLB phía API/lịch quét (mẫu `apps/api/lighting_bake/settings.py`).

"Hàm worker nhập": lịch `sweep_model_exports` chạy trong beat của worker đọc module này, nên chỉ `pydantic_settings`.
"""

from functools import cache

from pydantic import PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelExportSettings(BaseSettings):
    """Mốc tuổi và số bản giữ của lịch quét `sweep_model_exports`."""

    model_config = SettingsConfigDict(extra="ignore", env_file=None)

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
