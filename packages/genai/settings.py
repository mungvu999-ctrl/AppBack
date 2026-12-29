"""Cấu hình cổng mô hình sinh (AID-01), chỉ đọc biến môi trường.

Đọc **lười** qua `get_genai_settings()` như các gói khác (nạp module không đọc settings).
Có `DESIGN_DIRECTOR_GEMINI_API_KEY` thì dùng Gemini API, không thì khoá Vertex; thiếu cả hai là trạng thái
hợp lệ: `create_genai` trả `None` và tính năng tự tắt.
"""

import json
import re
from functools import cache

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class GenAISettings(BaseSettings):
    """Khoá Gemini API thường, khoá service account (nội dung JSON), dự án GCP và tên hai mô hình.

    `hide_input_in_errors`: lỗi kiểm của pydantic in cả giá trị đầu vào thô, tức là in khoá.
    """

    model_config = SettingsConfigDict(extra="ignore", env_file=None, hide_input_in_errors=True)

    design_director_gemini_api_key: SecretStr | None = None
    design_director_vertex_sa_json: SecretStr | None = None
    design_director_vertex_project: str | None = None
    design_director_model: str = "gemini-3.8-flash"
    design_director_photo_model: str = "gemini-nano-banana-3"

    @model_validator(mode="after")
    def _validate_key(self) -> "GenAISettings":
        """Khoá sẽ dùng phải đúng dạng; khoá Vertex mà thiếu dự án ở cả setting lẫn khoá → lỗi lúc nạp."""
        if self.api_key():
            return self
        info = self.service_account_info()
        if info is not None and not self.project():
            raise ValueError("Cần DESIGN_DIRECTOR_VERTEX_PROJECT hoặc project_id trong khoá service account")
        return self

    def api_key(self) -> str | None:
        """Khoá Gemini API đã cắt khoảng trắng; rỗng → `None`.

        Khoá đi vào header HTTP: ký tự lạ (dán thừa dòng, dấu cách) thì `http.client` ném lỗi **có in khoá**, nên chặn
        ở đây bằng lỗi không nêu giá trị.
        """
        secret = self.design_director_gemini_api_key
        key = secret.get_secret_value().strip() if secret else ""
        if not re.fullmatch(r"[!-~]*", key):
            raise ValueError("DESIGN_DIRECTOR_GEMINI_API_KEY chứa ký tự không hợp lệ")
        return key or None

    def service_account_info(self) -> dict[str, object] | None:
        """Nội dung khoá đã giải JSON; `None` khi chưa cấu hình (chuỗi rỗng coi như thiếu)."""
        secret = self.design_director_vertex_sa_json
        raw = secret.get_secret_value().strip() if secret else ""
        if not raw:
            return None
        try:
            info = json.loads(raw)
        except ValueError:
            raise ValueError("DESIGN_DIRECTOR_VERTEX_SA_JSON không phải JSON") from None
        if not isinstance(info, dict):
            raise ValueError("DESIGN_DIRECTOR_VERTEX_SA_JSON phải là đối tượng JSON")
        return info

    def project(self) -> str | None:
        """Dự án GCP: setting thắng, không thì `project_id` của khoá."""
        if self.design_director_vertex_project:
            return self.design_director_vertex_project
        info = self.service_account_info()
        value = info.get("project_id") if info else None
        return value if isinstance(value, str) and value else None


@cache
def get_genai_settings() -> GenAISettings:
    """Cấu hình của tiến trình, đọc biến môi trường một lần."""
    return GenAISettings()


def reset_genai_settings_cache() -> None:
    """Chỉ cho test: đọc lại biến môi trường ở lần gọi `get_genai_settings()` sau."""
    get_genai_settings.cache_clear()
