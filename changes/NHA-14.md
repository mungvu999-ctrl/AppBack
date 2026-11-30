# NHA-14 — đọc lớp chữ PDF vector thay OCR trên đường đọc bộ hồ sơ

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §4 mục 1, §6 câu 8 (mặc định chọn (a)). Nhánh `feature/nha-14-pdf-text-layer`
tách từ `origin/main` (`4b65f15f`). Không thêm thư viện (pypdfium2 đã có).

## Kế hoạch (viết trước mã)

1. `packages/vision/preprocess/pdf_text.py` (mới, thuần): chữ của một trang PDF → `TextPx` theo khung điểm ảnh của
   PNG `render_pdf_page` dựng cho cùng trang; trang không chữ hay chữ rác (glyph không ánh xạ, VNI/TCVN3) → `None`.
2. `apps/api/drawing_sets/jobs.py`: trang PDF có lớp chữ → ghi JSON ở khoá mới; trích hỏng chỉ ghi log, trang vẫn OCR.
3. `apps/ml/drawing_set_read/tasks.py`: có JSON → dùng làm chữ (`read=True`), không OCR; JSON hỏng → OCR, log.
4. Không đổi hợp đồng FE, OpenAPI, migration, payload; không chạm `apps/worker/pipeline_orchestrate`.
5. Test viết trước mã; đo trên 7 PDF thật ở `F:/runs/bench-3d`.

## Thay đổi

- `packages/vision/preprocess/pdf_text.py` (mới): `pdf_page_texts(data, page_index, width_px, height_px)`. Mỗi đối
  tượng chữ của PDF (một lệnh `Tj`/`TJ`) thành một `TextPx`, độ chắc 1,0, chuỗi NFC + `strip` như bộ OCR. Hộp là hộp
  "lỏng" (theo cao phông) của các ký tự không trắng, đổi sang điểm ảnh bằng `_display_transform` sẵn có của
  `pdf_vector.py` (CropBox, `/Rotate`) nhân `khổ ảnh thật / khổ trang` — người gọi đưa khổ PNG thật nên khớp cả khi
  ảnh bị hạ dpi hay `cap_pixels` cắt vài điểm. Trả `None` khi không có ký tự nhìn thấy, hoặc ≥ 1 % ký tự là rác: mã
  điều khiển, U+FFFD, vùng dùng riêng, lỗi ánh xạ Unicode, hay chữ Latin-1/Latin Extended không có trong tiếng Việt
  Unicode (VNI qua WinAnsi ra `Maët baèng`, qua Standard ra `Maºt baŁng`; TCVN3 ra `¸ µ © ®`…). Ký hiệu `° ± ² ³ µ · ×
  ¼ ½ ¾` được phép. Trần: 200 000 ký tự đọc, `MAX_TEXTS` (5 000) dòng; dòng > 64 ký tự (trần `TextPx`) bị bỏ như OCR.
- `packages/storage/keys.py`: `drawing_set_page_text` → `<tệp>texts/{i}.json`; ba khoá theo trang (ảnh, lớp chữ,
  kết quả đọc) dùng chung `_drawing_set_page_object` (luật số trang không âm một chỗ, R-07).
- `apps/api/drawing_sets/jobs.py`: `_render_page` trả `(PNG, text.json | None)`; trang PDF có lớp chữ thì `_write_pages`
  ghi thêm `TextResult` (hợp đồng `text.json` sẵn có của `dimensionReading`) ở khoá mới. `VisionError`/`ValueError` khi
  trích → log `drawing_set_page_text_failed`, trang vẫn ghi ảnh và vẫn vào lượt đọc.
- `apps/ml/drawing_set_read/tasks.py`: `_read_page` đọc `texts/{i}.json` trước; có thì chữ lấy từ đó, `read=True`, bộ
  đọc không được gọi — kể cả trang sau hạn OCR (không tốn gì). Vắng → OCR như cũ (không log: là trường hợp thường của
  trang quét). Hỏng, sai hợp đồng, quá `ARTIFACT_JSON_MAX_BYTES` → log `drawing_set_page_text_corrupt`, OCR.
