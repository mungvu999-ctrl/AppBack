# NHA-17 — số hàng nghìn trên bộ imperial, quyết định mái bị bỏ im lặng, cốt diềm dưới sàn

Nguồn: phán quyết PR 143 (`docs/reviews/2026-11-30-fix-nha-16-imperial-units.md`, finding 1, 3, 4) và nợ NO-603,
NO-604 (`changes/NHA-07a.md`).

## Kế hoạch (viết trước mã)

1. Finding 1 + 4: `_unit_system` so `_THOUSANDS` trên chữ đã bỏ mọi khoảng trắng (như `parse_level` nén), thêm
   `1, 500` / `1 ,500` vào tham số test; docstring nêu phần bị loại.
2. Finding 3 (R-19): lọc ở nơi đã thấy cả bộ, không ở `levels.py` (đọc một hình không biết hệ đơn vị, và cốt Việt Nam
   viết dấu phẩy thập phân). Hàm chung `building.level_texts`: bộ imperial bỏ chữ `d,ddd` không dấu khỏi chữ của từng
   hình; bộ mét trả nguyên. Gọi ở hai nơi duy nhất thấy cả bộ: `propose_building` (phủ `proposal.py:163` qua
   `solve_house`, `building.py` `_level_candidates`, `sections.py` `side_levels`) và `set_analysis.solve_set` (phủ
   `page_kind.py` `_levels_vertical` và `solve_house`/`side_levels` của màn đề xuất loại hình). Hệ đơn vị vẫn quyết trên
   chữ gốc.
3. NO-603: `decisions.blockers` thêm `decision:<hình>` khi quyết định mái có số (không `skip`) trỏ tới hình không được
   đề xuất mái — cùng nhóm lý do "quyết định không áp được" với hình không còn, ra 422 `building.decisions` sẵn có.
4. NO-604: (a) cốt diềm nhập trên tầng chưa có cốt → cũng `decision:<hình>` (lúc ráp `eave_above_floor_mm` thay nó bằng
   chiều cao tầng); (b) M-02 hai mức như T-01: diềm không cao hơn cốt sàn của tầng nó che là `error`.
5. Test trước mã cho từng mục; `verify --fast` tới mã thoát 0.

## Không làm

- `levels.py` (luật đọc cốt Việt Nam) không đổi.
- `page_kind.classify_page` gọi riêng từng trang (ngoài `solve_set`) không lọc: không biết hệ của bộ.
- Câu chữ FE cho `building.decisions` (AppFront) — ghi NO-700.

## Kết quả

- `packages/domain/drawing_set/building.py`: `_thousands` (so trên chữ nén khoảng trắng), docstring `_unit_system`,
  `level_texts`; `propose_building` quyết hệ đơn vị trên chữ gốc rồi đọc cốt (tầng, ứng viên, thang mặt cắt) trên chữ đã
  lọc; `_roof_asks` nhận `LevelSpec` để M-02 biết cốt sàn.
- `packages/domain/drawing_set/set_analysis.py`: `solve_set` lọc chữ của mọi hình bằng `level_texts` trước khi xếp
  loại và giải tầng.
- `packages/domain/drawing_set/rules.py`: `m02_eave(..., floor_mm=)` — lệch là cảnh báo, diềm ≤ cốt sàn là lỗi.
- `packages/domain/drawing_set/decisions.py`: `_unapplied` + dòng chặn `decision:<hình>` cho NO-603, NO-604a.
- Test: `test_building.py` (`test_us_thousands_are_not_metric_levels` +2 ca, `test_imperial_set_does_not_read_thousands_as_levels`,
  `test_metric_set_still_reads_comma_levels`), `test_set_analysis.py` (`test_imperial_set_does_not_read_thousands_as_levels`),
  `test_rules.py` (M-02 ba ca cảnh báo, ba ca lỗi), `test_decisions.py` (ba test NO-603/604). Bộ hệ mét: tầng, thang cốt
  và loại hình không đổi (test ghim `3,300` vẫn là cốt; bảng số dọc trên bộ không feet-inch vẫn đổi đề xuất như trước).

## Lệch khỏi yêu cầu

- Finding 3 phủ thêm `set_analysis.solve_set` (prompt nêu `page_kind.py:108`; nơi duy nhất gọi nó với cả bộ là
  `solve_set`, nên hệ đơn vị được quyết ở đó trên chữ mọi hình).
- Giới hạn đã biết: bộ Việt Nam chỉ có cốt `3,600` không dấu cộng một chữ feet-inch lạc đã ra imperial từ NHA-16; nay
  thêm việc mất các cốt đó. Phán quyết PR 143 đo 30 bộ Việt Nam: không bộ nào chỉ dựa vào cốt không dấu dấu phẩy.

## Trạng thái cổng

Phạm vi kiểm: fast + CI (R-33b).

| Bước | Trạng thái |
|---|---|
| `run.sh verify --fast` lượt 1 | hỏng (mã thoát 1): `ruff format --check` ở `decisions.py` — sửa |
| `run.sh verify --fast` lượt 2 | hỏng (mã thoát 1): 2317 đạt, 1 hỏng `test_heights.py::test_many_distinct_marks_solve_fast` (8,1 s so với trần 5 s, máy đang chạy cổng của phiên khác; `heights.py` không đổi) |
| `run.sh verify --fast` lượt 3 | **đạt** (mã thoát 0): bước 1 ruff format, 2 ruff check, 3 mypy, 4 lint-imports, 5 pytest 69 tệp 2318 đạt + cov `packages/domain`, 8 openapi — đạt; 5b, 6, 7 không chạy (cổng nhanh) |

Các test mới chưa được chạy trên mã cũ để thấy đỏ (bước chép đè mã cũ trong container bị chặn quyền); chúng gọi
chữ ký và hành vi chỉ có sau sửa (`m02_eave(..., floor_mm=)`, chặn `decision:`, lọc chữ).

## Nợ và việc chưa làm

- NO-603 — **Đã sửa** ở NHA-17 (quyết định mái có số cho hình không có mái chặn xác nhận, `decision:<hình>`).
- NO-604 — **Đã sửa** ở NHA-17 (cốt diềm nhập trên tầng chưa có cốt chặn `decision:<hình>`; diềm ≤ cốt sàn là lỗi M-02).
- NO-700 — Câu FE của `building.decisions` (AppFront `drawingSetText.ts`) chỉ nói "hình không còn trong bản duyệt";
  từ NHA-17 lý do còn gồm số mái cho hình không có mái và cốt diềm trên tầng chưa có cốt. Cần câu chung "giá trị đã
  nhập không áp được". Chủ: AppFront. P3. Mở.
- NO-701 — M-02 (kể cả mức lỗi "diềm dưới sàn") chỉ kiểm khi tầng có cả cốt lẫn chiều cao (`_wall_top`); tầng có cốt
  mà chưa có chiều cao thì cốt diềm nhập thấp hơn sàn vẫn qua. Nguyên nhân: M-02 so với đỉnh tường. Chủ: NHA-06b. P3. Mở.
