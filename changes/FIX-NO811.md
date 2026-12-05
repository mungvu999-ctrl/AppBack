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
  `ended_at` còn trong `training_purge_after_s` — lịch dọn chỉ chọn job quá hạn đó nên không thể đang xoá trọng số.
  Sau đó đi đúng đường `succeeded` cũ (kiểm trọng số, ghi bản, xin đánh giá); trọng số không tin được → mã lỗi thật.
  Log `training_heartbeat_lost_revised`.
- J06 giữ nguyên cho mọi trường hợp khác: `finished` lặp sau `succeeded`, `finished(failed|cancelled)` muộn (lý do
  khoá vẫn là mất nhịp tim; `cancel_key` do chính lịch đặt), `failed` mã khác, artifact đã dọn hay tới hạn dọn.
- Thang lùi `FINISHED_BACKOFF_S` (~51 phút) nằm trong hạn dọn mặc định (1 giờ): ghi ở docstring.
- Test (`test_finish.py`): tái hiện đường thật (lịch quét → `finished` muộn → `succeeded` + bản model); trọng số hỏng →
  `MODEL_CHECKSUM_MISMATCH`; bốn ca giữ phán quyết (đã dọn, tới hạn dọn — biên đúng bằng hạn, `finished(failed)`,
  `failed` mã khác).

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.

## Nợ và việc chưa làm

- NO-811 — đã sửa trong lát này.
