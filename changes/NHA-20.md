# NHA-20 — route đọc `building`: số tầng người duyệt, hạn mức, quyết định không đọc được của bộ đã xác nhận

Lát sửa ba nợ của `apps/api/drawing_sets/building_read.py` và `set_router.py`: NO-584, NO-591, NO-607.

## Kế hoạch (viết trước mã)

1. **NO-584 — số tầng người duyệt sửa ở N59 vào đề xuất.** N59 ghi `storey_no` kèm `storey_confidence = 1`
   (`USER_CONFIDENCE`) khi người duyệt đổi số. Máy không bao giờ cho độ tin tầng 1 (trần thực tế 0,95), nên độ tin 1 là
   dấu "người duyệt đặt". `solve_house` nhận thêm `storey_nos` (mã hình → số tầng người duyệt đặt): sau khi giải số từ
   chữ (và sau `follow_order`), số đó thay số máy cho đúng hình đó, độ tin 1, hết bất đồng; nhãn theo số như
   `order._label` (tum/áp mái/sân thượng giữ nhãn chữ). Cốt và chiều cao tính trên số đã thay, nên đại diện tầng và
   chuỗi chiều cao theo số người duyệt. Đi qua `propose_building(storey_nos=…)` → `decide(storey_nos=…)` →
   `building_read._propose`. Đường xác nhận N60 dùng chung `load_inputs`/`propose` nên cũng nhận số này.
   **`order_known` giữ `False`:** thiết kế (§2.B, §3 nhóm T) không coi thứ tự hình trong bộ là thứ tự tầng; `ord` là
   thứ tự trang/khung, một tầng có nhiều hình, có tầng hầm (lý do NHA-06b đã nêu). Số tường minh của người duyệt thay
   cho nhu cầu đó. Bỏ dòng `shortcut:` ở docstring module.
2. **NO-591 — hạn mức cho `GET …/building`.** `rate_limit` theo người dùng như N54 (`store="cache"`,
   `on_error="open"`), cấu hình `drawing_set_building_rate_limit` / `_window_s` (mặc định 30 lượt / 60 s; vòng
   review 1 nâng lên 120). Không đổi
   `openapi.json` (dependency không thêm tham số; N54 cũng không khai 429). Thêm `extra = ["C11"]` vào `cases.toml` và
   test `test_drawing_sets_read_building__C11`.
3. **NO-607 — quyết định không đọc được của bộ đã xác nhận.** Docstring nói "nghiêm có chủ ý": không được xác nhận
   bằng quyết định đọc thiếu. Lý do đó chỉ đúng với bộ **chưa** xác nhận (N60 chỉ chạy cho bộ đó). Bộ `confirmed` thì
   quyết định chỉ còn là lịch sử, đề xuất có hiệu lực là bản đóng băng. Sửa: `stored_decisions` của bộ `confirmed` mà
   JSONB không còn khớp `Decisions` → `None` kèm một dòng log `set_decisions_unreadable` (mẫu `_stored_entries`); bộ
   chưa xác nhận vẫn ném (500 ở route đọc và ở N60, N60 vẫn từ chối).
4. Test trước mã: miền (`test_proposal.py`), route (`test_set_building_routes.py`), cổng nhanh.

## Không làm

- Hình người duyệt đặt số nhưng chữ nói không phải mặt bằng (`NOT_A_PLAN`) hoặc không có chữ (`NO_TEXT`): vẫn không có
  tầng như trước; số chỉ áp cho hình đã vào bài toán tầng.
- Người duyệt xoá số (về `None`) không thành "lửng"; N59 không phân biệt "xoá" với "máy không đề xuất".
- ~~Câu hỏi `STOREY_CONFLICT` vẫn hiện trên hình đã đặt số~~ — vòng review 1 đã sửa: số ghim thắng (xem dưới).
- Không đổi dây, không migration.

## Kết quả

- **NO-584 đóng.** `solve_house(storey_nos=…)` → `_pin_reviewed` (`proposal.py`) ghim số người duyệt đặt, sau
  `follow_order` và `_cap_title_conflicts`, trước `_values_by_view`. `order._label` đổi tên thành `number_label` để
  dùng chung. `propose_building` và `decide` chuyển tiếp `storey_nos`; `building_read._load_views` lấy `storey_no` của
  dòng có `storey_confidence == USER_CONFIDENCE` (`_ViewSource.reviewed_storey`, mặc định `None` nên
  `tools/bench/muc3/predict.py` không đổi). Dòng `shortcut:` đã bỏ. N60 nhận cùng số qua `load_inputs`/`propose`.
