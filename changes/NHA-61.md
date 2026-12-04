# NHA-61 — không khép phòng từ cụm tường phụ (khung gạch chéo quanh sofa thành phòng giả)

- `rooms._gap_closers` (và `_corner_closers` qua nó): đầu tường thuộc **cụm phụ** không sinh đoạn nối khe. Cụm phụ = cụm
  chạm nhau (`clusters.wall_clusters` với dung sai chạm 10 mm của 3b, chỉ tường, không tính `bridges`) không phải cụm dài
  nhất trong vùng của nó (`clusters.region_labels`, mỗi mặt bằng trên tờ là một vùng) — hàm `clusters.side_walls`.
- `geometry._TOUCH_SLACK_MM` chuyển thành `constants.TOUCH_SLACK_MM` (cùng giá trị 10) để `rooms` dùng chung;
  `clusters.wall_clusters` thêm tham số `join_mm` (mặc định `WALL_JOIN_MM`, nơi gọi cũ không đổi).
- Lý do: model tường tô khung gạch chéo/bồn hoa/khối đặc đứng riêng thành tường (NHA-59: 7/32 trang CAD); đoạn nối từ đầu
  khung ra tường ngoài dựng phòng giả và C5 biến nó thành tường thật. DW-354 trệt: phòng khách 6,85 m² thay vì ~19 m².
- C5 (`geometry.close_envelope_gaps`): đoạn khép (`closers`, không phải `bridges` 3b) có đầu chạm tường cụm phụ không
  dựng tường. Tường mang ô mở không tính là cụm phụ (tường qua khe 3c mang cửa sổ đứng giữa khe). Khe có tường chủ
  thẳng hàng ở cả hai đầu (`_bridge_hosts`, khe giữa một đường tường) vẫn dựng — sửa NO-882. `_side_walls` chuyển
  thành `clusters.side_walls` dùng chung cho `rooms` và C5.
- Test mới: `tests/test_rooms.py` (khung chữ U không khép; tờ hai mặt bằng vẫn khép ở mặt bằng nhỏ),
  `tests/test_envelope_closers.py` (đoạn khép chạm mẩu tường đứng riêng vuông góc không dựng tường; chạm cụm chính hay
  mẩu đứng riêng thẳng hàng thì dựng).
- Đo (phát lại `build_layer` main vs nhánh trên 78 trang CAD của NHA-59, 51 trang có đáp án tường DXF), main → nhánh:
  đoạn khép ma 62 → 37, đoạn C5 ma 61 → 43; tổng đoạn ma 123 → 80 (181 → 117 m, −35 %). Cái giá: đoạn trên tường thật
  54 → 45 (khép 18 → 13, C5 36 → 32), qua ô mở 21 → 19. Chỉ R1 không áp cho C5 thì C5 khép bù (C5 ma 61 → 65, tổng
  123 → 102). Ngưỡng dài tối thiểu cho cụm phụ đã thử: ≥ 1 m mất 17 đoạn khép ma bỏ được, ≥ 2 m hỏng DW-354 → không
  dùng. Bỏ cả `bridges` chạm cụm phụ: thêm −6 ma nhưng −4 tường thật → không dùng. 7/25 đoạn khép ma bỏ được nằm trên
  một trang mái (DW-543 f01). Phòng đổi ở 10/78 trang (C5 chạy sau phòng nên không đổi phòng); DW-354 trệt phòng khách
  6,8 → 19,5 m², lầu 1/2 không đổi. Hồi quy thấy bằng mắt: DW-524 tầng tum (vách sảnh thang bị mặt nạ cắt rời thành cụm
  phụ → sảnh gộp vào sân phơi). DW-568 tầng 3: tường phòng karaoke bị hàng cột/cửa sổ cắt rời khỏi cụm chính thành
  cụm phụ → mất 2 đoạn tường mặt tiền qua cột (C5); điều kiện "tường chủ thẳng hàng cả hai đầu" lấy lại đúng 2 đoạn
  đó, không đổi gì ở 76 trang còn lại (C5 trên tường thật 32 → 34, ma giữ 43). Đo: trong 38 đoạn C5 bị luật cụm phụ
  chặn, ngưỡng "nằm trong bao lồi cụm chính" không tách được thật/ma (46 % / 47 % thật) → không dùng.

## Nợ và việc chưa làm

- NO-880: khung vẫn còn là tường lẻ dựng trong 3D (R1 chỉ bỏ đoạn khép); bỏ hẳn cần model tường không tô vùng gạch chéo
  không phải tường (huấn luyện lại segformer với nhãn tường DXF của CAD VN).
- NO-881: vách thật bị mặt nạ cắt rời hai đầu thành cụm phụ và mất đoạn khép (5/18 đoạn khép thật, DW-524): cần phân biệt
  khối đứng riêng (khép kín/chữ U, không chạm vỏ) với vách đứt — đo trên tập nhãn phòng khi có.
- NO-882 (đã sửa trong PR này): nguyên nhân không phải cột đứng riêng mà tường thật bị cột/cửa sổ cắt rời khỏi cụm
  chính; khe giữa một đường tường giờ vẫn dựng. Phần còn lại cùng gốc với NO-881 (vách đứt không thẳng hàng).
