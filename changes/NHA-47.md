# NHA-47 — chiều cao tường so với tầng (#12), tách quyền Redis của `ml` (#10) (30/11/2026)

Hai mục của lượt kiểm toàn repo. Chỉ deploy + test, không mã ứng dụng, không migration, không đổi dây API.

## Kế hoạch (viết trước mã)

1. **#12** — kiểm xem tường AI 3600 mm có vượt tầng 3000 mm thật không: pipeline có biết chiều cao tầng lúc dựng/ghi
   tường không, FE có kẹp không. Không thật → không sửa, ghi bằng chứng.
2. **#10** — liệt kê DB/khoá/lệnh Redis mà `ml` dùng thật, rồi tách quyền bằng Redis ACL trên chính `redis-broker`:
   `default` (api/worker/beat/migrate/bake) có mật khẩu, người dùng `ml` chỉ chạm khoá Celery và khoá an toàn của nó.

## Kết quả

### #12 — không phải lỗi, không sửa

- 3600 (`apps/worker/pipeline_build/constants.py:5`, `geometry.py:1191`, `:1432`) chỉ là chiều cao **giữ chỗ** lúc
  dựng (bước dựng không có DB). Trước khi ghi, `apps/worker/pipeline_persist/service.py:126` gọi
  `with_floor_height(built.layer, ctx.floor_height_mm)` (`merge.py:42-53`): mọi tường AI cao 3600 lấy `floors.height_mm`
  đọc dưới khoá tầng (`context.py:75`) — tầng tạo bởi N60 với 3000 (`confirm.py:278`) thì tường được ghi 3000. Không
  đường nào khác ghi lớp AI (`write_layer(merge=…)` chỉ gọi ở đây). Đã có test: `test_merge.py:44`
  (`test_with_floor_height_overrides_only_default_height_walls`), `test_persist_rules.py:146` (tài liệu tầng lưu
  đúng chiều cao tầng).
- FE không kẹp: `AppFront/src/lib/pascal/toPascal.ts:599` dựng tường cao `wall.heightMm`; `plan.ts:173`,
  `facade.ts:149` chỉ lấy chiều cao tầng khi tường không có `heightMm`. Không cần kẹp vì backend đã ghi đúng.
- `DEFAULT_HEIGHT_M = 3.3` (`packages/domain/drawing_set/heights.py:29`) là chiều cao **đề xuất** của tầng; N60 lấy
  số trong bản đóng băng (`confirm.py:_reviewed_levels`), 3000 chỉ khi hình không có cốt/chiều cao. Tường đi theo
  tầng nên ba hằng không thể làm tường xuyên sàn. Còn một khe khác: NO-808.

### #10 — ACL trên redis-broker

`ml` dùng thật (đọc mã `apps/ml`, `packages/messaging`): DB 0 Celery/kombu (hàng `ml.infer`/`ml.training`, gửi kết quả
vào `pipeline.cpu`/`default`, `unacked*`, `_kombu.binding.*`, hàng trả lời pidbox, pub/sub pidbox cho healthcheck
`inspect ping`), `CONFIG GET maxmemory-policy` (`celery_main.check_worker`); DB 2 `delivery:*` (`define_task`),
`lock:gpu:0`(+`:fence`), `training:slot`, `training:claim:*`, đọc `training:cancel:*` và `pipeline:cancelled:*`. Không
dùng DB 1 (Streams), không dùng `redis-cache`. Redis ACL không chia theo số DB nên rào là mẫu khoá.

- `deploy/redis/ml.acl` (mới): `+@all -@admin -@dangerous +config|get -scan -randomkey -client|tracking`, `&*`, mẫu
  khoá của danh sách trên; cờ huỷ chỉ đọc (`%R~`). `auth:*`, `rl:*` (DB 2) và `events:*` (DB 1) ngoài mọi mẫu.
- `deploy/redis/broker.sh` (mới, entrypoint của `redis-broker`): kiểm `REDIS_APP_PASSWORD`/`REDIS_ML_PASSWORD` (bắt
  buộc, khác nhau, chỉ ký tự an toàn trong URL, từ chối `change-me-*` ở staging/production như minio-init), ghi
  `/tmp/users.acl` (600, chủ redis) rồi `exec docker-entrypoint.sh redis-server … --aclfile`.
