# QA-BE — sửa phía AppBack của đợt nghiệm thu QA 02/12/2026

Chủ dự án giao: BUG-10, 22, 26, 30, 36, 40, 41, phía máy chủ của BUG-46/52, BUG-60/61/63 nếu nằm ở AppBack.

## Đã làm

- BUG-30: `ml-policy.json` thêm `GetObject` cho `…/drawing-sets/*/files/*/texts/*`; `drawing_set.analyze` luôn ghi
  `texts/{i}.json` (rỗng khi trang không có chữ PDF). Gốc: khoá `ml` không có quyền đọc lớp chữ (NHA-14) và không có
  `ListBucket`, nên GET khoá vắng cũng trả `AccessDenied` → task đọc hỏng cả lượt → mọi trang "Khác · không đọc được chữ".
- BUG-46/52: `projects/service.py` — mã dự án duy nhất (không phân biệt hoa thường) trong các dự án còn sống của cùng
  người tạo, khoá tư vấn theo (người tạo, mã) nên bấm nhanh song song chỉ tạo một; trùng → 409 `PROJECT_CODE_TAKEN`
  `field: "code"`. `Idempotency-Key` của #25 vốn đã có ở `AppRoute` — FE cần gửi nó.
- BUG-40/41: nginx `server_tokens off`, `Permissions-Policy`, `limit_req` theo IP cho `/api/*` (30 r/s, burst 200).

## Nợ và việc chưa làm

- NO-873 (mở, vừa, chủ `apps/api/auth` + hợp đồng W9): khoá đăng nhập đã theo (email, IP) ở máy chủ; khoá chéo tài khoản
  là `useLockout` của AppFront (khoá cả form). `Retry-After` bị W9 kẹp ≤ 10 s trong khi khoá thật kéo tới hết cửa sổ
  900 s — muốn FE đếm ngược đúng phải nới W9 cho 429 đăng nhập (quyết định hợp đồng).
- NO-874 (mở, vừa, chủ `apps/api/floors` + FE): PATCH tầng (#34) last-write-wins, `FloorOut` không có version/ETag;
  BUG-36 cần thêm phiên bản tầng vào dây và FE gửi `baseVersion`/`If-Match`.
- NO-875 (mở, lớn, chủ `apps/ml`): bước tải lên một tầng không có bộ phân loại "có phải mặt bằng không" (BUG-26);
  `NOT_A_PLAN` chỉ có ở bộ hồ sơ và dựa vào chữ — cần model hay luật ảnh mới.
