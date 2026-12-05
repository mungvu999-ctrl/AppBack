# QA2-UPLOAD — gỡ bản vẽ của tầng, cooldown quên mật khẩu, loại công trình Văn phòng

- BUG-59/60: `DELETE /api/projects/{project_id}/floors/{floor_id}/drawing` (`drawings_remove_drawing`, `apps/api/drawings/remove.py`),
  cổng `floor.upload`, 204 idempotent. Khoá tầng → huỷ lượt chạy sống của tầng (worker không ghi lại bản vẽ) → `bind_scale_page`
  (đổi tên công khai từ `_bind_scale_page`, như khi thay bản vẽ) → xoá dòng `drawings` → dòng đếm `has_upload=false`, `none`.
  FE gọi cho "Xoá bản vẽ" và tầng cũ của "Gán cho tầng khác". Không ghi nhật ký hoạt động (như N53). Đếm dòng hợp đồng 113 → 114.
- AUTH-11: `PASSWORD_RESET_COOLDOWN_MIN` mặc định 15 → 1, khớp nút "Gửi lại thư sau 60 giây" của FE (trước đây gửi lại sau 60 s
  luôn 204 nhưng không có thư). Chống dò/spam vẫn có `recovery_ip_limit`.
- BUG-58: loại công trình `office` (Văn phòng) — `BuildingType`, CHECK của model, migration contract `r20261203_qa_office` (đổi CHECK, đăng ký ở
  `docs/contracts.toml` như `r20261024_fe3d_roof`).
- `docs/contracts/openapi.json` xuất lại bằng `run.sh openapi` như PR #176/#181; `tools/contract/schema-map.ts` thêm mục.

## Nợ và việc chưa làm

- NO-880: E2E-07 muốn quy chuẩn tự dùng bộ luật Văn phòng cho dự án loại `office`. Bộ luật "Văn phòng" có sẵn ở FE
  (`RULE_PRESETS` kind `commercial`, màn Quy chuẩn) nhưng phải áp tay; không gì đọc `building_type` để chọn sẵn.
  Nguyên nhân gốc: chưa từng nối loại công trình với bộ luật. Chủ: AppFront `screens/rules`. Mức P3. Mở.
- NO-881: ảnh xoay đúng 90° vẫn báo "Độ nghiêng 0,0°" (QA-03): `estimate_skew` cố ý gấp góc về (-45°, 45°]
  (`packages/vision/preprocess/geometry.py`), không đo hướng ảnh. Cần phép đo hướng (vd. hướng chữ OCR). Chủ:
  `packages/vision`. Mức P3. Mở — FE cũng chưa có nút xoay ảnh 90° (việc tiếp theo).
