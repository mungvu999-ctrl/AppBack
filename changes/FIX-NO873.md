# FIX-NO873 — `Retry-After` của khoá đăng nhập nói thời gian thật, đóng NO-873 (05/12/2026)

Phiên điều phối giải nợ tồn đọng giao NO-873 (`changes/QA-BE.md`): khoá đăng nhập kéo tới hết cửa sổ đếm sai
(900 s) nhưng `Retry-After` bị W9 kẹp ≤ 10 s, nên khách không thể đếm ngược đúng.

## Đã làm

- **Ngoại lệ hẹp của W9** ở `packages/core/errors.py`: `ErrorCode.error(..., lockout=True)` chỉ cho 429, trần
  `MAX_LOCKOUT_RETRY_AFTER` = 3600 s thay vì 10 s. Mọi 429/503 khác giữ nguyên 1–10 s (FE tự thử lại GET/lệnh
  idempotent trong 15 s — lý do của W9 không đổi). Kiểm `retry_after` tách thành `_check_retry_after`.
- **`apps/api/auth/login_guard.py`**: kịch bản Lua trả thời gian tới lượt được thử thật = max(TTL khoá, TTL bộ đếm
  sai) — hết khoá 60 s mà bộ đếm còn thì lượt kế lại bị khoá, nên chờ thật là tới hết bộ đếm. Hạn mức mềm theo
  email giữ TTL bộ đếm email như cũ, chỉ bỏ kẹp 10 s. `lockout_retry_after` kẹp [1, 3600].
- Hạn mức theo IP (C11) và khôi phục mật khẩu vẫn đi `ratelimit.retry_after` (kẹp 10 s) — không đổi: NO-873 chỉ
  nói về khoá đăng nhập; cùng mã `RATE_LIMITED` mà hai nghĩa `Retry-After` khác nhau → NO-898 (review 06/12/2026).

## Hợp đồng với FE (W9)

- 429 `RATE_LIMITED` của `POST /api/auth/login` do **khoá** (email, IP) hay hạn mức mềm theo email: `Retry-After`
  là số giây thật còn khoá (tới 900 s với cấu hình mặc định, trần 3600). Đăng nhập là POST không idempotent nên lớp
  HTTP của FE không tự thử lại theo số này. 429 hạn mức theo IP (C11) vẫn ≤ 10 s.
- FE hiện bỏ qua header và khoá cứng `LOCKOUT_SECONDS` (60 s); `parseRetryAfterMs` còn kẹp 120 s → NO-890.

## Trạng thái cổng

| Bước | Trạng thái | Bằng chứng |
|---|---|---|
| Cổng đầy đủ | đạt | CI của PR #189 trên `3347c73d`: https://github.com/mungvu999-ctrl/AppBack/actions/runs/47538937792 (mọi job đạt) |
| `verify --fast` | chưa chạy | chủ dự án cấm chạy cổng trên máy (RAM); cổng đầy đủ do CI (R-33b) |

Lát sau `3347c73d` chỉ đổi tệp này và `docs/reviews/` — CI của PR chạy lại trên SHA mới.

## Nợ và việc chưa làm

- NO-873 — đã sửa trong lát này.
- NO-890 — AppFront `screens/auth/AuthScreen/useAuthScreen.ts` khoá form đăng nhập cố định `LOCKOUT_SECONDS` (60 s)
  bất kể `Retry-After`, và `lib/http/retry.ts` `parseRetryAfterMs` kẹp 120 s, nên đếm ngược vẫn sai so với khoá thật
  (tới 900 s). Nguyên nhân gốc: FE viết theo W9 cũ (header ≤ 10 s, vô dụng). Hướng sửa: 429 đăng nhập dùng
  `retryAfterSeconds` đọc không kẹp 120 s (rơi về 60 s khi vắng). Chủ: AppFront `screens/auth`. Mức P3. Mở.
- NO-898 — 429 `RATE_LIMITED` theo IP (C11) của đăng nhập và khôi phục mật khẩu vẫn kẹp `Retry-After` ≤ 10 s trong khi
  cửa sổ hạn mức dài hơn, nên cùng endpoint, cùng mã mà header lúc là thời gian thật (khoá), lúc là cận dưới. Nguyên
  nhân gốc: W9 kẹp chung mọi 429 để FE tự thử lại; NO-873 chỉ mở ngoại lệ cho khoá. Hướng: quyết W9 cho hạn mức của
  lệnh không idempotent (POST đăng nhập/khôi phục) — nói thời gian thật như khoá. Chủ: `apps/api/core/ratelimit.py`
  (+ hiến chương W9, người điều phối). Mức P3. Mở.
- NO-899 — `apps/api/auth/login_guard.py` `lockout_retry_after` chép lại `apps/api/core/ratelimit.retry_after`, chỉ khác
  trần (R-07). Nguyên nhân gốc: lát NO-873 không sửa module của chủ khác. Hướng: một hàm kẹp nhận trần ở
  `packages/core/errors.py`. Chủ: `apps/api/core` + `apps/api/auth`. Mức P3. Mở.
