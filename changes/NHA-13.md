# NHA-13 — mã hình, nét mái từ PDF vector, liên kết ký hiệu cắt

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §2.A mục 3, §2.C Câu 1 (dòng "Nét ridge/hip/valley … không trích ở đợt đầu"),
Câu 8, §2.D "Cắt khỏi đợt đầu", §5 dòng NHA-13. Nhánh `feature/nha-13-vector-roof-lines` xếp chồng trên
`feature/nha-14-pdf-text-layer` (PR 133, đã gộp vào `main` 2026-11-29, `7e268918`; PR này đổi đích sang `main`). Không
thêm thư viện.

## Kế hoạch (viết trước mã)

Phạm vi theo dữ liệu đang có:

1. **Tách mã hình — làm, đo được.** Hàm thuần `view_code(tên)` → `A-A`, `1-1`, `TRỤC 1-5` (chữ VNI/TCVN3 qua
   `fold` sẵn có). Ghi vào `machine.viewCode` của hình (JSONB nội bộ, không lên dây). Đo trên 68 tên mặt cắt/mặt
   đứng của phần **dev** (`title_raw` trong `truth/`); nhãn mã do worker gắn tay từ chính chuỗi tên — nhãn nháp,
   không chạm phần test.
2. **Nét ridge/hip/valley — làm như tín hiệu nội bộ, chưa đo.** Hàm thuần trên đoạn thẳng của
   `pdf_page_vectors`: đường chéo dài nối góc vuông của mép mái → hip (góc lồi) / valley (góc lõm); đoạn thẳng trục
   nối hai đầu trong → ridge; ≥ 2 hip → gợi ý `hip`. Ghi `machine.roofLines` (số đường, gợi ý, toạ độ bằng chứng)
   cho hình loại `roof` trên trang PDF ở chặng publish. **Chưa đo / cần duyệt:** đáp án mái 30 bộ không có
   gable/hip/shed hay hình học, và dữ liệu đo là ảnh PNG, không có bộ hồ sơ PDF vector nào (NO-640).
3. **Liên kết ký hiệu cắt — không làm ở lát này.** Không có nhãn liên kết; chữ `A` của ký hiệu cắt trùng chữ của
   bóng trục `A` trên cùng mặt bằng nên dò bằng chữ sẽ nhận nhầm; dò bằng hình học cần nét cắt + mũi tên chưa có
   dữ liệu. Ghi nợ.

**Xong khi:** test (viết trước mã) phủ mọi nhánh của hai hàm mới và phần nối; `view_code` báo k/n kèm Wilson 95 %
trên dev; publish ghi `viewCode`/`roofLines`, trích nét hỏng không làm hỏng publish; luồng 1 bản vẽ = 1 tầng, mái
người vẽ và cổng bench không đổi (`git diff` rỗng ở `apps/worker/pipeline_orchestrate`, `roof_build.py`,
`drawing_sets/assembly.py`); cổng nhanh đạt hoặc ghi "chưa chạy" + CI của PR xanh.

**Không làm:** đổi dây/OpenAPI/migration (FE cần mã hình → NO); sửa `roof_build.py`, phần mái của `assembly.py`,
tệp căn chồng (NHA-12) — móc gợi ý mái vào ráp là NO; nhận dạng gable (đỉnh mái trùng nét lợp/lưới trục khi không có
nhãn); nhà xoay lệch trục trang; chỉnh luật trên phần test.

## Thay đổi

- `packages/domain/drawing_set/view_code.py` (mới, thuần): `view_code(tên)` → `"A-A"`/`"1-1"` (cặp trùng, một chữ cái
  hay một-hai chữ số) hoặc `"TRỤC a-b"` (có `TRỤC`/`GRID`/`AXIS` ngay trước, giữ thứ tự hai đầu); không có → `None`.
  Tên qua `fold` sẵn có (VNI/TCVN3), gạch dài về `-`; cặp dính `- / . :` hay chữ khác bị bỏ (ngày, `KT-01`, `1/50`).
- `packages/domain/drawing_set/set_analysis.py`: `_guess` ghi `machine["viewCode"]` khi tên hình máy chọn có mã (3
  dòng). Không đổi loại, tầng, câu hỏi; `machine` là JSONB nội bộ, `set_read` không đưa khoá này lên dây.
