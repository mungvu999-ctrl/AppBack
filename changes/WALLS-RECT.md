# WALLS-RECT — vector hoá tường thẳng trục bằng dải chữ nhật trước xương

- `packages/vision/walls/rect_pass.py` (mới): run-length theo hàng/cột → chữ nhật → đoạn tim + bề dày = cạnh ngắn; gộp
  đoạn thẳng hàng; bản vẽ xoay (góc trội Hough) xoay về trục rồi xoay ngược đầu mút; có ảnh xám thì tim/bề dày theo
  nét mực (`refine_line` như bước 8c). Trả thêm phần mặt nạ còn lại (chéo, cong) cho xương.
- `vectorize_with_stats(mask, gray, rect=True)`: chữ nhật trước, xương trên phần còn lại; `dropped["rect"]`. Mặc định
  `rect=False` nên mọi test vector hoá cũ giữ nguyên. **Đường mặt nạ (`apps/ml/walls/step.py`) vẫn để tắt** (01/12/2026,
  xem "Đo lại sau sửa nợ"): bật thì replay bench còn tụt (NO-820), nên PR chỉ giao bước chữ nhật sau cờ, hành vi `main`
  không đổi (`walls.json` trùng từng byte 93/93 ca).
- Lý do (đo ngoài repo, `F:/App/docs/ml-accuracy-investigation/phase-3/bu-tuong/BAO-CAO.md` §5–6): trên 345 trang held-out
  (305 FloorPlanCAD + 40 CVC) mặt nạ a124 IoU 0,807, xương 0,671, chữ nhật 0,771 (+0,100 [+0,091; +0,109]); đường tâm R/P
  và số phòng kín không đổi; không thêm tường nên không sinh tường giả.
- Không đổi API, DB, migration, hợp đồng FE–BE (`walls.json` cùng schema).
- Cổng áp dụng: lint/type, test `packages/vision/walls`, `apps/ml/walls`. Migration/hợp đồng: không áp dụng.
- Đo lại với mã trong repo (`F:/runs/vector-loss/measure_rect.py`, 345 trang, đường mặt nạ): IoU không mực 0,720 → 0,775
  (+0,056 [+0,050; +0,062]), có mực 0,671 → 0,718 (+0,047); phòng kín 140 → 137–139/186; đoạn/trang CAD 19,8 → 18,4, scan
  56 → 87 (mép răng cưa còn sinh dải nhỏ — nợ). 0,16 s/trang.
- Cổng nhanh không chạy được vì container verify `m1-01` của phiên khác treo pytest > 5 h giữ khoá; thay bằng ruff/format/mypy/
  lint-imports/pytest (walls + ml/walls + vectorize, 145 test) + coverage `rect_pass` 99 % chạy thẳng trong `appback-verify:local`.
- Sửa sau CI (`tests/e2e/test_pipeline_e2e.py::test_spatial_read_layer__C01_pipeline`, tỉ lệ lệch 32 %): run-length chạy
  tới mặt ngoài tường vuông góc nên dải dài thêm nửa bề dày ở góc/nút T → nhịp ghép chữ kích thước sai, mẩu vách cạnh
  cửa bị coi là lát cắt. `_trim_ends` kéo đầu dải về tim dải vuông góc (như nút xương) trước khi lọc lát cắt; đo lại
  trang tổng hợp seed 7/5: tỉ lệ 10,0 / 12,502 (đáp án 10 / 12,5), bằng xương cũ.

## Đo lại sau rebase lên `main` 8eacd1b7 (2026-11-30)

Thước: replay bench (`tools.bench.gate ci`) chỉ chạy phần SAU ML từ `walls.json` đã cache, nên tự nó **không** chạy
`rect_pass`. Vì vậy đo hai bước, cùng lệnh cho cả hai phía: (1) vector hoá lại `walls.json` từ mặt nạ đã cache
(`ml-cache/<ca>/run/wallSegmentation/walls.png`, chính đầu ra model) bằng `segment_page` của từng worktree, model được
thay bằng mặt nạ cache (script ngoài repo, ảnh `appback-ml:f14`, không GPU vì không suy luận); (2)
`BENCH_ROOT=<gốc có ml-cache mới> python -X utf8 -m tools.bench.gate ci <worktree> <ra>`. Kiểm chứng: `main` vector
hoá lại cho `walls.json` trùng từng byte với cache ở cả 93/93 ca, và điểm trùng hệt lượt replay trên cache gốc.

