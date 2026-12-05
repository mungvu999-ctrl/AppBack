## Rà lại delta f8705602 (2026-12-06)

Phạm vi: chỉ `git diff 66abc834 f8705602` trên `origin/fix/no-459-ocr-corpus-external` (PR #188), đối chiếu finding ở trên.
Delta thật (bỏ `docs/reviews/*`): 2 tệp — `changes/FIX-NO459.md` (+15/−2), `packages/domain/drawing_set/tests/test_ocr_corpus.py`
(+13/−1); không có mã sản phẩm. Reviewer độc lập, không phải phiên viết mã; không sửa mã, không merge, không comment PR.

- Commit `f8705602`: dòng đầu `test(drawing_set): record the external OCR corpus run, test env reader` (70 ký tự) đúng mẫu;
  `%(trailers:key=Prompt)` = `FIX-NO459` (R-36b). Không chạm file cấm; diff không thêm `pragma`, `noqa`, `type: ignore`,
  `skip`/`xfail`.
- Cổng (CI, không chạy trên máy — R-33b): https://github.com/mungvu999-ctrl/AppBack/actions/runs/47549348395 (`pull_request`,
  headSha f8705602e91f = đầu nhánh, `conclusion: success`); `commits` run 47549348389 cùng SHA đạt. `gh pr checks 188`:
  **24/24 đạt** (changes, commits, lint, typecheck, build, perf, contract, unit + 2 shard, integration + 5 shard, ml + 3 shard,
  coverage, CodeQL ×3). unit-shard 1: "4080 passed, 1 skipped" (trước là 4079 → test mới có chạy trong CI; ca skipped vẫn là
  `test_external_corpus_meets_k30c` tham số rỗng).
- Độ phủ (job `coverage` cùng lượt, `coverage_gate: đạt`): tổng dòng 99,38 % · nhánh 97,54 %; `packages/domain` 99,66 % /
  98,63 %. `case_gate`: 114 thao tác, 0 cảnh báo.
- **Tự kiểm chế độ ngoài repo** (được phép đúng một lần): bản chép sạch `git worktree add <scratchpad>/rv459
  origin/fix/no-459-ocr-corpus-external --detach` (HEAD f8705602e91f, `git status` rỗng), chạy đúng lệnh được giao trong
  `appback-verify:local` (`--memory 4g`, `OCR_CORPUS_DIR=/ocr` gắn chỉ-đọc `F:/runs/dwglab/muc3/ocr_corpus/export`, 20 tệp):
  `pytest -q -p no:cacheprovider packages/domain/drawing_set/tests/test_ocr_corpus.py` → **24 passed, mã thoát 0**, 0,66 s.
  Số ca khớp đúng chế độ ngoài repo: 1 `test_corpus_present` + 1 `test_external_sets_reads_the_env_dir` + 20
  `test_no_silent_error_in_high_band` (3 bộ repo + 17 bộ ngoài) + 1 `test_storey_numbers_mostly_right` + 1
  `test_external_corpus_meets_k30c[external]` = 24 (không đặt biến thì chỉ còn 6). Worktree đã `git worktree remove`.

