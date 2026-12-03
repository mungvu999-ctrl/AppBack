# QA2-BUNDLE — "Tải cả bộ hồ sơ" của đợt QA 03/12/2026 (QA-07, QA-08, BUN-04), phía AppBack

## Đã làm

- QA-08 (BUN-05, BUN-07): bộ QA trên stack `appback-home` có 72 hình (tờ phối cảnh D6 bị tách 49 khung) trong khi
  N59 nhận tối đa `VIEWS_MAX` = 60 hình và FE gửi **cả** danh sách → mọi lượt lưu 422 `body.views`. Gốc: máy chủ
  đề xuất nhiều hình hơn chính nó nhận lại (trần đọc trang là 60 khung **mỗi trang**). `solve_set` nay giữ cả bộ
  ≤ `VIEWS_MAX`: tờ tách nhiều khung nhất về một hình cả trang, lặp lại. Test hợp đồng: trần domain = trần N59.
  Bộ đã phân tích trước bản sửa vẫn > 60 hình: phải tải lại bộ đó.

## Chưa làm (lý do)

- BUN-04 và phần "nhân thẻ" của QA-07: `split_views` cắt ở đường kẻ phủ ≥ 90 % hộp khi hai cạnh vuông góc có khung
  (`_line_cut`, để tách hai tờ có khung dán sát). Ảnh QA tự vẽ có tường trong chạy suốt, không cửa → mỗi mặt bằng
  thành 3 dải khít nhau; D17 thành 2 x 3 dải. Sửa heuristic phải đo lại trên bộ DS-/DM- (`tools/bench/muc3`) để
  không tụt độ tìm được 75 % đã đo — để lát riêng. FE (AppFront #145) đã hiện đúng vùng cắt nên các dải không còn
  trông như thẻ trùng.
- Phân loại sai (mặt bằng gắn "Mặt đứng"): hệ quả của dải cắt (mỗi dải chỉ có một phần chữ); không sửa riêng.

## Nợ và việc chưa làm

- NO-877: `split_views` băm mặt bằng có tường trong chạy suốt thành dải (BUN-04); cần guard + đo trên bench muc3.
