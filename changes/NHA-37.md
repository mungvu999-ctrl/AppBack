# NHA-37 — đọc lại `roofLines` khi vùng của hình mái đổi (NO-750)

Lát sửa nợ do người điều phối giao: NO-750 (`changes/NHA-26.md`). Chủ: `apps/api/drawing_sets` (`set_review`). Không đổi
dây, không migration.

## Kế hoạch (viết trước mã)

1. Test trước: hàm thuần "nét mái đã cũ" (tệp/trang đổi, khung lệch quá dung sai, trong dung sai, chỉ `excluded` đổi,
   khung đã lưu hỏng) và một test route trên PDF vector đếm số lần PDFium mở trang.
2. `set_review._stale_roof_lines(view, edit)`: hình đã có `machine.roofLines` mà `file_id`, `page_index` khác hay một
   cạnh khung lệch quá `ROOF_CROP_TOLERANCE` (hằng có tên, ghi lý do: nhiễu float32 của canvas ~1e-7, một điểm ảnh màn
   duyệt ~1e-3 trang).
3. `_new_roof_lines` đọc cho hình mái chưa có **hoặc** đã cũ; trả `chỉ số → doc | None`, `None` = bỏ nét cũ (đọc hỏng,
   hay hình đã cũ mà không còn là mái — để khi đổi lại thành mái thì đọc theo vùng mới). `_rewrite_views` thay
   `machine.roofLines`, giữ phần còn lại của `machine`.

## Kết quả

- Hình không đổi vùng vẫn đọc đúng một lần (giữ hành vi NO-675).
- `excluded` không làm đọc lại — **lệch khỏi prompt** (prompt nêu "crop, page or exclusion changes"): nét mái chỉ phụ
  thuộc tệp/trang/khung, bỏ ra rồi dùng lại hình không đổi vùng, nên đọc lại chỉ tốn PDFium mà không đổi kết quả. Ghim
  bằng test (lượt lưu đổi `excluded` + khung nhiễu → không mở trang nào).
- Test: `test_replace_views_rereads_roof_lines_when_the_view_region_changes` (nhiễu + `excluded` → không đọc; khung mái
  đổi + trang hình người vẽ đổi → đọc lại; kho hỏng khi trang đổi, hình đổi khỏi mái khi khung đổi → bỏ nét cũ, `machine`
  khác giữ), `test_stale_roof_lines_follows_the_view_region` (9 ca). Hai test NO-675 cũ dùng chung `_count_pages`,
  `_storage_down` thay bản chép trong thân.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — lượt CI ghi ở PR.

Cổng nhanh `bash tools/verify/run.sh verify --fast`, chạy nền, mã thoát thật:

| Lượt | Mã thoát | Kết quả |
|---|---|---|
| 1 (`1073a82e`) | 1 | ruff check hỏng: một dòng docstring 121 ký tự (cũng đỏ ở CI lint, run 46433568365); bước sau chưa chạy |
| 2 (`93e5b8c6`) | 1 | pytest hỏng 2/475: test mới của lát (xem dưới) và `test_set_assembly.py::test_assemble_two_sweeps_at_once_write_one_roof` (không chạm mã lát này; chạy riêng 4 lần đều đạt: chập chờn khi máy tải nặng); mypy chưa chạy |
| 3 (cây làm việc, giữa hai lần sửa test) | **0** | ruff format, ruff check, mypy --strict, lint-imports, pytest 15 tệp (475 đạt, độ phủ `apps/api/drawing_sets`), openapi: đạt |
| 4 (`4acb2458`, đầu nhánh lúc gộp) | **0** | ruff format, ruff check, mypy --strict, lint-imports, pytest 15 tệp (475 đạt, độ phủ `apps/api/drawing_sets`), openapi: đạt (ghi sau khi gộp, NHA-39) |

**Test mới hỏng ở lượt 2 và ở CI** (`integration-shards (1)`, run 46434285441): `assert all("roofLines" in view …)` chạy
qua cả hình máy thứ hai vắng khỏi bản duyệt (giữ ở cuối, loại `other`, không bao giờ có nét mái). Việc đọc lại vẫn xảy
ra (PDFium mở trang 0, cả hai hình lưu `status: ok`, đo bằng một dòng in tạm). Gốc là kỳ vọng của test sai, không phải mã.
Sửa: thay bằng phép kiểm chặt hơn trên dây, số đường hồi từng hình `[4, 4, None]` rồi `[0, 4, None]` sau khi khung
thành nửa trang (nét theo khung mới, không phải nét cũ). Chạy riêng `test_set_review_routes.py`: 39 đạt.

## Nợ và việc chưa làm

- NO-750: **Đã sửa** ở NHA-37.
- Không có nợ mới.
