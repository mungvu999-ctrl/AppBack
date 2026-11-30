# NHA-19 — lượt quét ráp nhà không kẹt ở tầng/cặp hỏng (NO-599, NO-688, NO-689, NO-610)

Lát sửa nợ của lịch `drawing_set.assemble` (NHA-07a, NHA-11a, NHA-12). Chỉ backend, không migration, không đổi dây.

## Kế hoạch (viết trước mã)

1. **NO-599 — `assembly.py`:** lượt ráp một tầng hỏng thì lưu **mục đánh dấu hỏng** ở `building.assembly[<levelRef>]`:
   một `FloorAssembly` hợp lệ mã `FAILED`, mang bộ ba lúc chọn (`runId`, `revision`, `heightMm` mà `_due` đã đọc) và
   giữ lịch sử của mục cũ khi đọc được (cờ "người đã xoá", id và dấu vân mái — M-11 không mất). `_due` so bộ ba như cũ
   nên tầng chỉ tới lượt lại khi bộ ba đổi. Bắt mọi lỗi theo từng tầng: lỗi dữ liệu của tầng (`AppError`,
   `ValueError`, `DocumentCorruptError`, thêm `GEOSException`) → log kèm vết, mục hỏng, lượt đi tiếp; lỗi hạ tầng của
   DB (`translate_db_error`: hết `lock_timeout`, mất kết nối) → `DEFERRED`, không lưu gì, chu kỳ sau thử lại; lỗi lạ
   (`TypeError`, lỗi SQL của mã…) → mục hỏng rồi ném lại (R-16, như NO-688): lượt này dừng một lần, lượt sau bỏ qua
   tầng đó. Không đổi mô hình miền (`FloorAssembly` đã có mã `FAILED`); `_due` trả thêm id tầng và bộ ba (`_Planned`,
   lớp con của `Due`).
2. **NO-688 — `stacking.py`:** đúng hướng sửa của nợ: lỗi lạ (ngoài `_PAIR_ERRORS`) của phép tính một cặp → log, lưu
   mục đánh dấu hỏng (như `_PAIR_ERRORS`) rồi **ném lại** (R-16). Lượt sau thấy mục hỏng nên đi tiếp các cặp khác. Lỗi
   DB (`SQLAlchemyError`) nổi lên ngay, không để mục (lỗi hạ tầng, không phải của cặp).
3. **NO-689 — `lower_roofs.py`:** `_clean` xét lại dưới khoá dòng bộ (`_clean_gone`): `building.stacking` đọc dưới khoá
   có lại cặp trong phạm vi nhận tầng này làm tầng dưới — cùng luật "còn cặp" của lúc chọn (`_pair_items` trên hình
   tầng hiện tại) — hay bộ mất bản đóng băng → `SKIPPED`, không gỡ mái.
4. **NO-610 — `packages/vision/roofs/rects.py`:** trần tổng số đỉnh mọi phòng (`_MAX_ROOM_VERTICES` = 5 000) kiểm ở đầu
   `_footprint`, trước `make_valid`/`union_all`/`buffer`; quá trần → `complex` (mái chính và mái tầng thấp ra
   `ROOF_SHAPE_COMPLEX`, `lower_excess_mm` → `None`). Đo trong container: 5 000 đỉnh ~31 ms, 50 000 đỉnh ~173 ms.

**Test viết trước** (Postgres thật cho khoá và JSONB): tầng hỏng không thử lại mỗi chu kỳ và thử lại khi bộ ba đổi;
lỗi lạ → mục hỏng giữ cờ người xoá rồi nổi lên, lượt sau bỏ qua tầng; lỗi SQL của mã không thành `DEFERRED`; hết `lock_timeout` thật (khoá dòng bộ ở phiên khác, `lock_timeout` 200 ms) → `DEFERRED` và bộ
sau vẫn ráp; bộ rời `confirmed` không bị ghi mục; cặp lỗi lạ → mục hỏng + lỗi nổi lên, lượt sau tới bộ lành; lỗi DB
không để mục; dọn mái tầng thấp `SKIPPED` khi cặp quay lại hay mất bản đóng băng; trần đỉnh (đúng trần dựng, quá trần
từ chối trước khi shapely chạy).

## Không làm

- Vòng đời mái trong `assembly.py` (lát khác sẽ chạm); NO-600 (khoá lạ của `FloorAssembly`).
- Cùng lỗ hổng "lỗi lạ dừng lượt" của `lower_roofs.roof_lower_floors` (`_ERRORS` hẹp) — ngoài phạm vi, ghi nợ NO-720.
- Dây/OpenAPI/migration/FE.

## Kết quả

- `assembly.py`: `_Planned`, `_FLOOR_ERRORS`, `_mark_failed`, `_attempt`; `assemble_sets` gọi `_attempt` từng tầng.
  Mã mới trong Counter: `DEFERRED`. Docstring mã `FAILED` ở `packages/domain/drawing_set/assembly.py` nay nói cả mái chính.
- `stacking.py`: `_run_pair` (tính + lưu một cặp, lỗi lạ → mục hỏng rồi ném lại).
- `lower_roofs.py`: `_clean_gone`, gọi ở đầu `_clean`.
- `rects.py`: `_MAX_ROOM_VERTICES`; `_footprint` trả `"no_rooms"`/`"complex"` thay cho `None`; ba nơi gọi theo.
- Test sửa: `test_assemble_one_bad_floor_does_not_block_the_others` (tầng hỏng nay mang mục `FAILED`, lượt hai không
  thử lại, bộ ba đổi thì ráp được).

## Trạng thái cổng

| Lượt | Lệnh | Mã thoát | Trạng thái |
|---|---|---|---|
| 1 | `bash tools/verify/run.sh verify --fast` | 1 | hỏng — `ruff format` (dòng trống thừa trong test) |
| 2 | `bash tools/verify/run.sh verify --fast` | 1 | hỏng — `ruff check`: BLE001 (`except Exception` không ném lại), E501 |
| 3 | `bash tools/verify/run.sh verify --fast` | 1 | hỏng — BLE001: ruff chỉ nhận logger tên `logger`; đổi sang lỗi lạ ném lại |
| 4 | `bash tools/verify/run.sh verify --fast` | 1 | hỏng — mypy: test vá `module.shapely` (không xuất tường minh) |
| 5 | `bash tools/verify/run.sh verify --fast` | 0 | đạt — 3 429 test; phủ tổng dòng 99,43 % · nhánh 97,57 %; tệp bị chạm 99,88 % · 98,94 % |

Phạm vi kiểm: fast + CI — CI của PR.

## Nợ và việc chưa làm

- NO-720 — `lower_roofs.roof_lower_floors` chỉ bắt `_ERRORS` (`AppError`, `ValueError`, `DocumentCorruptError`): lỗi
  lạ (`TypeError`, `GEOSException`, hết `lock_timeout`) của một tầng dừng cả lượt ở cùng tầng mỗi chu kỳ — cùng gốc
  NO-599, chưa sửa vì ngoài phạm vi lát. Sửa: theo `assembly._attempt` (mục hỏng sẵn có `_mark_failed`). Chủ: NHA-12
  (`apps/api/drawing_sets/lower_roofs.py`). P3. **Đã sửa** ở NHA-29 (`lower_roofs._attempt`: lỗi dữ liệu kể cả
  `GEOSException` → mục hỏng, lỗi hạ tầng DB → `DEFERRED`, lỗi lạ → mục hỏng rồi ném lại ở cuối lô; `changes/NHA-29.md`).
