# NHA-10f — thử mái bằng trên đường bao nhiều chữ nhật (NO-624): rút lại

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §2.C Câu 2, dòng "Mái bằng chữ L/T/U" (nhận có điều kiện). Lát do một sub-agent
review chọn sau kết quả NHA-10e (2/8 tầng mang mái của bộ hồ sơ thật bị từ chối vì mái bằng nằm trên đường bao chữ L).
**Kết quả: điều kiện của thiết kế chưa đạt, mã không đổi.** Lát này chỉ còn tài liệu.

## Đã thử gì

Commit `f6c4b738` (đã rút ở commit kế trên cùng nhánh) cho `roof_nodes` phát mỗi chữ nhật một `roof-segment` `flat` và
bỏ `flat` khỏi `_SINGLE_FACE` của `apps/api/drawing_sets/assembly.py`. Test viết trước, cổng nhanh đạt, một lượt
code-reviewer không có CRITICAL/HIGH.

## Vì sao rút

Bộ dựng mái của Pascal cộng các tấm bằng CSG (`three-bvh-csg`, `updateMergedRoofGeometry` trong
`vendor/pascal/packages/viewer/src/systems/roof/roof-system.tsx` của AppFront). Các tấm `flat` cùng cao độ có mặt trên
và mặt dưới đồng phẳng, và phép cộng trên chúng không ổn định:

- Hai ca mẫu (`l_flat` 2 tấm, `u_flat` 3 tấm) dựng thành một tấm liền, sạch, trong khoảng 30 giây. Tôi đã coi đây là
  bằng chứng đạt điều kiện; kết luận đó sai.
- Mái thật của bộ DS-267, tầng `L-02ECB5E40CD24E97B9D9` (3 tấm: 18,127×3,809 · 8,124×2,808 · 11,292×1,619 m, bề dày
  tường 0,1 m) làm trang 3D **treo**: luồng chính kẹt trong mã không ngắt được (`page.evaluate` và `Profiler.stop` của
  CDP không trả lời) quá 180 giây, ở cả "Tường: cắt" lẫn "Tường: đầy đủ". Tái hiện được không cần BE, bằng máy chủ giả
  của `e2e/nha10` nạp đúng các node đó.
- Thử theo tập con của ba tấm ấy: mỗi cặp đều dựng được (cặp 0+2 khoá trang khoảng 40 giây); cả ba tấm theo thứ tự
  2, 1, 0 dựng được sau khoảng 60 giây; theo thứ tự BE phát (0, 1, 2) thì treo. Thời gian phụ thuộc thứ tự cộng, không
  phải dữ liệu hỏng.
- Đối chứng trên stack thật: dự án không có mái (DS-466) mở trang 3D bình thường; hai dự án DS-267 có mái bằng nhiều
  tấm thì treo.

Không có cách sắp thứ tự hay dời tấm nào ở phía BE đáng tin cho mọi hình, nên mái bằng nhiều chữ nhật giữ nguyên là
`ROOF_SHAPE_COMPLEX` ("hình phức tạp, hãy vẽ tay"), đúng nhánh dự phòng của thiết kế.

## Thu được gì

- Trong lúc mã thử còn nằm trên stack `nha10`, bộ DS-267 có hai mái `BUILT`, và bài `e2e/fullstack/houseset.fullstack.ts`
  của AppFront đi hết phần duyệt một lần: mái `source: ai, reviewed: false` → chọn mái → "Duyệt mái" → "Bạn đã duyệt"
  → lượt tự lưu `PUT …/spatial/layer` 200 → mở lại, N15 trả đúng mái đó với `source: human, reviewed: true`. Đây là lần
  đầu nửa 3D của NO-619 chạy trên BE thật; nó chạy trên mã đã rút nên không tính là kết quả của `main`.
