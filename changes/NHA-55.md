# NHA-55 — bộ dò thang hình học vào `packages/vision/stairs` (đóng NO-528) (02/12/2026)

Port ba nhân nghiên cứu `muc3/kernel/stairs_geom.py`, `stairs_filters.py`, `stairs_curved.py` thành gói thuần
`packages/vision/stairs/` (`find_stairs`, `merge_flights`, `filter_stairs`, `find_curved_stairs`, kết quả dataclass
`Stairwell`/`StairCheck`/`CurvedStair`). Giữ nguyên ngưỡng và thứ tự gộp; bỏ đọc/ghi tệp, argparse, vẽ, `measure`.
Đối chiếu trong container cổng (OpenCV 5.1): 10 mặt bằng dev thật (DS-254/255/261/264/266, có OCR và mặt nạ tường) +
3 ảnh selfcheck của nhân cho đầu ra trùng từng trường với nhân ở cả bốn hàm. Không sửa `cores`, không nối pipeline.
**NO-528 đóng** (bộ dò đã vào repo); phần nối vào đường sản phẩm (chế độ YOLO "confirm") chuyển NO-869.

## Nợ và việc chưa làm

- NO-867 — Phép thử "lưới cắt ngang" (`crossed_grid`) của nhân chưa từng chạy lúc đo: nó tra ô góc `angle + 90`, luôn
  lệch 2° so với lưới ô 4° (0, 4, …, 176). Không chuyển (mã chết, giữ đúng hành vi đã đo); thêm lại phải đo lại dev/test.
  Chủ `packages/vision/stairs`, mức thấp, mở.
- NO-868 — Nét bậc đúng 90° (thang dọc trục ảnh) rơi vào cả ô 88° và 92° (biên ±2° tính cả hai): ô thang ra gấp đôi
  số bậc và `n_flights = 2` (9 bậc → 18). Hệ quả: 3-4 bậc dọc thành "stair", bằng chứng "two flights" giả, `wide` bị bỏ
  qua. Gốc: lưới ô của nhân; giữ nguyên vì số đo dev/test dựa trên nó (test `vertical_axis_counted_in_two_bins` khoá
  hành vi). Sửa (gộp vế trùng của ô kề) cần đo lại. Chủ `packages/vision/stairs`, mức vừa, mở.
- NO-869 — Chưa nối bộ dò vào đường sản phẩm (render 300 dpi → `find_stairs`/`merge_flights`/`filter_stairs`/
  `find_curved_stairs` → `cores.Detection` mm, YOLO "confirm"). Tiếp phần còn lại của NO-528, cùng NO-529/530. Chủ
  `apps/ml`/`apps/worker`, mức vừa, mở.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.
