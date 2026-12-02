# NHA-54 — bật lớp YOLO `stair` cho dự án nhiều tầng, đóng NO-529 (02/12/2026)

Chủ dự án hỏi "code không bắt cầu thang à?". Lớp `stair` của model đồ đạc bị tắt cứng (`DISABLED_LABELS`) từ thời sản
phẩm chỉ làm căn hộ một tầng; bộ hồ sơ nhiều tầng đã mở cho người dùng thật (PR 161) nên nhà phố cần thấy thang.

## Đã làm

- `apps/worker/pipeline_orchestrate/dispatch.py`: `is_multistorey` — dự án có ≥ 2 tầng sống không phải mặt cắt;
  `queue_infer` nhận `detect_stairs` và đặt vào mọi `InferStepPayload`. Gọi ở `start._gd2` và quét bù `sweep._resend`.
- `packages/ml_contracts/payloads.py`: `InferStepPayload.detect_stairs` (mặc định `False`, thông điệp cũ như trước).
- `apps/ml/objects`: `pipeline_labels(..., stairs=True)` giữ `stair`; bước đồ đạc truyền cờ của payload. Dự án một tầng
  không đổi. Đầu ra là đồ đạc `kind="stair"` sẵn có trong hợp đồng (`packages/domain/spatial/model.py`), không đổi
  openapi, FE đã đọc được.

## Nợ và việc chưa làm

- NO-866 (mở, nhỏ, chủ `apps/ml/objects/detector.py`): `stair` dùng ngưỡng chung `CONFIDENCE_MIN` 0,25, chưa có ngưỡng
  riêng đo F1 như các lớp B2; còn nhầm sofa (F1 ≈ 0,70). Ghép với bộ dò hình học (NHA-55, chế độ "confirm") để lọc.