| Chỉ số | `main` | nhánh này |
|---|---|---|
| Dev ch-01…14: ĐẠT | 8/14 | 4/14 (ch-04, ch-06, ch-10, ch-11 tụt) |
| Dev: phòng kín (đáp án 112) | 100 | 97 |
| Dev: số tường | 279 | 323 |
| Dev: W1 Đ / P1 Đ | 10 / 12 | 9 / 11 |
| Dev: ô Đ/C/T | 259/32/11 | 257/28/17 |
| Tập bench (66 ca): ĐẠT / im lặng | 42 / 9 | 30 / 10 |
| Tập bench: phòng | 472 | 475 |
| Tập F (29 ca): ĐẠT / im lặng | 9 / 1 | 5 / 2 |
| Tập F: phòng / tường | 194 / 723 | 187 / 876 |

Trang không phải mặt bằng `e-imp-1`, `e-imp-2`, `e-isg-1`, `f-30` hết bị từ chối `NOT_A_FLOOR_PLAN` (D: Đ → T, ba
ca thành lỗi im lặng). Không đo: mặt nạ/IoU (đã có ở trên), suy luận model (mặt nạ cache cố định), lượt f14 đầu-cuối,
cảnh 3D (M0/F). Mặt nạ cache và ảnh đo dùng OpenCV 5.0.0; `uv.lock` của `main` đã lên 5.1.0.95 (NO-821).

## Đo lại sau sửa nợ (01/12/2026, rebase lên `main` 12eb1d57)

Cùng thước hai bước như trên, cùng lệnh cho mọi cột; vector hoá lại bằng venv khoá của `main` (**OpenCV 5.1.0.95**, numpy
2.5.5, volume `appback-work`), replay + chấm bằng `appback-worker:f14` như lượt trước. Kiểm chứng: `main` vector hoá lại
trùng từng byte cache 93/93 ca ở OpenCV 5.1 (bước chữ nhật không phụ thuộc 5.0/5.1 nữa sau NO-821; `main` thì vốn không).
"bật" = nhánh này với `rect=True` ép trong `step.py` (bản chép ngoài repo), "giao" = nhánh này như đẩy (`rect` tắt).

| Chỉ số | `main` | bật, trước sửa | bật, sau sửa | giao (tắt) |
|---|---|---|---|---|
| Tập bench (66): ĐẠT / im lặng / phòng | 42 / 9 / 472 | 30 / 10 / 475 | 35 / 10 / 453 | 42 / 9 / 472 |
| Tập bench: ô Đ/C/T | 920/98/30 | 883/115/50 | 889/117/42 | 920/98/30 |
| Tập F (29): ĐẠT / im lặng / phòng | 9 / 1 / 194 | 5 / 2 / 187 | 6 / 1 / 188 | 9 / 1 / 194 |
| Dev ch-01…14: ĐẠT / im lặng / phòng | 8 / 2 / 100 | 4 / 2 / 97 | 7 / 4 / 96 | 8 / 2 / 100 |
| Trang không phải mặt bằng lọt `NOT_A_FLOOR_PLAN` | 0 | 4 (e-imp-1/2, e-isg-1, f-30) | 1 (e-imp-1) | 0 |

Từng bước sửa khi bật (bench ĐẠT/im lặng, F ĐẠT/im lặng): lát cắt theo run vuông góc 31/7, 7/1 → thêm phần đã đọc theo
mặt nạ 32/8, 7/1 → thêm kéo đầu tường xương 34/9, 7/1 → phân vị 40 thay trung vị 35/10, 6/1. Thử lọc phần còn lại áp
tường (cột, mép) làm tụt 30/7, 6/1 nên bỏ. Không đo: suy luận model (mặt nạ cache cố định), f14 đầu-cuối, IoU 345 trang
với bản sau sửa.

## Nợ và việc chưa làm

