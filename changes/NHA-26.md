# NHA-26 — mái trong `readiness`, khoá cảnh báo OCR, nét mái khi người duyệt đổi sang mái

Lát sửa nợ do người điều phối giao (FIX): NO-635, NO-606 (`changes/NHA-10h.md`, `changes/NHA-07a.md`), NO-605
(`changes/NHA-07a.md`), NO-675 (`changes/NHA-13.md`). Không đổi dây: không thêm/bớt trường, không đổi mẫu, enum.

## Kế hoạch (viết trước mã)

1. **NO-635** `apps/api/spatial_read/readiness.py`: tính lý do mái (`roofUnreviewed`) **trước** nhánh `sectionOnly`;
   tầng mặt cắt mang mái AI chưa duyệt → `needsReview` + chỉ `roofUnreviewed`, không mái/mái đã duyệt → `ready` như cũ.
   Đổi test cũ đang ghim lỗi (`test_section_only_run_stays_ready_even_with_an_ai_roof`).
2. **NO-606** cùng tệp, quyết định chủ ý: mái chưa duyệt chỉ thêm `roofUnreviewed`, không bật lại lý do mức lượt
   (`criticalIssues`, `geometrySuspect`, `fallback*`). Cách làm: lý do mức lượt tắt bằng `level_reviewed` xét trên lớp
   **bỏ mái**; vẫn là một định nghĩa "đã duyệt" (`assemble.level_reviewed`), `Level.reviewed` giữ nguyên (vẫn tính mái,
   nên tầng có mái chưa duyệt vẫn `reviewed: false`). Ghim bằng test.
3. **NO-605** `packages/domain/drawing_set/decisions.py` `hit_key`: mỗi phần của khoá NFC + bỏ ký tự Cc trước khi ghép
   (tập con của mẫu `PRINTABLE` mà `seen` dùng). Phía nhận: `BuildingDecisionsIn.seen` thành `NfcStr` (NFC ở biên, mẫu
   giữ nguyên nên schema không đổi). Test `\x00`, `​`, xuống dòng, tab/DEL, NFD ở miền và ở biên N59.
4. **NO-675** `apps/api/drawing_sets/set_review.py`: N59 đọc `roofLines` cho hình xếp `roof` mà **chưa có**
   `machine.roofLines` (người duyệt đổi loại sang mái, hình mái người vẽ thêm), dùng lại `_RoofReader` qua hàm mới
   `analysis.review_roof_lines` (cùng trần `ORIGINAL_MAX_BYTES`, PDFium ở luồng phụ, mỗi tệp/trang đọc một lần). Chạy
   **trước** câu giành `revision` để không giữ khoá dòng bộ trong lúc đọc kho/PDFium. Lỗi PDF → `status: error` như
   publish; lỗi kho (`AppError`, kể cả 503) → bỏ qua hình đó, lượt lưu vẫn 200, lượt lưu sau đọc lại. Khoá gốc PDF lấy
   ngay trong câu tệp có sẵn của `_context` (không thêm câu SQL).

## Không làm

- Không chặn mái trên tầng mặt cắt ở bước ráp (phương án kia của NO-635): luật mái xét trước là đủ để mái không im lặng.
- Không đọc lại `roofLines` khi người duyệt sửa **khung** của hình mái đã có `roofLines` (NO-750).
- Không đổi `Level.reviewed`, không đổi mẫu `PRINTABLE`, không đổi `openapi.json`.
- Không chuyển việc đọc nét mái của N59 sang việc nền: đọc chỉ xảy ra một lần cho mỗi hình mới thành mái, và lỗi
  không chặn lượt lưu (xem "Nợ" về giá của đường request).

## Kết quả

- `readiness_of`: `roofUnreviewed` tính một lần ở đầu; nhánh `sectionOnly` trả `needsReview`/`("roofUnreviewed",)` khi
  có mái AI chưa duyệt; lý do mức lượt dùng `level_reviewed(layer.model_copy(update={"roofs": ()}), …)`.
  Test: `test_section_only_run_still_checks_the_roof` (2 ca), `test_unreviewed_ai_roof_does_not_bring_back_run_reasons`
  (mặt bằng đã duyệt + mái AI + `criticalChecks` + mọi họ ghim cổ điển → chỉ `roofUnreviewed`; `level_reviewed` của
  cả lớp vẫn `False`).
- `hit_key`: `_printable(part)` = NFC rồi bỏ Cc; `​` (Cf) giữ vì mẫu nhận nó. Khoá cũ đã lưu trong `seen` có Cc
  vốn không lưu được (422), khoá NFD cũ (nếu có) sẽ hiện lại cảnh báo một lần — chấp nhận.
  Test: `test_hit_key_of_raw_ocr_text_can_be_sent_back` (5 ca), `test_warning_key_of_raw_ocr_text_is_accepted_back_in_seen`
  (4 ca, cả khoá gửi lại ở dạng NFD).
- N59: `_new_roof_lines` + `analysis.review_roof_lines`; `_rewrite_views` thêm `roofLines` vào `machine` (phần còn lại của
  `machine` giữ nguyên). Test route: `test_replace_views_reads_roof_lines_of_views_turned_into_roofs` (hình máy đổi sang
  mái + hình mái người vẽ trên PDF vector → `roofLines.hint = hip` trên dây, PDFium mở trang 0 và 1 một lần, lượt lưu
  sau không mở lại), `test_replace_views_saves_even_when_roof_lines_cannot_be_read` (kho 503 → 200 không `roofLines`;
  kho lành → lượt sau có).
