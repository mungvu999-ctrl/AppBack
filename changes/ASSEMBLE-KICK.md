# ASSEMBLE-KICK

Lượt pipeline `completed` (bước `qualityCheck`) gửi ngay một lượt `drawing_set.assemble` qua `send_periodic_now`, thay vì đợi beat 60 s (đo trên DB nhà: ghép tầng đáp 0–60 s sau lượt cuối, lâu hơn cả thời gian xử lý trung vị 12 s).
Lượt quét vốn idempotent (khoá từng tầng, bộ ba dấu vân ở `_due`), nên gửi cho mọi lượt, không lọc "tầng cuối"; lỗi broker chỉ log, beat giữ làm lưới an toàn.
Không migration, không đổi API/OpenAPI.

## Nợ và việc chưa làm

- Không có.