- NO-820 — Bật `rect=True` làm tụt replay bench: tập bench ĐẠT 42 → 30, F 9 → 5, dev 8 → 4, lỗi im lặng +1 mỗi tập; trang
  không phải mặt bằng lọt qua `NOT_A_FLOOR_PLAN`. Gốc: chưa xác định (tường chữ nhật ít và gọn hơn nên vượt ngưỡng nhận
  bản vẽ; dải thừa ở mép làm vỡ phòng). Chủ: `packages/vision/walls/rect_pass.py`, `apps/ml/walls/step.py`. P1. Mở.
  **01/12/2026**: gốc đã tìm được ba, đã sửa ba nhưng chưa đủ — `rect` tắt trên đường mặt nạ, nợ vẫn mở (bảng trên).
  (1) Lát cắt: `_is_slice` đo distance transform dọc tim dải và miễn trừ dải dài ≥ 48 px, nên dải mép và chồng dải
  1-5 px mà run-length cắt ra từ một mảng dày lệch khung (ảnh phối cảnh ở hệ xoay; cung) lọt qua → toàn bộ chiều dài ép
  về một cặp hướng, `axis_share` ảnh 3D 0,47 → 0,91 vượt `MIN_AXIS_SHARE` 0,65. Sửa: bề dày tại chỗ = phân vị 40 run
  mặt nạ vuông góc qua tim, không miễn trừ (e-imp-1 0,474 → 0,481; 3/4 trang lại bị từ chối). (2) Tường ma: phần còn lại
  trừ theo tường đã chỉnh mực (mỏng hơn dải mặt nạ) và bỏ qua dải mép bị nuốt → xương đọc tường song song sát mặt
  tường. Sửa: trừ theo dải mặt nạ trước khi chỉnh mực/nuốt mép. (3) Nút hở: phần còn lại bị cắt cách thân tường chữ
  nhật 2 px nên tường xương dừng trước tim tường kia → phòng không khép (đầu treo dev+mẫu 359 → 419). Sửa:
  `join_residual` kéo đầu tường xương tới tim tường chữ nhật (419 → 373). Còn lại: cột ở nút thành mẩu tường ngắn,
  tường chữ nhật dừng ở mép mặt nạ chứ không ở tường xương vuông góc, e-imp-1 vẫn lọt ở bước dựng (lớp còn 18 tường),
  f-27 bị từ chối nhầm `D` — xem NO-865.
- NO-821 — `test_rect_walls__curve_goes_to_the_residual` hỏng với OpenCV 5.1.0.95 (`uv.lock` của `main`), đạt với 5.0.0
  (ảnh f14): `rect_pass` cho dải thẳng trên cung tròn tuỳ phiên bản OpenCV. Gốc: chưa xác định. Chủ: `rect_pass.py`. P1. Mở.
  **Đóng 01/12/2026**: `HoughLinesP` của 5.1 trả mảng rỗng thay `None` khi không thấy đoạn → `_dominant_tilt` lấy `argmax` histogram toàn 0 = -44,5°, xoay cung và đọc dải giả; nay mảng rỗng = góc 0 (test giả lập mảng rỗng), test cung đạt trên 5.1.
- NO-822 — `test_segment_page_keeps_the_longest_walls_over_the_contract_limit` mất 137 s ở cổng nhanh khi `rect=True`
  (lưới 141×150 thanh): `_rects` dò tuyến tính các dải mở mỗi run, gộp đoạn theo cặp → siêu tuyến tính trên mặt nạ dày
  (R-25). Chủ: `rect_pass.py`. P2. Mở.
  **Đóng 01/12/2026**: đo profile thì `_rects` chỉ 0,1 s, nóng là `_fuse` (25 triệu lượt `_mergeable`, chỉ mục chỉ theo ô tim nên 150 thanh cùng hàng so từng cặp); nay thêm ô dọc trục, cùng kết quả (test so với bản cũ trên 40 mặt nạ ngẫu nhiên, bench trùng điểm), `vectorize_with_stats(rect=True)` trên lưới thanh 141×150 còn 5,0 s (trước 137 s ở cổng).
- NO-865 — Bật `rect=True` trên đường mặt nạ vẫn kém `main` sau ba sửa của NO-820: bench ĐẠT 35/42, im lặng 10/9, phòng
  453/472; F 6/9; dev 7/8; e-imp-1 lọt `NOT_A_FLOOR_PLAN`, f-27 bị từ chối nhầm. Gốc còn lại (đã thấy trên ảnh chồng lớp,
  chưa sửa): ghép hai bộ vector hoá (chữ nhật + xương trên phần còn lại) không giữ được nút giao như xương một mình — cột
  ở nút thành mẩu tường, đầu tường chữ nhật không nối tường xương vuông góc. Hướng: dùng dải chữ nhật để sửa tim/bề dày
  các tường xương trùng nó thay vì thay hẳn xương. Chủ: `rect_pass.py`, `vectorize.py`. P2 (cờ tắt, không ảnh hưởng `main`). Mở.
