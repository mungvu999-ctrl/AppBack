# QA-BE — sửa phía AppBack của đợt nghiệm thu QA 02/12/2026

Chủ dự án giao: BUG-10, 22, 26, 30, 36, 40, 41, phía máy chủ của BUG-46/52, BUG-60/61/63 nếu nằm ở AppBack; lượt hai
thêm BUG-29 (đếm mục chưa duyệt), BUG-56 (tên tệp lỗi của bộ hồ sơ) và yêu cầu sửa hết các lỗi đã hoãn.

## Đã làm

- BUG-30: `ml-policy.json` thêm `GetObject` cho `…/drawing-sets/*/files/*/texts/*`; `drawing_set.analyze` luôn ghi
  `texts/{i}.json` (rỗng khi trang không có chữ PDF). Gốc: khoá `ml` không có quyền đọc lớp chữ (NHA-14) và không có
  `ListBucket`, nên GET khoá vắng cũng trả `AccessDenied` → task đọc hỏng cả lượt → mọi trang "Khác · không đọc được chữ".
- BUG-46/52: mã dự án duy nhất (không phân biệt hoa thường) trong dự án còn sống của cùng người tạo, khoá tư vấn theo
  (người tạo, mã); trùng → 409 `PROJECT_CODE_TAKEN` `field: "code"`. `Idempotency-Key` của #25 vốn đã có.
- BUG-40/41: nginx `server_tokens off`, `Permissions-Policy`, `limit_req` theo IP cho `/api/*` (30 r/s, burst 200).
- BUG-36: `floors.version` (chỉ #34 sửa tầng và #13 sắp lại tăng, tường minh — lượt ghi nền như #35, pipeline, dựng bộ
  hồ sơ không tăng), `If-Match` tuỳ chọn ở #34, 409 `VERSION_CONFLICT`; phiên bản đi qua
  header (`X-Floor-Versions` ở #12, `ETag` ở #34) vì `FloorSchema` của FE là `.strict()`.
- BUG-63: #19 dựng `objectLabel` của thông báo gắn tầng theo tên tầng hiện tại; tầng đã xoá → tên lúc gửi + " (đã xoá)".
- BUG-29: `project_floor_summaries.unreviewed_total` (mục AI chưa duyệt: tường, ô mở, phòng, đồ đạc, kích thước); N1 thêm
  `unreviewedCount`, `status="done"` (và `approved`) chỉ khi số này 0.
- BUG-56: N54 báo mọi tệp khai lỗi trong `files: [{index, name, code}]`, giữ mã lỗi cũ.
- BUG-26: kiểm nhắc `NOT_A_FLOOR_PLAN_LIKELY` (`readiness.notices`, không chặn): ≤ 1 phòng, 0 ô mở, ≥ 10 chữ OCR, ≥ 40 %
  chữ dạng câu (≥ 3 từ, ≥ 12 ký tự). Đo: ảnh chụp giao diện của QA kêu (1 phòng, 0 cửa, 34 chữ, 0,68 câu); 0/95 bản vẽ
  thật bench-3d `ml-cache` (CAD, tô màu, quét, chụp nghiêng, ảnh nhỏ, PDF) và 0/64 lượt khác của stack local kêu. Không
  dùng màu: 15+ bản vẽ thật trong bench là mặt bằng tô màu. Chỉ có **một** mẫu âm (ảnh của QA) — ngưỡng chưa kiểm trên
  ảnh chụp/ảnh tài liệu khác.

## Hợp đồng mới (cho FE)

- #12 `GET /api/projects/{id}/floors`: header `X-Floor-Versions: <floorId>=<version>, …`.
- #34 `PATCH /api/projects/{id}/floors/{floorId}/spatial`: header vào `If-Match: "<version>"` (cũng nhận `W/"n"`, `n`;
  vắng hay `*` = last-write-wins như cũ; dạng khác → 422 `VALIDATION` `field: "ifMatch"`). Lệch → 409
  `{"code":"VERSION_CONFLICT","currentVersion":n,"remoteChanges":[],"requestId":…}`. 200 luôn có `ETag: "<version>"`.
- N1 `ProjectSummary.unreviewedCount` (số ≥ 0) — **FE phải khai khoá tuỳ chọn trước khi lát này lên `main`**
  (`ProjectSummarySchema` là `.strict()`).
- N54 422 (`VALIDATION` field `files.<i>.sizeBytes` / `FILE_TYPE_MISMATCH` / `CAD_NOT_SUPPORTED`) thêm
  `files: [{index, name, code: EMPTY_FILE | NOT_AN_IMAGE | CAD_NOT_SUPPORTED}]`. Tệp đuôi đúng mà ruột giả vẫn qua N54 và bị
  N56 đánh `rejected` từng tệp (`DrawingSetFile.rejectedCode`), các tệp còn lại đi tiếp.
- `readiness.notices[].code = "NOT_A_FLOOR_PLAN_LIKELY"`, `entityIds: []`.

## Nợ và việc chưa làm

- NO-873 (mở, vừa, chủ `apps/api/auth` + hợp đồng W9): khoá đăng nhập đã theo (email, IP) ở máy chủ; khoá chéo tài khoản
  là `useLockout` của AppFront (khoá cả form). `Retry-After` bị W9 kẹp ≤ 10 s trong khi khoá thật kéo tới hết cửa sổ
  900 s — muốn FE đếm ngược đúng phải nới W9 cho 429 đăng nhập (quyết định hợp đồng). **Đã sửa** (05/12/2026,
  `changes/FIX-NO873.md`): 429 khoá đăng nhập nói thời gian thật còn khoá; phía FE dùng số đó → NO-890.
- NO-874 (đã sửa lượt hai): PATCH tầng có `If-Match`/409; #13 sắp lại và #11 xoá vẫn last-write-wins (đổi thứ tự tăng
  `version` nên #34 sau đó vẫn bắt được).
- NO-875 (mở, vừa, chủ `apps/worker/pipeline_quality`): `NOT_A_FLOOR_PLAN_LIKELY` hiệu chỉnh trên một mẫu âm; cần thêm
  ảnh chụp màn hình/ảnh chụp tài liệu để đo tỉ lệ bắt được trước khi tin nó.
- NO-876 (mở, nhỏ, chủ `apps/api/spatial_read`): `unreviewed_total` của tầng cũ là 0 tới lượt ghi hay lượt đối chiếu
  `recount_floor` kế tiếp; dự án cũ giữ luật "xong" chỉ theo tường tới lúc đó.
