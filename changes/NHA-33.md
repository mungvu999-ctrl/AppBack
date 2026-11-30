# NHA-33 — thước Mức 3 gọi hàm công khai, chấm cốt tầng và chiều cao tầng trên cùng

Nhánh `fix/nha-33-bench-public` tách từ `main` (`fbc12962`). Đóng NO-589, NO-621, NO-570, NO-638 và phần `--sheets` của
NO-616. Không đổi hành vi sản phẩm.

## Kế hoạch (viết trước mã)

1. NO-589 + NO-621 — đổi tên năm tên riêng mà thước gọi thành tên công khai có docstring, sửa mọi chỗ gọi (chỉ module
   chủ và test của nó gọi, nên đổi tên chứ không thêm lớp bọc):
   `jobs._render_page` → `render_page`, `tasks._read_one` → `read_page_image`, `analysis._to_domain` →
   `reading_to_domain`, `building_read._propose` → `propose_from_readings`, `building_read._ViewSource` → `ViewSource`
   (thêm vào `__all__` của module có `__all__`). Thân hàm không đổi.
2. NO-570 — `metrics.py` thêm hai chỉ tiêu, không đụng năm chỉ tiêu cũ:
   - `level`: cốt mỗi tầng đáp án có số nguyên, có hình, không `scored: False`, có cốt (`level_reviewed_m` rồi
     `level_main_m`); ghép theo `view_id` với `floors[].level_m` của dự đoán; đạt khi lệch <= 50 mm (mm làm tròn).
   - `h_top`: chiều cao tầng trên cùng = dòng `storey_heights` của đáp án đi từ tầng số lớn nhất (tầng đó không
     `scored: False`) lên mốc không có số nguyên (`mai`, `tum`, null); cờ `scored` của chính dòng đó bị bỏ qua vì nó bị
     tắt chỉ do đầu trên không phải tầng số. Dự đoán ghi khoá mới `top_storey` `{floor_no, height_m, source,
     confidence}`; đạt khi cùng số tầng và lệch <= 50 mm.
   - `wilson()` chuyển từ `roof.py` sang `metrics.py` (một bản, `roof.py` nhập lại). `report.py` thêm khoá `wilson`
     cho mọi chỉ tiêu và một khối "wilson 95 %" cuối bảng; dòng cũ của bảng giữ nguyên từng ký tự.
   - `predict.py` ghi `top_storey` từ `height_mm` của tầng số lớn nhất (bỏ ghi chú `shortcut:` của `_heights`).
3. NO-638 — `roof.py --part all`: một nhóm gộp dev + test (khoá `all/all`, `all/sure`).
4. NO-616 (phần `--sheets`) — `readings.py --sheets DIR` (mặc định `<gốc>/sheets`), ví dụ `sheets_v3`.
5. Test tổng hợp cho từng nhánh mới; README, SCHEMA cập nhật.

## Không làm

- Phần còn lại của NO-616 (dựng `sheets_v3` cho đủ 51 bộ, đổi mốc của thước). Nhóm "bộ có trang v3" của NO-638
  không cần mã riêng: `--part all` với `--split-file` chỉ liệt kê các bộ đó.
- Không chấm lại số thật trên dữ liệu ngoài repo (lát này chỉ thêm khả năng chấm).
- "Lỗi im lặng" kiểu K-32a (sai mà không kèm câu hỏi) của NO-570: giữ định nghĩa >= 0,9 để số so được.

## Kết quả

- Tên công khai (thân hàm không đổi, mọi chỗ gọi đã sửa; docstring ghi lý do công khai):
  `apps/api/drawing_sets/jobs.py` `render_page`, `apps/ml/drawing_set_read/tasks.py` `read_page_image` (vào
  `__all__`), `apps/api/drawing_sets/analysis.py` `reading_to_domain`, `apps/api/drawing_sets/building_read.py`
  `propose_from_readings` và `BuildingSource` (vào `__all__`). Tên `ViewSource` của kế hoạch đổi thành
  `BuildingSource` vì `set_schemas.py` đã có bí danh kiểu `ViewSource` (chuỗi `ai`/`user`). Không còn tên riêng nào
  của module khác trong `tools/bench/muc3/`.