- `packages/vision/preprocess/tests/synthetic.py`: PDF tổng hợp có thêm phông `/F2` Helvetica mã WinAnsi (như PDF
  xuất từ CAD) để test được `'` U+0027 và chữ VNI; `/F1` giữ nguyên.
- Test (viết trước mã): `test_pdf_text.py` (mới, 17 ca: hộp khớp vết mực trên PNG ở `/Rotate` 0/90/180/270 và khổ
  A4, A3 ngang, A1, 700x500 pt; `i=2%`, `+3.600`, `10'-6"`, chữ dọc, `CÀ PHÊ` ra đúng; trang trống/chỉ nét/chỉ khoảng
  trắng → `None`; VNI qua hai bảng mã, glyph không ánh xạ → `None`; một `©` giữa chữ sạch vẫn qua; dòng dài, chữ ngoài
  trang, chữ chờm mép; trần dòng và ký tự; mã lỗi). `test_set_jobs.py`: JSON chỉ có cho trang PDF có chữ, khớp khổ
  PNG; bộ trích hỏng không làm mất trang. `test_tasks.py` (ml): lớp chữ thay OCR, bộ đọc không bị gọi, cả sau hạn;
  JSON hỏng / sai hợp đồng / quá trần → OCR. `test_keys.py`: bố cục và luật số trang của ba khoá.

**Lệch khỏi thiết kế giao:** (1) hàm nhận khổ ảnh thật thay vì `max_pixels` — khớp chính xác hơn với ảnh đã ghi, không
phải tính lại dpi; (2) dùng hợp đồng `TextResult`/`text_to_json` sẵn có, không thêm model; (3) JSON vắng không ghi log
(chỉ JSON hỏng mới ghi) vì vắng là trường hợp thường của mọi trang quét; (4) `'` chỉ ra U+0027 khi phông dùng WinAnsi;
phông mã Standard ra `’` (U+2019) đúng theo PDF — `feet_inch.py` và `building.py` đã nhận cả hai.

## Phạm vi kiểm

fast (chưa xong) + pytest đích + CI của PR. Đổi `packages/storage/keys.py` (fixture dùng chung nhập nó) làm
`verify --fast` chọn **cả bộ** (12 792 test, ~45 phút, `affected.py`), tức một lượt đầy đủ trên máy:

| Lượt | Bước 1 ruff format | 2 ruff check | 4 lint-imports | 3 mypy | 5 pytest |
|---|---|---|---|---|---|
| fast #1 | đạt | hỏng (5 lỗi lint, đã sửa) | chưa chạy | chưa chạy | chưa chạy |
| fast #2 | đạt | đạt | đạt | chưa chạy (cổng dừng ở bước 5) | hỏng: 10 653 đạt, 3 hỏng, 2 lỗi, 2 worker xdist chết, INTERNALERROR của xdist — lượt này chạy cùng lúc với lượt đo OCR của tôi, nên máy thiếu tài nguyên |
| fast #3 (commit `f8f83452`) | đạt | đạt | đạt | chưa chạy | không xong: 2 worker chết rồi Docker Desktop tắt giữa chừng (`run.sh` thoát 125); không khởi động lại được Docker trong phiên này |

Pytest đích (`run.sh shell`; `apps/api/drawing_sets`, `apps/ml/drawing_set_read`, `packages/vision/preprocess`,
`packages/storage`, `test_upload_flow.py`, `pipeline_orchestrate/tests/test_preprocess.py`, `test_pdf_walls.py`): mọi test
đạt trừ `test_drawing_sets_read_building__C01` (503 do `asyncio.timeout(DEADLINE_S)` khi máy tải nặng; chạy riêng
tệp đó đạt 3/3 lần). Độ phủ dòng/nhánh: `pdf_text.py` 100/100 %, `drawing_set_read/tasks.py` 100/100 %,
`drawing_sets/jobs.py` 96 % (dòng thiếu là hàm task mỏng có sẵn), `storage/keys.py` 97 %. Cổng đầy đủ: CI của PR.

## Sửa theo review PR 133 (vòng 1)

- CI `typecheck` (run 46189474287) đỏ: `tools/bench/muc3/readings.py` gọi `_read_one(_render_page(...))` theo chữ ký
  cũ. Sửa caller (chủ file là lát bench NHA-10a; sửa tối thiểu cho khớp chữ ký mới).
