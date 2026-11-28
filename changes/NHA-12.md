# NHA-12 — mái tầng thấp (sảnh/hiên/gara) từ kết quả chồng tầng

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §2.B đoạn cuối, §2.C Câu 2 (dòng "mái nhiều cấp") và Câu 3, §3 X-06 và M-14,
§5 "Để đợt sau", §6 câu 3. Xếp chồng trên NHA-11a (PR 132). Chỉ backend.

## Kế hoạch (viết trước mã)

1. **Mái gì:** phần đường bao tầng *n* không bị tầng *n+1* phủ. Đường bao dưới = hợp phòng có mái che của tầng *n*
   (bỏ loggia/sân thượng/ban công như mái chính), nới nửa bề dày tường; đường bao trên = hợp **mọi** phòng tầng *n+1*
   (ban công trên cũng là sàn che tầng dưới), nới như thế, rồi dời `shiftMm` của `building.stacking[<tầng trên>]`
   ("dưới = trên + dịch"). Phần hiệu bỏ mọi chỗ hẹp hơn 1,5 m (ngưỡng của M-14, mở hình bằng buffer âm/dương).
2. **Dạng:** luôn mái **bằng**, độ đua 0, diềm ở đỉnh tường tầng *n*; độ tin 0,3 (dạng chưa đo — mặc định, cần duyệt).
   Không dựng mái dốc tầng thấp: hướng dốc chưa đo được và mái dốc nhiều chữ nhật còn NO-630.
3. **Một phần, một chữ nhật:** phần hiệu rời thành nhiều khối, có lỗ, hay cần nhiều chữ nhật (mái bằng nhiều tấm chưa
   được dựng ở nhánh này — PR 130) → không dựng, `ROOF_SHAPE_COMPLEX` + gợi ý M-14 "hãy vẽ tay".
4. **Bỏ qua X-06:** cặp có X-06 (không độ dời, độ tin < 0,7, xung đột, mục đánh dấu hỏng) → không mái, mã
   `SHIFT_UNTRUSTED`, gợi ý M-14 khi khung bao tầng dưới rộng hơn tầng trên > 1,5 m (không cần độ dời).
5. **Lưu:** mái `source: ai`, `reviewed: false` vào lớp tầng *n* bằng đúng đường của mái chính (khoá bộ → tầng → tài
   liệu, `settle` M-11/M-16, `write_layer`), id tất định riêng (`roof_id(pk, lower=True)`), nên `roofUnreviewed` báo
   cho tới khi người duyệt (mái im lặng vẫn 0). Kết quả ở `building.lowerRoofs[<levelRef tầng n>]` (cạnh `assembly`,
   `stacking`). Chạy trong lịch `drawing_set.assemble`, sau bước chồng tầng. Tầng đã có `RoofSpec` đóng băng (tầng
   trên cùng, tầng dưới tum) không nhận mái tầng thấp.

**Xong khi:** (a) cặp tin được + tầng dưới rộng hơn → đúng một mái bằng AI chưa duyệt phủ phần hiệu; (b) X-06 → không
mái, `SHIFT_UNTRUSTED` + M-14; (c) mái người vẽ/đã duyệt không bị ghi đè, mái AI người đã xoá không tạo lại; (d) chạy
lại không ghi gì; tầng hay độ dời đổi → dựng lại; (e) test viết trước, cổng nhanh hay CI xanh.

**Không làm:** trường dây/OpenAPI/migration (NHA-11b); mái dốc tầng thấp; nhiều mái tầng thấp trên một tầng; đo trên
tập test; FE.

## Đã làm

- `packages/vision/roofs/rects.py`: tách `_footprint` (hợp phòng, nới, khép khe) khỏi `roof_outline` (hành vi không
  đổi); thêm `lower_outline` (phần hiệu + phép mở 1,5 m; `None` / `no_rooms` / `split` / `hole`) và `lower_excess_mm`
  (chênh cạnh khung bao, cho gợi ý M-14 khi chưa có độ dời tin được).
- `packages/domain/drawing_set/assembly.py`: mã `SHIFT_UNTRUSTED`, `NO_LOWER_ROOF`; `roof_id(pk, lower=True)` (id
  riêng, mái chính giữ nguyên id cũ); `LowerRoof(FloorAssembly)` thêm `upper_ref`, `stack_revisions`, `shift_mm`.
  `rules.py`: M-14 (gợi ý, 1 500 mm) và `m14_lower_roof`.
- `apps/api/drawing_sets/assembly.py`: tách `wall_thickness`, `room_outlines`, `roofed_rooms`, `roof_from_outline`
  khỏi `build_roof` (hành vi không đổi); đổi tên công khai `lock_floor`, `floor_run`, `envelope_refusal`,
  `write_roofs`, `Due` để bước mới dùng lại đúng đường khoá/ghi của mái chính.
