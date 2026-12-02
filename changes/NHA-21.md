# NHA-21 — lớp chữ PDF: bắt chữ VNI dưới phông đổi tên, xét rác theo dòng, `µ` của TCVN3

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §5 (NHA-14). Nối tiếp `changes/NHA-14.md` (NO-641, NO-642, NO-643) và
`changes/NHA-14b.md` (NO-691), nit hậu kiểm ở `changes/NHA-15.md` dòng NO-694.

## Kế hoạch (viết trước mã)

1. **NO-691 — luật bigram**: VNI ghi dấu bằng byte đứng **sau** nguyên âm gốc, nhiều byte trùng chữ Việt Unicode
   (`Taàng` = Tầng, `Khaùch` = Khách, `Coâng` = Công). Trang có một cặp "nguyên âm ASCII + byte dấu VNI" mà tiếng
   Việt Unicode không bao giờ có → `None` (OCR), bất kể tên phông. Chỉ lấy cặp đã soát không va chữ Unicode thật:
   `a`/`e` + `à á â ã è é ê ù ú õ` (tiếng Việt không có vần `aa ae ea ee`; trong `ao au eo` dấu luôn ở nguyên âm đầu),
   `o` + `â ù õ`, `u` + `ù õ`; không phân biệt hoa thường. Không lấy `o` + `à á ã` (`hoà`, `toán`), `u` + `à á â`
   (`quà`, `quân`), `i`/`y` + gì cả (`giùm`, `già`, `giây`, `yên`).
   **Tên phông**: nới lại `VNI[-_ ]?` (`VNI Times`, `VNI_Times`, `VNITimes`), vẫn phân biệt hoa thường để `VNF-*`,
   `VNM-*`, `Vnpro` không khớp.
2. **NO-641 — xét theo dòng**: ngoài ngưỡng 1 % cả trang, trang bị bỏ khi **một dòng** có ký tự rác dính liền một
   chữ cái (`PHOØNG`, `Maºt`, glyph không ánh xạ giữa từ). Ký hiệu đứng riêng hay cạnh chữ số (`© CTY`, `Ø12`,
   `2Ø12`) không đổi cách xét. Không thêm ngưỡng số nào: luật dựa trên cách mã 8-bit cũ ghi dấu (byte dấu nằm trong
   từ), không cần hiệu chỉnh.
3. **NO-643 — `µ`**: đối chiếu `_SYMBOLS` với bảng TCVN3: `µ` = `à`, `·` = `ã`, `×` = `ì`, `¼ ½ ¾` = `ẳ ẵ ắ`;
   `° ± ² ³` không có trong bảng. Bỏ `µ` khỏi danh sách cho phép (bản vẽ xây dựng đo mm/m, không dùng µm) nên
   `nhµ` thành rác dính chữ → `None`. Giữ `·` (`kN·m`), `×` (`600×600`), `¼ ½ ¾` (feet-inch): đều dùng thật trên
   bản vẽ, bỏ thì mất lớp chữ của trang đúng.
4. **NO-642** không làm: cần đo độ phủ lớp chữ so với mực trên trang và một ngưỡng — ngưỡng đó cần bộ PDF CAD thật có
   kích thước dạng nét (NO-640), chưa có dữ liệu.
5. **Test trước** (`packages/vision/preprocess/tests/test_pdf_text.py`, PDF dựng bằng `tests/synthetic.py`):
   nhãn VNI `Taàng 2`, `Khaùch`, `Coâng trình`, `Beáp`, `TAÀNG` bằng `/F2` (Helvetica — tên phông không phải VNI,
   đúng như phông đổi tên) giữa 480 chữ sạch → `None`; chữ Unicode thật `Hoà`, `Toán`, `Quân`, `Giùm`, `Giây`,
   `Kéo`, `Sáu` → giữ; một nhãn `PHO\330NG` giữa 480 chữ sạch → `None` (trước đây giữ); `Ø12`, `2Ø12` → giữ;
   `nh\265` → `None`; bảng tên phông mở rộng.

## Không làm

- NO-642 (độ phủ chữ so với mực): cần ngưỡng hiệu chỉnh trên dữ liệu thật (xem mục 4).
- Không chuyển mã VNI/TCVN3 → Unicode: OCR đã đọc lại trang bị bỏ.
- Không hạ/nâng `_JUNK_RATIO` 1 %: chưa có dữ liệu (NO-640).

