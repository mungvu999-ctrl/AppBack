# NHA-10f — mái bằng trên đường bao nhiều chữ nhật (NO-624)

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §2.C Câu 2, dòng "Mái bằng chữ L/T/U" (nhận có điều kiện). Nhánh tách từ `main`
(`4b65f15f`). Lát do một sub-agent review chọn theo luật của chủ dự án (2026-11-27), sau kết quả NHA-10e: 2/8 tầng mang
mái của bộ hồ sơ thật bị từ chối chỉ vì mái bằng nằm trên đường bao chữ L.

## Thay đổi

- `packages/domain/spatial/roof_build.py`: `roof_nodes` chỉ còn từ chối **mái một dốc** trên nhiều chữ nhật. Mái bằng
  nhiều chữ nhật là mỗi chữ nhật một `roof-segment` `flat` cùng cao độ; không có nhánh riêng nào cho nó.
- `apps/api/drawing_sets/assembly.py`: `_SINGLE_FACE` còn `{"shed"}`, nên `build_roof` dựng mái bằng chữ L/T/U và vẫn
  trả `ROOF_SHAPE_COMPLEX` cho mái một dốc nhiều chữ nhật (thiết kế để "Sau").
- `packages/vision/roofs/tests/data/roof_golden.json`: thêm ca `l_flat` (2 tấm) và `u_flat` (3 tấm); AppFront chép
  nguyên văn tệp này.
- `docs/thiet-ke-bo-ho-so.md` dòng 190: ghi điều kiện đã đạt.
- Không đổi hợp đồng, migration hay dữ liệu đã lưu. Mái đã ráp không bị dựng lại; tầng từng bị từ chối chỉ có mái khi
  có lượt chạy hay lượt ghi mới làm tác vụ ráp xét lại.

## Điều kiện của thiết kế: dựng hình thật

Thiết kế chỉ cho nhận mái bằng chữ L/T/U khi có fixture dựng hình thật chạy đúng, vì lượt thử ở NHA-02 (dựng từng tấm
riêng) cho hai mặt trùng khít ở vùng chồng. Lần này dựng qua trang 3D thật của AppFront (`e2e/nha10/house-roof.spec.ts`,
ca `l_flat` và `u_flat`, nhánh `test/nha-10f-flat-l-roof`): bộ dựng mái của Pascal cộng CSG các tấm; ảnh nhìn từ trên
của cả hai ca là **một tấm liền**, không có vệt hay đường nối ở vùng chồng, trang không ném lỗi. Bài kiểm golden của
AppFront (`roofGolden.test.ts`) cho hai ca mới đọc ngược y nguyên (0 lệnh).

## Trên BE thật (stack `nha10`, ML thật trên GPU)

Hai tệp mã của lát này được chép vào container `api`, `worker`, `beat` của stack rồi chạy lại bộ DS-267 ba lượt bằng
`e2e/fullstack/houseset.fullstack.ts`:

- Cả ba lượt: hai tầng mang mái của DS-267 đều `BUILT` (trước lát này: `ROOF_SHAPE_COMPLEX`). Trang 3D nhận 2 mái,
  5 `roof-segment`.
- Lượt ba đi hết phần duyệt: mái `source: ai, reviewed: false` → chọn mái → "Duyệt mái" → "Bạn đã duyệt" → lượt tự lưu
  `PUT …/spatial/layer` 200 → mở lại, N15 trả đúng mái đó với `source: human, reviewed: true`. Đây là lần đầu nửa 3D
  của NO-619 chạy trên BE thật.
- Bước cuối của bài kiểm (chọn lại mái sau khi mở lại) không qua: trang 3D treo ở lần mở thứ hai (NO-630).
- Hai lượt đầu lộ hai lỗi của chính bài kiểm, đã sửa trong nhánh AppFront: `page.waitForFunction` bị CSP của nginx
  chặn, và mức chờ 60 giây quá ngắn cho lần mở đầu của nhà năm tầng.

## Kiểm chứng

- Test viết trước: 4 test đỏ trước khi sửa mã (`test_flat_roof_spans_several_rects`, hai test golden,
  `test_build_roof_puts_a_flat_roof_on_an_l_shaped_floor`), xanh sau khi sửa. Ca mái một dốc chữ L vẫn bị từ chối.
- Cổng nhanh (`bash tools/verify/run.sh verify --fast`) trên trạng thái cuối: **đạt** sáu bước đã chạy (ruff format,
  ruff check, mypy --strict, lint-imports, pytest bị ảnh hưởng 205 tệp test, openapi); độ phủ tập file bị chạm dòng
  100 % · nhánh 100 %. Cổng đầy đủ để CI.
- Review (code-reviewer): không có CRITICAL/HIGH. Đã xử lý: dòng thiết kế trái với mã, thêm ca ba tấm `u_flat`, ảnh
  chụp của ca e2e chờ hình dựng xong. Review xác nhận không chỗ nào khác giả định mái bằng chỉ có một tấm
  (`_ridge_hits`, trần nút của `Roof`, bộ chấm mức 3, bộ đổi mái của AppFront).

## Nợ và việc chưa làm

- NO-624 — **Đóng** cho mái bằng. Phần "một dốc" trong dòng nợ gốc không làm: thiết kế xếp shed nhiều khối vào "Sau".
- NO-619 — nửa 3D đã chạy trên BE thật tới hết bước lưu và đọc lại từ BE; còn bước kiểm thẻ sau khi mở lại, chờ NO-630.
- NO-630 — Trang 3D treo khi mở lại dự án của DS-267 (8 tầng kể cả mặt cắt, 112 tường, 147 đồ đạc) trên máy thử: hai
  lần treo ở lần mở thứ hai (lệnh hỏi đầu dò không trả lời), một lần sập tab ở lần mở đầu của một phiên khác. Lúc đó
  GPU đang bị container ML giữ 3,2/6 GB; chưa tách được nguyên nhân là trang hay là thiếu bộ nhớ. Chủ: trang 3D
  (AppFront). P2. Mở.
- NO-631 — Trang 3D mở ở một tầng với "Tường: cắt", nên mái của tầng khác không hiện. Bài kiểm có đường
  dự phòng chọn mái qua đầu dò; chưa xem lượt thật đi đường nào, và chưa kiểm người dùng tìm mái để bấm "Duyệt mái"
  ra sao. Chủ: trang 3D (AppFront). P2. Mở.
- Chưa có ca chữ T cho mái bằng (chữ L và chữ U có); bộ dựng không phân biệt hình nên rủi ro thấp.
- Ảnh tĩnh không cho thấy nhấp nháy theo thời gian; bài e2e chỉ đếm node và bắt lỗi ném ra, hình có sạch hay không
  là do người nhìn hai ảnh đính kèm.
- NO-625, NO-626 (6/8 tầng còn lại không có mái) vẫn mở.
