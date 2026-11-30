# NHA-32 — cốt bản vẽ lệch tầng có sẵn (T-05 `existingFloor`) và `LevelSource` một định nghĩa

Đóng NO-593 (`changes/NHA-06b.md`). Thiết kế: `docs/thiet-ke-bo-ho-so.md` §2.E "Tầng có sẵn" (không tự đổi cốt; lệch
quá 250 mm thì `LEVEL_SOURCE_CONFLICT` ở bước duyệt, sửa ở màn Quản lý tầng), §3 nhóm T dòng T-05 (Cảnh báo, ≤ 250 mm,
kiểm lúc đề xuất), §2.D mục 5 (`LevelSource` một định nghĩa ở miền, thêm `elevation`, `roofPlan`; dây suy từ miền,
`dims` giữ chỗ).

## Kế hoạch (viết trước mã)

1. **Mã trên dây: dùng lại T-05, không thêm `QuestionCode`.** Vi phạm luật ghép đi trên dây theo mã luật
   (`RuleHitOut.code`, FE nhận `^[TM]-\d{2}$`), như T-02 thay `STOREY_COUNT_CONFLICT` và T-06 thay
   `UNIT_SYSTEM_UNSURE`. `LEVEL_SOURCE_CONFLICT` của thiết kế chính là T-05, nên cốt lệch tầng có sẵn là một T-05 mức
   cảnh báo, số liệu `(cốt bản vẽ, cốt tầng có sẵn, "existingFloor")` — dấu cuối theo mẫu `M-06 (…, "sloped")` để FE
   viết câu riêng (không bảo "chọn nguồn", vì không có `Conflict` để chọn).
2. **Luật thuần** `rules.t05_existing_floor` dùng lại `t05_sources` (cùng dung sai 250 mm của bảng `RULES`).
3. **Đề xuất**: `propose_building(existing=…)` (hình → cốt đang lưu của tầng có sẵn được gán) so trên cốt **đang hiệu
   lực** (số người duyệt nhập > nguồn đã chọn > máy): nhập đúng cốt tầng có sẵn thì cảnh báo hết. `decisions.decide`
   chuyển tiếp. `building_read.load_inputs` đọc thêm một câu SQL (hình chưa loại, đích `floor`, tầng chưa xoá, không
   phải mặt cắt).
4. **N60 không cần mã mới**: `_settled` → `blockers` đã chặn mọi cảnh báo chưa xem (422 `building.warnings`); xác
   nhận rồi cốt tầng có sẵn vẫn giữ nguyên (`_create_floors` chỉ tạo tầng mới).
5. **`LevelSource`**: định nghĩa duy nhất `packages/domain/drawing_set/heights.LevelSource` (7 giá trị theo thứ tự ưu
   tiên). Bỏ `heights.HeightSource` (bản sao). `building.Source = Literal["reviewer", LevelSource]`; dây
   `schemas.LevelSource = Literal[<miền>, "dims"]`; `building_schemas.BuildingSource = Source`.
6. **Test trước**: `test_rules` (biên 250/251 mm, số liệu), `test_building` (tầng có sẵn lệch → T-05; nhập cốt khớp →
   hết), route DB thật `test_set_building_decisions` (route đọc trả T-05 đúng khoá, N60 422 rồi 200 sau khi xem, cốt
   tầng có sẵn không đổi).
7. **AppFront trước** (PR riêng): câu tiếng Việt cho T-05 `existingFloor`; `HOUSE_LEVEL_SOURCES` thêm `roofPlan`,
   `elevation` cho khớp enum dây. Rồi xuất lại `openapi.json`, ghim `APPFRONT_SHA` vào đầu nhánh FE.

## Không làm

- Không so tầng **mới** với các tầng có sẵn khác của dự án (tầng mới ở cùng cốt tầng có sẵn vẫn chồng lên): NO-780.
- Không thêm mã vào `QuestionCode` (N52): các mã câu hỏi mới của thiết kế đã thành mã luật trên `violations`.
- Không đổi cốt tầng có sẵn ở N60 (thiết kế: người dùng sửa ở màn Quản lý tầng).

## Kết quả

- `packages/domain/drawing_set/rules.py`: `t05_existing_floor`, `EXISTING_FLOOR`.
- `packages/domain/drawing_set/building.py`: tham số `existing`, T-05 trên cốt đang hiệu lực; `Source` suy từ
  `heights.LevelSource`.
- `packages/domain/drawing_set/decisions.py`, `apps/api/drawing_sets/building_read.py`: chuyển `existing`;
  `_existing_levels` (một câu SQL).
- `packages/domain/drawing_set/heights.py`: `LevelSource` một định nghĩa, bỏ `HeightSource`.
- `apps/api/drawing_sets/schemas.py`, `building_schemas.py`: enum dây nhập từ miền.
- `apps/api/drawing_sets/confirm.py`: chỉ docstring `_create_floors`.

**Hợp đồng** (`docs/contracts/openapi.json`): `LevelSource` thêm `roofPlan`, `elevation` (thứ tự đổi theo ưu tiên);
`BuildingSource` không đổi. Thêm giá trị vào enum phản hồi, FE giải `elevationSource`/`heightSource` của N52 là chuỗi
tự do nên không vỡ; máy chưa bao giờ gán hai giá trị mới cho tầng N52.

## Trạng thái cổng

GATE_PLACEHOLDER

## Nợ và việc chưa làm

- NO-780 — Tầng **mới** của bộ chưa được so với các tầng có sẵn khác của dự án (T-01 "kể cả so với tầng có sẵn"):
  dự án đã có tầng ở cùng cốt thì tầng mới vẫn chồng lên. Phần còn lại của NO-593. Chủ: lát nhóm T sau (chưa có mã).
  P2. Mở.
- NO-781 — Cốt tầng có sẵn đọc lúc tính đề xuất (chặng 1 của N60), không đọc lại dưới khoá ở chặng 3: người khác sửa
  cốt tầng đó ở màn Quản lý tầng giữa hai chặng thì N60 vẫn xác nhận theo khoá cảnh báo cũ. Không mất dữ liệu (N60
  không ghi cốt tầng có sẵn). Chủ: `confirm.py`. P3. Mở.
- NO-782 — `HOUSE_LEVEL_SOURCES` của AppFront vẫn là bản chép tay enum dây `LevelSource` (hai repo không nhập được
  nhau); không cổng nào so hai tập. Chủ: cổng hợp đồng. P3. Mở.
- NO-783 — Bộ chưa từng nhận quyết định (`building` NULL, client cũ) xác nhận không qua đề xuất nên không có T-05 tầng
  có sẵn, như mọi luật khác. Chủ: không ai (client hiện tại luôn gửi `building`). P3. Mở.
