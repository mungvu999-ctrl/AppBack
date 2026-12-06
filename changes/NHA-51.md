# NHA-51 — luật âm tiết tiếng Việt cho chữ phông 8-bit cũ trong PDF, đóng NO-740, NO-744 (01/12/2026)

Chủ dự án yêu cầu "fix các nợ đi" cho ba nợ đọc lớp chữ PDF vẽ bằng phông TCVN3/VNI (NO-740, NO-741, NO-744). Không có
PDF mẫu thật nên sửa bằng luật và chứng minh bằng PDF tổng hợp.

## Đã làm

- **Bộ kiểm âm tiết** `is_syllable` ở `packages/domain/drawing_set/legacy_text.py` (thay regex `_SYLLABLE` lỏng, một
  nguồn cho cả bộ giải mã bản vẽ lẫn lớp chữ PDF): phụ âm đầu (`b c ch d đ g gh gi h k kh l m n ng ngh nh p ph qu r s
  t th tr v x`), nhóm nguyên âm, phụ âm cuối (`c ch m n ng nh p t`), luật chính tả `k c g gh ng ngh` theo nguyên âm sau,
  phụ âm tắc chỉ đi với sắc/nặng, dấu thanh đúng chỗ (nhận cả kiểu cũ `hóa` lẫn mới `hoá`). Bảng vài chục dòng, không
  tệp dữ liệu. Thêm `decode_as` (đọc theo đúng một bảng mã, không đoán).
- **`pdf_text._legacy_word`**: một từ có chữ ngoài ASCII mà đọc thẳng không phải âm tiết Việt nhưng đọc theo TCVN3 hay
  VNI thì phải → dòng hỏng, trang về OCR. Thay luật "rác dính chữ cái" và bảng ngoại lệ `_LEGIT_AFTER` (NO-742): chữ
  nước ngoài không thành âm tiết ở bảng nào thì giữ (chỉ tính vào ngưỡng 1 %). Glyph không ánh xạ dính chữ (U+FFFD,
  vùng riêng) vẫn bỏ dòng như cũ; `Ø` trước chữ số là chỗ cắt từ (`2xØ12`). Luật bigram NO-691 và tên phông giữ nguyên.
- **NO-740 đóng**: ký hiệu cho phép `· × ¼ ½ ¾` dính trong từ thành âm tiết TCVN3 (`M·` = Mã, `th¼ng`, `b¾c`, `n½ng`,
  `chìm`) bỏ trang; `kN·m`, `b×h` không thành âm tiết nên giữ. `ã è` trùng chữ Unicode bị bắt khi cách đọc thẳng sai
  luật (`tèt` = tốt, `mãt`). `Cã` (Có) còn lọt → NO-855.
- **NO-744 đóng**: `Häfele`, `Müller`, `König`, `µF`, `ØBOLT`, `©CTY`, `Nº`, `naïve`, `Noël` giữ trang, chữ ra đúng;
  `ngoÑo`, `quÑo`, `Ngñ2`, `häc`, `cöa`, `möa` bỏ trang. Phần kerning hẹp gộp từ NO-743 → NO-856.
- **NO-741 vẫn mở**: mọi vần VNI `oà oá oã` (`Soá`, `Toái`, `Moãi`) đọc thẳng là vần `oa` hợp lệ, có khi là từ thật
  (`toái`), nên luật chính tả không quyết được. Ghim bằng test để đổi hành vi phải có chủ ý.
- Test: mọi ví dụ trong ba nợ thành ca (`test_pdf_page_texts_legacy_words_still_none`,
  `test_pdf_page_texts_foreign_words_are_kept`, `test_legacy_word_both_readings_valid_is_kept`); ca cũ giữ nguyên trừ
  `©CTY`, `Häfele`, `µF` chuyển từ "bỏ trang" sang "giữ" đúng theo NO-744. Bộ kiểm âm tiết có test nhận/loại riêng.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.

| Bước | Trạng thái |
|---|---|
| cổng nhanh (ruff, mypy, lint-imports, pytest 112 tệp bị ảnh hưởng — 3731 đạt, phủ tập chạm 99,70 % dòng · 99,07 % nhánh, openapi) | đạt |
| CI đầy đủ | xem PR |

## Nợ và việc chưa làm

- NO-855 — Từ mà cả cách đọc thẳng lẫn cách đọc TCVN3/VNI đều là âm tiết hợp lệ vẫn lọt dưới phông đổi tên: `Cã` (Có),
  `Sè` (Số) TCVN3; `Soá` (Số), `Toái` (Tối), `Moãi` (Mỗi) VNI (cùng lớp với NO-741). Nguyên nhân gốc: luật chính tả
  không phân biệt âm tiết có nghĩa với âm tiết hợp lệ mà không dùng; cần danh sách âm tiết thật hay tần suất đo trên bộ
  PDF thật (NO-640). Tên phông `.Vn*`/`VNI*` vẫn bắt khi không đổi tên. Chủ: `pdf_text.py`. P3. Đã sửa
  (`changes/FIX-NO855.md`: bảng tần suất đo trên DXF thật).
- NO-856 — (chuyển từ NO-744, gốc NO-743) bigram có thể bắt qua ranh giới hai từ khi kerning hẹp dưới ngưỡng PDFium
  chèn khoảng trắng (`Cửa âm` → `aâ`). Nguyên nhân gốc: chưa đo, chưa có PDF thật (NO-640). Chủ: `pdf_text.py`. P3. Mở —
  chặn bởi NO-640 (`changes/FIX-NO855.md`).
- NO-857 — Giới hạn của luật theo từ: (a) đơn vị/ký hiệu dính chữ mà cách đọc TCVN3 tình cờ là âm tiết bị bỏ trang về
  OCR (`N·m` → nãm, `t·m` → tãm; hướng an toàn, không lọt chữ sai); (b) từ không có chữ ASCII nào (`ë` = ở TCVN3 đứng
  riêng) không xét theo từ, chỉ tính vào ngưỡng 1 % như trước. Nguyên nhân gốc: cần bộ PDF thật để biết tần suất
  (NO-640). Chủ: `pdf_text.py`. P3. Mở — chặn bởi NO-640 (`changes/FIX-NO855.md`).