- Lớp chữ rỗng không còn thay chỗ OCR: `pdf_page_texts` trả `None` khi mọi dòng bị bỏ (không bao giờ `()`); task `ml`
  coi `items` rỗng như không có lớp chữ.
- Không cắt cụt im lặng: vượt `_MAX_CHARS` (đếm trước khi đọc) hay `MAX_TEXTS` → log + `None` (OCR).
- Lớp chữ cũ: `_write_pages` xoá `texts/{i}.json` khi trang không còn lớp chữ, nên phân tích lại không bao giờ ghép JSON
  cũ với PNG mới.
- `jobs._text_layer` bắt thêm `pypdfium2.PdfiumError` (ngoài `VisionError`, `ValueError`), log kèm `exc_info` và
  `file_id`. Lỗi pdfium trong khối `_open_page` vốn đã thành `FILE_CORRUPT`; nhánh này chặn phần lọt ra ngoài khối.
- `_is_junk`: nửa cặp thay thế U+D800…U+DFFF là rác. `_item`: chuỗi rỗng → `None` (đúng docstring).
- Chữ ẩn `3 Tr` (lớp OCR của PDF quét) bị bỏ qua `FPDFTextObj_GetTextRenderMode` — hàm công khai của `fpdf_edit.h`
  trong PDFium mà pypdfium2 5.14 sinh binding. **Chưa chạy được trên máy** (Docker tắt), CI xác nhận.
- Test thêm: ngưỡng rác đúng biên (99 sạch + 1 rác → `None`, 199 + 1 → giữ), `/CropBox [100 100 600 800]` so với
  vết mực (một mình và cùng `/Rotate 90`), chữ ẩn, nửa cặp thay thế, mọi dòng bị bỏ → `None`, trần → `None`, lớp
  chữ rỗng → OCR, xoá lớp chữ cũ khi phân tích lại, `PdfiumError` không làm hỏng tác vụ, và một test nối hai chặng
  thật `tests/test_drawing_set_text_layer.py` (`analyze_set` trên PDF vector rồi `read_pages` với bộ đọc luôn ném →
  `read=True`, chữ đúng). Test đặt ở `tests/` vì `.importlinter` cấm `apps.api` và `apps.ml` nhập nhau.
- Cổng vòng này: Docker của máy đang tắt, người điều phối dặn không khởi động lại → mọi bước cổng trên máy **chưa
  chạy**; kiểm bằng CI của PR.

## Đo trên PDF thật (`F:/runs/bench-3d`, 7 tệp, 8 trang)

Chạy trong container verify, ảnh dựng đúng `PAGE_MAX_PIXELS` như tác vụ phân tích. Cột OCR là **RapidOCR mặc định
của wheel trên CPU**, không phải model `dimensionReading` đang kích hoạt trong registry — chỉ để đối chiếu thô.

| Tệp, trang | Khổ ảnh | Ký tự PDF | Lớp chữ | OCR (dòng) | Mẫu |
|---|---|---|---|---|---|
| `vector-apt.pdf` p0 | 3306x2339 | 58 | 6 dòng, 1,1 s | 6 dòng, 4,6 s | lớp chữ `MAT BANG CAN HO - TL 1:50`, `P. KHACH`, `9000`; OCR `MAT BANGCANHO-TL1:50` |
| `brochure-ch11.pdf` p0 | 1334x943 | 0 | `None` → OCR | 24 | OCR `PHONGNGU`, `9.4M2` |
| `ch-03-scan.pdf` p0 | 1280x905 | 0 | `None` → OCR | 53 | |
| `two-page-ch04.pdf` p0, p1 | 2339x1654, 1721x1217 | 0, 0 | `None` → OCR | 1, 54 | |
| `tap-f/f-06`, `f-18`, `f-25` p0 | | 0 | `None` → OCR | 21, 20, 69 | OCR `PNGU01`, `Ghengoaitrdi` |

