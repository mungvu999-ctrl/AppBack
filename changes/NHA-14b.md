# NHA-14b — nhận chữ VNI/TCVN3 theo tên phông (sửa NO-686)

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §5 (NHA-14, lớp chữ PDF thay OCR). Nối tiếp `changes/NHA-14.md` dòng NO-686.

## Kế hoạch (viết trước mã)

1. **Gốc lỗi**: `_is_junk` xét theo bảng ký tự, trong khi VNI vẽ dấu bằng mã Latin-1 trùng chữ Việt Unicode
   (`Ta\340ng` → `Taàng`): không ký tự nào là rác, độ chắc 1,0, OCR bị bỏ qua.
2. **Sửa**: đọc `/BaseFont` của từng đối tượng chữ (`FPDFTextObj_GetFont` + `FPDFFont_GetBaseFontName`, trong
   `PDF_LOCK`, lúc trang còn mở). Tên khớp `VNI-*`, `.Vn*`/`Vn*` (có thể sau tiền tố tập con `ABCDEF+`) và dòng có
   ký tự ngoài ASCII → bỏ cả trang (`None`, OCR đọc lại) — đúng mặc định "không chữ còn hơn chữ sai", không theo ngưỡng
   1 % vì một nhãn sai dấu đã đủ làm sai chuỗi đề xuất. Dòng chỉ ASCII của cùng phông (số đo, mã trục) đúng nên không tính.
3. **Test** (`packages/vision/preprocess/tests/test_pdf_text.py`): `Taàng 2`, `Caàu thang`, `TÀNG` qua ba phông
   `VNI-Times`, `.VnTime`, `ABCDEF+VNI-Helve` giữa 480 ký tự sạch (dưới ngưỡng rác) → `None`; `A-3600` bằng
   `VNI-Times` → giữ trang. `synthetic.make_pdf` thêm `/F3`…`/F5` cho các phông đó.

**Không làm**: luật bigram "nguyên âm + nguyên âm có dấu" (review NHA-14 gợi ý): tên phông là gốc; bigram chỉ cần khi
PDF đổi tên phông (NO-691). Không đổi NO-641 (pha loãng tỉ lệ) hay NO-643 (`µ` TCVN3): khác gốc. Không chuyển mã
VNI → Unicode (OCR đã đọc được trang đó).

## Kết quả

`packages/vision/preprocess/pdf_text.py`: `_LEGACY_FONT`, `_legacy_font`, `_has_legacy_text`; `pdf_page_texts` trả
`None` khi có chữ ngoài ASCII của phông cũ. Một lời gọi đọc phông cho mỗi dòng ngoài ASCII (dòng ASCII không gọi).
Chỗ gọi duy nhất `apps/api/drawing_sets/jobs.py:148` coi `None` là "đi OCR" — không đổi.

## Trạng thái cổng

Phạm vi kiểm: đích — chỉ chạm `packages/vision/preprocess/**` (mã + test), không dây, không DB.

| Bước | Trạng thái |
|---|---|
| `bash tools/verify/run.sh verify --fast` | chưa chạy (Docker tắt) |
| CI đầy đủ | xem PR |

## Nợ và việc chưa làm

- NO-691 — PDF nhúng phông VNI nhưng đổi `/BaseFont` (vd `F1`, `TT0`, tên do trình xuất tự đặt) thì không nhận ra:
  vẫn ra chữ sai dấu như NO-686. Hướng sửa: thêm luật bigram "nguyên âm + nguyên âm mang dấu VNI" (`aà`, `aù`,
  `oâ`) mà tiếng Việt Unicode không có. Chưa có mẫu thật để đo tần suất. Chủ: `pdf_text.py`. P3. **Đã sửa** ở NHA-21
  (luật bigram `_VNI_MARKS`, tên `VNI[-_ ]?`; cặp va chữ Unicode còn ở NO-741).

## Vòng review (2026-11-30)

/merge-review lượt 1 (`docs/reviews/2026-11-30-feature-nha-14b-vni-font.md`): APPROVE 4,85/5. Đã sửa P3 LOG-02:
regex không phân biệt hoa thường bắt nhầm phông Unicode `VNF-*`, `VNM-*`, `Vnpro` (trang đúng chữ bị đẩy sang OCR) —
nay phân biệt hoa thường (`VNI-`, `.Vn`/`Vn` + chữ hoa), thêm `test_legacy_font_name_pattern`; sửa docstring test
"~1 000" → 480 ký tự. Không sửa (Nit): nhánh `if not font` chưa có test; trang bị bỏ vì phông không ghi log.