- Sở hữu: `apps/api/spatial_read` không thuộc prompt NHA; sửa theo FIX người điều phối giao (K27), ghi ở đây.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — lượt CI ghi ở PR.

Cổng nhanh `bash tools/verify/run.sh verify --fast`, chạy nền, mã thoát thật:

| Lượt | Mã thoát | Kết quả |
|---|---|---|
| 1 | 1 | ruff check hỏng (2 dòng > 120 ký tự); bước sau chưa chạy |
| 2 | 1 | pytest hỏng 1/3731: `test_heights.py::test_many_distinct_marks_solve_fast` 5,09 s > 5,0 s (test đo giờ đã biết là chập chờn khi máy tải nặng, không chạm mã lát này); mypy chưa chạy |
| 3 (`8db4c89a`) | 1 | mypy hỏng: test vá `analysis.pdf_page_vectors`/`read_all_capped` qua thuộc tính không xuất; pytest 3731 đạt |
| 4 (`3c5dd6cb`) | **0** | ruff format, ruff check, mypy --strict, lint-imports, pytest 129 tệp (3731 đạt, độ phủ `apps/api/drawing_sets`, `apps/api/spatial_read`, `packages/domain`), openapi: **đạt** cả sáu bước |

**Đính chính:** "openapi đạt" ở cổng nhanh trên máy **không** chứng minh dây không đổi — ngoài `VERIFY_BRANCH=integration`
bước 8 chỉ xuất, không so (`tools/verify/steps.py` `step_openapi`; NO-752). CI của PR 152 (job `typecheck`, run
46402733385) bắt lệch thật do lát này: (1) bọc phần tử `seen` bằng `NfcStr` làm mất `pattern` khỏi schema; (2) sửa
docstring `BuildingDecisionsIn` đổi `description` trên schema. Sửa: NFC thành `AfterValidator` đặt **sau** `Field`
(mẫu còn trên schema), trả docstring về như cũ, ghi lý do bằng comment. Kiểm bằng
`python -m apps.api.core.openapi --out /tmp/o.json --compare docs/contracts/openapi.json` qua `run.sh shell`: mã thoát
**0** (trước khi sửa: 1, hai chỗ lệch như trên). Nhánh đã rebase lên `origin/main` (`16f5478d`, gồm PR 146–149, 151).

| Lượt | Mã thoát | Kết quả |
|---|---|---|
| 5 (`512bc240`, sau rebase + sửa openapi) | **0** | ruff format, ruff check, mypy --strict, lint-imports, pytest 129 tệp (3755 đạt), openapi (chỉ xuất, xem đính chính): đạt |

Phần đính chính, NO-752 và dòng lượt 5 viết sau lượt 5 (chỉ tài liệu, không chạy lại cổng).

## Nợ và việc chưa làm

- NO-635, NO-606, NO-605, NO-675: **Đã sửa** ở NHA-26.
- NO-750 — `roofLines` không đọc lại khi người duyệt sửa khung của hình mái đã có `roofLines` (hay khi `excluded`/trang
  đổi với hình người vẽ): nét mái ứng với khung cũ. Nguyên nhân gốc: N59 chỉ đọc khi hình chưa có `roofLines`; so khung
  để đọc lại cần chịu được nhiễu số thực của client, không thì mỗi lượt lưu đọc lại PDF. Chủ: `apps/api/drawing_sets`
  (`set_review`). P3. Mở.
  **Đóng 30/11/2026** (NHA-37): N59 đọc lại nét mái khi tệp, trang hay khung (dung sai `ROOF_CROP_TOLERANCE` = 1e-4)
  của hình đã có `roofLines` đổi; đọc hỏng hay hình không còn là mái thì bỏ nét cũ. `excluded` không làm đọc lại.
- NO-751 — Đọc nét mái ở N59 nằm trên đường request: tệp gốc tới `ORIGINAL_MAX_BYTES` (100 MB) vào RAM và một lần
  PDFium cho mỗi trang có hình mới thành mái, trong lúc giao dịch DB mở (chưa giữ khoá dòng bộ). Chỉ xảy ra một lần mỗi
  hình; chưa đo độ trễ trên PDF CAD thật. Đường nâng cấp: việc nền sau commit. Chủ: `apps/api/drawing_sets`. P3. Mở.
  **Đóng 01/12/2026** (NHA-50): N59 không còn mở PDF; xếp `drawing_set.roof_lines` sau commit, worker đọc và ghi nét.
- NO-752 — Cổng nhanh trên máy báo bước 8 `openapi` "đạt" mà không so với `docs/contracts/openapi.json` (chỉ so khi
  `VERIFY_BRANCH=integration`, `tools/verify/steps.py` `step_openapi`), nên lệch dây chỉ lộ ở CI. Nguyên nhân gốc: so
  sánh gắn với nhánh tích hợp từ NO-105. Cần: cổng nhanh cũng `--compare` khi đầu vào bước 8 đổi (hay in "chỉ xuất,
  chưa so" thay vì "đạt"). Chủ: `tools/verify/*` (B0-01, người điều phối). P2. Mở.
  **Đóng 30/11/2026** (NHA-35): `step_openapi` luôn `--compare docs/contracts/openapi.json`, mọi giá trị `VERIFY_BRANCH`.
