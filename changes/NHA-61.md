# NHA-61 — không khép phòng từ cụm tường phụ (khung gạch chéo quanh sofa thành phòng giả)

- `rooms._gap_closers` (và `_corner_closers` qua nó): đầu tường thuộc **cụm phụ** không sinh đoạn nối khe. Cụm phụ = cụm
  chạm nhau (`clusters.wall_clusters` với dung sai chạm 10 mm của 3b, chỉ tường, không tính `bridges`) không phải cụm dài
  nhất trong vùng của nó (`clusters.region_labels`, mỗi mặt bằng trên tờ là một vùng) — hàm mới `rooms._side_walls`.
- `geometry._TOUCH_SLACK_MM` chuyển thành `constants.TOUCH_SLACK_MM` (cùng giá trị 10) để `rooms` dùng chung;
  `clusters.wall_clusters` thêm tham số `join_mm` (mặc định `WALL_JOIN_MM`, nơi gọi cũ không đổi).
- Lý do: model tường tô khung gạch chéo/bồn hoa/khối đặc đứng riêng thành tường (NHA-59: 7/32 trang CAD); đoạn nối từ đầu
  khung ra tường ngoài dựng phòng giả và C5 biến nó thành tường thật. DW-354 trệt: phòng khách 6,85 m² thay vì ~19 m².
- Test mới ở `apps/worker/pipeline_build/tests/test_rooms.py`: khung chữ U không khép; tờ hai mặt bằng vẫn khép ở mặt bằng nhỏ.
- Đo (phát lại `build_layer` main vs nhánh trên 78 trang CAD của NHA-59, 51 trang có đáp án tường DXF): đoạn khép ma
  62 → 37, đoạn khép trên tường thật 18 → 13, qua ô mở 10 → 8. C5 khép bù một phần khe bị bỏ: đoạn C5 ma 61 → 65
  (tường thật 36 → 35, ô mở 11 → 12), nên tổng đoạn ma (khép + C5) 123 → 102, 181 → 159 m. 7/25 đoạn khép ma bỏ được nằm
  trên một trang mái (DW-543 f01, đường nóc). Đổi ở 17 trang thuộc 17 bộ khác nhau; phòng đổi ở 10/78 trang; DW-354 trệt
  phòng khách 6,8 → 19,5 m², lầu 1/2 không đổi. Hồi quy thấy bằng mắt: DW-524 tầng tum (vách sảnh thang bị mặt nạ cắt
  rời thành cụm phụ → sảnh gộp vào sân phơi), DS-334 f05 (bỏ 1 đoạn khép, C5 thêm 3 đoạn ma, một đoạn cắt ngang sân xe).

## Nợ và việc chưa làm

- NO-880: khung vẫn còn là tường lẻ dựng trong 3D (R1 chỉ bỏ đoạn khép); bỏ hẳn cần model tường không tô vùng gạch chéo
  không phải tường (huấn luyện lại segformer với nhãn tường DXF của CAD VN).
- NO-881: vách thật bị mặt nạ cắt rời hai đầu thành cụm phụ và mất đoạn khép (5/18 đoạn khép thật, DW-524): cần phân biệt
  khối đứng riêng (khép kín/chữ U, không chạm vỏ) với vách đứt — đo trên tập nhãn phòng khi có.
- C5 (`close_envelope_gaps`) vẫn nối đầu tường cụm phụ ra vỏ (đoạn C5 ma chạm cụm phụ 34 → 34): R1 chưa áp cho C5.
