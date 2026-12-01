# NHA-41 — bốn lỗi "phải sửa" của lượt kiểm toàn repo (30/11/2026)

Chỉ backend + deploy, không migration, không đổi dây API.

## Kế hoạch (viết trước mã)

1. **Dọn lượt tải xoá lượt còn sống** (`apps/api/drawings`): `_save_chunk` làm mới `uploads.updated_at` (khúc mới là
   dấu hiệu còn sống); `_purge_abandoned` xoá dòng trước (chờ khoá `FOR UPDATE` của #6/#7, xét lại điều kiện) rồi mới
   xoá kho — lượt vừa `complete` không mất `original.*`; kho hỏng thì phần còn lại là mồ côi, `run_orphan_purge` dọn.
2. **Dọn artifact xoá lượt mới nhất** (`apps/worker/pipeline_steps/purge.py`): `_select_due` bỏ qua lượt mà route còn
   đọc — lượt `completed` mới nhất chưa bị thay (`spatial_read.detected.latest_run`) và lượt `completed|failed` mới
   nhất chưa bị thay (`drawing_sets.service`).
3. **Khoá gốc MinIO mẫu** (`deploy/minio/init.sh`): `change-me…` ở staging/production → thoát 1 trước mọi lệnh `mc`;
   `minio-init` nhận `APP_ENV` tường minh ở `base.yml` (env_file prod là `required: false`).
4. **Log chưa bao giờ bật** (`packages/core`, `apps/api/core/app.py`, `packages/messaging/celery_app.py`): `serve()` là
   điểm vào uvicorn (bật `configure_logging` rồi `create_app`); receiver `setup_logging` của Celery bật log đã che cho
   worker/beat/ml theo `LogSettings` (tách `LOG_LEVEL`/`LOG_JSON` khỏi `CoreSettings` vì ảnh `ml` không cầm
   `SECRET_KEY`). Worker thử của pytest gỡ receiver trong lúc dựng (như NO-078).

## Kết quả

- Test mới: khúc làm mới `updated_at`; lượt `complete` sau bước chọn còn dòng + bản gốc; kho hỏng vẫn xoá dòng; lượt
  mới nhất (`completed`, `failed`) quá hạn giữ còn `runs/`; `init.sh` từ chối khoá mẫu ở production/staging, nhận ở
  dev; `serve` bật log trước khi dựng app; tín hiệu `setup_logging` đọc `LOG_*` không cần `SECRET_KEY`.
- `build_scene` (test purge) mặc định thêm một lượt `completed` mới hơn cùng tầng, để các test cũ vẫn mô tả lượt lịch sử.

## Cổng

| # | Lệnh | Mã thoát | Trạng thái |
|---|---|---|---|
| 1 | `bash tools/verify/run.sh verify --fast` (lượt đầu) | 1 | hỏng — bước 2 `ruff check` (2 × E501, S106 ở test) |
| 2 | `bash tools/verify/run.sh verify --fast` | 0 | đạt — bước 1, 2, 3, 4, 5, 8; cả bộ 13 239 test; độ phủ các đơn vị bị chạm |

Phạm vi kiểm: fast + CI — CI của PR.

## Nợ và việc chưa làm

- Không có.
