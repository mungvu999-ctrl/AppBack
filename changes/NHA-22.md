# NHA-22 — đóng sổ các dòng nợ đã sửa xong nhưng còn ghi "mở"

Chỉ sửa tài liệu `changes/*.md`. Nguồn: lượt phân loại nợ ngày 30/11/2026 (đối chiếu từng dòng với mã trên
`origin/main` `ac0ba08e` và AppFront `master` `a0a279ad`).

## Đã đóng (mỗi dòng gốc thêm một câu "**Đóng 30/11/2026** (NHA-22): …" kèm bằng chứng)

| Nợ | Tệp | Bằng chứng |
|---|---|---|
| NO-576 | `NHA-01.md` | parser đã có nơi dùng (`building.py`, `roof_reading.py`) |
| NO-578, NO-579 | `NHA-02.md` | AppFront PR 113 `c0551473` (sửa ở `0d7b73fb`), `roofGolden.test.ts` trên `master` |
| NO-585 | `NHA-06a.md`, `NHA-06b.md` | FE có schema `setBuilding.ts`, `houseProposal.ts`, client (`f381f117`) |
| NO-592 | `NHA-06b.md` | `ReplaceViewsSchema` có `building` (AppFront PR 114 `8486d9dd`) |
| NO-594 | `NHA-07b.md` | `APPFRONT_SHA` = `a0a279ad`, có `roofUnreviewed` |
| NO-619, NO-624 (dòng cũ) | `NHA-10d.md`, `NHA-10e.md`, `NHA-10f.md` | đã đóng ở `NHA-10g.md` khi BE 130 gộp (`a752bbdd`) |
| NO-690 phần 2 | `NHA-11b.md` | ghi chú nay tả đúng `_stored_entries` và bỏ từng mục |

## Cập nhật, chưa đóng

- NO-580: phần còn lại chỉ là `rules.t04_one_plan_per_storey` chưa có nơi gọi — chuyển cho NHA-18. Mã NO-580/NO-581
  trùng với `changes/MAIN-RED.md` (nghĩa khác); không đổi số để khỏi gãy tham chiếu cũ.
- `NHA-16.md`: câu về bộ Carpinteria sửa cho đúng (chưa chạy lại; còn `4.303` nên nhiều khả năng vẫn T-06 0,5 — review
  PR 143 P3 #2).

## Trạng thái cổng

Phạm vi kiểm: đích — chỉ tài liệu `changes/`; CI của PR chạy đủ vì chạm `changes/`.

## Nợ và việc chưa làm

Không có nợ mới.