Đọc: 7/8 trang là PDF bọc ảnh (không ký tự nào) nên đi OCR như trước — không đổi gì. Trang duy nhất có lớp chữ
(`vector-apt`, tệp dựng tay, chữ không dấu) cho 6/6 dòng trùng chuỗi OCR, giữ đúng khoảng trắng mà OCR làm mất. **Chưa
đo trên bộ hồ sơ PDF thật xuất từ CAD** (không có trong `F:/runs`; bench bộ hồ sơ là ảnh PNG) — NO-640. Đường một tầng
cũ không đổi: `git diff origin/main -- apps/worker/pipeline_orchestrate` rỗng.

## Giới hạn

- PDF in từng ký tự thành một đối tượng riêng (vài máy in PDF làm vậy) cho mỗi ký tự một dòng; chưa ghép đối tượng
  liền nhau. Gặp thì trang vẫn đúng chữ nhưng vỡ dòng — đường nâng cấp: ghép theo khoảng cách cùng đường cơ sở.
- Phông SHX của AutoCAD xuất thành nét, không có lớp chữ → OCR như cũ.
- Ngưỡng rác 1 % chưa hiệu chỉnh trên tệp thật; trang ghi `Ø` đường kính dày đặc sẽ quay về OCR (an toàn, không sai).

## Nợ và việc chưa làm

- NO-640 — Chưa đo lớp chữ PDF trên bộ hồ sơ PDF thật xuất từ CAD (chỉ 1 trang có lớp chữ trong `F:/runs/bench-3d`,
  là tệp dựng tay không dấu); ngưỡng rác và cách tách dòng chưa hiệu chỉnh. Nguyên nhân gốc: chưa có bộ PDF vector có
  đáp án. Chủ: người điều phối (dữ liệu đo). Mức P2. Mở.
- NO-641 — Ngưỡng rác 1 % tính trên cả trang: vài nhãn VNI (`PHOØNG NGUÛ`) giữa hàng trăm chữ số kích thước bị pha
  loãng dưới 1 %, trang được nhận và các nhãn rác thay chỗ OCR. Nguyên nhân gốc: phán xét theo trang, không theo dòng
  (đường sửa: bỏ dòng có ký tự rác, hay bỏ trang khi một dòng chữ có dấu là rác). Chủ: `packages/vision/preprocess/
  pdf_text.py` (NHA-14). Mức P2. **Đã sửa** ở NHA-21 (dòng có rác dính chữ cái bỏ cả trang, `changes/NHA-21.md`).
- NO-642 — PDF CAD có kích thước xuất thành đường cong (chữ SHX/outline) mà khung tên là chữ thật: lớp chữ được nhận
  dù chỉ phủ khung tên, trang mất OCR cho phần kích thước. Nguyên nhân gốc: chưa đo độ phủ của lớp chữ so với mực trên
  trang. Chủ: `pdf_text.py` + `apps/ml/drawing_set_read` (NHA-14). Mức P2. Mở (review PR 133).
- NO-643 — `µ` đang được phép như ký hiệu bản vẽ nhưng cũng là chữ `à` của TCVN3; trang TCVN3 chỉ dùng `µ` (hiếm)
  lọt qua bộ dò. Nguyên nhân gốc: danh sách ký hiệu cho phép chọn tay, chưa đối chiếu bảng TCVN3. Chủ: `pdf_text.py`
  (NHA-14). Mức P3. **Đã sửa** ở NHA-21 (`µ` bỏ khỏi `_SYMBOLS`; `· × ¼ ½ ¾` còn ở NO-740).
- NO-686 — Bộ dò chữ rác bỏ sót phần lớn chữ VNI: VNI ghi dấu bằng những ký tự cũng là chữ Việt Unicode hợp lệ, nên
  `Taàng 2`, `Caàu thang` ra `Taàng 2`, `Caàu thang` (review /merge-review 2026-11-29 tái hiện qua `run.sh shell`):
  chữ sai, độ tin 1,0, OCR bị bỏ qua. Mặc định "không chữ còn hơn chữ sai" chỉ đúng với nhãn VNI tình cờ có `ø ö ñ û`.
  Nguyên nhân gốc: xét theo bảng ký tự thay vì theo phông (`VNI-*`, `.Vn*`). Khác gốc với NO-641, NO-643. Chủ:
  `pdf_text.py` (NHA-14). Mức P2. **Đã sửa** ở NHA-14b (nhận theo tên phông, `changes/NHA-14b.md`); phần phông đổi
  tên còn ở NO-691.
