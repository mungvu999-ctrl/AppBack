# FIX-NO811 — `finished(succeeded)` thử lại muộn thắng phán đoán mất nhịp tim, đóng NO-811 (05/12/2026)

Phiên điều phối giải nợ tồn đọng giao NO-811 (`changes/NHA-46.md`).

## Nguyên nhân gốc

Runner trả claim ngay khi gửi `finished`, nhịp tim ngừng. Nếu `finished` lỗi tạm và phải thử lại quá
`training_heartbeat_timeout_s` (300 s), `sweep_lost_training_jobs` thấy job `running` mất nhịp tim, claim vắng → chốt
`failed` `TRAINING_HEARTBEAT_LOST`. Lượt thử lại sau đó gặp job đã kết thúc và bị bỏ theo J06 → mất bản model của cả
lượt huấn luyện. Lịch không thể biết còn `finished` đang chờ; chỉ `finished` biết. Đã tái hiện bằng test chạy lịch
quét thật rồi gửi `finished` (đỏ trên `origin/main`: job giữ `failed`, không bản model).

## Đã làm

- `apps/worker/training_bridge/tasks.py` `_sweep_verdict_revisable`: `finished(succeeded)` được ghi đè job `failed`
  **chỉ khi** `failure_code = TRAINING_HEARTBEAT_LOST` (phán đoán của lịch), `artifacts_purged_at IS NULL` và
  `ended_at` còn trong `training_purge_after_s`; không đua với lịch dọn vì lịch giữ chỗ dưới khoá hàng trước khi xoá
  (mục "Sửa theo review" dưới).
  Sau đó đi đúng đường `succeeded` cũ (kiểm trọng số, ghi bản, xin đánh giá); trọng số không tin được → mã lỗi thật.
  Log `training_heartbeat_lost_revised`.
- J06 giữ nguyên cho mọi trường hợp khác: `finished` lặp sau `succeeded`, `finished(failed|cancelled)` muộn (lý do
  khoá vẫn là mất nhịp tim; `cancel_key` do chính lịch đặt), `failed` mã khác, artifact đã dọn hay tới hạn dọn.
- Thang lùi `FINISHED_BACKOFF_S` (~51 phút) nằm trong hạn dọn mặc định (1 giờ): ghi ở docstring.
- Test (`test_finish.py`): tái hiện đường thật (lịch quét → `finished` muộn → `succeeded` + bản model); trọng số hỏng →
  `MODEL_CHECKSUM_MISMATCH`; bốn ca giữ phán quyết (đã dọn, tới hạn dọn — biên đúng bằng hạn, `finished(failed)`,
  `failed` mã khác).

## Sửa theo review 06/12/2026 (`docs/reviews/2026-12-06-fix-no-811-late-finished.md`)

- P2 #1 (CON-01): `failed` không còn là trạng thái cuối, nên lịch dọn có thể chọn job lúc `failed` rồi xoá trọng số
  sau khi `finished` muộn đã commit `succeeded` (giao dịch `finished` vắt qua hạn dọn, đồng hồ worker lệch).
  `jobs._purge_one` nay **giữ chỗ trước**: `UPDATE … SET artifacts_purged_at` có điều kiện (`failed|cancelled`,
  `ended_at < cutoff`, chưa dọn) dưới khoá hàng, rồi mới `delete_prefix`; kho lỗi → trả mốc về `NULL`, ném lại.
  `finished` đọc job dưới `FOR UPDATE` và đã từ chối khi `artifacts_purged_at` có giá trị → hai phía tuần tự hoá.
  Test: bên kia commit giữa `SELECT` và giữ chỗ (lịch khác / `succeeded`); đồng thời thật — `finished` giữ khoá
  hàng, lịch dọn chờ rồi bỏ; kho lỗi nhả chỗ, lượt sau dọn được. Tiến trình chết giữa giữ chỗ và xoá → tiền tố
  còn lại (rò kho của job hỏng) → NO-930.
- P3 #2: `test_finished_backoff_fits_in_purge_window` giữ ràng buộc tổng `FINISHED_BACKOFF_S` < `training_purge_after_s`.
- P3 #3: hướng sửa do phiên điều phối giao trong brief giải nợ 05/12/2026; không có câu duyệt riêng của chủ dự án về
  J06. J06 theo `CASE.md` (một `finished` lặp không ghi lại kết quả đã chốt) vẫn giữ: chỉ phán đoán
  `TRAINING_HEARTBEAT_LOST` của lịch được sửa, không kết quả nào do runner gửi bị ghi đè.

## Trạng thái cổng

| Bước | Trạng thái | Bằng chứng |
|---|---|---|
| ruff, `ruff format`, mypy `apps/worker/training_bridge` | đạt | chạy tại chỗ, mã thoát 0 |
| `test_jobs.py` + `test_finish.py` (Postgres, Redis thật) | đạt (51) | `run.sh shell`, mã thoát 0 |
| Cổng đầy đủ | CI của PR #187 | `gh pr checks 187` trên SHA đầu nhánh (không chạy trên máy, R-33b) |

## Nợ và việc chưa làm

- NO-811 — đã sửa trong lát này.
- NO-930 — `apps/worker/training_bridge/jobs.py` `_purge_one`: tiến trình chết giữa giữ chỗ (`artifacts_purged_at`) và
  `delete_prefix`, hay lượt nhả chỗ sau lỗi kho cũng lỗi, thì tiền tố artifact của job `failed|cancelled` còn trong kho
  mãi, lịch dọn không chọn lại. Nguyên nhân gốc: mốc dọn vừa là khoá giữ chỗ vừa là dấu "đã xoá" (đổi thứ tự để không
  xoá trọng số của `succeeded`, review 06/12/2026). Hướng: cột/trạng thái giữ chỗ riêng có hạn, hay lịch đối soát tiền
  tố mồ côi trong kho. Chủ: `apps/worker/training_bridge`. Mức P3. Mở.
