# QA2-UPLOAD — gỡ bản vẽ của tầng, cooldown quên mật khẩu, loại công trình Văn phòng

- BUG-59/60: `DELETE /api/projects/{project_id}/floors/{floor_id}/drawing` (`drawings_remove_drawing`, `apps/api/drawings/remove.py`),
  cổng `floor.upload`, 204 idempotent. Khoá tầng → huỷ lượt chạy sống của tầng (worker không ghi lại bản vẽ) → đặt
  `uploads.removed_at` cho mọi lượt tải đã kết thúc của tầng → `bind_scale_page` (đổi tên công khai từ `_bind_scale_page`, như
  khi thay bản vẽ) → xoá dòng `drawings` → dòng đếm `has_upload=false`, `none`. FE gọi cho "Xoá bản vẽ" và tầng cũ của "Gán cho
  tầng khác". Đếm dòng hợp đồng 113 → 114.
- Gỡ phải bền (review #184 finding 1): N7 bỏ lượt tải có `removed_at`, N51 trả 404 `resource:"upload"` cho chúng (như tầng đã
  xoá, không mã lỗi mới), nên "Xử lý lại" (N7 → N51) không đưa bản vẽ vừa gỡ quay lại. Lượt tải `receiving` không bị đánh dấu
  (#7 chốt sau lượt gỡ = bản tải mới); bản tải mới sau khi gỡ hiện ở N7 và chạy lại được như thường. Migration expand
  `r20261205_qa2_upload` (cột nullable, không đổi CHECK `status` — tập đó dùng chung với `drawing_sets`).
- Nhật ký: gỡ ghi một dòng `floor.drawing_remove` (`ActivityKind.FLOOR_DRAWING_REMOVE`, `logged = true`) khi có lượt tải hay bản
  vẽ bị gỡ; tầng đã trống gỡ lần nữa không thêm dòng. `outside = true` như N53 (cắm cờ huỷ + phát `Progress` sau commit), có
  hai test C10 riêng. Đếm `logged` 32 → 33, `outside` 13 → 14.
- AUTH-11: `PASSWORD_RESET_COOLDOWN_MIN` mặc định 15 → 1, khớp nút "Gửi lại thư sau 60 giây" của FE (trước đây gửi lại sau 60 s
  luôn 204 nhưng không có thư). SEC-14: thêm trần theo tài khoản `PASSWORD_RESET_ACCOUNT_MAX_PER_HOUR` (mặc định 5) — đếm mọi
  lượt N8 theo `email_key` trong một giờ trên Redis `safe` (cùng bộ đếm cửa sổ cố định với `recovery_ip`, lõi chung
  `over_quota` ở `apps/api/core/ratelimit.py`); vượt trần vẫn 204, cùng đường PING như cooldown, chỉ không có thư (C27/C28).
- BUG-58: loại công trình `office` (Văn phòng) — `BuildingType`, CHECK của model, migration contract `r20261203_qa_office` (đổi CHECK, đăng ký ở
  `docs/contracts.toml` như `r20261024_fe3d_roof`); test PUT cài đặt với `office` đi tới CHECK của DB.
- `docs/contracts/openapi.json` xuất lại bằng `run.sh openapi` như PR #176/#181; `tools/contract/schema-map.ts` thêm mục.

## Nợ và việc chưa làm

- NO-883: E2E-07 muốn quy chuẩn tự dùng bộ luật Văn phòng cho dự án loại `office`. Bộ luật "Văn phòng" có sẵn ở FE
  (`RULE_PRESETS` kind `commercial`, màn Quy chuẩn) nhưng phải áp tay; không gì đọc `building_type` để chọn sẵn.
  Nguyên nhân gốc: chưa từng nối loại công trình với bộ luật. Chủ: AppFront `screens/rules`. Mức P3. Mở.
  (Trước đây ghi nhầm là NO-880, trùng `changes/NHA-61.md`.)
- NO-884: ảnh xoay đúng 90° vẫn báo "Độ nghiêng 0,0°" (QA-03): `estimate_skew` cố ý gấp góc về (-45°, 45°]
  (`packages/vision/preprocess/geometry.py`), không đo hướng ảnh. Cần phép đo hướng (vd. hướng chữ OCR). Chủ:
  `packages/vision`. Mức P3. Đã sửa một phần (`changes/FIX-NO884.md`: cảnh báo `ORIENTATION_ROTATED`, ~30 % ảnh nằm
  ngang); phần còn lại → NO-893; nút xoay 90° của FE → NO-896.
  (Trước đây ghi nhầm là NO-881.)
- NO-885: gỡ bản vẽ không đụng lớp không gian của tầng: `floor_documents` (tường/phòng pipeline dựng từ bản vẽ vừa gỡ) giữ
  nguyên, nên sau "Gán cho tầng khác" tầng cũ vẫn hiện hình học của bản vẽ đã chuyển đi trong màn Duyệt/3D. Nguyên nhân gốc:
  chưa quyết — **cần chủ dự án quyết** gỡ bản vẽ có xoá luôn tường/phòng (mục nguồn pipeline) của tầng không. Chủ:
  `apps/api/drawings/remove.py` (+ `spatial_write` nếu xoá). Mức P2. Đã sửa 2026-12-05 (`changes/NO-885.md`: chủ dự án quyết gỡ bản vẽ xoá sạch lớp, có xác nhận chỗ sửa tay). Cùng gốc: bộ bản vẽ
  (`drawing_sets/assembly.py:221-235`, `stacking.py:147-155`) đi view → upload không xét `removed_at`, nên tầng vừa gỡ
  bản vẽ vẫn nhận mái/xếp chồng từ bộ bản vẽ (review #184 vòng 2).
- NO-886: `drawing_sets/confirm.py` `_view_rows` coi tầng "có bản vẽ" khi có bất kỳ lượt tải `complete` nào, không bỏ lượt tải
  đã gỡ (`removed_at`), nên xác nhận bộ hồ sơ vào tầng vừa gỡ bản vẽ vẫn 409 `FLOOR_HAS_DRAWING` (người dùng phải chọn "thay").
  Nguyên nhân gốc: điều kiện viết trước khi có `removed_at`. Chủ: `apps/api/drawing_sets`. Mức P3. Đã sửa 2026-12-05
  (`changes/NO-885.md`).