## Kết quả

`packages/vision/preprocess/pdf_text.py`: `_VNI_MARKS` (bảng cặp NO-691) và `_bad_line` (rác dính chữ cái + cặp VNI,
xét từng dòng); `_usable` bỏ trang khi có một dòng `_bad_line`, sau ngưỡng 1 % cũ (không đổi). `_LEGACY_FONT` nhận
`VNI[-_ ]?` + chữ cái. `µ` rời `_SYMBOLS`. Chỗ gọi duy nhất `apps/api/drawing_sets/jobs.py` coi `None` là "đi OCR" —
không đổi. Test: 25 case mới ở `test_pdf_text.py` (7 nhãn VNI dưới phông Helvetica, 9 chữ Unicode có cặp nguyên âm
giữ nguyên, 3 nhãn rác thưa, 2 `Ø` cạnh số, 4 tên phông) và phép kiểm `µ` là rác; 14 case đỏ trước khi sửa mã, xanh sau. Mọi test
PDF chạy được trên máy (PDF dựng trong bộ nhớ bằng `synthetic.make_pdf`), không có test nào chỉ chạy trên CI.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — xem PR. Chỉ chạm `packages/vision/preprocess/**` (mã + test) và `changes/*.md`.

| Bước | Trạng thái |
|---|---|
| `bash tools/verify/run.sh verify --fast` lượt 1 | hỏng (mã thoát 1: ruff E501, RUF001 trong docstring) |
| `bash tools/verify/run.sh verify --fast` lượt 2 | đạt (mã thoát 0: ruff, mypy, lint-imports, 1212 test của 46 tệp; độ phủ `packages/vision` dòng 99,29 % · nhánh 96,38 %, tệp bị chạm 98,33 % · 93,33 %) |
| CI đầy đủ | xem PR |

## Nợ và việc chưa làm

- NO-740 — Chữ TCVN3 dưới phông đổi tên mà các chữ có dấu chỉ gồm byte trùng ký hiệu bản vẽ còn cho phép (`·` = `ã`,
  dấu nhân = `ì`, `¼ ½ ¾` = `ẳ ẵ ắ`) hay trùng chữ Việt Unicode (`ã` = `ó`, `è` = `ố`) vẫn lọt: `Cã` (Có)
  ra chữ sai, độ chắc 1,0. Nguyên nhân gốc: bảng TCVN3 phủ lên Latin-1 nên có byte vừa là chữ TCVN3 vừa là ký hiệu/chữ
  hợp lệ; tên phông `.Vn*` vẫn bắt khi không đổi tên. Chưa có mẫu thật để biết trang TCVN3 nào không có byte rác khác
  (`Ç ¸ ¶ ®`…). Chủ: `pdf_text.py`. P3. Mở.
  **Đóng 01/12/2026** (NHA-51): luật âm tiết bắt ký hiệu `· × ¼ ½ ¾` dính trong từ (`M·` = Mã, `th¼ng`) và `ã è`
  khi cách đọc thẳng sai luật (`tèt` = tốt); `Cã`/`Sè` (hai cách đọc đều hợp lệ) chuyển NO-855.
- NO-741 — Luật bigram NO-691 bỏ có chủ ý các cặp VNI va chữ Unicode thật: `o` + `à á ã` (VNI `ồ ố ỗ`, va `hoà`,
  `toán`), `u` + `à á â`, `i`/`y` + dấu. Nhãn VNI chỉ có các vần đó (`Soá`, `Toái`) dưới phông đổi tên vẫn lọt. Nguyên
  nhân gốc: cặp hai ký tự không phân biệt được VNI với Unicode; cần luật theo từ (từ điển âm tiết tiếng Việt) hay đếm
  tần suất trên bộ PDF thật (NO-640). Chủ: `pdf_text.py`. P3. Mở.
  **Vẫn mở 01/12/2026** (NHA-51): luật âm tiết đã có (`is_syllable`) nhưng mọi vần VNI `oà oá oã` đọc thẳng vẫn là
  vần `oa` hợp lệ (`Soá` = soá, `Toái` = toái có thật, `Moãi`): chính tả không phân biệt được, cần từ điển hay tần
  suất (NO-640). Ghim ở `test_legacy_word_both_readings_valid_is_kept`.
- NO-642 vẫn mở (không làm, xem "Không làm").