- Hai lỗi của chính bài kiểm ấy lộ ra và được sửa ở AppFront (`page.waitForFunction` bị CSP của nginx chặn; mức chờ
  60 giây quá ngắn cho nhà nhiều tầng).
- NO-625 đã đo trên dữ liệu thật (cùng cách tính của `roof_outline`): bốn tầng bị `split` đều là **hai khối lớn**, khối
  nhỏ chiếm 21–47 % diện tích, cách khối lớn 3–7 m; DS-466 và DS-571 còn mang `MULTIPLE_PLANS` (một hình chứa hai mặt
  bằng). Từ chối là đúng; không có mảnh vụn dưới 2 % nào để bỏ theo M-01.

## Nợ và việc chưa làm

- NO-624 — **Mở lại, đổi chủ.** (Cập nhật: đã áp lại ở NHA-10g, đóng khi AppFront PR 119 và AppBack PR 130 vào nhánh chính — `changes/NHA-10g.md`.) BE không được phát mái bằng nhiều tấm cho tới khi trang 3D dựng mái bằng nhiều tấm
  không qua CSG đồng phẳng (ví dụ hợp 2D đường bao các tấm rồi đùn). Chủ: bộ dựng mái của trang 3D (AppFront). P2.
  Bản sửa phía trang 3D ở AppFront PR 119 (đã gộp 2026-11-29, `30ded945`); khi nó vào `master` thì áp lại mã của `f6c4b738` và chạy
  lại DS-267 trên BE thật.
  **Đóng 30/11/2026** (NHA-22): đã đóng ở `changes/NHA-10g.md` khi BE 130 gộp (`a752bbdd`).
- NO-625 — **Đóng, không sửa ở bộ dựng mái.** Gốc là khâu tách hình (một hình hai mặt bằng) và máy thiếu phòng; xem
  `MULTIPLE_PLANS`. Phần việc còn lại chuyển sang NO-632.
- NO-632 — Bốn tầng mái thật (DS-466, DS-254, DS-571, DS-264; bảng của `changes/NHA-10e.md`) không có mái vì đường
  bao phòng tách thành hai khối lớn: hình chứa hai mặt bằng (`MULTIPLE_PLANS`, thấy ở DS-466 và DS-571) hoặc máy thiếu
  phòng ở giữa. Chưa có lát nào nhận việc tách một hình thành từng mặt bằng trước khi đọc tầng. Chủ: khâu đọc bộ hồ
  sơ (tách hình). P2. Mở.
- NO-630 — Trang 3D khoá luồng chính hàng chục giây khi cộng CSG các tấm mái, và treo với một số hình; chưa đo mái
  dốc nhiều chữ nhật (đã cho phát từ NHA-02) có ca tương tự hay không. Chủ: bộ dựng mái của trang 3D (AppFront). P2. Mở.
- NO-631 — Trang 3D mở ở một tầng với "Tường: cắt", nên mái của tầng khác không hiện. Bài kiểm có đường dự phòng chọn
  mái qua đầu dò; chưa kiểm người dùng tìm mái để bấm "Duyệt mái" ra sao. Chủ: trang 3D (AppFront). P2. Mở.
- NO-619 — vẫn mở một phần: trên mã của `main` chưa bộ hồ sơ thật nào có mái.
  **Đóng 30/11/2026** (NHA-22): đã đóng ở `changes/NHA-10g.md` khi BE 130 gộp (`a752bbdd`).

## Kiểm chứng và giới hạn

- Nhánh này so với `main` chỉ khác tài liệu; mã, test và tệp golden đã trả về đúng `main`, nên không chạy lại cổng.
- Mỗi phép thử dựng hình chạy một lần trên một máy (Chrome headless, RTX 4050 đang bị container ML giữ 3,2/6 GB);
  các con số giây là quan sát thô, không phải phép đo hiệu năng.
- "Treo" nghĩa là không trả lời trong thời gian theo dõi (100–180 giây); không biết nếu chờ lâu hơn nó có xong không.
