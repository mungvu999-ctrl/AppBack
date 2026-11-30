# NHA-38 — phục hồi phiên bản không để lại `USER_REMOVED` vĩnh viễn (NO-601)

Lát sửa nợ của lịch `drawing_set.assemble` (NHA-07a, NHA-12). Chỉ backend, không migration, không đổi dây.

## Kế hoạch (viết trước mã)

- Gốc: `settle` suy "người đã xoá" từ việc mái máy dựng vắng khỏi lớp; phục hồi phiên bản (N19) về ảnh chụp trước khi
  có mái cũng làm mái vắng → `USER_REMOVED` dính mãi cho bộ + tầng.
- Sửa ở chỗ cả ba đường ráp đi qua (mái chính, mái tầng thấp, dọn mái tầng thấp): `assembly.forget_restored` đọc
  bảng `versions` (dòng phục hồi có `restored_from_id`, `floor_revision` > `revision` của lượt ráp trước) — một câu
  SQL, không đụng module `versions`. Có phục hồi kể từ lượt trước → bỏ cờ "người đã xoá"; mái máy dựng chỉ tính là
  "từng có" khi bản "sau" của lần phục hồi mới nhất (chụp tài liệu thật) còn mang nó. Người xoá mái **sau** khi phục
  hồi vẫn ra `USER_REMOVED`. `settle` (miền thuần) giữ nguyên, chỉ thêm một dòng docstring.
- Không lưu cờ theo tầng, không migration: cờ vẫn ở `building.assembly`/`lowerRoofs` (JSON), lịch sử bị quên đúng
  lúc tầng tới lượt ráp lại (phục hồi đổi `revision` nên tầng luôn tới lượt).
- Test viết trước (Postgres thật): phục hồi về ảnh chụp không mái → `BUILT`, mái dựng lại, `userRemoved` false; cờ
  đã dính rồi phục hồi → cờ xoá; phục hồi về ảnh chụp có mái rồi người xoá → `USER_REMOVED`. Người xoá không qua phục
  hồi → `USER_REMOVED` (test cũ giữ nguyên).

## Kết quả

- `apps/api/drawing_sets/assembly.py`: `forget_restored`, gọi trước `settle` ở `_assemble_floor`.
- `apps/api/drawing_sets/lower_roofs.py`: cùng hàm ở `_settle` và `_clean`.
- `packages/domain/drawing_set/assembly.py`: docstring `settle` mục 1.
- `apps/api/drawing_sets/tests/test_set_assembly.py`: hai test mới (phục hồi mô phỏng đúng `versions._apply_restore`:
  ghi lớp rồi `record_version(restored_from_id=…)`).

## Cổng

| # | Lệnh | Mã thoát | Trạng thái |
|---|---|---|---|
| 0 | pytest đích (`-k "restore or user_removed"`) qua `run.sh shell` | 0 | đạt — 4 test |
| 1 | `bash tools/verify/run.sh verify --fast` (lượt đầu) | 1 | hỏng — bước 1 `ruff format` (chữ ký `forget_restored`), sửa ở `889ffd81` |
| 2 | `bash tools/verify/run.sh verify --fast` | 0 | đạt — bước 1, 2, 3, 4, 5, 8; 72 tệp test; độ phủ `apps/api/drawing_sets`, `packages/domain` |

Phạm vi kiểm: fast + CI — CI của PR.

## Nợ và việc chưa làm

- NO-601 — **Đóng** ở lát này (dòng ở `changes/NHA-07a.md`).
- NO-805 — Mục đánh dấu hỏng (`_mark_failed`, NO-599) mang `revision` lúc chọn, có thể đã bằng `floor_revision` của
  một lần phục hồi xảy ra trước lượt hỏng; lượt ráp sau so `> revision` nên không thấy lần phục hồi đó và mái vắng vì
  phục hồi lại ra `USER_REMOVED`. Gốc: mục hỏng giữ lịch sử của mục cũ nhưng thay `revision`. Cần ba điều cùng lúc
  (phục hồi bỏ mái → lượt ráp kế tiếp hỏng → khoá đổi). Chủ: `apps/api/drawing_sets` (NHA-07a). P3. Mở.
  **Đóng 30/11/2026** (NHA-40): `_mark_failed` gọi `forget_restored` trước khi ghi mục hỏng (cả mái tầng thấp).
- Mái tầng thấp chưa có test phục hồi riêng (đường gọi `forget_restored` chung với mái chính, đã phủ).
