# Review merge fix/no-855-legacy-collisions → main

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#196 ·
  Commit đầu nhánh: 36923b062df4 (`gh pr view 196 --json headRefOid` = `git ls-remote origin` = `origin/fix/no-855-legacy-collisions`).
  Merge-base = `origin/main` a596bdc8ead5, tức nhánh không lệch `main`.
- Phạm vi review: `git diff origin/main...origin/fix/no-855-legacy-collisions`, 1 commit, 9 tệp, +616/−17. Mã sản phẩm:
  `legacy_text.py` +27, `pdf_text.py` +22/−7 (đổi `_legacy_word`, `_bad_line`), bảng sinh `legacy_collisions.py` 127 dòng
  (112 âm tiết), công cụ `tools/legacy_collisions.py` 204 dòng. Logic thật dưới 400 dòng nên không có `MNT-05`.
- Phạm vi kiểm: CI tại https://github.com/mungvu999-ctrl/AppBack/actions/runs/47544561452 (workflow `CI`, sự kiện
  `pull_request`, `headSha` 36923b06 = đầu nhánh, `conclusion: success`). `gh pr checks 196`: 25/25 đạt, gồm changes, lint,
  typecheck, build, perf, contract, unit + 2 shard (4756 + 3967 passed), integration + 5 shard, ml + 3 shard, coverage,
  Commits (run 47544561448), CodeQL, Bench. **Không chạy** `verify` hay `--fast` trên máy (chủ dự án cấm ở phiên này; R-33b).
- Độ phủ: job `coverage` của lượt trên, cùng SHA, in `coverage_gate: đạt`, `case_gate: đạt` (114 thao tác, 0 cảnh báo).
  Luật của cổng là mỗi gói bị chạm (`packages`, `tools`) và tổng ≥ 90 % dòng **và** ≥ 90 % nhánh. Log không in con số, và
  reviewer không tải artifact `cov-*` nên **không ghi số %** (K25: không chép số của SHA khác).
- Bảng chấm: `docs/RULE.md` đã bị xoá khỏi `main` ở `5e08d45f`, nên dùng `git show 5e08d45f^:docs/RULE.md` cho §3 và §5,
  cộng `docs/RULE-CODE.md`.
