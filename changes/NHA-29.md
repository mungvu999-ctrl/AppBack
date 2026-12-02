# NHA-29 — vòng đời mái và lượt quét ráp nhà chịu lỗi lạ (P3 của PR 147, NO-720, NO-602, NO-664, NO-608)

Lát sửa nợ của lịch `drawing_set.assemble` (NHA-07a, NHA-12, NHA-19). Chỉ backend, không migration, không đổi dây.

## Kế hoạch (viết trước mã)

1. **PR 147 P3 #1 — lỗi lạ dừng cả chu kỳ.** `assembly.assemble_sets`: lỗi lạ của một tầng vẫn để mục `FAILED` (như
   NHA-19) nhưng không dừng lô: giữ lỗi lạ **đầu tiên**, ráp nốt lô, ném lại ở cuối (`sweep`, dùng chung với mái tầng
   thấp). `jobs.assemble_drawing_sets`: ba bước (ráp mái → chồng tầng → mái tầng thấp) chạy trong `try/finally` lồng
   nhau, nên lỗi của bước trước không bỏ đói bước sau; lỗi vẫn nổi lên.
2. **PR 147 P3 #2 — `TimeoutError` của pool.** Nhánh `DEFERRED` xét `isinstance(exc, SQLAlchemyError)` thay cho
   `DBAPIError` (đúng tập `translate_db_error` xử), vẫn loại `OSError` ngoài DB. Hàm dùng chung `deferrable`.
3. **PR 147 P3 #3 — `_mark_failed` ghi đè mù.** Dưới khoá dòng bộ: mục đang lưu đọc được, cùng bộ ba với tầng hỏng
   và mã khác `FAILED` (lượt chồng khác vừa ráp xong) → không ghi.
4. **NO-720 — `lower_roofs.roof_lower_floors`.** Cùng khuôn với mái chính (`_attempt`): lỗi dữ liệu của tầng
   (`FLOOR_ERRORS`, thêm `GEOSException`) → mục hỏng, đi tiếp; lỗi hạ tầng DB → `DEFERRED`, không lưu gì; lỗi lạ →
   mục hỏng, lượt đi tiếp, ném lại ở cuối (`sweep`).
5. **NO-664 — dọn bên cạnh mái người vẽ.** `settle` với lý do `OUT_OF_SCOPE` (dọn) gỡ mái AI **chưa sửa, chưa
   duyệt** của chính mình kể cả khi tầng có mái khác của người; mái của chính mình đã sửa/duyệt vẫn giữ (M-11).
6. **NO-602 — bộ mới hơn chọn "không mái".** Bộ `confirmed` mới hơn cùng nhắm tầng, bản đóng băng đọc được mà không
   có mái cho hình của nó trên tầng ấy (người duyệt bỏ mái, hay tầng không còn trên cùng) → bộ cũ ráp tầng đó với lý
   do `OUT_OF_SCOPE`: gỡ mái AI chưa sửa (luật của mục 5), lưu mục mã `OUT_OF_SCOPE`. `_due` chọn tầng khi trạng thái
   "đã dọn" đã lưu khác trạng thái "có bộ mới hơn không mái" (cả chiều ngược lại: bộ mới bị xoá → dựng lại). Bộ mới
   hơn **không có** bản đóng băng (FE cũ) vẫn không che bộ cũ (test PR 121 giữ nguyên).
7. **NO-608 (phần rõ ràng).** Test mức route: 422 `building.conflicts` khi mâu thuẫn độ dốc (mặt bằng mái và mặt cắt)
   chưa chọn nguồn, rồi chọn nguồn → xác nhận đóng băng trị số của nguồn đã chọn. Dọn trùng lặp: `RoofForm` một nơi
   (`roof_build`), trần 85° một nơi (`slope.MAX_PITCH_DEG`), tập nguồn đoán (`rules.ASSUMED_SOURCES`) thay cho
   `_GUESSED_SOURCES`/`_ASSUMED_SOURCES`; docstring "Chưa nối vào luồng nào" cũ; `caplog` trỏ đúng logger.
   Phần mặt mái thừa ở bậc 100–300 mm góc trong là thay đổi hình học (`rects.py`), cần đo trên bộ thật → nợ mới.