- `packages/vision/roofs/lines.py` (mới): `roof_lines(segments, box)` → `RoofLines` (hip, valley, ridge, `hint`) theo
  luật ở docstring module (khung suy biến → `None`); `view_roof_lines(vectors, crop)` ra `machine.roofLines` có
  `status` (xem mục review bên dưới). `pdf_page_vectors` nhận thêm `with_text` (mặc định `True`, hành vi cũ).
  Không sửa `packages/vision/roofs/__init__.py`, `rects.py` (vùng NHA-12 có thể chạm).
- `apps/api/drawing_sets/analysis.py`: `with_roof_lines` thêm `machine["roofLines"]` (`hint`, số hip/valley/ridge, ≤ 64
  đường bằng chứng theo tỉ lệ khung hình) cho hình máy xếp `roof` trên trang của tệp PDF, giữ một tệp gốc trong bộ nhớ
  mỗi lúc; tệp gốc vắng, trích hỏng (`VisionError`, `ValueError`, `PdfiumError`) → log, hình vẫn ghi như cũ.
  `publish_set` nhận thêm `pdf_keys`; `ORIGINAL_MAX_BYTES` chuyển từ `jobs.py` sang đây (jobs nhập lại, cùng trị số).
- `apps/api/drawing_sets/jobs.py`: `publish` truyền `pdf_keys` (mã tệp PDF → khoá gốc).
- Test (viết trước mã): `test_view_code.py` (28 ca: cắt, trục, VNI, TCVN3, gạch dài; tên không mã, ngày, tỉ lệ, số
  tờ), `test_set_analysis.py` (+1: `viewCode` vào `machine` chỉ khi có mã), `roofs/tests/test_lines.py` (17 ca: mái
  bốn mái, chữ L có khe mái, nét trùng, mái hai mái, gạch chéo sàn mái, ô trống chéo X, gạch kích thước, đường dẫn ra
  ngoài góc, ngã tư, ngoài khung, nhà xoay, rỗng/khung suy biến, dung sai gộp góc, JSON và trần, PDF thật theo khung,
  trang quét), `test_set_jobs.py` (+3: `roofLines` trên PDF vector cả hai trang và không có trên PNG; trích hỏng ×3 và
  trang quét → không có khoá; tệp gốc vắng).
- Không chạm: `apps/worker/pipeline_orchestrate` (luồng 1 bản vẽ = 1 tầng), `packages/domain/spatial/roof_build.py`,
  `apps/api/drawing_sets/assembly.py`, tệp căn chồng, mái người vẽ, hợp đồng, OpenAPI, migration, `tools/bench`.

## Đo

**Mã hình** — script ngoài repo `F:/runs/dwglab/muc3-nha00/nha-13-viewcode.py` (kết quả `nha-13-viewcode.txt|json`),
trên `title_raw` của `truth/` (tên lấy từ DXF, **không** phải tên OCR mà đường sản phẩm chọn), mọi hình mặt cắt và mặt
đứng. Nhãn mã do worker gắn tay từ chính chuỗi tên — nhãn nháp, chưa người duyệt.

| Phần | Tên | Recall đúng chuỗi | Precision | Nhận nhầm trên tên không mã |
|---|---|---|---|---|
| dev (đã lộ: regex viết sau khi đọc các tên này) | 68 | 44/44 [92–100 %] | 44/44 [92–100 %] | 0/24 [0–14 %] |
| test (nhãn viết trước khi chạy) | 113 | 53/56 [85–98 %] | 53/53 [93–100 %] | 0/57 [0–6 %] |

Khoảng Wilson 95 %. Ba ca trượt ở test đều là dạng chưa có trong mẫu: `trôc a_c` (gạch dưới) và hai lần `trôc 1*-4`
(trục phụ có dấu sao). Không sửa parser theo test (NO-674). Chưa đo trên tên OCR của đường sản phẩm (NO-676).
Hai giới hạn của dòng test (review /merge-review 2026-11-29): (1) luật chặn `TL`/`NGÀY` thêm **sau** lượt đo test đầu
(sửa theo review code, không theo tập test); đo lại sau sửa trùng từng dòng; (2) không tên âm nào của tập test có cặp
`X-Y` — âm khó chỉ có `TL: 1/75`, `TL 1:50`, `TL1/100` — nên 0/57 gần như không thử luật chặn cặp.

