# FIX-NO884 — cảnh báo ảnh bản vẽ nằm ngang (xoay 90°/270°), đóng NO-884 (06/12/2026)

Phiên điều phối giải nợ tồn đọng giao NO-884 (`changes/qa2-upload.md`, QA-03: ảnh xoay đúng 90° vẫn báo "Độ nghiêng
0,0°") kèm quyết định: mã mới trong `QUALITY_CODES` (mức attention) + số đo `orientationDeg`; heuristic hình học rẻ (hướng
dòng chữ, không OCR); nhãn tự do = xoay ảnh render đứng thật của DN-/DM-; DN3- và 39 bộ DW- giữ riêng để đo; không
commit dữ liệu ảnh, test đơn vị dùng ảnh tổng hợp nhỏ; chỉ cảnh báo, không tự xoay.

## Đã làm

- `packages/vision/quality/orientation.py` (mới): `orientation_gray` (ảnh xám cạnh dài ≤ 4.000 px) và
  `estimate_orientation` → `OrientationEstimate(quarter_turn, angle_deg, long_chars)`. Luật ở docstring module: chữ của
  dòng dài (≥ 5 ký tự) ở vùng giữa trang — dọc gấp ≥ 4 lần ngang và ≥ 50 ký tự → ảnh nằm ngang; chiều 90°/270° theo
  phía đỉnh chữ của dòng dọc (mép gồ ghề + dấu rời), chênh ≥ 3 lần mới báo, không thì để trống.
- `assess`: mã thứ tám `ORIENTATION_ROTATED` (nối cuối `QUALITY_CODES`, chỉ số bảy mã cũ không đổi), mức `attention`,
  vùng cả ảnh, `metrics = {"orientationDeg": 90.0 | 270.0}` khi rõ chiều, `{}` khi không. Ảnh đứng, lộn ngược, ảnh
  không chữ: không phát hiện. `apps/api/quality` không đổi: mã đi qua bộ lọc `QUALITY_CODES` như các mã khác.

## Số đo (mã sản phẩm, xoay thật 0/90/180/270° từng ảnh render mặt bằng)

Mỗi ảnh xoay thật 0/90/180/270° rồi chạy đúng `estimate_orientation(orientation_gray(...))` của mã này. "Đứng" = 0° + 180°
(không được báo), "nằm ngang" = 90° + 270° (cần báo). Góc chỉ chấm trên ảnh nằm ngang đã báo.

| Tập | Ảnh / bộ | Ảnh đứng bị báo nhầm | Ảnh nằm ngang được báo | Góc đúng / sai / để trống |
|---|---|---|---|---|
| dev DN-/DM- (chọn thông số) | 416 / 45 | 2/832 (0,24 %) | 240/832 (28,8 %) | 93 / 2 / 145 |
| DN3- (giữ riêng) | 144 / 18 | 0/288 (0 %) | 92/288 (31,9 %) | 42 / 0 / 50 |
| DW- (giữ riêng, đã xem để chọn dải mép) | 408 / 39 | 4/816 (0,49 %) | 254/816 (31,1 %) | 94 / 3 / 157 |

DW- có 410 ảnh, bỏ 2: DW-474 vượt trần (`IMAGE_TOO_LARGE`), DW-856 thiếu tệp render. Thời gian một ảnh: `estimate_orientation`
trung vị 0,09 s, p95 0,18 s, tối đa 0,32 s; `orientation_gray` tối đa 0,09 s. **180° không tách được khỏi 0°**: ảnh lộn
ngược không báo (chủ ý, tính trong cột "đứng").

Thông số (5 ký tự, 4 lần, 50 ký tự, 3 lần, 4.000 px) chọn trên dev DN-/DM- (24 + 21 bộ). Dải bỏ mép 12 % thêm **sau
khi** xem ca báo nhầm của DW- (tờ dọc có dải khung tên chữ xoay dọc ở mép dưới: DW-438 báo nhầm 13 ảnh, DW-514 2), nên số
DW- của luật này không còn hoàn toàn độc lập; DN3- là tập giữ riêng sạch duy nhất. Không dải đó (đặc trưng mô phỏng, chưa
qua lượt xoay thật): ảnh đứng báo nhầm dev 1/416, DN3- 3/144, DW- 16/408; phát hiện 49 %, 47 %, 43 %.

Đã thử và bỏ (số trong PR): (a) xác suất bốn lớp đỉnh chữ (trên/phải/dưới/trái) — tách 180° không đủ tin, ở mức báo
nhầm ≤ 0,5 % chỉ bắt ~19 % ảnh nằm ngang; (b) đo ở bản làm việc 2.000 px — chữ ~9 px, kém hơn. Lỗi đã gặp khi làm: dấu rời
nằm giữa hai dòng cách đều từng được gán cố định cho một phía → lệch theo hướng ảnh (phép đo không đẳng biến với phép xoay);
đã sửa (bỏ dấu đó), test tổng hợp kiểm cả bốn góc.

