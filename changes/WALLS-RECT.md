# WALLS-RECT — vector hoá tường thẳng trục bằng dải chữ nhật trước xương

- `packages/vision/walls/rect_pass.py` (mới): run-length theo hàng/cột → chữ nhật → đoạn tim + bề dày = cạnh ngắn; gộp
  đoạn thẳng hàng; bản vẽ xoay (góc trội Hough) xoay về trục rồi xoay ngược đầu mút; có ảnh xám thì tim/bề dày theo
  nét mực (`refine_line` như bước 8c). Trả thêm phần mặt nạ còn lại (chéo, cong) cho xương.
- `vectorize_with_stats(mask, gray, rect=True)`: chữ nhật trước, xương trên phần còn lại; `dropped["rect"]`. Mặc định
  `rect=False` nên mọi test vector hoá cũ giữ nguyên. `apps/ml/walls/step.py` bật `rect=True` trên đường mặt nạ.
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

## Nợ và việc chưa làm

- NO-820 — Bật `rect=True` làm tụt replay bench: tập bench ĐẠT 42 → 30, F 9 → 5, dev 8 → 4, lỗi im lặng +1 mỗi tập; trang
  không phải mặt bằng lọt qua `NOT_A_FLOOR_PLAN`. Gốc: chưa xác định (tường chữ nhật ít và gọn hơn nên vượt ngưỡng nhận
  bản vẽ; dải thừa ở mép làm vỡ phòng). Chủ: `packages/vision/walls/rect_pass.py`, `apps/ml/walls/step.py`. P1. Mở.
- NO-821 — `test_rect_walls__curve_goes_to_the_residual` hỏng với OpenCV 5.1.0.95 (`uv.lock` của `main`), đạt với 5.0.0
  (ảnh f14): `rect_pass` cho dải thẳng trên cung tròn tuỳ phiên bản OpenCV. Gốc: chưa xác định. Chủ: `rect_pass.py`. P1. Mở.
- NO-822 — `test_segment_page_keeps_the_longest_walls_over_the_contract_limit` mất 137 s ở cổng nhanh khi `rect=True`
  (lưới 141×150 thanh): `_rects` dò tuyến tính các dải mở mỗi run, gộp đoạn theo cặp → siêu tuyến tính trên mặt nạ dày
  (R-25). Chủ: `rect_pass.py`. P2. Mở.
