# NHA-50 — đóng NO-751 (nét mái ra việc nền) và NO-702 (một hệ đơn vị cho cả bộ) (01/12/2026)

Chủ dự án yêu cầu "fix các nợ đi".

## Đã làm

- **NO-751 đóng**: N59 (`set_review.replace_views`) không còn đọc tệp gốc hay chạy PDFium trên đường request. Nó chỉ
  bỏ `roofLines` cũ của hình đổi vùng (NO-750, như trước) và, khi sau lượt lưu còn hình mái chưa có `roofLines`, xếp
  task mới `drawing_set.roof_lines` **sau commit** (`jobs.send_roof_lines_after_commit`, `on_after_commit`, hàng
  `default`). Lõi `analysis.read_pending_roof_lines`: session ngắn lấy hình mái chờ đọc + khoá gốc PDF, trả kết nối,
  đọc bằng đúng `_RoofReader` của publish, rồi dưới khoá dòng bộ chỉ ghi cho hình **vẫn** là mái chưa có nét, cùng
  tệp/trang/khung như lúc đọc (lượt N59 xen giữa đổi vùng thì bỏ, lượt đó tự xếp lượt đọc mới). Lỗi kho tạm thời lan
  ra để hàng đợi thử lại (J02); hết lượt thì `on_failed` chỉ ghi log. `review_roof_lines` và `pdf_keys` của N59 bị xoá.
- Dây không đổi hình dạng (`roofLines` vốn tuỳ chọn, `openapi.json` không đổi). Đổi hành vi: thân 200 của N59 không
  còn mang `roofLines` của hình vừa xếp mái; nét ra ở lượt đọc N57 sau khi worker chạy (vài giây). `roofLines` không
  vào `readiness`, ráp mái hay M-10 (đã `grep`: chỉ `set_read`, `set_review`, `analysis` đọc khoá này), nên hình chờ
  đọc không làm tầng nào "Sẵn sàng" — y như hình đọc hỏng trước đây.
- **NO-702 đóng**: `building._unit_system` tách thành `count_units` (đếm cốt mét / chữ feet-inch) và `unit_system`
  (quyết từ số đếm). `set_analysis.solve_set` đếm **một lần** trên chữ mọi hình và trả số đếm; publish lưu vào hai cột
  mới `drawing_sets.units_metric`, `units_imperial` (migration `r20261201_nha_50`, expand thuần, nằm trên head duy nhất
  `r20261125_nha_06b`). `building_read.load_inputs` → `decide` → `propose_building(units=…)` dùng đúng số đó cho hệ
  đơn vị, T-06 và lọc `1,500`, nên màn loại hình và khối ngôi nhà (kể cả bản đóng băng của N60) không còn lệch nhau.
  Không lưu vào `building` JSONB vì N60 coi `building` NULL là "chưa có quyết định" (`confirm._phase_one`).
- Test: J01/J03/J06 của `read_drawing_set_roof_lines`, ghi bỏ hình đổi giữa chừng, lỗi kho thử lại; N59 xếp đúng một
  thông điệp và không mở PDF; NO-750 qua việc nền; publish lưu số đếm; `propose_building`/`solve_set` cùng quyết định;
  route đề xuất dùng số đã lưu; migration lên/xuống.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.

| Bước | Trạng thái |
|---|---|
| cổng nhanh (ruff, mypy, lint-imports, pytest cả bộ — 13270 đạt, migrate_check, openapi) trên `255e1c28` | đạt |
| CI đầy đủ | xem PR |

Lượt cổng nhanh đầu tiên: 13270 đạt, 1 lỗi teardown ở `test_common__C13[drawings_rerun_upload]` (Redis hết giờ kết nối
khi `flushdb`, không liên quan); lượt chạy lại trên cùng mã đạt hết.

## Nợ và việc chưa làm

- NO-850 — Bộ phân tích trước NHA-50 có `units_metric`/`units_imperial` NULL: đề xuất ngôi nhà của các bộ đó vẫn đếm
  hệ đơn vị trên mặt bằng + mặt cắt (cách cũ của NO-702). Nguyên nhân gốc: không backfill — cần đọc lại kết quả đọc
  của mọi trang từng bộ. Thực tế 50/50 bộ đã đo cùng `metric` ở cả hai cách. Chủ: `apps/api/drawing_sets`. P3. Mở.
- NO-851 — FE nhận `roofLines` của hình vừa xếp mái ở lượt đọc N57 sau đó, không còn trong thân 200 của N59 (NO-751).
  Màn duyệt muốn hiện nét ngay thì phải đọc lại N57 sau vài giây. Chủ: AppFront. P3. Mở.
