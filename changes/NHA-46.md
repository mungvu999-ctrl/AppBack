# NHA-46 — lỗi đúng/sạch còn lại của lượt kiểm toàn repo (30/11/2026)

Chủ dự án: "Tiếp tục fix all đã xong t merge". Trên `main` sau khi PR #162 đã merge. Không migration,
không đổi `openapi.json` (route N41 chỉ thêm dependency hạn mức, docstring giữ nguyên).

## Kế hoạch (viết trước mã)

1. **#6 tầng hầm** (`storeys._number_clusters`): cụm dưới cụm gần 0 đánh số `0, -1, …` (`i - g + 1`) thay vì số dương
   trùng tầng 1, 2; `_rows` đã bỏ số < 1.
2. **#7 cốt cách đúng 30 mm**: một phép so `levels.within_tol` (làm tròn mm) cho bốn chỗ gộp cốt (`levels._clusters`,
   `heights._build_ladder`, `chain._cluster`, `storeys._merge`).
3. **#8 `finished` của huấn luyện**: thang lùi riêng `FINISHED_BACKOFF_S` (10, 60, 300, 900, 1800 s ≈ 51 phút) qua
   `define_task(backoff=…)`.
4. **#9 N41 ảnh nhỏ trang**: hạn mức theo người `DRAWINGS_THUMBNAIL_RATE_LIMIT` 30 / 600 s (`store="cache"`, mở khi
   Redis hỏng như #5); `cases.toml` thêm C11.
5. **#16 dọn kho**: `S3Storage.delete_prefix` xoá sót object → log tên rồi `DEPENDENCY_UNAVAILABLE` (thay
   `RuntimeError`); `run_pipeline_artifact_purge` bỏ qua dòng hỏng (log, không đánh dấu) thay vì dừng cả lô.
6. **#17 lượt đọc bộ hồ sơ**: `_queue_read` gửi thẳng ngay sau commit (`asyncio.to_thread`), broker hỏng → task thử lại.
7. **#18 client Redis**: đóng client dựng mới mỗi lượt ở lịch quét bước, khoá dựng dataset, khoá GPU bake.
8. **#19 gọn**: `js_round` một bản (domain); `open_worker_storage` ở `packages/storage/settings.py` thay chín bản chép;
   `client_host` một bản ở `apps/api/auth/sessions.py`; xoá `violation_found`, `drawing_url`, `finalize_upload_stream`,
   `operation_rows` (chỉ test dùng); `apps/ml` bỏ `pyclipper`, `six`, `shapely`, `safetensors` (đến gián tiếp),
   `packages/domain` khai `shapely`; khoá lại `uv.lock`.

## Kết quả

Theo kế hoạch trên; xem CI của PR.

## Cổng

Cổng nhanh cục bộ không chạy hết: lượt 1 treo ở 99 % (worker xdist chết, ba cổng chạy song song), lượt 2 bị
SIGKILL ở 52 % (exit 137) khi một cổng khác chạy cùng máy. CI của PR là cổng.

## Nợ và việc chưa làm

- NO-811 — `finished` thử lại muộn vẫn thua lịch `sweep_lost_training_jobs`: runner trả claim khi gửi `finished`, nhịp
  tim ngừng, nên sau `training_heartbeat_timeout_s` (300 s) lịch chốt job `failed` `TRAINING_HEARTBEAT_LOST`; lượt thử
  lại sau đó gặp job đã kết thúc và bỏ qua (J06). Thang dài hơn (#8) chỉ cứu được khi DB cũng hỏng (lịch cũng không
  chạy). Gốc: lịch không biết còn `finished` đang chờ. Hướng sửa (cần chủ quyết vì đổi J06): `finished(succeeded)` được
  ghi đè `TRAINING_HEARTBEAT_LOST` khi `artifacts_purged_at` còn NULL. Chủ: `apps/worker/training_bridge`. Mức P2.
  **Đã sửa** (05/12/2026, `changes/FIX-NO811.md`).
