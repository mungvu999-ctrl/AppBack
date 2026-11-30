# NHA-31 — lớp chữ PDF: bắt `ơ` và `y` có dấu của VNI (`Lôùp`, `Kyù`)

Nối tiếp `changes/NHA-27.md` (PR 149) và review `docs/reviews/2026-11-30-fix-nha-27-pdf-latin-letters.md` (finding 2
P3, nit 1).

## Kế hoạch (viết trước mã)

1. **NO-770 — cặp `ô`/`y` + `ù õ`.** VNI ghi `ơ` bằng `ô` (chữ Việt hợp lệ), nên `ớ ỡ` = `ôù ôõ` (`Lôùp` = Lớp,
   `Môùi`, `Giôùi`, `Khôùp`, `Côõ`, `Gôõ`), và `ý ỹ` = `yù yõ` (`Kyù` = Ký, `Lyù` = Lý, `kyõ` = kỹ); các dấu còn lại
   của `ơ`/`y` (`ø û ï`, `î`) đã là rác. Tiếng Việt Unicode không có vần `ôu ôo` (`ô` chỉ đi với `i`: `ôi`) và không có
   `yu yo` (vần `uyu` đặt dấu ở `y`: `khuỷu`; `y` đứng trước nguyên âm chỉ có `yê`). Dạng NFD không va: dấu tách là
   ký tự tổ hợp, không phải `ù õ` dựng sẵn. Thêm `"ô": "ùõ"`, `"y": "ùõ"` vào `_VNI_MARKS` (`_bad_line` đã hạ chữ
   thường cả hai ký tự nên `ÔÙ`, `YÙ` cũng bắt).
2. **Nit — NO-743** (`changes/NHA-27.md`): giữ "Đã sửa" cho phần đo được (test ghim `TJ` + docstring `_chars`), chuyển
   phần kerning hẹp chưa đo sang NO-744 (mở).
3. **Test trước** (`test_pdf_text.py`): nhãn `/F2` giữa 480 chữ sạch `Lôùp Môùi Giôùi Khôùp Côõ Gôõ LÔÙP Kyù Lyù kyõ
   KYÙ` → `None`; `Tôi Ôn Yêu Ký` (WinAnsi) giữ, chữ ra đúng; `_bad_line` không bắt `Lớp Mới Khớp Cỡ Gỡ Ký Lý kỹ yêu
   tôi cố ồn Tôn Ôm khuỷu LỚP KỸ`, dạng NFD và dạng nửa tách (`ơ` + dấu sắc tổ hợp, `ô` + dấu sắc tổ hợp) — gọi thẳng
   hàm thuần vì `ơ ớ ỡ ỹ` không có trong mã WinAnsi của phông thử.
4. Chạy lại script thăm dò của reviewer (`fp_probe2.py`) trước (`origin/main` `879601dd`) / sau.

## Không làm

- Không đổi NO-741 (`oà oá oã`, `uà uá uâ`, dấu trên `i`): các cặp đó va chữ Unicode thật.
- Không đổi `_glued_junk`, `_LEGIT_AFTER`, `_JUNK_RATIO`. `packages/domain/drawing_set/legacy_text.py` (giải mã DXF,
  bảng `VNI_SINGLE` đã có `ô` → `ơ`) là bộ giải mã khác, không phải bộ phát hiện này — không chạm.

## Kết quả

`packages/vision/preprocess/pdf_text.py`: `_VNI_MARKS` thêm `"ô": "ùõ"`, `"y": "ùõ"`, docstring nêu vì sao hai cặp
không va chữ Unicode. Chỗ gọi duy nhất `apps/api/drawing_sets/jobs.py` không đổi (`None` = đi OCR).

Test (`test_pdf_text.py`): 11 nhãn VNI `ôù ôõ yù yõ` (cả hoa) dưới phông Helvetica → `None` (đỏ trước khi sửa mã: `_bad_line` của `main` trả `False` cho cả 11, các ký
tự đều là chữ Việt hợp lệ nên ngưỡng rác cũng không bắt); 4
chữ WinAnsi `ô`/`y` giữ; 20 chữ Unicode qua `_bad_line` (dựng sẵn, NFD, nửa tách) không bị bắt.

Thăm dò `fp_probe2.py` (`py -3.13 -I`, trước = `origin/main` `879601dd`, sau = nhánh này), kết quả ở
`C:\Users\mxuan\AppData\Local\Temp\claude\ae7f68c39ac4980e\b21c1729-b49e-4aba-b28a-889a376f386f\scratchpad\nha31\probe_out.txt`:

| Tập | Trước | Sau |
|---|---|---|
| Văn xuôi Việt Unicode của repo (6 177 dòng) | 16 | 16 (cùng dòng, không dòng nào là chữ Việt) |
| Danh sách tay Việt Unicode (79 từ) | 0 | 0 |
| 8 PDF Mỹ thật (25 015 span) | 0 | 0 |
| DN3-795 TBN (3 157 chuỗi) | 2 | 2 |
| Danh sách tay TBN / Anh | 12 / 10 | 12 / 10 |
| Từ vựng Việt của repo mã hoá VNI (1 674 từ) — bắt được | 1 455 (86,9 %) | 1 487 (88,8 %): thêm 32 (`Lôùp`, `vôùi`, `Kyù`, `kyõ`…) |

## Trạng thái cổng

Phạm vi kiểm: fast + CI — xem PR. Chỉ chạm `packages/vision/preprocess/**` (mã + test) và `changes/NHA-27.md`,
`changes/NHA-31.md`.

| Bước | Trạng thái |
|---|---|
| `bash tools/verify/run.sh verify --fast` lượt 1 | hỏng (mã thoát 1: ruff RUF005 ở danh sách tham số test) |
| `bash tools/verify/run.sh verify --fast` lượt 2 | hỏng (mã thoát 1: ruff format) |
| `bash tools/verify/run.sh verify --fast` lượt 3 | hỏng (mã thoát 1: ruff E501, SIM905) |
| `bash tools/verify/run.sh verify --fast` lượt 4 | đạt (mã thoát 0: ruff format/check, mypy, lint-imports, 1272 test của 46 tệp; độ phủ `packages/vision` dòng 99,29 % · nhánh 96,40 %) |
| CI đầy đủ | xem PR |

## Nợ và việc chưa làm

- NO-770 — Review NHA-27 finding 2 (P3): VNI ghi `ơ` bằng `ô` nên `ớ ỡ` = `ôù ôõ` (`Lôùp`, `Môùi`, `Côõ`), và `ý ỹ` =
  `yù yõ` (`Kyù`, `Lyù`); các byte đều là chữ Việt Unicode hợp lệ nên dòng không có byte dấu nào khác lọt qua
  `_bad_line`. Nguyên nhân gốc: `_VNI_MARKS` chỉ có khoá nguyên âm ASCII `a e o u`. Chủ: `pdf_text.py`. P3. **Đã sửa** ở
  NHA-31 (thêm khoá `ô`, `y`; từ vựng VNI bắt được 1 455 → 1 487, không thêm dương tính giả nào trên các tập thăm dò).
- NO-743 đóng phần đo được; phần kerning hẹp chuyển vào NO-744 (mở, `changes/NHA-27.md`). Hai cặp mới cũng chịu rủi ro
  đó (`Cô` + `ùn` dính nhau khi PDFium không chèn khoảng trắng), cùng mức với các cặp cũ.