**Nét ridge/hip/valley — chưa đo / cần duyệt.** Không có đáp án: `roof_review.json` (30 bộ) chỉ có loại thô
bằng/dốc/hỗn hợp, không có gable/hip/shed hay hình học đường mái; và dữ liệu đo là ảnh PNG, không bộ hồ sơ nào là PDF
vector (3 PDF `newdata/permit_samples` không có đáp án và không mở được trên máy: Docker tắt, máy không có pypdfium2).
Kết quả chỉ được giữ làm tín hiệu nội bộ `machine.roofLines`, không ai đọc (NO-671, NO-672). Không có số nào ở mục này.

**Liên kết ký hiệu cắt** — không làm (NO-673).

## Phạm vi kiểm

- Docker Desktop tắt (`docker version` lúc 2026-11-29: không nối được `dockerDesktopLinuxEngine`); theo lệnh không khởi
  động lại. Cổng nhanh `bash tools/verify/run.sh verify --fast`: **chưa chạy** (cả 5 bước). Cổng đầy đủ: CI của PR.
- Kiểm phụ trên máy (không phải cổng, không thay cổng): `ruff format --check` + `ruff check` 0.16.8 của máy trên các tệp
  đổi: đạt. Pytest bằng Python 3.13 của máy, không conftest: `test_view_code.py` + `test_set_analysis.py` 53 đạt;
  `test_lines.py` 15/17 đạt với module PDF giả lập (máy không có shapely/pypdfium2) — hai ca PDF thật, `test_set_jobs.py`
  (Postgres) và mypy chỉ chạy được trên CI.
- CI chạy bằng `workflow_dispatch` (workflow `CI` chỉ tự chạy cho PR vào `main`, PR này xếp chồng trên PR 133):
  - lượt 1 (`ac608347`, run 46193736464): `typecheck` hỏng (5 lỗi mypy: danh sách bộ số nguyên trong `test_lines.py`,
    `FakeClock()` thiếu đối số trong `test_set_jobs.py`), `integration-shards (3)` hỏng (6 test mới của
    `test_set_jobs.py`, cùng lỗi `FakeClock()`); `lint`, `unit` (gồm `test_lines.py` cả hai ca PDF thật,
    `test_view_code.py`), `ml`, `perf`, các shard tích hợp khác đạt; `contract`, `coverage` bị bỏ qua vì job trước hỏng.
    Sửa: chú thích `list[Seg]`, test dùng fixture `fake_clock`.
  - lượt 2 (`a3a563f3`, run 46194249407): **đạt** mọi job.

## Sửa theo review PR 135 (vòng 1, không có CRITICAL/HIGH)

1. Cô lập lỗi: `_guarded` (thay `_roof_lines`) bắt thêm `RuntimeError`, `OSError`, `ctypes.ArgumentError`,
   `ArithmeticError` (ngoài `VisionError`, `ValueError`, `PdfiumError`); không `Exception` trần, không `MemoryError`;
   log giữ `exc_info`. Test PDF thật: tệp cụt (20 byte đầu) và trang DB khai vượt số trang thật → `error`, không giả
   lập; thêm test từng loại lỗi qua `view_roof_lines`.
2. Không mở lại PDF cho mỗi hình: `_RoofReader` giữ một tệp gốc và một trang vector (khoá `(file_id, page_index)`,
   nhớ cả lỗi); đường này gọi `pdf_page_vectors(..., with_text=False)`. Test: hai hình mái cùng trang 0 + một hình
   trang 1 → đúng hai lời gọi `[(0, False), (1, False)]`.
3. Vắng khác rỗng: mọi hình mái có `roofLines.status`: `ok` (đã đọc, kể cả 0 đường), `scan`, `degenerate` (khung
   suy biến — `roof_lines` trả `None`, không còn "0 hip"), `error`, `missing` (tệp gốc vắng hay quá trần), `notPdf`.
