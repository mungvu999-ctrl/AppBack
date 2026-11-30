# NHA-16 — số hàng nghìn kiểu Mỹ không còn lật bộ feet-inch sang hệ mét

Nguồn: chạy thử feet-inch ngày 30/11/2026 trên 8 bộ PDF công khai của Mỹ (`F:\runs\dwglab\feet-inch\SMOKE.md`, ngoài
repo). §6 câu 11 của `docs/thiet-ke-bo-ho-so.md`.

## Nguyên nhân gốc

`building._unit_system` đếm mọi cốt mà `levels_from_texts` nhận là bằng chứng hệ mét. `levels.parse_level` nhận số không
dấu `[0-9]{1,2}[.,][0-9]{3}`, nên số hàng nghìn kiểu Mỹ `1,500`, `3,780`, `9,215` (bảng diện tích, khoảng cách) thành
"cốt 1,5 m". Hai bộ Carpinteria ra metric/imperial = 23/179 và 25/188 → T-06, độ tin 0,5; chỉ một `1,500` cạnh một
`10'-6"` là đủ lật cả bộ sang mét.

## Sửa

Chỉ ở phép đếm hệ đơn vị (`_unit_system`): cốt viết **không dấu, dấu phẩy, đúng ba chữ số** (`_THOUSANDS`) không tính
là bằng chứng mét — nó mơ hồ giữa cốt mét viết dấu phẩy và hàng nghìn. Cốt có dấu (`+3,600`, `±0.000`), cốt không dấu
viết dấu chấm (`3.600`) và cốt milimét vẫn tính. `levels.py` và mọi nơi khác dùng cốt (chiều cao tầng, mặt cắt, loại
trang) **không đổi**.

## Lệch khỏi yêu cầu

Lỗi thứ hai của bản chạy thử ("hoà thì chọn mét", `building.py` dòng `value = …`) **không sửa**: hoà số lượng là mơ hồ
thật, sản phẩm cho thị trường Việt Nam nên mặc định mét, và T-06 đã hỏi người duyệt với độ tin 0,5. Ca lật bộ trong bản
chạy thử là hệ quả của lỗi thứ nhất (một `1,500` bị đếm là mét); sửa gốc thì ca tối thiểu đó ra imperial 0,9. Hai bộ
Carpinteria thật **chưa chạy lại** sau sửa: còn chuỗi `4.303` (dấu chấm) được đếm là mét nên nhiều khả năng vẫn ra
imperial kèm T-06 ở độ tin 0,5 (suy từ `SMOKE.md`, chưa đo; review PR 143 P3 #2). Test
`test_metric_level_marks_still_count` ghi lại hành vi hoà.

## Test (viết trước mã)

`packages/domain/drawing_set/tests/test_building.py`: `test_us_thousands_are_not_metric_levels` (3 ca) và
`test_metric_level_marks_still_count`.

## Trạng thái cổng

Phạm vi kiểm: đầy đủ — chạm `packages/domain/**` (R-33b); cổng đầy đủ chạy trên CI.

| Bước | Trạng thái |
|---|---|
| `run.sh verify --fast` | đạt (mã thoát 0; lượt 1 hỏng E501 ở chú thích — sửa; lượt 2: bước 1–5, 8 đạt, pytest 68 tệp 2298 đạt, cov `packages/domain`) |

## Nợ và việc chưa làm

- NO-695 — Độ dốc mái trên bản vẽ Mỹ thường vẽ thành tam giác với `4` và `12` là hai chữ riêng; bản chạy thử không thấy
  chuỗi `x:12` nào trong lớp chữ nên `parse_slope` chưa được thử trên bản vẽ thật. Chủ: NHA-01 (`feet_inch.py`). P3. Mở.
