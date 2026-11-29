# NHA-10g — mái bằng trên đường bao nhiều chữ nhật (NO-624), áp lại sau khi trang 3D dựng được

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §2.C Câu 2, dòng "Mái bằng chữ L/T/U" (nhận có điều kiện: bộ dựng hình thật phải
dựng đúng các tấm `flat` chồng nhau). NHA-10f đã thử đúng thay đổi này rồi rút lại vì trang 3D treo khi cộng CSG các
tấm đồng phẳng. Điều kiện ấy nay được đáp ứng ở AppFront PR 119 (nhánh `fix/no-624-flat-roof-merge`): mái gồm toàn tấm
bằng thẳng trục, cùng cao độ và độ dày được dựng thẳng từ hợp các hình chữ nhật, không qua CSG.

**PR này phụ thuộc AppFront PR 119. Không gộp trước khi PR 119 vào `master` và `tools/contract/APPFRONT_SHA` (tệp được
bảo vệ, do người điều phối đổi) trỏ tới một commit có nó:** `deploy.yml` dựng ảnh `web` từ ghim ấy, nên gộp sớm thì
bản triển khai phát mái bằng nhiều tấm cho một trang 3D còn treo.

## Thay đổi

- `packages/domain/spatial/roof_build.py`: `roof_nodes` phát mỗi chữ nhật một `roof-segment` `flat` cùng cao độ. Chỉ
  còn mái một dốc (`shed`) bị từ chối trên nhiều chữ nhật.
- `apps/api/drawing_sets/assembly.py`: `_SINGLE_FACE` chỉ còn `shed`, nên `build_roof` không trả `ROOF_SHAPE_COMPLEX`
  cho mái bằng trên đường bao 2–n chữ nhật nữa.
- Test viết trước ở NHA-10f, giữ nguyên: `test_flat_roof_spans_several_rects`,
  `test_build_roof_puts_a_flat_roof_on_an_l_shaped_floor`, hai ca golden `l_flat` và `u_flat`
  (`packages/vision/roofs/tests/data/roof_golden.json`).
- Mã, test và golden lấy nguyên từ commit `f6c4b738` (nhánh của PR 129); chỉ sửa một câu docstring từng nói trang 3D
  "cộng CSG" các tấm. Không đổi hợp đồng, OpenAPI hay migration.

## Kiểm chứng

- Cổng nhanh (`bash tools/verify/run.sh verify --fast`): **đạt** sáu bước đã chạy — ruff format, ruff check,
  mypy --strict, lint-imports, pytest bị ảnh hưởng (205 tệp test; độ phủ tập file bị chạm dòng 100 % · nhánh 100 %),
  openapi. Cổng đầy đủ để CI.
- Chạy thật bộ DS-267 (chín trang) qua trình duyệt trên stack `nha10`, ML trên GPU, bằng bài
  `e2e/fullstack/houseset.fullstack.ts` của AppFront (bản của AppFront PR 118): **đạt**, hai lượt (8,3 và 6,1
  phút). Ở cả hai lượt, hai tầng mang mái đều có mái: một mái bằng 2 tấm và một mái bằng 3 tấm (chính mái từng làm trang 3D treo ở
  NHA-10f). Bài kiểm mở trang 3D của dự án, thấy mái do máy dựng, bấm "Duyệt mái", tải lại vẫn "Bạn đã duyệt"; trong
  DB mái 2 tấm là `source: human, reviewed: true`, mái 3 tấm còn `source: ai, reviewed: false` (bài chỉ duyệt một mái).
- Cách đưa mã lên stack: ảnh `api`/`worker`/`beat` của `main` `5c7f7bd5`, chép đè hai tệp `.py` của lát này vào
  container rồi khởi động lại; `web` nhận bản `pnpm build` của nhánh PR 119 (lượt 1 ở `1b0d555c`, lượt 2 ở
  `b015276b`) chép vào thư mục nginx phục vụ. Không dựng lại ảnh Docker, nên đây không phải ảnh mà CI hay bản triển
  khai sẽ dựng.

## Giới hạn

- Mới một bộ hồ sơ thật (DS-267) có mái bằng nhiều tấm; sáu bộ còn lại của NHA-10e không đổi kết quả vì chúng hỏng ở
  khâu khác (NO-626, NO-632).
