# NHA-52 — lọc hộp mái "gần nằm trọn" (bậc nhỏ ở góc trong), đóng NO-760 (01/12/2026)

Chủ dự án yêu cầu "fix các nợ đi". NO-760 (`changes/NHA-29.md`) chờ một ngưỡng đo trên bộ thật trước khi đổi hình học
mái; lát này đo trước, rồi mới sửa.

## Đã làm

- **Đo trên đường bao thật** (mục dưới). Ngưỡng chọn: hộp chỉ thò khỏi một hộp khác ≤ 300 mm mỗi phía là bậc, không
  phải cánh.
- `packages/vision/roofs/rects.py`: `_drop_steps` bỏ các hộp cực đại như thế, xét hộp nhỏ trước, **chỉ khi** phần còn lại
  vẫn liền một khối và phủ thiếu/thừa ≤ 2 % (`_fits`, tách từ thân `roof_rects`, cùng phép kiểm M-08 và 2 % cũ). Ngưỡng
  `_STEP_MM = 2 * _CLOSE_MM`: cùng mức khe mà đường bao đã coi là nhiễu bề dày tường. Hình không có bậc nhỏ (L/T/U, chữ
  nhật, fixture vàng) không đổi.
- Test (`packages/vision/roofs/tests/test_rects.py`): bậc 150/200/300 mm ở góc trong chữ L cho đúng mái
  của chữ L không bậc (trước: ba mặt); ca phải giữ: bậc 400 mm (ba mặt), mấu thật sâu 1,2 m (hai mặt), dải 300 mm mà bỏ
  đi thì hở 4,8 % (hai mặt, chặn bởi `_fits`).

## Số đo

Dữ liệu (chỉ đọc, kịch bản và kết quả ở `F:/runs/nha-52-roofs/`, ngoài repo):

- **db**: bảng `floor_documents` của bản sao DB f14 ngày 27/11 (`F:/runs/dwglab/f14-db-backup-20261127.sql.gz`), tầng có
  phòng nguồn `ai`, bỏ tầng trùng hình: **542 tầng**. Đường bao mái dựng như `assembly.build_roof` (phòng có mái che,
  nới nửa bề dày tường). Nguồn là bản vẽ thật qua đường sản phẩm: phần lớn căn hộ của bộ `bench-3d` (`ch-*`, `cn-*`,
  `f-*`), chỉ **3 bộ nhà** (DN-244, DN-451, DN-602; 11 mặt bằng).
- **dxf**: tường thật của 30 bộ muc3 (`F:/runs/dwglab/muc3/building/*.json`), mỗi tầng hợp tường rồi lấp lỗ: 61 tầng.
  Phần lớn bị từ chối (`split` 34) nên chỉ 3 tầng có từ hai hộp trở lên; không hộp nào thò dưới 300 mm.

Mỗi hộp cực đại của một tầng có từ hai hộp: "độ thò" = mức nó thò khỏi hộp khác gần nhất, lấy phía thò nhiều nhất.
Trên 252 tầng db có phủ nhiều hộp được dựng (1001 hộp):

| Độ thò (mm) | 0–100 | 100–150 | 150–200 | 200–250 | 250–300 | 300–400 | 400–500 | 500–700 | 700–1000 | 1000–1500 | 1500–2000 | 2000–3000 | ≥ 3000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Số hộp | 2 | 19 | 19 | 15 | 20 | 57 | 28 | 71 | 89 | 273 | 124 | 127 | 157 |

| Độ thò | Số hộp | Số tầng | Phần chỉ hộp này phủ (% đường bao), trung vị / p90 / max | Tỉ lệ nằm trong hộp gần nhất, p10 / trung vị |
|---|---|---|---|---|
| < 300 mm | 75 | 56 | 0,32 / 1,36 / 6,9 | 0,94 / 0,97 |
| 300–600 mm | 133 | 79 | 0,96 / 2,76 / 10,4 | 0,87 / 0,94 |
| 600–1000 mm | 115 | 75 | 2,3 / 9,2 / 78,7 | 0,81 / 0,88 |
| ≥ 1000 mm | 683 | 251 | 5,7 / 33,5 / 96,9 | 0,47 / 0,77 |

