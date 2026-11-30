# NHA-39 — ghi nhận các PR gộp không qua /merge-review (30/11/2026)

Chỉ sửa tài liệu `changes/`.

## Lệch khỏi R-37

Ngày 30/11/2026 chủ dự án yêu cầu "push thôi ko p review": gộp ngay khi CI xanh, không chạy `/merge-review`. Các
PR dưới đây vào nhánh chính **không có phán quyết review** (lệch `docs/RULE-CODE.md` R-37, theo lệnh chủ). Mỗi PR
vẫn qua đủ các bước CI bắt buộc (lint, typecheck, unit, integration, ml, contract, build, commits); thân commit gộp
ghi "Merged on CI green without merge-review at the owner's request (30/11)".

| Repo | PR | Lát | Nợ đóng |
|---|---|---|---|
| AppBack | 152 | NHA-26 | readiness mái theo thứ tự, khoá NFC, nét mái |
| AppBack | 153 | NHA-29 | quét vượt lỗi lạ, gỡ mái cũ |
| AppBack | 154 | NHA-33 | NO-589, NO-621, NO-570, NO-638, một phần NO-616 |
| AppBack | 156 | NHA-32 | NO-593 |
| AppBack | 155 | NHA-34 | NO-595, NO-600, NO-627, NO-662, NO-650 |
| AppBack | 158 | NHA-35 | NO-752, NO-701 |
| AppBack | 157 | NHA-37 | NO-750 |
| AppBack | 159 | NHA-38 | NO-601 |
| AppFront | 127 | NHA-23 | NO-683, NO-684; `test-pascal` thành bước chặn |
| AppFront | 130 | NHA-32 | (FE của NO-593) |
| AppFront | 131 | NHA-34 | (FE của NHA-34) |
| AppFront | 132 | NHA-36 | NO-700, NO-804 |

Hai PR AppFront 130 và 131 gộp liền nhau, không chạy chung trước khi gộp; CI trên `master` sau đó xanh.

## Sửa sổ sau gộp

- `changes/NHA-35.md`: dòng kết quả cổng nhanh (commit `723b1c22` đẩy sau khi PR 158 đã gộp ở `117a1b0f`) — nhặt lại.
- `changes/NHA-37.md`: thêm lượt cổng nhanh 4 trên đầu nhánh lúc gộp.
- PR 159 đổi số nợ của NHA-38 từ NO-804 sang NO-805 trước khi gộp (NO-804 đã dùng ở NHA-35).

## Trạng thái cổng

Phạm vi kiểm: đích — chỉ tài liệu `changes/`; CI của PR chạy đủ.

## Nợ và việc chưa làm

- NO-806 — Review bù cho các PR trong bảng trên (R-37) chưa làm; chủ chọn bỏ review ngày 30/11/2026. Chủ: chủ dự án
  quyết có review bù hay không. P3. Mở.
  **Đóng 30/11/2026** (NHA-40): không review bù; chủ đã chọn bỏ review, CI sau gộp xanh.
- NO-807 — `apps/api/drawing_sets/tests/test_set_assembly.py::test_assemble_two_sweeps_at_once_write_one_roof` hỏng
  một lần ở cổng nhanh khi máy tải nặng (NHA-37 lượt 2), chạy riêng 4/4 đạt: nghi chập chờn theo thời gian. Chủ:
  `apps/api/drawing_sets` (assembly). P3. Mở.
  **Đóng 30/11/2026** (NHA-40): test khẳng định bất biến một mái, một lần ghi với mọi thứ tự quét hợp lệ.