# QA2-SPLIT — `split_views` không băm mặt bằng thành dải ở tường trong (NO-877; BUN-04, QA-07, BUN-06, UX-01, BUG-67)

## Đã làm

- Gốc: hai luật tách tờ có khung của `packages/vision/preprocess/views.py` cũng khớp với tường của **một** mặt bằng.
  `_line_cut` cắt ở tường trong chạy suốt chiều cao (hai cạnh vuông góc là tường bao nên "có khung"); `_refine` thay
  hộp bằng các "ô khung kín", mà mỗi gian phòng (thông nhau qua lỗ cửa) đúng là một ô kín. Ảnh QA `plan1.png` ra 3
  dải, D17 ra 2 × 3, `d3-3trang.pdf` trang 2-3 ra 4 dải, PDF 6 trang (`dws_01M8VSMFBYW9N4FY2PPTR3071N`) ra 21 mảnh.
- Luật mới `_drawn`: một tờ có khung chứa **hình vẽ riêng**, tức một cụm đường kẻ dài nằm trọn bên trong và cách
  mép >= 3 % (`DRAWN_MARGIN`). Một gian phòng chỉ có tường dính vào biên cùng chữ. Đường dài đo theo khổ của chính
  phần đó (`_axis_lines` trên ảnh con), vì tờ nhỏ trong bản ghép lớn có hình vẽ ngắn hơn ngưỡng của cả tờ.
  `_line_cut` thử ứng viên theo thứ tự cũ và chỉ cắt khi ít nhất một phần có hình vẽ. `_refine` chỉ thay hộp khi
  >= một nửa số ô có hình vẽ.
- Đã thử rồi bỏ: (1) luật "đường vuông góc chạm nét cắt từ hai phía". Lưới tờ (DS-252) có khung trên dưới gặp nhau
  ở cùng x, nên test tụt 238 → 222. (2) Buộc cả hai phần đều có hình vẽ: DS-439 tụt 3 hình.
- Test (`tests/test_views.py`, ảnh numpy): mặt bằng có tường trong chạy suốt → 1 khung; hai mặt bằng cách khe 8 %
  → 2 khung. Cả hai hỏng trên mã cũ. Ca ô khung cũ được thêm một đường ngang trong mỗi ô (tờ thật luôn có nét
  thẳng).

## Số đo trước / sau (chỉ tách khung, không OCR; IoU >= 0,5 ghép tham lam; `split_views` trên tờ có đáp án hộp)

Tờ `F:/runs/dwglab/muc3/sheets` (v1, phần theo `split.json`) và `sheets_v3` (209 tờ DS- một trang một tờ).

| phần | tờ | tìm được trước | sau | chính xác trước | sau |
|---|---|---|---|---|---|
| v1 test | 33 | 238/306 (78 %) | 238/306 | 238/311 (77 %) | 238/311 |
| v1 dev | 17 | 137/183 (75 %) | 137/183 | 137/166 (83 %) | 137/166 |
| v1 train | 64 | 317/426 (74 %) | 317/426 | 317/403 (79 %) | 317/403 |
| v3 test | 97 | 55/110 (50 %) | 55/110 | 55/98 (56 %) | 55/98 |
| v3 dev | 112 | 68/128 (53 %) | 68/128 | 68/117 (58 %) | 68/117 |

Không tờ nào đổi kết quả (so từng tờ: số khung đáp án, khung máy, khung khớp). Ảnh QA thật trên stack
`appback-home` (sau): `plan1.png` 1 hình, D17 2 hình (khe 0,46-0,54), `d3-3trang.pdf` trang 2-3 mỗi trang 1 hình,
PDF 6 trang: các trang mặt bằng và trang mặt cắt A-A mỗi trang 1 hình (6 hình thay vì 21). Bộ đã phân tích trước
bản sửa giữ khung cũ: phải tải lại.

## Phạm vi kiểm

- Cổng nhanh trên máy. Cổng đầy đủ do CI của PR chạy.
- Không đổi API, DB, migration, hợp đồng FE-BE. Trần 60 hình của `solve_set` (QA2-BUNDLE) giữ nguyên.

## Nợ và việc chưa làm

- NO-879: tờ phối cảnh D6 (`dws_01M8VXP5128C7RBE94H22FJCQG`, ảnh nền xám chuyển dần) vẫn ra 49 khung. Lần này không
  do đường kẻ mà do `_step_cut`: bậc xám >= 7 trên nền gradient lặp lại mỗi cửa sổ. Trần 60 hình của QA2-BUNDLE
  đang che lỗi này.
- Giới hạn đã biết của `_drawn`: mặt bằng có đồ đạc vẽ bằng nét thẳng dài trong một gian (giường, bàn) có thể làm
  gian đó "có hình vẽ", và tường trong cạnh gian đó lại bị cắt. Bench chưa có bộ mặt bằng CAD có đồ đạc với đáp án
  hộp để đo.
- `NO-877` cũng là mã của một nợ khác trong `changes/QA-AI.md` (trùng mã, khác việc). Ở đây NO-877 là nợ ghi trong
  `changes/QA2-BUNDLE.md`.