- `metrics.py`: `scored_floors` (tách từ `storey_items`, dùng chung cho cốt tầng), `level_of`, `level_items`,
  `top_row`, `top_items`, `wilson`; `ITEM_METRICS` thêm `level`, `h_top`; `extra_counts` đếm thừa cho hai chỉ tiêu mới.
- `report.py`: `fmt_wilson`, khoá `wilson` cho mọi chỉ tiêu (cả `set_exact`, `stairs`), hai dòng tên mới và khối
  "wilson 95% of correct/total". Kiểm trên dữ liệu tổng hợp 3 bộ: 41/41 dòng của bảng cũ (`origin/main`) xuất hiện đúng
  thứ tự trong bảng mới (64 dòng), chỉ có dòng chen thêm.
- `roof.py`: dùng `wilson` của `metrics`, `fmt_wilson` của `report` (bỏ `_percent`, bỏ bản `wilson` riêng); `--part
  all` + `part_sets`. Bảng mặc định (dev, test) trùng từng byte với `origin/main` trên cùng dữ liệu tổng hợp.
- `predict.py`: `_by_storey` (tách từ `_heights`), `_top_storey` → khoá `top_storey` trong mỗi tệp dự đoán.
- `readings.py`: `--sheets DIR`.
- Trên `truth_v3` (chỉ đếm số mục chấm được, không chấm dự đoán): cốt tầng 53 mục test + 27 mục dev; chiều cao tầng
  trên cùng chỉ 3 mục test, 0 mục dev (NO-790).
- Test (dữ liệu tổng hợp): `test_muc3_score.py` +6 hàm, `test_muc3_roof.py` +1 hàm và CLI `--part all`,
  `test_muc3_predict.py` +1 hàm, `test_muc3_readings.py` +1 hàm; `test_set_jobs.py` theo tên mới.
- So sánh cũ/mới ở trên chạy bằng Python 3.13 của máy trên bản chép các module chỉ dùng stdlib, ngoài cổng; cổng chạy
  trong container như thường.

## Trạng thái cổng

`bash tools/verify/run.sh verify --fast` (2026-11-30), mã thoát 0. Phạm vi kiểm: fast + CI của PR.

| Bước | Trạng thái |
|---|---|
| 1 ruff format --check | đạt |
| 2 ruff check | đạt |
| 3 mypy --strict | đạt |
| 4 lint-imports | đạt |
| 5 pytest bị ảnh hưởng (64 tệp test, 1351 test; độ phủ `apps/api/drawing_sets`, `apps/ml/drawing_set_read`, `tools`) | đạt |
| 6, 7 | không áp dụng (đầu vào không đổi, cổng nhanh bỏ qua) |
| 8 openapi | đạt |

## Nợ và việc chưa làm

- Đóng: NO-589, NO-621, NO-570, NO-638 (dòng gốc ở `NHA-00.md`, `NHA-10c.md`, `NHA-10h.md` đã ghi "**Đã sửa** ở NHA-33").
  NO-616 chỉ đóng phần `--sheets` (dòng gốc ở `NHA-10a.md` ghi rõ), phần dựng đủ `sheets_v3` còn mở.
- NO-790 — Chỉ tiêu `8 top storey height` chỉ có 3 mục chấm được trên `truth_v3` (test), 0 ở dev: đáp án chỉ ghi
  chiều cao tầng trên cùng khi người soát gặp mốc `mai`/`tum` trong mặt cắt, và ghi vào `storey_heights` với đầu trên
  không số. Số của chỉ tiêu này chưa dùng để kết luận được (khoảng Wilson rộng). Gốc: nhãn. Cần thêm chiều cao tầng
  trên cùng cho mọi bộ có mặt cắt (hay cốt mái `section_levels_m` đã soát). Chủ: chủ dự án (người gắn nhãn) + lát
  thước. P2. Mở.
- `docs/thiet-ke-bo-ho-so.md` dòng 453 còn nhắc tên cũ (`_render_page` → `_read_one` → `_to_domain`) như lịch sử của
  K-32a; không sửa tài liệu thiết kế trong lát này.