- Trang 3D chỉ bỏ CSG khi mọi tấm của mái đều bằng, thẳng trục, cùng cao độ và độ dày, không phụ kiện khoét mái, không
  mái khác cùng tầng chồng lên. Mái BE phát thoả các điều kiện này; người dùng sửa mái (thêm ống khói, cửa mái, xoay
  một tấm) thì mái quay về đường CSG và có thể đứng hình trở lại (NO-633).
- Review (python-reviewer, 2026-11-29): không CRITICAL/HIGH. MEDIUM "độ đua của mái bằng nhiều tấm chìa ra ở góc
  trong" không sửa: các tấm chồng lên nhau và cùng độ đua, nên dải chìa của một tấm hoặc nằm dưới tấm khác, hoặc trùng
  dải chìa đúng của đường bao; mái bằng do BE dựng có độ đua 0. Ba LOW về test (mái bằng xoay, chữ T/U ở test ráp)
  để nguyên.
- Không đo trên máy yếu hơn; thời gian mỗi lượt gồm cả pipeline ML của chín trang.
- Nhánh này đã gộp nhánh của PR 129 (NHA-10f, chỉ tài liệu) để sửa luôn dòng 190 của thiết kế và trạng thái NO-624 ở
  `changes/NHA-10f.md`. Gộp PR 129 trước PR này.

## Nợ và việc chưa làm

- NO-624 — **Đóng khi PR này và AppFront PR 119 cùng vào nhánh chính** và `APPFRONT_SHA` đã trỏ tới commit có PR 119.
- NO-619 — đóng cùng lúc: "Duyệt mái" đã chạy trên BE thật với một bộ hồ sơ thật có mái.
- NO-633 — Mái bằng nhiều tấm mà người dùng gắn phụ kiện khoét mái (ống khói, cửa mái, cửa trời) quay về đường CSG
  và làm trang 3D treo. **Đã tái hiện và có bản sửa ở AppFront PR 120** (xếp chồng lên PR 119): ca e2e đặt cửa trời
  lên mái ba tấm của DS-267 làm trang ngừng trả lời khi chưa sửa, qua 12/12 lượt khi đã sửa. Đóng khi PR 120 vào
  `master`. Nên gộp 119 → 120 → PR này.
- NO-630 — còn mở cho mái dốc nhiều chữ nhật và mái bằng lệch trục hoặc khác độ dày.
- NO-683 — Review gác cổng AppFront PR 119 (2026-11-29, APPROVE WITH COMMENTS): hai P2 đã sửa ở `1e5c2d7e` (phép
  kiểm mái chồng cộng phần đua; đường nhanh có chặn lỗi và hình hỏng). Còn lại: `buildFlatRoofUnionGeometry` trong
  `roof-system.tsx` không có test (nhánh lùi về CSG, nhóm vật liệu), vì tệp đó chỉ chạy được ở job `test-pascal` đang đỏ
  trên `master`; test đơn vị chỉ đo diện tích, không đo hướng pháp tuyến hay khung bao; e2e không xác nhận đã đi đường
  không CSG. Nguyên nhân gốc: phần quyết định nằm trong tệp tsx nặng. Chủ: trang 3D (AppFront). P2. Mở.
- NO-684 — Review gác cổng AppFront PR 120 (2026-11-29): P1 "mái có ván diềm cộng phụ kiện khoét thì biến mất" là
  sai (ván diềm đã có `uv2` từ `createGeometryFromFaces`); thêm ca e2e ván diềm + cửa trời, qua. Còn lại: chưa test nào
  khẳng định lỗ khoét có thật (diện tích mặt trên giảm, tia xuyên lỗ), chưa ca phụ kiện nằm trên đường nối hai tấm;
  `carveFlatRoofUnionSolids` không giải phóng hình khi ném lỗi giữa chừng (rò nhỏ); tấm vành tường vẫn dựng và khoét
  khi `withWalls=false`. Chủ: trang 3D (AppFront). P2. Mở.
- Bản chép `roof_golden.json` phía AppFront chưa có `l_flat`/`u_flat`; không bài kiểm tự động nào so hai bản. Chủ:
  AppFront. P3. Mở.