Phân bố **không có khe** tự nhiên: ngưỡng chọn bằng mắt trên ảnh mẫu (`sample-lt300.png`, `sample-300-700.png`). 12/12
mẫu ngẫu nhiên dưới 300 mm là hộp gần trùng một hộp khác, chỉ khác một dải bậc mảnh ở mép; trong dải 300–700 mm phần lớn
vẫn là bậc nhưng đã có mấu thật (cửa sổ lồi, mấu 0,6–0,7 m), nên không lọc tới đó. Trên tầng nhà DN-244 f01 ba hộp thò
123/123/171 mm là ba mặt thừa.

**Trước/sau, cùng lệnh, cùng 603 tầng** (`measure.py before` trên `main`, `measure.py after` trên nhánh, `compare.py`):

| Nhóm | Tầng | Dựng được (trước → sau) | Tổng mặt mái | Tầng đổi |
|---|---|---|---|---|
| db | 542 | 339 → 339 | 1090 → 1024 | 56 (đều giảm mặt; 0 tầng đổi lý do từ chối; 0 tầng giữ số mặt mà đổi mặt) |
| dxf | 61 | 14 → 14 | 17 → 17 | 0 |

8/8 tầng đổi lấy ngẫu nhiên (`changed-sample.png`): hộp bị bỏ đều gần trùng một hộp còn giữ. Phần để hở do bỏ hộp bị
chặn ≤ 2 % đường bao bởi `_fits`, và thường nằm trong độ đua mái (300–450 mm).

Thước mái của NHA-10h (loại mái 9/20, recall mái dốc 3/19 trên DN3) chấm loại mái và cốt từ trang đọc, không gọi
`roof_rects` (`tools/bench` không nhập `packages.vision.roofs` hay `build_roof`): không đổi theo lát này, không chạy lại.

Lệnh (thay `<wt>` bằng worktree):

```
docker run --rm -v <wt>:/repo -v F:/runs/nha-52-roofs:/data -v F:/runs/dwglab/muc3/building:/muc3:ro -w /repo \
  -e PYTHONPATH=/repo --entrypoint python appback-api:dev /data/measure.py before|after
python -X utf8 -I F:/runs/nha-52-roofs/compare.py before-floors.json after-floors.json
```

## Giới hạn của phép đo

- Nhà có mái chỉ 11 mặt bằng; phần lớn đường bao là căn hộ. Phép lọc chỉ phụ thuộc hình đường bao, nhưng tỉ lệ bậc nhỏ
  trên nhà thật có thể khác (NO-860).
- Không có nhãn "bậc hay cánh": ngưỡng dựa trên ảnh mẫu và mức nhiễu tường sẵn có, không phải điểm cắt học từ nhãn.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.

| Bước | Trạng thái |
|---|---|
| cổng nhanh (ruff, mypy, lint-imports, pytest 51 tệp bị ảnh hưởng — 1447 đạt, phủ tệp bị chạm 100 % dòng/nhánh) | đạt |
| CI đầy đủ | xem PR |

## Nợ và việc chưa làm

- NO-760 (`changes/NHA-29.md`) **đóng**.
- NO-860 — Ngưỡng `_STEP_MM` (300 mm) đo chủ yếu trên đường bao căn hộ, chỉ 11 mặt bằng nhà có mái. Gốc: chưa có bộ nhà
  thật nào có nhãn mặt mái. Kiểm lại phân bố độ thò bằng `F:/runs/nha-52-roofs/measure.py` khi có thêm bộ nhà qua đường
  sản phẩm. Chủ: lát hình học mái (NHA-10x). P3. Mở.