- `apps/api/drawing_sets/lower_roofs.py` (mới): `roof_lower_floors` — chọn việc, ráp dưới khoá, lưu
  `building.lowerRoofs`; `jobs.assemble_drawing_sets` gọi nó sau `stack_sets`, log `drawing_sets_lower_roofs`.
- Test viết trước mã: `packages/vision/roofs/tests/test_rects.py` (7 hàm mới), `packages/domain/drawing_set/tests/
  test_assembly.py` (id, khứ hồi `LowerRoof`, hai mã từ chối mới trong `settle`), `test_rules.py` (M-14),
  `apps/api/drawing_sets/tests/test_set_lower_roofs.py` (mới, Postgres thật, 12 hàm: dựng mái, chạy lại không ghi,
  ngoài phạm vi, X-06 ba dạng, gỡ mái khi thành X-06, hai tầng bằng nhau, tầng trên chưa có tài liệu, độ dời/chiều cao
  đổi, hình hai khối và chữ L, M-15, không tường/không phòng, M-11 mái người vẽ và mái đã xoá, việc mất dưới khoá, lô
  và trần, tầng hỏng, test khói hàm lịch).

## Chọn gì cho mái dốc nhiều chữ nhật (NO-630)

Phương án nhỏ nhất đúng: mái tầng thấp **luôn bằng**, nên không bao giờ phát mái dốc nhiều chữ nhật. Mái bằng nhiều chữ
nhật đi qua `roof_from_outline` dùng chung với mái chính, nên ở nhánh này (chưa có PR 130) nó ra `ROOF_SHAPE_COMPLEX`
+ M-14; khi PR 130 vào `main`, `_SINGLE_FACE` chỉ còn `shed` và mái tầng thấp chữ L được dựng mà không sửa gì ở đây
(chỉ phải đổi ca `L_PORCH` của `test_set_lower_roofs.py` từ từ chối sang dựng).

## Lệch khỏi prompt

1. Kết quả ở `building.lowerRoofs[<tầng dưới>]` (khoá mới cạnh `assembly`, `stacking`) chứ không trong
   `building.assembly`: `FloorAssembly` cấm khoá lạ, và mái chính cùng tầng (nếu có) dùng khoá kia.
2. Không có gợi ý M-14 nào trong mã trước lát này (M-14 chỉ có trong thiết kế); lát này thêm luật và ghi nó vào
   `lowerRoofs[...].hits` khi máy không dựng. Chưa ra dây (NHA-11b).
3. Đường bao trên lấy **mọi** phòng (kể cả ban công/sân thượng của tầng trên), khác mái chính: sàn ban công tầng trên
   che tầng dưới ngay bên dưới nó.

## Phạm vi kiểm

- Docker Desktop của máy đang tắt (`docker version`: không nối được `dockerDesktopLinuxEngine`), người điều phối dặn
  không khởi động lại. Python của máy là 3.11, không có shapely/pydantic: **không chạy được test nào trên máy**.
- `ruff format --check` và `ruff check` của máy (0.16.8; repo khoá 0.16.10) trên các tệp chạm: **đạt**.
- `verify --fast` bước 1–8: **chưa chạy** (cần container). Phép kiểm là CI của PR.
- Đo trên bộ hồ sơ thật: **chưa đo** (cần stack và Docker).

## Nợ và việc chưa làm

- NO-660 — Mỗi tầng tối đa một mái tầng thấp, mái bằng một chữ nhật: phần hở rời nhiều khối (hiên trước + gara sau),
  có lỗ, hay chữ L (mái bằng nhiều tấm, chờ PR 130) đều ra `ROOF_SHAPE_COMPLEX` + M-14 "hãy vẽ tay". Gốc: `settle` và
  `roof_id` giữ một mái máy mỗi tầng cho mỗi loại. Chủ: lát sau của NHA-12. P3. Mở.
- NO-661 — Dạng mái tầng thấp không đọc từ bản vẽ: luôn bằng, độ đua 0, độ tin 0,3 (chưa đo — cần duyệt); mái hiên
  dốc một mái hiện ra thành mái bằng tới khi người duyệt sửa. Gốc: chưa có nguồn đọc dạng mái phần nhà thấp; mái một dốc
  cần hướng dốc (về phía tường tầng trên) chưa tính. Chủ: lát sau (sau NO-630). P3. Mở.
- NO-662 — `building.lowerRoofs` và gợi ý M-14 chưa ra dây, màn duyệt chưa hiện; mái AI tầng thấp vẫn nằm lại khi cặp
  tầng biến mất (tầng trên bị xoá/loại, bộ khác thay) — vẫn báo `roofUnreviewed` nên không im lặng, nhưng không tự gỡ.
  Chủ: NHA-11b + người điều phối. P3. Mở.
- NO-663 — Chưa đo trên bộ thật nào (Docker tắt); chưa biết bao nhiêu cặp tin được của DS-466 (độ tin 0,78–0,80) cho
  mái tầng thấp đúng. Chủ: lượt đo sau khi gộp NHA-11a/12. P3. Mở.
