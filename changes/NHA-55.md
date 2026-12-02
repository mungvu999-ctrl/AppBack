# NHA-55 — bộ dò thang hình học vào `packages/vision/stairs` (đóng NO-528) (02/12/2026)

Port ba nhân nghiên cứu `muc3/kernel/stairs_geom.py`, `stairs_filters.py`, `stairs_curved.py` thành gói thuần
`packages/vision/stairs/` (`find_stairs`, `merge_flights`, `filter_stairs`, `find_curved_stairs`, kết quả dataclass
`Stairwell`/`StairCheck`/`CurvedStair`). Giữ nguyên ngưỡng và thứ tự gộp; bỏ đọc/ghi tệp, argparse, vẽ, `measure`.
Đối chiếu trong container cổng (OpenCV 5.1): 10 mặt bằng dev thật (DS-254/255/261/264/266, có OCR và mặt nạ tường) +
3 ảnh selfcheck của nhân cho đầu ra trùng từng trường với nhân ở cả bốn hàm — trước khi đổi lưới ô góc, và sau khi đổi
thì trùng với bản nhân chỉ vá lưới (`F:/runs/nha-55-stairs/geom_after.py`, `curved_after.py`). Không sửa `cores`,
không nối pipeline. **NO-528 đóng** (bộ dò đã vào repo); nối vào đường sản phẩm (YOLO "confirm") chuyển NO-869.

## Lưới ô góc (NO-868)

Nhân chia hướng theo ô 4° (tâm 0, 4, …, 88, 92, …) và nhận đoạn lệch ≤ 2°: 90° nằm đúng biên nên vào cả ô 88° lẫn 92°
(thang dọc đếm đôi), nét dọc rung 89,5°/90,5° bị tách hai ô, còn nét ngang (tâm 0°) thì không — lưới lệch giữa hai trục.
Nay ô 4,5° (180/40, chia hết 90 nên 0° và 90° đều là tâm) và mỗi đoạn vào đúng ô gần nhất (`primitives.bin_index`, 180°
quấn về 0°). Bộ dò cong (ô 3°, đã có 0° và 90° là tâm) cũng đổi sang một ô mỗi mảnh; `filters._family` là cửa sổ ±5°
quanh một hướng cho trước, không chia ô, nên không đổi. Đo lại như report nhân (truth_v3, nhãn gộp 700 mm, kind = stair;
"trước" tái hiện đúng số của report; kịch bản và dữ liệu ở `F:/runs/nha-55-stairs/`):

| | pred | matched | missed | extra | dọc pred/matched | ngang pred/matched |
|---|---|---|---|---|---|---|
| dev 89 mặt bằng, 84 ô nhãn — trước | 98 | 49 | 35 | 49 | 53 / 20 | 42 / 29 |
| dev — sau | 94 | 56 | 28 | 38 | 45 / 25 | 43 / 31 |
| test cũ 134 mặt bằng, 145 ô nhãn — trước | 166 | 98 | 47 | 68 | 84 / 48 | 74 / 49 |
| test cũ — sau | 157 | 99 | 46 | 58 | 69 / 47 | 80 / 51 |

Ô đổi (kind = stair): dev dọc 21 mất / 14 mới / 30 đổi số bậc, ngang 5 / 6 / 13; test dọc 27 / 12 / 53, ngang 6 / 13 / 24.
Thang cong: 0 mặt bằng đổi trên cả dev lẫn test. Thời gian không đổi (~1,2 s/mặt bằng).

## Nợ và việc chưa làm

- NO-867 — Phép thử "lưới cắt ngang" (`crossed_grid`) của nhân chưa từng chạy lúc đo: nó tra ô góc `angle + 90`, luôn
  lệch 2° so với lưới ô 4° (0, 4, …, 176). Không chuyển; trên lưới 4,5° nó sẽ bắt đầu chạy, nên số đo trên đã tắt nó.
  Thêm lại phải đo lại dev/test. Chủ `packages/vision/stairs`, mức thấp, mở.
- NO-868 — Nét bậc đúng 90° (thang dọc trục ảnh) rơi vào cả ô 88° và 92° (biên ±2° tính cả hai): ô thang ra gấp đôi
  số bậc và `n_flights = 2` (9 bậc → 18). Hệ quả: 3-4 bậc dọc thành "stair", bằng chứng "two flights" giả, `wide` bị bỏ
  qua. Gốc: lưới ô 4° của nhân có biên ở 90°. **Đã sửa** trong NHA-55: ô 4,5°, mỗi đoạn một ô (mục "Lưới ô góc"); dev
  matched 49 → 56, extra 49 → 38; test matched 98 → 99, extra 68 → 58 (test dọc matched 48 → 47). Test
  `vertical_stair_counted_once_like_horizontal` khoá hành vi mới. Chủ `packages/vision/stairs`, mức vừa, đóng.
- NO-869 — Chưa nối bộ dò vào đường sản phẩm (render 300 dpi → `find_stairs`/`merge_flights`/`filter_stairs`/
  `find_curved_stairs` → `cores.Detection` mm, YOLO "confirm"). Tiếp phần còn lại của NO-528, cùng NO-529/530. Chủ
  `apps/ml`/`apps/worker`, mức vừa, mở.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.
