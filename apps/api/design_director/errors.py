"""Mã lỗi riêng của AI chọn phong cách; mã lõi (`NOT_FOUND`, `VALIDATION`) ở `packages.core.error_codes`.

Câu chữ cho người dùng (FE): `DESIGN_DIRECTOR_DISABLED` "Tính năng AI gợi ý nội thất đang tạm tắt.",
`DESIGN_DIRECTOR_QUOTA` "Dự án đã dùng hết lượt AI gợi ý nội thất hôm nay, vui lòng thử lại vào ngày mai.",
`DESIGN_DIRECTOR_PHOTO_FAILED` "Chưa tạo được ảnh, vui lòng thử lại.",
`DESIGN_DIRECTOR_PHOTO_REFUSED` "AI từ chối tạo ảnh này, hãy đổi câu mô tả hoặc góc chụp."
"""

from typing import Final

from packages.core.errors import ERRORS

DESIGN_DIRECTOR_DISABLED = ERRORS.define("DESIGN_DIRECTOR_DISABLED", 503)
"""Công tắc tắt hoặc thiếu khoá."""

DESIGN_DIRECTOR_QUOTA = ERRORS.define("DESIGN_DIRECTOR_QUOTA", 429)
"""Chủ dự án đã dùng hết lượt trong ngày UTC: `DESIGN_DIRECTOR_DAILY_QUOTA` (N48) hay
`DESIGN_DIRECTOR_PHOTO_DAILY_QUOTA` (tạo ảnh), hai số đếm riêng."""

DESIGN_DIRECTOR_PHOTO_FAILED = ERRORS.define("DESIGN_DIRECTOR_PHOTO_FAILED", 503)
"""Google không trả lời, trả lỗi hay trả thứ không phải ảnh. 503 vì W8 không có 502."""

DESIGN_DIRECTOR_PHOTO_REFUSED = ERRORS.define("DESIGN_DIRECTOR_PHOTO_REFUSED", 503)
"""Google trả lời nhưng không có ảnh: bộ lọc an toàn chặn, hay mô hình từ chối."""

RETRY_AFTER_S: Final = 10
"""`Retry-After` của mọi mã ở đây — W9 giới hạn 1-10 s; FE không tự thử lại các mã này."""