- Thử nghiệm của reviewer: `git archive` `packages/domain/drawing_set` của nhánh ra scratchpad, nạp thẳng `legacy_text.py` và
  `legacy_collisions.py` bằng `importlib`, chép đúng `_WORD`, `_DIAMETER`, `_words`, `_legacy_word` và chặn chữ chỉ Unicode của
  `pdf_text._bad_line`, rồi chạy trên nhãn Unicode tự soạn (kết quả ở finding #1). Không chạy bộ test, không đụng worktree nào.

## Phạm vi và điều kiện dừng sớm

Không vướng điều kiện dừng sớm nào:
- Nhánh đã đẩy, `origin` khớp đầu PR. Reviewer không checkout.
- Có `changes/FIX-NO855.md`.
- Dòng đầu commit `fix(pdf_text): drop pages with TCVN3/VNI collision words (NO-855)` đúng mẫu, dài 65 ký tự.
- Không chạm `docs/charter/*`, `openapi.json`, `APPFRONT_SHA`, `uv.lock`, `pyproject.toml`.
- Không thêm `pragma`, `noqa`, `type: ignore`, `skip` hay `xfail` mới (đã grep các dòng `+` của diff).

Về dòng `Prompt: FIX-NO855`: dòng có trong thân commit, nhưng git **không đọc được nó là trailer**, xem finding #2. Phiên
này xếp lỗi đó P2, không REJECT, vì ba lý do:
- câu chữ trailer có mặt, chỉ sai định dạng khối;
- `main` gộp bằng squash, thông điệp squash soạn lúc merge;
- tiền lệ `2026-12-05-fix-qa2-upload-r2.md` #5 xếp lỗi trailer trong commit nhánh ở P3.

Phiên này nâng lên P2 vì thân PR #196, tức thông điệp squash mặc định, cũng **không** có `Prompt:`.

Sở hữu: NO-855 ghi chủ `pdf_text.py`. Phiên điều phối giao kèm phần `legacy_text` (domain) và công cụ sinh bảng. Ranh giới
import (domain ← vision, tools → domain) do `lint-imports` trong job `lint` kiểm, kết quả đạt.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 | LOG-02 / LOG-06 | **Chữ Unicode phổ biến làm trang mất lớp chữ, mà số đo chưa thấy được ở mức trang.**<br><br>**Bảng có từ rất thường gặp.** Bảng chứa nhiều âm tiết rất thường trong chữ Unicode viết dấu kiểu cũ hay không có chữ chỉ Unicode viết được: `hoà`, `hoá`, `hoàn`, `hoàng`, `hoài`, `thêm`, `thoát`, `mét`, `lâm`, `vì`, `dùng`, `cá`, `bó`, `thù`, `dông`.<br><br>**Probe của reviewer** (luật của nhánh, nạp thẳng `legacy_text.py` và `legacy_collisions.py` của nhánh): `_bad_line` = True cho các dòng Unicode thật sau:<br>• địa danh trong khung tên: `Thanh Hoá`, `THANH HOÁ`, `Khánh Hoà`, `Hoà Bình`, `HOÀ BÌNH`, `Hoàng Mai`, `HOÀNG MAI`, `Tân Hoà`, `Lâm Viên`, `Tô Hoài`;<br>• nhãn: `HOÀN CÔNG`, `Thêm`, `THÊM`, `THOÁT`, `Mét vuông`.<br>Các dòng này không có `ư đ ơ ă ĩ ũ` hay chữ U+1EA0+ nên chặn ở `:194` không cứu. Chỉ một dòng hỏng là `_usable` trả False (`:203`) và **cả trang** về OCR.<br><br>**Số đo không trả lời được câu hỏi mức trang.**<br>• Con số "0/5 493 chuỗi Unicode bỏ oan" tính theo chuỗi. Trang thật có hàng trăm chuỗi, nên câu cần trả lời là tỉ lệ trang hay tệp Unicode bị đẩy về OCR, và con số này chưa đo.<br>• Nhãn của bộ đếm có tính vòng. `count` gán nhãn bằng `decode_legacy(text, prefer=<phiếu tệp>)`. Với chuỗi bằng chứng yếu không có `_UNI_VN`, `_prefer_decoding` giải mã khi mọi từ đổi đều là âm tiết. Vậy một `Thanh Hoá` Unicode nằm trong tệp đa số VNI được đếm là "cần giải mã" (= Thanh Hố), đúng nhóm chuỗi đang bàn.<br>• Mẫu Unicode chỉ có 19 071 từ. Kết quả "0 lần `hoà` Unicode so với 126 lần mã cũ" khớp với độ lệch này.<br><br>**Tác động.** Hướng lỗi an toàn: không có chữ sai, chỉ rơi về OCR. Nhưng trang PDF Unicode hiện đại mất lớp chữ (dấu tiếng Việt, feet-inch) với tần suất chưa biết. Đánh đổi đã được nhận ở mức "ca mơ hồ", nhưng tỉ lệ sai báo cáo không phải tỉ lệ ảnh hưởng tới người dùng. | `packages/vision/preprocess/pdf_text.py:169, 194, 203`; `packages/domain/drawing_set/legacy_collisions.py:46-50, 95-96, 65, 59, 119, 40`; `tools/legacy_collisions.py:109-132`; `packages/domain/drawing_set/legacy_text.py:338-346` | (a) Gán nhãn độc lập với bộ giải mã: lấy tên phông của bảng `STYLE` hay mã `\f…;` của MTEXT (`.VnTime`, `VNI-*` so với phông Unicode), rồi đo lại bảng.<br>(b) Báo thêm tỉ lệ **tệp hay trang** đa số Unicode bị bỏ, trên tệp giữ riêng.<br>(c) Nếu tỉ lệ đó đáng kể, nâng chặn lên mức trang (trang đã có dòng chữ chỉ Unicode viết được và không có phông 8-bit thì không tra bảng), hoặc đòi ≥ 2 từ trong bảng trên trang.<br>(d) Ghi `NO-<kế tiếp>` (mã lấy theo lệnh của R-34, hiện số lớn nhất trên `main` là NO-886) vào `changes/FIX-NO855.md` trước khi merge, đủ trường R-34: chủ `pdf_text.py`, mức P2, trạng thái `mở`. Có thể ghi "chặn bởi NO-640" cho phần đo trên PDF thật, còn (a) và (b) làm được ngay trên DXF. |
| 2 | P2 | R-36b | **Trailer `Prompt:` không đọc được.**<br>• Thân commit có dòng trống giữa `Prompt: FIX-NO855` và `Co-Authored-By: …`, nên khối trailer cuối chỉ còn `Co-Authored-By`. `git log -1 --format='%(trailers:key=Prompt,valueonly)' 36923b06` in ra chuỗi rỗng.<br>• Job `Commits` đạt chỉ vì tên nhánh `fix/no-855-…` không khớp `_PROMPT_CODE_RE` `^[a-z][0-9]+-[0-9]+` (`tools/ci/commits.py:24, 144`), nên phần kiểm trailer bị bỏ qua.<br>• Thân PR #196, thông điệp squash mặc định, cũng không có `Prompt:`.<br><br>Squash như hiện tại thì commit trên `main` mất đường tra chủ sở hữu. | commit 36923b06 (thân); PR #196 (body) | Sửa thân commit cho khối trailer liền nhau (`Prompt: FIX-NO855` ngay trên `Co-Authored-By`, không dòng trống giữa), force-push rồi chờ CI xanh lại. Hoặc người điều phối bảo đảm thông điệp squash kết thúc bằng đúng khối đó. Kiểm lại bằng lệnh R-36b. |
| 3 | P3 | LOG-06 / R-05 | **Số đo tự mâu thuẫn và không tái hiện được bằng mã đã commit.**<br>• Docstring `_bad_line` ghi chặn chữ chỉ Unicode "giảm báo nhầm 27 → 6 / 5493 chuỗi". `changes/FIX-NO855.md` và thân PR lại ghi kết quả là "0/5 493".<br>• `errors()` của công cụ chỉ đếm theo lần gặp từ, không mô phỏng chặn chữ chỉ Unicode và cũng không đo mức chuỗi hay dòng. Vì vậy các số 655/728, 0/5 493, 27 → 6 và phần quét K ∈ {1…16} không chạy lại được bằng `python -m tools.legacy_collisions --eval`. | `packages/vision/preprocess/pdf_text.py:185-186`; `changes/FIX-NO855.md` (bảng "Số đo"); `tools/legacy_collisions.py:148-152, 194-199` | Ghi rõ số nào đo trong mẫu, số nào đo kiểu bỏ-một-bộ. Thêm vào `--eval` phép đo mức chuỗi có chặn chữ chỉ Unicode, và mức tệp theo #1b, để lần sinh lại bảng tự in đúng các số được trích. |
| 4 | P3 | R-07 | Regex `_WORD` của công cụ chép lại nguyên văn `pdf_text._WORD` (docstring tự nhận "Cùng cách cắt từ"). Đổi cách cắt từ ở `pdf_text` thì bảng sinh lại sẽ lệch âm thầm với luật đang chạy. | `tools/legacy_collisions.py:45-46`; `packages/vision/preprocess/pdf_text.py:77` | Đưa regex cắt từ (chữ cái + mã TCVN3) thành tên công khai trong `legacy_text`, rồi cho cả `pdf_text` và công cụ nhập nó. |
| 5 | P3 | MNT-02 | Công cụ nhập bốn tên riêng `_CODAS`, `_ONSETS`, `_OPEN_TONE`, `_TONES` của `legacy_text` và tự dựng lại không gian âm tiết từ chi tiết bên trong `is_syllable`. Luật chính tả thuộc domain nhưng phần liệt kê lại nằm ở `tools/`, nên đổi cấu trúc bảng riêng là vỡ công cụ. | `tools/legacy_collisions.py:28-33, 52-64` | Chuyển `syllables()` vào `legacy_text` thành hàm công khai (domain giữ luật). Công cụ chỉ gọi hàm đó. |
| 6 | Nit | R-02 | Docstring cũ sau khi đổi hành vi:<br>• Docstring test `unicode_vowel_pairs_are_kept` vẫn hứa giữ "`oà` kiểu dấu cũ", nhưng fixture đã đổi `Hoà` → `Hòa`, và `Hoà` giờ làm bỏ trang.<br>• Docstring `_VNI_MARKS` vẫn nói `Soá`, `Toái` "còn lọt" (`Soá` nay bị bắt).<br>• Docstring module không kể lý do "từ va chạm trong bảng tần suất". | `packages/vision/preprocess/tests/test_pdf_text.py:196-214`; `packages/vision/preprocess/pdf_text.py:8-13, 74-76` | Sửa câu chữ cho khớp hành vi mới. |

Đã soát, không có finding:
- **SEC:** không biên HTTP. Công cụ chỉ đọc tệp DXF cục bộ do người chạy chỉ định. Bảng sinh là hằng `frozenset` thuần, không `exec` hay `pickle` dữ liệu ngoài. Không có dữ liệu DXF của bên thứ ba vào repo, docstring bảng chỉ có nhãn thư mục.
- **CON:** hằng bất biến cấp module, không trạng thái dùng chung mới.
- **PERF:**
  - Thêm một lần tra `set` cho mỗi từ. `collides` chỉ chạy khi trúng bảng.
  - `has_unicode_vietnamese` dùng lại `_UNI_VN` sẵn có (R-06), O(n) mỗi dòng.
  - Công cụ `read_bytes` cả tệp DXF, chấp nhận được vì đây là công cụ ngoại tuyến chạy tay.
- **RES, DB, API:** không gọi ra ngoài, không migration, không đổi openapi.
- **LOG khác:**
  - `collides` loại chữ ASCII và chữ giải ra chính nó (`DÙNG`); probe xác nhận `MÉT`, `LÂM`, `CÁ`, `DÙNG` viết hoa vẫn giữ.
  - `same_word` gộp `y` thành `i` trên toàn chữ, nhưng chỉ so một chữ với bản giải mã của chính nó, nên phần ASCII trùng nhau và không gây gộp sai.
  - NFD được chuẩn hoá trước khi chặn (có test).
- **TEST:**
  - Có ca âm cho `collides` (ASCII, `cña`, `Lý`, `QUÝ`, `DÙNG`) và cho chặn chữ chỉ Unicode (cả NFD).
  - Có ca ngoài bảng (`Toái`, `Moãi`, `Mã`) đi qua `pdf_page_texts` với PDFium thật.
  - Công cụ được test trên DXF tổng hợp cho cả hai trang mã, phiếu tệp, luật chọn, `main` đầu cuối.
  - `test_committed_table_holds_only_collisions` giữ bảng không trôi khỏi luật âm tiết hiện tại.
- **MNT:** hàm mới đều có docstring tiếng Việt (R-01, R-04), dưới trần R-08. Sổ nợ: NO-855 chuyển "Đã sửa" ở `changes/NHA-51.md` mà không xoá dòng. NO-856 và NO-857 ghi "Mở — chặn bởi NO-640", đúng quyết định điều phối.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 3 (P2 #1; P3 #3) | 0,45 |
| PERF | 10 % | 5 | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 5 | 0,35 |
| OBS, OPS | 5 % | 3 (P2 #2, truy vết commit) | 0,15 |
| MNT | 3 % | 4 (P3 #4, #5; Nit #6) | 0,12 |

Tổng: 4,57 / 5

## PHÁN QUYẾT: APPROVE

Không có P0 hay P1, tổng 4,57 ≥ 4,0. CI xanh 25/25 trên đúng SHA đầu nhánh 36923b06, trong đó `coverage_gate` đạt. Commit đúng
mẫu dòng đầu, không chạm tệp cấm, không thêm thư viện. Cách làm đúng quyết định của phiên điều phối: không từ điển trong
repo, liệt kê va chạm bằng mã, chỉ commit bảng 112 âm tiết cùng script sinh lại, ca mơ hồ được nhận và có báo số.

Điều kiện trước khi squash vào `main` (R-38: nợ do review chỉ ra phải có dòng trước khi merge; phiên gọi thực hiện):
1. **#2 (P2, R-36b): bắt buộc sửa.** Sửa khối trailer của commit, hoặc bảo đảm thông điệp squash kết thúc bằng
   `Prompt: FIX-NO855` liền trên `Co-Authored-By`. Kiểm bằng `git log -1 --format='%(trailers:key=Prompt,valueonly)'` ra
   `FIX-NO855`. Nếu sửa bằng force-push, CI phải xanh lại trên SHA mới, và delta chỉ được là thông điệp commit (đổi mã thì
   phải review lại).
2. **#1 (P2): ghi `NO-<kế tiếp>`** vào `changes/FIX-NO855.md`, gồm hai việc: đo tỉ lệ trang hay tệp Unicode bị đẩy về OCR
   với nhãn độc lập (tên phông `STYLE` hay MTEXT), và chặn ở mức trang nếu tỉ lệ đáng kể. Ghi đủ chủ, mức P2, trạng thái
   `mở`. Nên sửa ngay #3 (câu "27 → 6" mâu thuẫn với "0/5 493") cùng lượt đó.
3. P3 #4, #5 và Nit #6 không chặn merge, nên đi cùng lát kế tiếp chạm `pdf_text`/`legacy_text`.

Phiên này không sửa mã, không merge, không comment lên PR.
