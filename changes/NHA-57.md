# NHA-57 — thang của nhà nhiều tầng không phụ thuộc cài đặt "dò đồ đạc", đóng NO-871 (02/12/2026)

Chủ dự án: "Làm NO-871". Miền mô hình thang là đồ đạc (`Furniture.kind="stair"`), nên khi dự án tắt `detectFurniture`
bước dựng bỏ luôn thang (NHA-56). Thang là kết cấu: nhà nhiều tầng tắt đồ đạc vẫn phải thấy thang.

## Đã làm

- `apps/worker/pipeline_build/build.py`: `_Attempt.stairs`; `furniture=False` + `stairs=True` → chỉ dựng đồ từ hộp
  `stair` (bộ dò hình học + YOLO nếu có), không đồ khác, không gợi ý mực dư. Bộ dò hình học chạy theo `stairs`, không
  còn theo `furniture`. Dự án một tầng tắt đồ đạc không đổi (lớp không có đồ, kể cả hộp `stair` của bộ giả).
- Test `test_stairs.py`: tắt đồ đạc vẫn có thang khi nhiều tầng; một tầng tắt đồ đạc vẫn rỗng.

## Nợ và việc chưa làm

Không có nợ mới.