## Lệch khỏi prompt

- `orientationDeg` **chưa lên dây** và **không** xuất lại `openapi.json`: `ImageQualityMeasurementSchema` của AppFront
  (`src/api/schemas/quality.ts`) là `.strict()`, thêm trường vào `measurement` làm H1 đỏ ở `APPFRONT_SHA` đang ghim và làm
  hỏng màn chất lượng với mọi ảnh. Số đo nằm ở `Finding.metrics` (nội bộ); mã mới thì an toàn (FE nhận `code` tự do, hiện
  "Phát hiện chưa có mô tả"). Đưa trường lên dây: NO-895 rồi NO-897 (phiên điều phối đồng ý cách này 06/12/2026).
- 180° không báo (phương án dự phòng của quyết định): đỉnh/chân chữ trên dòng ngang không đủ tin.

## Trạng thái cổng

Phạm vi kiểm: ruff, mypy, `test_orientation.py` (13 đạt) trong container; cổng đầy đủ — CI của PR.

## Nợ và việc chưa làm

- NO-884 — đã sửa một phần: ảnh nằm ngang được cảnh báo khi luật chắc chắn (~30 % ảnh nằm ngang trên DN3-/DW-, báo
  nhầm ≤ 0,5 %); phần còn lại → NO-893.
- NO-893 — `packages/vision/quality/orientation.py`: ~2/3 ảnh nằm ngang vẫn không được báo (DN3- 196/288 không báo), và
  ảnh lộn ngược (180°) không báo. Nguyên nhân gốc: chỉ dùng hướng dòng chữ dài ở vùng giữa trang, ngưỡng chọn để báo
  nhầm gần 0; trang ít chữ dòng dài hay chữ dọc nhiều không đủ bằng chứng, đỉnh/chân chữ ngang không tách được 0°/180°.
  Hướng: thêm bằng chứng không phụ thuộc chữ (khung tên, chiều dòng kích thước) hoặc mô hình nhỏ; đo trên DN3- như
  bảng trên. Chủ: `packages/vision/quality`. Mức P3 (review 06/12/2026 xếp P2 vì NO-884 không được ghi đóng trọn). Mở.
- NO-894 — `apps/api/quality/assessments.py` `_findings_out` sắp xếp bằng `QUALITY_CODES.index(code)` không chốt: bản
  API cũ hơn mã đã lưu (lùi phiên bản sau PR này, hay API cũ đọc dòng do worker mới ghi) gặp `ORIENTATION_ROTATED`
  → `ValueError` → 500 cho mọi lượt đọc chất lượng của tầng đó tới khi đo lại. Nguyên nhân gốc: thứ tự sắp xếp coi
  bảng mã là đóng. Hướng: mã lạ xếp cuối (khoá `(QUALITY_CODES.index(c) if c in … else len(…), c)`), lên trước mọi mã
  mới tiếp theo. Chủ: `apps/api/quality`. Mức P2 (review 06/12/2026, OPS-03). Mở.
- NO-895 — FE: (1) thêm `orientationDeg` (số 90/270, tuỳ chọn, `null` được) vào `ImageQualityMeasurementSchema`
  (`src/api/schemas/quality.ts`); (2) thêm `ORIENTATION_ROTATED` vào `IMAGE_QUALITY_FINDING_CODES` với nhãn tiếng Việt
  "Ảnh đang nằm ngang (xoay 90°)" ở `InputQualityGate` (hiện là "Phát hiện chưa có mô tả"). Nguyên nhân gốc: schema
  `.strict()` từ chối trường lạ, bảng nhãn chưa biết mã mới. Chủ: AppFront `src/api/schemas/quality.ts` +
  `screens/upload/InputQualityGate`. P3. Mở.
- NO-896 — FE (+ BE nếu cần thao tác mới): nút "Xoay 90°" cho ảnh bị cảnh báo; hiện "Tự động nắn" (#32) chỉ xoay góc nhỏ.
  Nguyên nhân gốc: quyết định chỉ cảnh báo, không tự xoay. Chủ: AppFront `InputQualityGate` + `apps/api/quality`. P3. Mở.
- NO-897 — BE: đưa `orientationDeg` lên dây trong `measurement` (90/270/null) **sau khi** NO-895 vào master AppFront và
  người điều phối nâng `APPFRONT_SHA`: thêm `MeasurementOut.orientation_deg`, lưu vào báo cáo, xuất lại `openapi.json`.
  Nguyên nhân gốc: thêm trường trước khi FE nới schema làm H1 đỏ và hỏng màn chất lượng. Chủ: `apps/api/quality`. P3.
  Mở, chặn bởi NO-895.