- **NO-591 đóng.** `_building_limit` ở `set_router.py`, cấu hình `drawing_set_building_rate_limit` (120) /
  `drawing_set_building_rate_window_s` (60). `cases.toml`: `extra = ["C11"]`; test
  `test_drawing_sets_read_building__C11`. `openapi.json` không đổi (bước 8 của cổng nhanh đạt).
- **NO-607 đóng.** `stored_decisions`: bộ `confirmed` đọc hỏng → `None` + log `set_decisions_unreadable` (`set_id`,
  loại lỗi); bộ chưa xác nhận vẫn ném `ValidationError`.
- Test mới: 4 ở `test_proposal.py` (8 ca), 1 ở `test_decisions.py`, 4 ở `test_set_building_routes.py`.

## Trạng thái cổng

`bash tools/verify/run.sh verify --fast` (30/11/2026, bản cuối), **mã thoát 0**:

| # | Bước | Trạng thái |
|---|---|---|
| 1 | ruff format --check | đạt |
| 2 | ruff check | đạt |
| 3 | mypy --strict (1533 tệp) | đạt |
| 4 | lint-imports | đạt |
| 5 | pytest bị ảnh hưởng (72 tệp, 2443 đạt; độ phủ `apps/api/drawing_sets`, `packages/domain`) | đạt |
| 8 | openapi | đạt |

Các lượt trước: lượt 1 hỏng ở bước 2 (dòng docstring quá 120 ký tự); lượt 2 và 3 hỏng ở bước 5 chỉ vì
`test_heights.py::test_many_distinct_marks_solve_fast` (6,2 s và 7,5 s so với trần 5 s, máy đang chạy cổng của phiên
khác; `solve_heights` không bị lát này chạm) — mọi test khác đạt; lượt 4 hỏng ở bước 3 (tham số mới `storeys` trùng
biến cục bộ `storeys` của `propose_building`, nay đổi tên thành `storey_nos`); lượt 5 hỏng ở bước 2 (một docstring
test quá dài). Cổng đầy đủ: CI của PR.

## Nợ và việc chưa làm

- NO-584, NO-591, NO-607 **đã sửa** (dòng gốc ở `NHA-06a.md`, `NHA-06b.md`, `NHA-07a.md` đã ghi).
- Không có nợ mới. Phần "Không làm" ở trên là giới hạn có chủ ý, không phải nợ.

## Vòng review 1 (PR 150, phán quyết REQUEST CHANGES 30/11/2026, `docs/reviews/2026-11-30-fix-nha-20-building-read.md`)

- **Finding 1 (P1, xung đột):** rebase lên `origin/main` `879601dd`. `building.py`: giữ khối
  `original`/`_unit_system`/`level_texts` của PR 146 rồi gọi `solve_house(..., storey_nos=storey_nos)`; docstring gộp
  câu `storey_nos` và câu imperial NHA-17. `test_decisions.py`: giữ bốn test của main và test của lát này.
- **Finding 2 (P3, số ghim vẫn bị hạ 0,65):** sửa mã, số ghim thắng. `_plan_floor(pinned=…)` (`_floor` nhận mã các
  hình ghim từ `_propose`): hình ghim không bị hạ `_CONFLICT_CAP`, không hỏi `STOREY_CONFLICT`/`STOREY_UNSURE`/
  `ORDER_TEXT_CONFLICT`, `order_conflict` rỗng; cốt lệch đại diện vẫn hỏi qua câu hỏi của cốt (`LEVEL_MISSING`). Test
  `test_reviewed_storey_is_not_capped_by_a_level_dispute`. Docstring `solve_house`/`_pin_reviewed` nay đúng.
- **Finding 3 (P3, hạn mức thấp):** mặc định nâng 30 → **120 lượt / 60 s**. Lý do: AppFront đọc lại `building` sau mỗi
  lần N59 tự lưu (trễ 800 ms) và lượt bị huỷ vẫn tính, nên sửa liên tục cỡ 75 lượt/phút; 120 để người sửa nhanh không
  chạm 429 mà một client lặp vô hạn vẫn bị chặn ở 2 lượt/s.
- Cổng nhanh sau vòng sửa: lượt 7 hỏng ở bước 3 (mypy: kiểu của `asked`), đã sửa; lượt 8 hỏng ở bước 5 chỉ vì
  `test_many_distinct_marks_solve_fast` (test thời gian, máy tải nặng); lượt 9 **mã thoát 0**: 1 ruff format đạt,
  2 ruff check đạt, 3 mypy (1533 tệp) đạt, 4 lint-imports đạt, 5 pytest 72 tệp (2468 đạt, độ phủ đơn vị chạm) đạt,
  8 openapi đạt.
