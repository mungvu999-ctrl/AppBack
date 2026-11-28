# NHA-11a — chồng tầng XY lúc ráp nhà, lưu kết quả, kiểm luật nhóm X

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §2.B đoạn cuối, §3 "Nhóm X", §5 "Để đợt sau". Chỉ backend.

## Kế hoạch (viết trước mã)

1. **Bộ chuyển** `packages/vision/stacking/floors.py` (thuần): lớp tầng (mm) → `FloorObservation` bằng cách vẽ tường
   (đường tâm, đúng bề dày) lên mặt nạ 25 mm/px trong **một khung chung của cặp tầng**, nên dịch ảnh = dịch thế giới.
   Trục có nhãn → bong bóng ở hai đầu trục; ô thang = phòng `stairwell` (không có thì đồ `stair`). Lớp không có cột.
   Khung cặp vượt 50 m mỗi chiều (đầu vào lạ/độc) hay lớp không tường → không trả lời. `stack_floors` gọi `stack_pair`.
2. **Ráp**: `apps/api/drawing_sets/stacking.py::stack_sets` chạy ngay sau `assemble_sets` trong lịch
   `drawing_set.assemble`. Mỗi bộ `confirmed`: tầng thật (bỏ dòng mặt cắt `is_section`, hình `section`) xếp theo cốt,
   từng cặp liền nhau; cặp chỉ tính lại khi `revision` tài liệu của hai tầng đổi (idempotent). Tính hình ngoài khoá, trong
   `to_thread`; ghi dưới khoá dòng bộ. Một cặp hỏng chỉ ghi log, không chặn cặp khác hay mái (mái đã ráp trước đó).
3. **Lưu**: `drawing_sets.building.stacking[<levelRef tầng trên>]` = `{lowerRef, revisions, shiftMm, confidence, basis,
   conflict, hits, unchecked}` — cạnh `building.assembly`, không migration, không trường dây mới.
4. **Luật** (`packages/domain/drawing_set/stacking.py` đo, `rules.py` mức): X-01 (bề sâu vượt > 1 500 mm), X-02 (tường
   `loadBearing` tầng trên có tường dưới trong 150 mm ≥ 70 %; tầng trên không có tường chịu lực thì dùng tường bao),
   X-03 (IoU thang ≥ 0,5, chỉ khi cả hai tầng có thang), X-06 (không trả lời, độ tin < 0,7 hay có xung đột). Đều là
   Cảnh báo. X-01…X-03 chỉ kiểm khi X-06 đạt. **Chưa kiểm được**: X-04 (cần bộ dò thang NO-528), X-05 (lớp không mang
   nhãn thông tầng) — ghi trong `unchecked`.
5. **Để NHA-11b**: trường dây (`SetBuildingOut.stacking`, OpenAPI, zod `.strict()` của FE), FE áp `shiftMm` làm căn
   ban đầu của tầng, người dùng chỉnh/ghi đè độ dời, mái tầng thấp (NHA-12) đọc X-06.

## Đã làm

- `packages/vision/stacking/floors.py` (mới): `frame`, `observe`, `stack_floors` — bộ chuyển ở mục 1 của kế hoạch.
- `packages/domain/drawing_set/stacking.py` (mới): `FloorStack`/`StackConflict` (hình dạng lưu), `stair_boxes`,
  `overhang_mm` (X-01), `support` (X-02), `stair_iou` (X-03), `check_pair`. `rules.py`: mục X-01/02/03/06 trong `RULES`
  và hàm `x01_overhang`, `x02_support`, `x03_stairs`, `x06_shift`.
- `apps/api/drawing_sets/stacking.py` (mới): `stack_sets` (chọn cặp → tính trong `to_thread` → ghi dưới khoá dòng bộ),
  mỗi lượt tối đa 10 cặp. `jobs.assemble_drawing_sets` gọi nó sau `assemble_sets`, log `drawing_sets_stacked`.
- `apps/api/drawing_sets/assembly.py`: tách `latest_run()` (câu LATERAL dùng chung với lô chồng tầng), `FLOOR_MODES`
  thành công khai. Không đổi hành vi ráp mái (M-11), không sửa `merge.py`, `runs.py`, phần dựng trang của `jobs.py`.
- Test viết trước mã: `packages/vision/stacking/tests/test_floors.py`, `packages/domain/drawing_set/tests/
  test_stacking.py`, `apps/api/drawing_sets/tests/test_set_stacking.py` (Postgres thật: độ dời lưu đúng, chạy lại không
  đổi, `revision` đổi → tính lại một lần, tầng hỏng không chặn cặp khác, bỏ dòng mặt cắt, chờ tầng đang chạy, vi phạm
  X-02 lưu, tầng chưa có tài liệu → X-06, bỏ mục cũ, trần lô/trần dòng, bộ rời `confirmed` → `SKIPPED`, hai lượt song
  song, test khói hàm lịch). Factory mới `packages/testing/factories/stacking.py` (căn nhà mẫu dời được);
  `make_floor_document` nhận thêm `axes`.

## Lệch khỏi prompt

1. Kết quả nằm ở `building.stacking[<levelRef tầng trên>]`, **cạnh** `building.assembly` chứ không trong nó:
   `building.assembly` chỉ có mục cho tầng mang mái (thường chỉ tầng trên cùng) và `FloorAssembly` cấm khoá lạ (NO-600).
