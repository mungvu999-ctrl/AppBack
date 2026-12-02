# NHA-56 — dựng thang từ bộ dò hình học trên mặt bằng nhà nhiều tầng, đóng NO-869 (02/12/2026)

Chủ dự án: "Làm tiếp NO-869". NHA-55 đã đưa bộ dò vào `packages/vision/stairs`; lát này nối nó vào bước dựng tầng.

## Số đo (chọn luật)

223 mặt bằng truth_v3 (dev 89 / 84 ô thang nhãn, test cũ 134 / 145), kịch bản và kết quả ở `F:/runs/nha-56-stairs/`
(ngoài repo, `RESULT.md`). Model đồ đạc sản phẩm (`yolo11m-v4-ft-B`, chạy đúng như `apps/ml/objects/tasks.py`, GPU)
cho **0 hộp `stair`** trên cả 223 trang, kể cả hạ ngưỡng 0,05, ở 300 dpi và 200 dpi; kênh `stair` thô trong ô thang
nhãn cao nhất 0,014. Mọi luật cần YOLO (chỉ YOLO, giao, "confirm") vì vậy rỗng hay trùng luật chỉ hình học.

| luật | dev P / R / F1 | test P / R / F1 |
|---|---|---|
| R1 hình học (`plan_stairs`) | 0,640 / 0,655 / 0,647 | 0,795 / 0,669 / 0,727 |
| R4 thêm `stair_score` ≥ 0,4 (chọn trên dev) | 0,692 / 0,643 / 0,667 | 0,816 / 0,641 / 0,718 (kém R1) |
| R1 + quạt cong | 0,621 | 0,713 (15 quạt, không cái nào trúng) |

Chọn R1. Soi 11 ca: ô thừa là sàn gỗ/gạch lát, ngói mái (trang mái gõ nhầm "plan"), dải hatch; không ca nào là sofa.

## Đã làm

- `packages/vision/stairs/plan.py`: `erase_texts` (chữ `is_wordy` + 50 mm tô trắng) và `plan_stairs` (chuỗi R1).
- `apps/worker/pipeline_build/build.py`: `_stairs` thêm hộp `stair` vào phát hiện trước khi tìm mực dư, khi
  `stairs=True`, có đồ đạc, có trang và tỉ lệ đáng tin; thành đồ đạc `kind="stair"` sẵn có trong hợp đồng.
- `BuildStepPayload.detect_stairs` (mặc định `False`), `step_done.queue_build` đặt bằng `is_multistorey` (NHA-54).

## Nợ và việc chưa làm

- NO-870 (mở, vừa, chủ `apps/ml/objects` + huấn luyện): lớp `stair` của model sản phẩm không thấy thang trên bản vẽ
  nhà VN (0/229 ô); NO-866 (ngưỡng) vô nghĩa đến khi huấn luyện lại có ảnh thang nhà phố (bộ `train_stairs` của muc3).
- NO-871 (**đóng** ở NHA-57, nhỏ, chủ `apps/worker/pipeline_build`): thang đi theo cài đặt `detectFurniture` vì miền mô hình nó là
  đồ đạc; tắt đồ đạc thì mất thang dù thang là kết cấu.
- NO-872 (mở, vừa, chủ `packages/vision/stairs`): ô thừa còn lại là sàn gỗ/gạch lát ở WC, ngói mái, dải hatch; thang
  4 bậc bị cắt bởi `MIN_TREADS`. Chưa đo trên ảnh quét (`_300scan`) mà bộ hồ sơ thật đưa vào.
