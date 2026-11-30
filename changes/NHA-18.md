# NHA-18 — luật tầng của bộ hồ sơ: quy ước Mỹ chỉ đọc từ mặt bằng, bỏ hàm T-04 không nơi gọi

## Kế hoạch (viết trước mã)

1. NO-609: `storeys._decide` dò `FIRST FLOOR` / `MAIN FLOOR|LEVEL` trên mọi hình giữ làm `PlanView`, kể cả mặt cắt
   độ tin thấp. Test trước: mặt cắt `SECTION A-A MAIN LEVEL` / `SECTION B-B FIRST FLOOR` cạnh `SECOND FLOOR PLAN`
   không bật `us_english`; cùng chữ trên tên mặt bằng vẫn bật. Sửa: `_has` (một nơi gọi) chỉ xét `kind == "plan"`.
2. NO-580 phần còn lại: `rules.t04_one_plan_per_storey` không có nơi gọi. Thiết kế §3 nhóm T ghi T-04 "422 khi xác
   nhận (sẵn có)"; N60 `confirm._plan` đã từ chối hai hình cùng một tầng đích, NHA-06b đã quyết không gọi thêm (kiểm
   hai lần). Vậy không nối dây mà xoá hàm và hai test của nó (R-10, R-11); giữ dòng `T-04` trong bảng `RULES` kèm
   comment chỉ chỗ kiểm thật, để bảng vẫn đủ bảy mã nhóm T như thiết kế.
3. Sổ nợ: sửa câu "**Đóng 30/11/2026**" sai ở `NHA-06a.md` (NO-580), đánh dấu dòng NO-580 ở `NHA-05a.md`,
   `NHA-05b.md`, NO-609 ở `NHA-03.md`, đóng NO-692 ở `NHA-15.md` (AppFront PR 125 `526ab38d`, đã kiểm là tổ tiên của
   `origin/master` bằng `git merge-base --is-ancestor`, mã thoát 0).

## Không làm

- Không đổi phép dò chữ trệt (`_GROUND_WORD`) và cặp "trệt + tầng 1" trong `_decide`: nợ chỉ nêu từ khoá kiểu Mỹ.
- Không đụng `confirm._plan`: kiểm T-04 ở đó đã đúng thiết kế.

## Kết quả

- `packages/domain/drawing_set/storeys.py`: `_has` bỏ qua hình không phải mặt bằng.
- `packages/domain/drawing_set/rules.py`: xoá `t04_one_plan_per_storey`; dòng `T-04` của `RULES` ghi nơi kiểm (N60).
- Test: `test_section_title_does_not_set_the_north_american_count` (2 ca) trong `test_storeys.py`; bỏ hai test T-04 trong
  `test_rules.py`.
- Sổ: NO-580, NO-609, NO-692 đã sửa (dòng gốc thêm câu có ngày, không xoá dòng).

## Trạng thái cổng

| Bước | Lệnh | Trạng thái |
|---|---|---|
| Cổng nhanh, lượt 1 | `bash tools/verify/run.sh verify --fast` | hỏng (mã thoát 1): ruff PT018 ở test mới (hai điều kiện trong một `assert`); tách đôi |
| Cổng nhanh, lượt 2 | `bash tools/verify/run.sh verify --fast` | đạt (mã thoát 0): ruff format, ruff check, mypy, lint-imports, pytest 70 tệp bị ảnh hưởng (2327 đạt, độ phủ `packages/domain`), openapi |

Phạm vi kiểm: fast + CI của PR.

## Nợ và việc chưa làm

Không có nợ mới.