| # | Trạng thái | Ghi chú |
|---|---|---|
| 1 (P2, thiếu bằng chứng chế độ `OCR_CORPUS_DIR`) | Đã sửa đúng, reviewer tự xác nhận | `changes/FIX-NO459.md:27-32` ghi SHA mã (66abc8348f05), ảnh, lệnh, 23 đạt, mã thoát 0, 59/62 (95,2 %), 20 bộ, 62 mặt bằng. Lần chạy độc lập trên đầu nhánh mới f8705602 cho 24 đạt (23 + test mới), mã thoát 0 — logic test không đổi giữa 66abc834 và f8705602 (chỉ docstring + test mới) nên số của tác giả vẫn áp dụng. Lưu ý giới hạn: ca `test_external_corpus_meets_k30c` đạt chỉ chứng minh `right ≥ 0,9 × total`; với total ≥ 40 thì `right/total ≥ 90 %` — con số chính xác 59/62 reviewer **không** tự đo lại (lệnh được phép không in `(right, total)`), không phải finding. |
| 2 (P3, `_external_sets` không có test) | Đã sửa đúng | `test_external_sets_reads_the_env_dir` (`test_ocr_corpus.py:65-74`): vắng biến → `()`; thư mục rỗng → `RuntimeError` khớp `OCR_CORPUS_DIR`; có `DM-2.json`, `DM-1.json`, `note.txt` → đúng hai `.json` đã sắp. Đi qua cả ba nhánh của hàm (dòng 53-58), dùng `monkeypatch` (tự hoàn môi trường) + `tmp_path` (riêng mỗi worker xdist) nên chạy song song được; không đụng `_EXTERNAL` (tính một lần lúc import). Thiếu hai ca biên đã đề xuất (chuỗi rỗng, thư mục không tồn tại) — cùng nhánh đã phủ, xem mới #1. |
| 3 (P3, docstring `_external_sets` sai) | Đã sửa đúng | `test_ocr_corpus.py:47` nay nói đúng "mọi `.json` … kể cả bộ trùng tên (`_EXTERNAL_ONLY` bỏ chúng)"; `changes/FIX-NO459.md:16` cập nhật theo. Câu giải thích vì sao `_EXTERNAL_ONLY` loại trùng (đề xuất phụ) chưa thêm ở dòng 62 — không đáng finding. |
| 4 (P3, mục "Trạng thái cổng") | Sửa phần lớn | Nay là bảng E.10 với trạng thái + bằng chứng (`changes/FIX-NO459.md:34-39`); dòng "Cổng đầy đủ" vẫn chỉ ghi "CI của PR #188", không dẫn lượt CI — xem mới #2. |
| 5 (Nit, `_REPO_NAMES`) | Không sửa | Dòng 62 giữ nguyên; chấp nhận được (Nit). |
| 6 (Nit, trailer `Fix:`) | Không sửa | Commit mới cũng chỉ có `Prompt: FIX-NO459`; job `commits` đạt. Giữ như ghi chú cho người điều phối khi squash. |

Finding mới:

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | Nit | TEST-01 | Test mới không khẳng định `OCR_CORPUS_DIR=""` → `()` (vế `not root` với chuỗi rỗng, hành vi mà docstring module ngụ ý "vắng biến") và thư mục không tồn tại → `RuntimeError` (trường hợp "trỏ sai đường" thực tế nhất). Cả hai đi đúng nhánh đã phủ nên độ phủ không đổi; chỉ là ca biên hành vi chưa có phép kiểm. | `packages/domain/drawing_set/tests/test_ocr_corpus.py:67-71` | Thêm `monkeypatch.setenv(_EXTERNAL_ENV, "")` → `()` và `setenv(..., str(tmp_path / "khong-co"))` → `RuntimeError`, cùng test. |
| 2 | Nit | R-33 / K25 (OPS) | Bảng cổng: dòng "ruff, mypy, `test_ocr_corpus.py` … đạt — chạy tại chỗ, mã thoát 0" không kèm log/SHA, dòng "Cổng đầy đủ" không dẫn lượt CI. Mục "Chế độ ngoài repo đã chạy" lại ghi mã ở 66abc834 trong khi đầu nhánh là f8705602 (24 ca chứ không phải 23). Không sai về nội dung (CI 47549348395 xanh, reviewer chạy lại được 24/24), chỉ thiếu dấu vết. | `changes/FIX-NO459.md:29-32, 38-39` | Khi squash, thêm "CI: https://github.com/mungvu999-ctrl/AppBack/actions/runs/47549348395 (đạt, f8705602)" và một câu "rà lại trên f8705602: 24 đạt, mã thoát 0 (review r2)". |

Delta không gây lỗi mới: không mã sản phẩm, không dữ liệu OCR bên thứ ba vào repo (chỉ tệp `{}` tạm trong `tmp_path`), test mới
thuần và rẻ, docstring tiếng Việt (R-01), hàm ≤ 10 dòng (R-08), không phụ thuộc thứ tự chạy.

Điểm sau delta: SEC 5 · CON 5 · LOG 5 · PERF 5 · RES 5 · DB/API 5 · TEST 5 (P2 #1, P3 #2 đóng; Nit mới #1) · OBS/OPS 5 (P3 #4
đóng phần chính; Nit mới #2) · MNT 5 (P3 #3 đóng; Nit #5, #6 còn) → **5,00 / 5**.

**Kết luận: giữ APPROVE** — P2 #1 đã đóng bằng kết quả chạy thật và reviewer tự chạy lại được trên đúng đầu nhánh f8705602
(24 passed, mã thoát 0); CI 24/24 xanh trên cùng SHA. Không P0/P1/P2/P3 mở; hai Nit mới không chặn. Điều kiện merge còn lại
(do phiên gọi): không có commit mới sau f8705602 (có thì CI phải xanh lại và rà lại delta). Phiên này không sửa mã, không merge.
