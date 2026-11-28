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