8. **NO-601 — không làm**: cần quyết định thiết kế (cờ "người đã xoá" lưu theo tầng ở đâu, và đường khôi phục phiên
   bản của module `versions` — chủ khác — báo cho bước ráp bằng cách nào). Ghi lý do ở "Nợ".

**Test viết trước** (Postgres thật cho khoá/JSONB): lô ráp có tầng lỗi lạ vẫn ráp tầng sau rồi ném lỗi đầu tiên;
hàm lịch chạy đủ ba bước khi bước đầu ném; `sqlalchemy.exc.TimeoutError` → `DEFERRED`; `_mark_failed` không đè mục
lành cùng bộ ba, vẫn đè mục khác bộ ba; mái tầng thấp: lỗi lạ → mục hỏng + tầng sau vẫn ráp + lỗi nổi lên, hết pool →
`DEFERRED`, `GEOSException` → `FAILED`; dọn mái tầng thấp cạnh mái người vẽ; bộ mới hơn không mái gỡ mái AI chưa sửa,
giữ mái đã duyệt, xoá bộ mới thì dựng lại; route 422 `building.conflicts` → chọn nguồn → 200.

## Không làm

- NO-601 (xem mục 8); phần hình học của NO-608 (NO-760).
- Nit 4/5 của review PR 147; mẫu "lỗi lạ dừng lượt" của `stacking.stack_sets` (đã có mục hỏng, NO-688; hàm lịch nay
  chạy bước sau dù nó ném).
- Dây/OpenAPI/migration/FE.

## Kết quả

- `apps/api/drawing_sets/assembly.py`: `FLOOR_ERRORS` (công khai, dùng chung), `deferrable` (`SQLAlchemyError` +
  `translate_db_error`), `sweep` (giữ lỗi lạ đầu tiên, ném ở cuối lô; một `noqa: BLE001` có lý do, cùng khuôn
  `apps/api/core/routing.py`), `_triple` + điều kiện bỏ qua ở `_mark_failed`; `_newer_set_on_floor(floor_pk, set_id,
  roofed=…)` dùng cho cả che (`roofed`) lẫn trao tầng (`not roofed`); `_due` thêm vế `(mã lưu = OUT_OF_SCOPE) ≠ (có bộ
  mới hơn không mái)`; `_assemble_floor` xét lại dưới khoá, tầng đã trao luôn lưu `OUT_OF_SCOPE` (giữ lịch sử M-11
  của `settle`) để `_due` không chọn lại mỗi chu kỳ.
- `jobs.py`: ba bước của hàm lịch trong `try/finally` lồng nhau.
- `lower_roofs.py`: `_attempt` (khuôn của mái chính), `roof_lower_floors` gọi `sweep`; bỏ `_ERRORS`.
- `packages/domain/drawing_set/assembly.py`: `_touched`; `settle` bước 2 mới (dọn gỡ mái AI chưa sửa bên cạnh mái
  người); docstring `OUT_OF_SCOPE` nêu cả NO-602.
- Dọn NO-608: `decisions.RoofForm` nhập từ `roof_build`; `slope.MAX_PITCH_DEG` dùng ở `rules` và `set_schemas`
  (`roof_build._MAX_PITCH_DEG` giữ riêng: trần schema Pascal ở tầng `spatial`, không nhập ngược `drawing_set`);
  `rules.ASSUMED_SOURCES` thay `building._GUESSED_SOURCES` và `proposal._ASSUMED_SOURCES`; bỏ câu "Chưa nối vào luồng
  nào" ở `slope`, `feet_inch`, `level_words`, `roof_build`; `caplog` của test bản đóng băng hỏng trỏ
  `apps.api.drawing_sets.assembly`.
