# QA-AI — sửa phía AppBack của nhóm "3. AI xử lý", đợt QA 03/12/2026

## Đã làm

- QA-06 (UP-20, AI-12): N51 `drawings_rerun_upload` chạy lại cả lượt tải mà lượt chạy mới nhất đã `completed`, không
  chỉ `failed`: nút "Xử lý lại" của FE (không kèm tệp mới) gọi N7 → N51 cho từng tầng, để áp cài đặt dự án mới (vd. tắt
  "Nhận diện đồ đạc", đọc lúc chạy ở `pipeline_steps/step_done.py`). Gốc: FE chỉ chuyển trang, còn N51 trả 409
  `PIPELINE_NOT_FAILED` cho lượt đã xong. Bỏ mã lỗi đó (không còn nơi ném). Phần đã duyệt/sửa tay vẫn giữ nhờ
  `merge_pipeline_result`; cùng lượt tải nên `set_current_drawing` cập nhật bản vẽ tại chỗ, giữ `id`.
- QA-11 (AI-04): `pipeline_runs.step_ended_at` JSONB nullable (migration `r20261203_qa_ai`, expand thuần), `_apply` ghi
  giờ xong/hỏng của từng bước; N7b trả `stepEndedAt` (vắng với lượt cũ, W2). Gốc: DB chỉ có `started_at`/`ended_at` của
  cả lượt, nên tab Nhật ký không có nguồn cho mốc từng bước.

## Hợp đồng (cho FE)

- N7b `PipelineRunOut.stepEndedAt?: {<id bước>: datetime}` — `PipelineRunSchema` của FE là `.strict()`, nên PR FE cùng
  đợt phải vào trước hoặc cùng lúc. `openapi.json` cập nhật tay (thêm một thuộc tính, mô tả).
- N51 không còn 409 `PIPELINE_NOT_FAILED`.

## Nợ và việc chưa làm

- NO-877: mô tả N51 trong `router.py`/`openapi.json` còn ghi "chạy lại lượt tải hỏng" — để nguyên vì đổi docstring
  route là đổi hợp đồng do người điều phối xuất.
- NO-878: QA-10 (G2-medium ra 12 phòng so với 7 không gian của đáp án) chưa sửa — giả thuyết: `_envelope_outlines`
  (`apps/worker/pipeline_build/rooms.py:779`) nhận cả phần căn bên cạnh bị cắt ở mép ảnh, cộng hộp kỹ thuật, buồng thang
  ngoài căn được khoanh. Chưa đo được vì Docker hỏng lúc làm; cần phát lại dựng phòng trên `walls.json`/`objects.json`
  của lượt G2 ở `31bc4948` (r4) và `main`.