4. Cắt bằng chứng ở 64 đường: lấy xen kẽ hip, valley, ridge (`itertools.zip_longest`) nên loại nào cũng còn.
5. Test thêm: `/Rotate 90` và `/CropBox` lệch gốc (số hip + toạ độ tương đối của hip đầu), khung chạm mép phải
   (x + rộng = 1,0), `ORIGINAL_MAX_BYTES` quá trần → `missing`, lỗi kho 503 ở `_original` lan ra (ghim), `with_text=False`
   giữ nguyên nét; `view_code` từ chối `TL 1-1`, `TỈ LỆ: 1-1`, `NGÀY 11-11`, `DATE 11-11`, `A-B`, `A–B` (gạch dài),
   `MẶT ĐỨNG TRỤC` không cặp. Luật mới của `view_code`: cặp đứng ngay sau từ tỉ lệ/ngày (`TL`, `TỈ LỆ`, `SCALE`,
   `NGÀY`, `DATE`) không phải mã. Chạy lại phép đo mã hình sau sửa: dev và test **trùng từng dòng** kết quả cũ
   (`nha-13-viewcode-r1.txt`).

Cổng sau khi gộp `main` (2026-11-29, `224bc284`): `verify --fast` thoát 0 (bước 1–5 và 8 đạt); CI lượt 4 trên
`e4bce5fe` (run 46195348643) xanh. Cổng vòng trước: Docker tắt → `verify --fast` **chưa chạy**; kiểm phụ trên máy: ruff format +
check đạt, pytest Python 3.13 của máy `test_view_code` + `test_set_analysis` 60 đạt, `test_lines` 15 ca không PDF đạt
(5 ca PDF và `test_set_jobs` chỉ chạy trên CI). CI: lượt 3 (`8bd49b54`, run 46195053284) `typecheck` hỏng (6 lỗi mypy chỉ ở test: `RoofLines | None` chưa thu hẹp,
`empty` thiếu chú thích, `analysis.pdf_page_vectors` không xuất tường minh); sửa ở commit sau, CI chạy lại.

## Nợ và việc chưa làm

- NO-670 — `viewCode` và `roofLines` chỉ nằm trong `drawing_set_views.machine` (JSONB nội bộ); FE chưa thấy mã hình.
  Cần trường dây tuỳ chọn ở đọc bộ hồ sơ (`set_read`, OpenAPI, AppFront). Nguyên nhân gốc: lát cấm đổi dây. Chủ: người
  điều phối (hợp đồng) + `apps/api/drawing_sets`. P3. Mở.
- NO-671 — Nét ridge/hip/valley chưa đo: không có bộ hồ sơ PDF vector nào có nhãn dạng mái/đường mái; mái hai mái, nhà
  xoay lệch trục và valley không gặp hip không cho tín hiệu. Cần bộ PDF CAD thật + nhãn gable/hip/shed (thiết kế §6 câu
  2, gộp NO-636, NO-640). Chủ: chủ dự án (dữ liệu, nhãn) + NHA-13. P2. Mở.
- NO-672 — `roofLines.hint` chưa vào ráp mái (`assembly.py`/`roof_build.py` của NHA-12): mái máy dựng không dùng
  được bằng chứng hip. Móc vào chỉ sau khi NO-671 có số. Chủ: NHA-12 (`drawing_sets/assembly.py`). P3. Mở.
- NO-673 — Liên kết ký hiệu cắt trên mặt bằng ↔ hình mặt cắt chưa làm: không có nhãn liên kết; chữ `A` của ký hiệu
  cắt trùng chữ bóng trục trên cùng mặt bằng; dò hình học cần nét cắt + mũi tên. Mã hình (`viewCode`) đã có làm đầu
  nối. Chủ: NHA-13 (lát sau). P3. Mở.
- NO-674 — `view_code` bỏ sót trục viết `a_c` (gạch dưới) và trục phụ `1*` (3/56 ở test). Không sửa vì tìm thấy trên
  phần test; sửa cần mẫu ngoài test (bộ `DN3-`). Chủ: `packages/domain/drawing_set/view_code.py` (NHA-13). P3. Mở.
- NO-675 — `roofLines` chỉ tính lúc publish cho hình **máy** xếp `roof`; người duyệt đổi loại sang mái thì hình không có
  `roofLines`. Chủ: `apps/api/drawing_sets` (`set_review`). P3. **Đã sửa** ở NHA-26 (N59 đọc nét mái cho hình mới
  thành mái; khung sửa sau: NO-750; `changes/NHA-26.md`).
- NO-676 — Mã hình mới đo trên tên DXF của `truth/`, chưa trên tên OCR mà đường sản phẩm chọn (cần chạy
  `tools/bench/muc3/predict.py` trên đệm đọc, cần Docker). Chủ: lát thước. P3. Mở.
