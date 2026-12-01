# NHA-27 — lớp chữ PDF: chữ Latin thật ngoài tiếng Việt không còn làm bỏ cả trang

Nối tiếp `changes/NHA-21.md` (PR 145) và review `docs/reviews/2026-11-30-fix-nha-21-pdf-text-layer.md` (finding 1 P2,
finding 2 P3, nit 3).

## Kế hoạch (viết trước mã)

1. **NO-742 — luật "rác dính chữ cái" theo vị trí trong bảng mã.** `_bad_line` hiện coi mọi chữ Latin ngoài bảng Việt
   dính chữ cái là byte VNI/TCVN3, nên `ENERGY STAR®`, `DISEÑO`, `Façade` bỏ cả trang. Không đổi `_is_junk` (ngưỡng 1 %
   cả trang giữ nguyên, các chữ này vẫn tính rác ở đó — đúng như `main` trước PR 145); chỉ thêm ngoại lệ vị trí cho
   những byte mà bảng mã cũ **không bao giờ** đặt ở vị trí đó:
   - `® §` = `đ Đ` của TCVN3, `đ` luôn đầu âm tiết → hợp lệ khi đứng sau một chữ cái (`STAR®`, `Brand®`); vẫn bắt
     `®Þa`, `§K`.
   - `ñ Ñ` = `đ Đ` của VNI (đầu âm tiết) và `ủ ẹ` của TCVN3 (sau phụ âm đầu: `cña` = của, `mÑ` = mẹ) → hợp lệ chỉ khi
     đứng sau nguyên âm `a e i o u` (`Baño`, `DISEÑO`, `ALBAÑILERIA`, `BRUÑA`); chặt hơn đề xuất "sau chữ cái bất kỳ"
     của review vì đề xuất đó để lọt `cña`.
   - `ç Ç` không có trong VNI; TCVN3 là `ỗ ầ`, chỉ đứng sau phụ âm hay `u` (`TÇng`, `quÇn`, `chuçi`) → hợp lệ sau
     `a e i o` (`Façade`, `leçon`).
   - Byte rác đứng **ngay trước chữ số** là ký hiệu, không phải byte dấu (byte dấu VNI/TCVN3 nằm trong từ, theo sau là
     phụ âm cuối hay hết từ) → `2xØ12` giữ.
   - Giữ là rác: `ä ö ü` sau phụ âm (= `ọ ử ỹ` TCVN3, `ư` VNI: `häc`, `cöa`, `kü`, `möa` — chữ Việt thường gặp) nên
     `Häfele` về OCR; `µ` trước chữ cái (`µF`, = `à` TCVN3, NO-643) về OCR; rác đứng đầu từ trước chữ cái (`©CTY`,
     `Ñaát`, `ØBOLT`) về OCR.
2. **Finding 2 (P3) — bigram qua ranh giới từ.** Tái hiện trước: PDF dựng một `TJ` có khoảng kerning giữa `Ca` và `âm`.
   Đo trong container: khoảng trắng PDFium tự chèn **trong** một `TJ` vẫn mang đối tượng chữ nên `_chars` giữ nó
   (`Ca âm`); giữa hai `Tj` thì là hai dòng riêng. Không tái hiện được qua đường đó → thêm test ghim, sửa docstring
   `_chars` (đang nói mọi khoảng trắng tự chèn đều bị bỏ), không đổi mã.
3. **Test trước** (`test_pdf_text.py`, nhãn `/F2` giữa 480 chữ sạch): giữ `ENERGY STAR®`, `Brand®`, `Baño`,
   `ALBAÑILERIA`, `DISEÑO`, `Façade`, `2xØ12`, `Ca âm` (TJ); `None` cho `Ñaát`, `©CTY`, `®Þa`, `cña`, `TÇng`, `quÇn`,
   `Häfele`, `µF`; các test VNI/TCVN3 cũ giữ nguyên.

## Không làm

- Luật âm tiết tiếng Việt (onset + vần + phụ âm cuối) để tách `Häfele`/`Müller` khỏi `häc`/`cöa`: rộng hơn lát sửa,
  tiếng Đức ngoài phạm vi ngôn ngữ (`docs/thiet-ke-bo-ho-so.md:156`); ghi NO-744.
- Không đổi `_JUNK_RATIO`, `_is_junk`, `_VNI_MARKS`, NO-740/741/642.

## Kết quả

`packages/vision/preprocess/pdf_text.py`: bảng `_LEGIT_AFTER` (byte → chữ đứng trước mà bảng mã cũ không cho phép) và
`_glued_junk(prev, char, nxt)` thay hai vế "rác dính chữ cái" của `_bad_line`; `_bad_line` duyệt bộ ba có đệm khoảng
trắng hai đầu. `_is_junk`, `_JUNK_RATIO`, `_VNI_MARKS` không đổi. Docstring `_chars` sửa theo đo thật (khoảng trắng tự
chèn trong một `TJ` được giữ). Chỗ gọi duy nhất `apps/api/drawing_sets/jobs.py` không đổi (`None` = đi OCR).