2. Cặp tới lượt theo `revision` tài liệu hai tầng (không theo id lượt chạy): tài liệu là thứ phép chồng đọc. Lượt ghi mái
   làm tăng `revision` nên cặp chạm tầng có mái tính lại một lần sau lượt ráp đầu (kết quả như cũ).
3. X-01…X-03 chỉ kiểm khi X-06 đạt (độ dời sai sẽ báo nhầm); khi đó chúng nằm trong `unchecked`.
4. Không có trục có nhãn trong tài liệu tầng thật (pipeline chưa ghi `axes`) nên đầu mối lưới thường câm: độ tin thực tế
   0,7–0,8 (dưới mức "hai nguồn" 0,9), xem số đo dưới.

## Đo trên tầng thật

Stack compose `nha10` (`nha10-postgres-1`, chỉ `SELECT`): bộ `confirmed` duy nhất có ≥ 2 tầng là DS-466 (4 tầng, không
trục, không phòng thang). `stack_floors` + `check_pair` trên tài liệu tầng đã lưu:

| Cặp (floor_pk) | Độ dời (mm) | Độ tin | Ghi chú |
|---|---|---|---|
| 65 → 66 | (0, 350) | 0,791 | đáp án `truth/DS-466.json` tầng 1→2: (0, 338) — lệch 12 mm |
| 66 → 67 | (25, 0) | 0,775 | không có đáp án |
| 67 → 68 | (0, 0) | 0,799 | X-01: tầng trên nhô 3 128 mm (chưa soát là ban công thật hay phòng vẽ thừa) |

Mỗi cặp 1,9–3,6 giây CPU. X-03 "chưa kiểm được" ở cả ba cặp (không có phòng `stairwell`). Một bộ, ba cặp: chưa kết luận
được độ chính xác (NO-522 vẫn mở).

## Để NHA-11b

1. Trường dây `SetBuildingOut.stacking?` (map `levelRef` → `{lowerRef, shiftMm, confidence, basis, conflict, hits,
   unchecked}`; bỏ `revisions` khỏi dây), `run.sh openapi`, nới zod `.strict()` `SetBuildingSchema` của FE cùng lúc
   (cùng gói với NO-595), cập nhật `APPFRONT_SHA`.
2. FE áp `shiftMm` làm căn ban đầu của tầng trên (`floorAlignment.ts`), chỉ khi không có X-06; X-06 thì để người dùng
   tự căn và hiện cảnh báo.
3. Người dùng chỉnh/ghi đè độ dời: cần chỗ lưu độ dời người duyệt và luật "không ghi đè" kiểu M-11 cho lượt quét.
4. Màn duyệt hiện X-01/02/03/06 và danh sách `unchecked` (X-04, X-05 "chưa kiểm được").
5. NHA-12 (mái tầng thấp) đọc `building.stacking` và bỏ qua cặp có X-06.

## Phạm vi kiểm

- Phạm vi kiểm: fast (một phần) + CI — PR https://github.com/mungvu999-ctrl/AppBack/pull/132.
- Test đích qua `run.sh shell` (Postgres thật), mã thoát 0: 117 test (`test_floors.py`, `test_stacking.py`,
  `test_rules.py`) — **đạt**; 12 test `apps/api/drawing_sets/tests/test_set_stacking.py` — **đạt**; `ruff check`, `mypy`
  trên 11 tệp chạm — **đạt** sau khi sửa.
- `verify --fast` lượt 1 (trên `4b191220`): bước 1 ruff format, 2 ruff check, 3 mypy, 4 lint-imports — **đạt** ("All checks
  passed", 11 hợp đồng giữ); bước 5 pytest bị `timeout 2400` của chính lệnh gọi cắt ở 89 % (mã 124) — **chưa chạy xong**.
- `verify --fast` lượt 2 (trên `b6e9cb87`): bước 1–4 **đạt**; bước 5 pytest (12 814 test) — **hỏng** giữa chừng vì Docker
  Desktop của máy sập (worker pytest bị thay, mã 125, có vài `F` chưa đọc được tên); bước 6/7/8 — **chưa chạy**. Không khởi
  động lại Docker (người điều phối dặn). Cổng đầy đủ: CI của PR 132.

## Nợ và việc chưa làm

- NO-650 — Kết quả chồng tầng (`building.stacking`) chưa ra dây nên FE chưa dùng được độ dời và chưa hiện luật X; cần
  trường mới trong `SetBuildingOut` cùng lúc FE nới `SetBuildingSchema` (đổi hợp đồng). Chủ: NHA-11b + người điều phối.
  P2. Mở.
- NO-651 — Dữ liệu tầng thiếu cho luật X: lớp tầng không có cột (X-02 chỉ tính tường; pipeline thường không gắn
  `loadBearing` nên X-02 lùi về tường bao), không có nhãn thông tầng (X-05), không có bộ dò thang đếm bậc (X-04, NO-528),
  tường cong vẽ như dây cung, tầng chưa có tỉ lệ vẫn được chồng theo mm suy ra. Chủ: pipeline (K-32e/NO-528) + lát sau.
  P3. Mở.
- NO-652 — Mỗi chu kỳ đọc mọi hình tầng của mọi bộ đã xác nhận (trần 5 000 dòng) và tính tới 10 cặp × 2–4 giây CPU
  trong worker; chưa `EXPLAIN` trên dữ liệu thật (cùng gốc NO-598). Chủ: lát riêng trước khi số bộ lên hàng nghìn. P3.
  Mở.
