# Review merge fix/no-459-ocr-corpus-external → main

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#188 ·
  Commit đầu nhánh: 66abc8348f05 · merge-base với `origin/main`: 7eeeb237d656 (`main` đi trước 4 commit, chỉ
  `docs/reviews/*`, không chạm `packages/domain/drawing_set`; PR `MERGEABLE`).
- Phạm vi review: `git diff origin/main...origin/fix/no-459-ocr-corpus-external` — 1 commit, 3 tệp, +89/−13
  (`changes/FIX-NO459.md` mới, `changes/K-30c.md`, `packages/domain/drawing_set/tests/test_ocr_corpus.py`). Đọc nhánh qua
  `git fetch` + `git diff/show` trên `origin`; không checkout, không đổi worktree nào.
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47538932126 (`pull_request`, headSha
  66abc8348f05 = đầu nhánh, `conclusion: success`): changes, lint, typecheck, build, perf, contract, unit + 2 shard
  (4079 passed 1 skipped · 4611 passed), integration + 5 shard, ml + 3 shard, coverage — đều đạt; `commits`
  (run 47538932283, cùng SHA) đạt; CodeQL đạt. `verify --fast` **không chạy** tại chỗ và không chạy test nào trên máy —
  theo lệnh chủ dự án (R-33b). Reviewer thử chạy một script dò đọc-thôi gọi trực tiếp các hàm test trên dữ liệu ngoài repo
  (`F:/runs/dwglab/muc3/ocr_corpus/export`) — bị chặn bởi quyền phiên, nên **không có** kết quả chạy chế độ ngoài repo
  (xem finding #1). Chỉ đọc cấu trúc JSON: 20 tệp, 62 mặt bằng có đáp án số tầng (khớp mẫu số 62 của `changes/K-30c.md`);
  ba bộ trong repo `cmp` trùng từng byte với bản `export` (đúng khẳng định của tác giả).
- Độ phủ (job `coverage` của lượt CI trên, cùng SHA, `coverage_gate: đạt`): tổng dòng 99,38 % · nhánh 97,54 % — gói bị chạm
  `packages/domain` 99,66 % / 98,63 %. `case_gate`: 114 thao tác, 0 cảnh báo — ca `skipped` duy nhất (unit-shard 1) mang lý
  do "empty parameter set", ngoại lệ `tools/case_gate.py:398` cho phép.
- Bảng chấm: `docs/RULE.md` đã xoá khỏi `main`; dùng `git show 5e08d45f^:docs/RULE.md` cho §3/§5, cộng `docs/RULE-CODE.md`.

## Phạm vi

Đóng NO-459 (`changes/K-30c.md`, P2) theo quyết định của chủ dự án: **không** đưa 17 bộ chữ OCR của bản vẽ bên thứ ba vào repo
công khai. Diff không chứa dữ liệu OCR nào (chỉ 3 tệp văn bản/mã test). Test `test_ocr_corpus.py` thêm chế độ đọc bộ đầy đủ
qua `OCR_CORPUS_DIR`: bộ ngoài repo đi qua `test_no_silent_error_in_high_band`, cộng `test_external_corpus_meets_k30c`
(≥ 8 bộ, ≥ 40 mặt bằng, số tầng đúng ≥ 90 %). Vắng biến → tham số rỗng; ba bộ trong repo giữ nguyên ID ca
(`ids=lambda p: p.stem` cho cùng `DM-445`…), nên `test_durations.json` và vết case không lệch. Không có mã sản phẩm đổi.

Điều kiện dừng sớm: không vướng. Nhánh đã đẩy đủ (`origin` = PR head 66abc834; bước "cây bẩn" áp cho nhánh trên origin, không
áp cho worktree của phiên khác). Có `changes/FIX-NO459.md`. Commit `66abc834`: dòng đầu
`test(drawing_set): read the full OCR corpus from OCR_CORPUS_DIR` (63 ký tự) đúng mẫu; khối trailer `Prompt: FIX-NO459` +
`Co-Authored-By` là đoạn cuối, `%(trailers:key=Prompt)` in `FIX-NO459` (R-36b). Không chạm `docs/charter/*`, `openapi.json`,
`APPFRONT_SHA`, `uv.lock`, `pyproject.toml`, `tools/**`. Không `pragma`, `noqa`, `type: ignore`; không `pytest.skip`/`skipif`/
`xfail` — ca vắng dữ liệu dùng tham số rỗng, cùng khuôn đã có ở `apps/api/core/tests/test_common.py:1-5`. Ranh giới: tệp test
của HS sửa bằng FIX do người điều phối giao (K27) — đúng. Nợ: NO-459 đổi trạng thái thành **Đóng** có lý do và dẫn
`changes/FIX-NO459.md`, không xoá dòng (R-34).

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 | TEST-02 / K25 | **Không có bằng chứng chế độ ngoài repo đã từng chạy xanh.** `changes/FIX-NO459.md` chỉ ghi *cách* chạy (dòng 21-22), không ghi kết quả: số ca đạt, `(right, total)` của `_storeys_right`, mã thoát, SHA. CI không bao giờ chạy được nhánh này (unit-shard 1: "4079 passed, 1 skipped" — ca skipped chính là `test_external_corpus_meets_k30c` tham số rỗng). Số đo duy nhất là bảng 22/11 của `changes/K-30c.md` (59/62 = 95,2 % với K-30a), đo bằng `score.py` của nghiên cứu, không phải bằng test này, và trên mã cũ hơn. Hệ quả: NO-459 (P2) được đóng bằng một công cụ thay thế chưa kiểm — nếu test đỏ trên dữ liệu thật (vd. dòng tầng thứ hai của hình nhiều tầng mà K-30c ghi "1 dòng 'sai' ở ≥ 0,9") hay `_solved` hỏng với khuôn `export`, không ai biết cho tới lần chạy tay đầu tiên. | `changes/FIX-NO459.md:12-22`; `packages/domain/drawing_set/tests/test_ocr_corpus.py:79, 115-124` | Chạy đúng một lần lệnh tác giả ghi (chép `export` vào container qua `run.sh shell`, `OCR_CORPUS_DIR=… pytest packages/domain/drawing_set/tests/test_ocr_corpus.py`) và ghi vào `changes/FIX-NO459.md`: SHA, số ca đạt/đỏ, `(right, total)`, mã thoát. Không chạy được trước merge → ghi dòng `NO-<nnn>` (mã kế tiếp theo R-34; hiện các nhánh đã đẩy dùng tới NO-897, tránh dải NO-900…929 của M1/M2) "chế độ `OCR_CORPUS_DIR` chưa chạy lần nào. Chủ: HS (`packages/domain/drawing_set/tests`). Mức P2. Mở." (R-38). |
| 2 | P3 | TEST-01 / R-14, R-15 | Hai nhánh của `_external_sets` — biến đặt và có tệp (dòng 55, 58), biến đặt mà không có `.json` → `RuntimeError` (dòng 56-57) — không có test nào đi qua; ca lỗi tác giả nêu là tính năng ("trỏ sai đường phải đỏ") nhưng không được khẳng định ở đâu. Hàm thuần, test rẻ. | `packages/domain/drawing_set/tests/test_ocr_corpus.py:46-58` | Thêm test dùng `monkeypatch.setenv`/`delenv` + `tmp_path` gọi thẳng `_external_sets()`: vắng biến và chuỗi rỗng → `()`; thư mục rỗng hay không tồn tại → `RuntimeError` khớp thông điệp; thư mục có `b.json`, `a.json`, `c.txt` → `(a.json, b.json)` đã sắp. |
| 3 | P3 | MNT-04 / R-02 | Docstring `_external_sets` nói "trừ bộ trùng tên đã có trong repo", nhưng hàm trả **mọi** `.json` (gồm 3 bộ trùng tên); việc loại trùng nằm ở `_EXTERNAL_ONLY` (dòng 62), và `test_external_corpus_meets_k30c` cố ý dùng `_EXTERNAL` đầy đủ 20 bộ. Docstring sai làm người sửa sau dễ "chữa" hàm cho khớp docstring, khiến tiêu chí K-30c chỉ còn 17 bộ. | `packages/domain/drawing_set/tests/test_ocr_corpus.py:47, 61-62` | Sửa câu đầu docstring: "Mọi bộ ở `OCR_CORPUS_DIR` (kể cả bộ trùng tên trong repo — tiêu chí K-30c tính trên cả bộ kiểm); vắng biến → rỗng." và thêm một câu ở `_EXTERNAL_ONLY` vì sao loại trùng (tránh chạy hai lần cùng bộ trong ca lỗi im lặng). |
| 4 | P3 | R-33 / K25 (OPS) | Mục "Trạng thái cổng" chỉ có một câu mẫu "Phạm vi kiểm: fast + CI — CI của PR.": không đường dẫn lượt CI, không bảng trạng thái từ mã thoát thật (E.10), và khẳng định "fast" không kèm log nào để kiểm (chủ dự án đang cấm chạy cổng trên máy, nên nhiều khả năng `--fast` không chạy). | `changes/FIX-NO459.md:24-26` | Ghi đúng: "Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47538932126 (đạt, SHA 66abc834); `verify --fast` không chạy tại chỗ (lệnh chủ dự án)", hoặc dán mã thoát `--fast` nếu đã chạy thật. |
| 5 | Nit | PERF / R-07 | Ở chế độ ngoài repo, `_solved` được cache theo `Path` nên 3 bộ trùng tên bị giải hai lần (đường repo cho ca lỗi im lặng, đường `export` cho ca K-30c); `{q.name for q in _SETS}` dựng lại cho mỗi phần tử của genexpr. Không đáng kể (K-30c đo ~0,6 s cho 3 bộ). | `packages/domain/drawing_set/tests/test_ocr_corpus.py:62, 65-66` | Đưa tập tên ra một hằng `_REPO_NAMES`; tuỳ chọn ghép `_EXTERNAL` dùng đường repo cho bộ trùng tên (đã chứng minh trùng từng byte). |
| 6 | Nit | R-36 (CLAUDE.md "Git: commit") | CLAUDE.md ghi "FIX thêm `Fix: FIX-<nnn>`"; commit chỉ có `Prompt: FIX-NO459`. Cùng khuôn với `FIX-NO811`, `FIX-NO873` đã đẩy, và job `commits` đạt — mã prompt vẫn tra được, nên chỉ là lệch câu chữ quy ước. | commit `66abc834` (khối trailer) | Khi squash-merge, người điều phối có thể thêm `Fix: FIX-NO459`; hoặc chốt quy ước "FIX-NO<nnn> dùng `Prompt:`" trong CLAUDE.md cho khỏi lệch. |

Đã soát, không có finding: SEC (không dữ liệu OCR bên thứ ba vào repo — đúng quyết định chủ dự án; biến môi trường chỉ đọc
trong test, không đường dẫn từ người dùng, không bí mật; đường `F:/runs/...` đã có sẵn trong repo từ K-30c), CON (cache
`@cache` trên hàm thuần trong một tiến trình test; xdist không chia sẻ trạng thái), LOG (biến rỗng coi như vắng; đường không
tồn tại hay không có `.json` → fail-closed lúc thu thập; ID ca giữ nguyên; `DM-852` có 0 đáp án số tầng không làm chia cho 0
vì phép kiểm là `right >= 0,9 * total`), PERF (dữ liệu ngoài repo ~0,4 MB, đọc một lần), RES/DB/API (không gọi ra ngoài, không
migration, không đổi openapi), OBS (không log).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 5 | 0,75 |
| PERF | 10 % | 5 (Nit #5) | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 3 (P2 #1; P3 #2) | 0,21 |
| OBS, OPS | 5 % | 4 (P3 #4) | 0,20 |
| MNT | 3 % | 4 (P3 #3; Nit #6) | 0,12 |

Tổng: 4,78 / 5

## PHÁN QUYẾT: APPROVE

Không có P0/P1; điểm 4,78 ≥ 4,0. CI đầy đủ xanh trên đúng SHA đầu nhánh 66abc834 (mọi job, độ phủ `packages/domain`
99,66 % / 98,63 %, tổng 99,38 % / 97,54 %, `case_gate` 0 cảnh báo), commit đúng mẫu, không chạm file cấm, không thêm thư
viện, không commit dữ liệu OCR. Việc đóng NO-459 đứng được vì gốc của nợ là một quyết định của chủ dự án, nay đã có.
**Điều kiện trước khi merge (R-38):** P2 #1 phải được xử lý bằng một trong hai cách — (a) chạy chế độ `OCR_CORPUS_DIR` một lần
và ghi kết quả thật (SHA, số ca, `(right, total)`, mã thoát) vào `changes/FIX-NO459.md`, hoặc (b) ghi dòng `NO-<nnn>` mức P2,
trạng thái Mở, chủ HS. Ba P3 (#2 test cho `_external_sets`, #3 docstring sai, #4 mục trạng thái cổng) nên sửa cùng lần đó;
nếu để sau thì mỗi cái một dòng nợ. Đổi nội dung mã sau phán quyết này → rà lại delta. Việc merge (squash) do phiên gọi thực
hiện, sau khi CI của SHA mới (nếu có) xanh.