Test (`test_pdf_text.py`): 6 chữ Latin giữ (`ENERGY STAR®`, `Brand®`, `Baño`, `ALBAÑILERIA`, `DISEÑO`, `Façade`) và
`2xØ12` — 7 case đỏ trước khi sửa mã, xanh sau; 8 ca vẫn `None` (`Ñaát`, `©CTY`, `®Þa`, `cña`, `TÇng`, `quÇn`,
`Häfele`, `µF`) ghim nhánh "rác đầu từ trước chữ cái" (nit 3 của review) và ranh giới bảng ngoại lệ; `Ca âm` qua `TJ`
có kerning giữ (finding 2). Thăm dò hàm thuần trong container: 26 từ VNI/TCVN3 (`Phoøng`, `Töôøng`, `cña`,
`ViÖt`, `TÇng`, `chuçi`, `§K`, `mÑ`…) vẫn bị bắt; 19 từ Việt Unicode và ký hiệu (`Cửa`, `Đường`, `2Ø12`, `kN·m`, `m²`)
không bị bắt; `Müller`, `ØBOLT`, `Nº`, `naïve` vẫn về OCR (NO-744).

## Trạng thái cổng

Phạm vi kiểm: fast + CI — xem PR. Chỉ chạm `packages/vision/preprocess/**` (mã + test) và `changes/NHA-27.md`.

| Bước | Trạng thái |
|---|---|
| `bash tools/verify/run.sh verify --fast` lượt 1 | đạt (mã thoát 0: ruff format/check, mypy, lint-imports, 1228 test của 46 tệp; độ phủ `packages/vision` dòng 99,29 % · nhánh 96,39 %, tệp bị chạm 98,43 % · 93,75 %) |
| CI đầy đủ | xem PR |

## Nợ và việc chưa làm

- NO-742 — Luật "rác dính chữ cái" của `_bad_line` (NHA-21) coi mọi chữ Latin ngoài tiếng Việt dính chữ cái là byte
  VNI/TCVN3, bỏ cả trang có `ENERGY STAR®` (2/73 trang PDF Mỹ thật), `DISEÑO`, `ALBAÑILERIA`, `Façade`, `2xØ12`.
  Nguyên nhân gốc: luật không xét vị trí mà bảng mã cũ đặt byte đó. Chủ: `pdf_text.py`. P2 (review NHA-21 finding 1).
  **Đã sửa** ở NHA-27 (`_LEGIT_AFTER`, `_glued_junk`).
- NO-743 — Review NHA-21 finding 2: bigram có thể bắt qua ranh giới hai từ khi PDFium không chèn khoảng trắng
  (`Cửa âm` → `aâ`). Đo trong container: khoảng trắng tự chèn ở kerning trong một `TJ` mang đối tượng chữ nên được giữ
  (`Ca âm`), hai `Tj` là hai dòng — không tái hiện qua hai đường đó; còn khả năng kerning hẹp dưới ngưỡng chèn khoảng
  trắng của PDFium (chưa có PDF thật, NO-640). Chủ: `pdf_text.py`. P3. **Đã sửa** phần tái hiện được: test ghim + sửa
  docstring `_chars`. Phần kerning hẹp chưa đo đã chuyển sang NO-744 (NHA-31, nit review NHA-27).
- NO-744 — Chữ Latin ngoài phạm vi vẫn làm bỏ trang (về OCR, không lọt chữ sai): `ä ö ü` sau phụ âm (`Häfele`,
  `Müller`, `König`), rác đầu từ trước chữ cái (`µF`, `ØBOLT`), `º ï ë` (`Nº`, `naïve`, `Noël`). Ngược lại, ngoại lệ
  NO-742 để lọt vài chữ TCVN3 hiếm: `Ñ` = ẹ sau `o`/`u` (`ngoÑo`, `quÑo`), byte cuối từ dính chữ số (`Ngñ2`).
  Nguyên nhân gốc: `ọ ử ỹ` TCVN3/`ư` VNI nằm đúng vị trí của umlaut tiếng Đức; cần luật âm tiết tiếng Việt (phụ âm đầu
  + vần + phụ âm cuối: `fele` không phải vần Việt) hay bộ PDF thật để đo (NO-640). Thêm từ NO-743 (NHA-31): bigram
  có thể bắt qua ranh giới hai từ khi kerning hẹp dưới ngưỡng PDFium chèn khoảng trắng (`Cửa âm` → `aâ`), chưa đo vì
  chưa có PDF thật (NO-640). Chủ: `pdf_text.py`. P3. Mở.
  **Đóng 01/12/2026** (NHA-51): `Häfele Müller König µF ØBOLT Nº naïve Noël` giữ trang, `ngoÑo quÑo Ngñ2` bỏ trang
  (luật âm tiết thay `_LEGIT_AFTER`); phần kerning hẹp (từ NO-743) chuyển NO-856.