- Test mới: `test_assemble_finishes_the_batch_then_raises_the_first_unknown_error`,
  `test_assemble_defers_only_database_infrastructure_errors` (hết pool → `DEFERRED`; `ConnectionResetError` ngoài DB →
  `FAILED` + nổi lên), `test_mark_failed_keeps_a_result_another_sweep_just_stored`,
  `test_assemble_drawing_sets_runs_every_step_when_one_raises`,
  `test_assemble_a_newer_set_that_drops_the_roof_retires_the_old_ai_roof`,
  `test_roof_lower_floors_marks_an_unknown_error_finishes_then_raises`,
  `test_roof_lower_floors_defers_database_outages_and_marks_geometry_errors`,
  `test_cleanup_removes_an_untouched_lower_roof_beside_a_hand_drawn_roof`,
  `test_cleanup_drops_its_untouched_roof_beside_a_hand_drawn_one` (thuần),
  `test_conflict_blocks_confirm_until_the_reviewer_picks_a_source` (route, bộ bốn trang có mặt cắt `i=60%`).
  Helper `_newer_set` thay hai khối dựng bộ mới hơn chép tay; `_house` của test route nhận trang mặt cắt.

## Trạng thái cổng

| Lượt | Lệnh | Mã thoát | Trạng thái |
|---|---|---|---|
| 0 | `run.sh shell` (ruff/mypy/pytest đích, xem trước) | 0 (lệnh cuối) | hỏng — `ruff format` (test, `building.py`), I001 `decisions.py`; 1 ERROR: decorator `parametrize` của test cũ bị tách khỏi hàm khi chèn test mới |
| 1 | `bash tools/verify/run.sh verify --fast` | 0 | đạt — bước 1, 2, 3, 4, 5, 8; 177 tệp test, 5 254 đạt; phủ tổng dòng 99,57 % · nhánh 98,38 %; `apps/api/drawing_sets` 99,29 % · 97,00 %; `packages/domain` 99,67 % · 98,72 %; tệp bị chạm 99,41 % · 99,39 % |

Bước 5b, 6, 7: không chạy ở cổng nhanh. Phạm vi kiểm: fast + CI — CI của PR.

## Nợ và việc chưa làm

- NO-601 — vẫn **Mở** (dòng ở `changes/NHA-07a.md`), không sửa ở lát này: cần quyết định thiết kế hai chỗ — (1) cờ
  "người đã xoá" lưu theo tầng ở đâu (cột/khoá của tầng hay tài liệu tầng, chủ `floors`/`spatial_write`) để bộ mới hơn
  cũng thấy; (2) đường khôi phục phiên bản (`apps/api/versions`, chủ khác) báo cho bước ráp "mái vắng vì khôi phục"
  bằng cách nào (xoá cờ, hay ghi dấu vào nhật ký lớp mà `settle` đọc). Đoán từ phía ráp (ví dụ đọc nhật ký hoạt động)
  là sửa mò.
- NO-760 — Phần còn lại của NO-608: bậc 100–300 mm ở góc trong cho thêm một mặt mái thừa (đỉnh lệch vài cm) vì
  `roof_rects` giữ hộp gần như nằm trọn trong hộp lớn hơn. Gốc: phép phủ chữ nhật không lọc hộp nhỏ bị chứa gần hết
  (`packages/vision/roofs/rects.py`, review `docs/reviews/2026-11-26-feature-nha-07a-set-assembly.md` finding 14). Cần ngưỡng lọc đo trên bộ thật trước khi
  đổi hình học mái đang dựng. Chủ: lát hình học mái (NHA-10x). P3. Mở.
  **Đóng 01/12/2026** (NHA-52): `_drop_steps` bỏ hộp thò ≤ 300 mm khi phần còn lại vẫn phủ đạt; đo trên 542 tầng thật, xem `changes/NHA-52.md`.