- `deploy/compose/base.yml`: `redis-broker` dùng script, nhận hai mật khẩu, healthcheck có `REDISCLI_AUTH`; `ml`,
  `ml-gpu` (và `ml-train` qua anchor) đặt `REDIS_BROKER_URL=${REDIS_ML_BROKER_URL:?…}`. dev/ci/prod kế thừa, không đổi.
- `deploy/compose/env.example`: `REDIS_APP_PASSWORD`, `REDIS_ML_PASSWORD`, `REDIS_BROKER_URL` có mật khẩu,
  `REDIS_ML_BROKER_URL` mới. `deploy/scripts/bundle.sh` đóng gói thêm `deploy/redis`. `ml.env.example`, README triển
  khai nêu biến mới.
- Test: `deploy/tests/test_redis_acl.py` (script thật với entrypoint giả; tệp ACL script sinh ra nạp vào Redis thật:
  worker Celery `ml` chạy task + gửi sang `pipeline.cpu` + trả lời ping, khoá an toàn của `ml` dùng được, khoá đăng
  nhập/Streams/FLUSHDB/KEYS/SCAN/CONFIG SET/ghi cờ huỷ bị `NOPERM`, nối không mật khẩu bị từ chối); `test_compose.py`
  (`ml` chỉ thấy URL `ml`), `test_env_example.py` (mật khẩu trong URL khớp biến, placeholder riêng).

## Cổng

| # | Lệnh | Mã thoát | Trạng thái |
|---|---|---|---|
| 1 | `bash tools/verify/run.sh verify --fast` | 1 | hỏng — bước 1 `ruff format` (một dòng test) |
| 2 | `bash tools/verify/run.sh verify --fast` | 1 | hỏng — bước 2 `ruff check` (E501, S106, SIM117 ở test) |
| 3 | `bash tools/verify/run.sh verify --fast` | 1 | hỏng — bước 2 `ruff check` (S105 ở test) |
| 4 | `bash tools/verify/run.sh verify --fast` | 125 | hỏng — pytest treo ở `test_ml_acl_runs_celery_worker_and_healthcheck_ping`: `ACL LOG` của Redis thử cho thấy `LLEN <tên>@<máy>.celery.pidbox…` bị từ chối, worker không lên; đã dừng container. Sửa: mẫu `~*.celery.pidbox*` (+ `~celeryev.*`) |
| 5 | `run.sh shell`: `pytest deploy/tests/test_redis_acl.py test_compose.py test_env_example.py` | 0 | đạt — 106 test |
| 6 | `bash tools/verify/run.sh verify --fast` | 0 | đạt — bước 1–5; 19 tệp test bị ảnh hưởng, 380 đạt; không đơn vị mã nào để đo độ phủ |

Phạm vi kiểm: fast + CI — CI của PR.

## Nợ và việc chưa làm

- NO-808 — sửa chiều cao tầng sau khi đã có tường (#34 `PATCH` floor, `apps/api/floors/service.py:_changed_fields`)
  không đổi `heightMm` của tường đã lưu; FE dựng tường theo `wall.heightMm` (`toPascal.ts:599`), nên hạ tầng thấp hơn
  tường có thể làm tường xuyên sàn trên. Nguyên nhân gốc: chưa xác định (chưa kiểm FE có tự cập nhật tường khi sửa
  tầng không). Chủ: `apps/api/floors` + AppFront. Mức: P3. Trạng thái: mở.
- NO-809 — `ml` vẫn ghi được vào hàng của worker (`default`, `pipeline.cpu`, `bake`) và phát lệnh pidbox (vd.
  `shutdown`) cho mọi worker: cần cho việc báo kết quả, khôi phục tin chưa ack và healthcheck. Task giả vẫn đi qua kiểm
  payload của `define_task`. Nguyên nhân gốc: một broker chung cho mọi app (BE-00 §7). Chủ: deploy/messaging. Mức: P3.
  Trạng thái: chấp nhận.
- NO-810 — `tools/verify/run.sh:188` dựng `TEST_SHARED_REDIS_BROKER_URL` không mật khẩu: stack f14 dựng lại từ
  compose này thì cổng không dùng chung được Redis của f14 nữa (`services.py` cảnh báo rồi tự dựng container riêng —
  vẫn đúng, chậm hơn). Chủ: `tools/verify` (người điều phối). Mức: P3. Trạng thái: mở.
- Chưa chạy trên stack compose thật (dev/f14/staging): ACL mới kiểm trên container Redis thật của test, chưa với
  `docker compose up` (entrypoint ảnh `redis:7-alpine`, healthcheck, worker `ml` có mingle/gossip/heartbeat bật).
