# FIX-NO855 — bảng tần suất âm tiết va chạm TCVN3/VNI cho lớp chữ PDF, đóng NO-855 (05/12/2026)

Phiên điều phối giải nợ tồn đọng giao NO-855 (`changes/NHA-51.md`) kèm quyết định: không đưa danh sách âm tiết hay từ
điển vào repo; liệt kê âm tiết va chạm bằng mã, quyết chiều ưu tiên theo tần suất trên chữ CAD thật (DXF ngoài repo,
`F:/runs/dwglab`), chỉ commit bảng kết quả nhỏ kèm script sinh lại; ca mơ hồ thật (`toái`) chấp nhận, báo tỉ lệ sai đo được.

## Đã làm

- `legacy_text.collides(word)`: âm tiết hợp lệ khi đọc thẳng **và** khi giải TCVN3/VNI ra từ **khác** — đúng cách viết
  hoa/thường đang gặp; chỉ khác hoa/thường hay `ý`/`í` (`Lý` → `LÝ`, `QUÝ` → `QUÍ`, `same_word`) không tính.
  `has_unicode_vietnamese(text)`: chữ chỉ Unicode viết được (`ă đ ơ ư`, U+1EA0+).
- `tools/legacy_collisions.py`: sinh mọi âm tiết theo `is_syllable` (2 219 khoá va chạm), đếm trên DXF thật (nhãn chuỗi =
  `decode_legacy` với phiếu bảng mã đa số của tệp), chọn bảng theo tỉ số khả năng (≥ 2 lần cần giải mã, tỉ lệ ở chữ mã
  cũ > tỉ lệ làm trơn ở chữ Unicode), ghi `packages/domain/drawing_set/legacy_collisions.py` (112 âm tiết). Dữ liệu DXF
  không vào repo. Chạy lại (máy Windows: trong ảnh `appback-verify`, gắn `F:/runs/dwglab` vào `/dwglab`):
  `python -m tools.legacy_collisions --out packages/domain/drawing_set/legacy_collisions.py /dwglab/dxf
  /dwglab/muc3/newdata/dxf /dwglab/muc3/newdata3/dxf /dwglab/muc3/ds-new-20261124/dxf`.
- `pdf_text._legacy_word`: từ va chạm trong bảng → chữ mã cũ (bỏ trang, OCR đọc lại), **trừ** khi dòng có chữ chỉ
  Unicode viết được (phông 8-bit không bao giờ ra `ư đ ộ`: dòng đó là Unicode thật).

## Số đo (bốn bộ DXF, 157 387 từ; kiểm chéo bỏ-một-bộ: bảng dựng từ ba bộ, đo trên bộ thứ tư)

| Đo | Trước | Sau |
|---|---|---|
| Chuỗi mã cũ chỉ gồm từ va chạm (luật cũ không bắt được chuỗi nào) — bắt được | 0/728 | 655/728 (90,0 %) |
| Chuỗi Unicode bị báo nhầm (bỏ trang oan) | 0/5 493 | 0/5 493 |
| Lần gặp từ va chạm cần giải mã — lọt | 9 753/9 753 | 1 080/9 753 (11,1 %) |
| Lần gặp từ va chạm trong chữ Unicode — báo nhầm (chưa tính chặn chữ chỉ Unicode) | 0/937 | 12/937 (1,3 %) |

Ngưỡng tỉ số khả năng đã quét K ∈ {1, 2, 4, 8, 16}: K = 1 tốt nhất (K = 4 bắt chỉ 473/728, báo nhầm chuỗi vẫn 0) — giữ
luật không hệ số. Giới hạn đã nhận: `toái` (phiền toái / tối VNI), `moãi` chưa gặp, `mã` (Unicode 90 lần, mã cũ 0) giữ
chữ; `Hoà` dấu kiểu cũ đứng riêng bỏ trang (chữ CAD thật: 126 lần `hoà` = hồ VNI, 0 lần `hoà` Unicode).

## Trạng thái cổng

Phạm vi kiểm: ruff, mypy và ba tệp test bị chạm chạy trong container (300 đạt); cổng đầy đủ — CI của PR.

## Nợ và việc chưa làm

- NO-855 — đóng (bảng tần suất, giới hạn còn lại đo và nhận ở trên).
- NO-856, NO-857 — chặn bởi NO-640 (chưa có bộ PDF thật xuất từ CAD để đo); không làm ở lát này.
- NO-892 — chữ Unicode thường gặp nằm trong bảng va chạm (`Thanh Hoá`, `Khánh Hoà`, `HOÀNG MAI`, `HOÀN CÔNG`, `THÊM`,
  `THOÁT`, `Mét vuông`) làm dòng `_bad_line` khi dòng không có chữ chỉ Unicode viết được, và một dòng đủ bỏ cả trang về
  OCR (hướng an toàn: chậm hơn, không ra chữ sai). Số "0/5 493" là theo chuỗi, chưa đo theo trang/tệp; nhãn đếm lấy
  từ phiếu bảng mã của tệp nên có tính vòng. Nguyên nhân gốc: chặn bằng chữ chỉ Unicode viết được đặt ở mức dòng.
  Hướng: đo lại với nhãn độc lập (tên phông `STYLE`/MTEXT), đo tỉ lệ trang Unicode bị bỏ; đáng kể thì nâng lớp chặn
  lên mức trang (đổi lại: trang trộn hai bảng mã lọt chuỗi chỉ gồm va chạm). Chủ: `packages/vision/preprocess`
  (+ `tools/legacy_collisions.py`). Mức P2 (review 06/12/2026). Mở.
