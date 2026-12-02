# NHA-17 — số hàng nghìn trên bộ imperial, quyết định mái bị bỏ im lặng, cốt diềm dưới sàn

Nguồn: phán quyết PR 143 (`docs/reviews/2026-11-30-fix-nha-16-imperial-units.md`, finding 1, 3, 4) và nợ NO-603,
NO-604 (`changes/NHA-07a.md`).

## Kế hoạch (viết trước mã)

1. Finding 1 + 4: `_unit_system` so `_THOUSANDS` trên chữ đã bỏ mọi khoảng trắng (như `parse_level` nén), thêm
   `1, 500` / `1 ,500` vào tham số test; docstring nêu phần bị loại.
2. Finding 3 (R-19): lọc ở nơi đã thấy cả bộ, không ở `levels.py` (đọc một hình không biết hệ đơn vị, và cốt Việt Nam
   viết dấu phẩy thập phân). Hàm chung `building.level_texts`: bộ imperial bỏ chữ `d,ddd` không dấu khỏi chữ của từng
   hình; bộ mét trả nguyên. Gọi ở hai nơi duy nhất thấy cả bộ: `propose_building` (phủ `proposal.py:163` qua
   `solve_house`, `building.py` `_level_candidates`, `sections.py` `side_levels`) và `set_analysis.solve_set` (phủ
   `page_kind.py` `_levels_vertical` và `solve_house`/`side_levels` của màn đề xuất loại hình). Hệ đơn vị vẫn quyết trên
   chữ gốc.
3. NO-603: `decisions.blockers` thêm `decision:<hình>` khi quyết định mái có số (không `skip`) trỏ tới hình không được
   đề xuất mái — cùng nhóm lý do "quyết định không áp được" với hình không còn, ra 422 `building.decisions` sẵn có.
4. NO-604: (a) cốt diềm nhập trên tầng chưa có cốt → cũng `decision:<hình>` (lúc ráp `eave_above_floor_mm` thay nó bằng
   chiều cao tầng); (b) M-02 hai mức như T-01: diềm không cao hơn cốt sàn của tầng nó che là `error`.
5. Test trước mã cho từng mục; `verify --fast` tới mã thoát 0.

## Không làm

- `levels.py` (luật đọc cốt Việt Nam) không đổi.
- `page_kind.classify_page` gọi riêng từng trang (ngoài `solve_set`) không lọc: không biết hệ của bộ.
- Câu chữ FE cho `building.decisions` (AppFront) — ghi NO-700.

## Kết quả

- `packages/domain/drawing_set/building.py`: `_thousands` (so trên chữ nén khoảng trắng), docstring `_unit_system`,
  `level_texts`; `propose_building` quyết hệ đơn vị trên chữ gốc rồi đọc cốt (tầng, ứng viên, thang mặt cắt) trên chữ đã
  lọc; `_roof_asks` nhận `LevelSpec` để M-02 biết cốt sàn.
- `packages/domain/drawing_set/set_analysis.py`: `solve_set` lọc chữ của mọi hình bằng `level_texts` trước khi xếp
  loại và giải tầng.
- `packages/domain/drawing_set/rules.py`: `m02_eave(..., floor_mm=)` — lệch là cảnh báo, diềm ≤ cốt sàn là lỗi.
- `packages/domain/drawing_set/decisions.py`: `_unplaced_eave` + dòng chặn `decision:<hình>` cho NO-604a (vòng 1 của
  review đổi NO-603 thành cảnh báo M-20, xem "Vòng review 1").
- Test: `test_building.py` (`test_us_thousands_are_not_metric_levels` +2 ca, `test_imperial_set_does_not_read_thousands_as_levels`,
  `test_metric_set_still_reads_comma_levels`), `test_set_analysis.py` (`test_imperial_set_does_not_read_thousands_as_levels`),
  `test_rules.py` (M-02 ba ca cảnh báo, ba ca lỗi), `test_decisions.py` (ba test NO-603/604). Bộ hệ mét: tầng, thang cốt
  và loại hình không đổi (test ghim `3,300` vẫn là cốt; bảng số dọc trên bộ không feet-inch vẫn đổi đề xuất như trước).

## Lệch khỏi yêu cầu

- Finding 3 phủ thêm `set_analysis.solve_set` (prompt nêu `page_kind.py:108`; nơi duy nhất gọi nó với cả bộ là
  `solve_set`, nên hệ đơn vị được quyết ở đó trên chữ mọi hình).
- Giới hạn đã biết: bộ Việt Nam chỉ có cốt `3,600` không dấu cộng một chữ feet-inch lạc đã ra imperial từ NHA-16; nay
  thêm việc mất các cốt đó. Phán quyết PR 143 đo 30 bộ Việt Nam: không bộ nào chỉ dựa vào cốt không dấu dấu phẩy.

## Vòng review 1

Phán quyết `docs/reviews/2026-11-30-fix-nha-17-unit-roof-rules.md` (REQUEST CHANGES trên `d0103a50`):

- **Finding 1 (P1), sửa theo (i)** — chặn NO-603 là ngõ cụt trên AppFront (hình vẫn là mặt bằng nên FE không có thẻ
  mái, không tỉa quyết định, 422 mãi). Nay NO-603 là cảnh báo mới **M-20** (`rules.m20_orphan_roof`, `warning`,
  `floor_refs = (hình,)`, `values` = tên các trường bị bỏ), phát ở `propose_building` cho hình còn trong bộ, không
  `skip`, không được đề xuất mái; số vẫn bị bỏ như trước nhưng hiện ra, người duyệt "Đã xem" là hết chặn. Chỉ NO-604a
  (cốt diềm nhập trên mái đang đề xuất mà tầng chưa có cốt) còn chặn `decision:<hình>` — gỡ được vì thẻ mái và dòng
  tầng đều hiện. Hợp đồng không đổi: `RuleHitOut.code` là chuỗi tự do trong `openapi.json`; AppFront
  `setBuilding.ts` nhận `^[TM]-\d{2}$`, mã chưa có câu ra câu chung kèm mã (`buildingRules.ts`). Thêm dòng M-20 vào bảng
  luật `docs/thiet-ke-bo-ho-so.md`. Test: `test_roof_numbers_for_a_view_without_a_roof_warn_until_seen`,
  `test_skipped_empty_or_stale_roof_decisions_raise_no_orphan_warning`, `test_m20_names_the_dropped_roof_fields`;
  `test_rule_table_lists_the_proposal_time_m_rules` thêm M-20.
- **Finding 2 (P2)** — NO-700 nâng P2, thêm câu cho M-20.
- **Finding 3 (P3)** — ghi NO-702.
- **Finding 4 (Nit), sửa** — `level_texts(pages, unit)` nhận hệ đã tính; `propose_building` chỉ gọi `_unit_system` một
  lần.

## Trạng thái cổng

Phạm vi kiểm: fast + CI (R-33b).

| Bước | Trạng thái |
|---|---|
| `run.sh verify --fast` lượt 1 | hỏng (mã thoát 1): `ruff format --check` ở `decisions.py` — sửa |
| `run.sh verify --fast` lượt 2 | hỏng (mã thoát 1): 2317 đạt, 1 hỏng `test_heights.py::test_many_distinct_marks_solve_fast` (8,1 s so với trần 5 s, máy đang chạy cổng của phiên khác; `heights.py` không đổi) |
| `run.sh verify --fast` lượt 3 | **đạt** (mã thoát 0): bước 1 ruff format, 2 ruff check, 3 mypy, 4 lint-imports, 5 pytest 69 tệp 2318 đạt + cov `packages/domain`, 8 openapi — đạt; 5b, 6, 7 không chạy (cổng nhanh) |

| Vòng review 1, lượt 1 | hỏng (mã thoát 1): `ruff format --check` ở `decisions.py` — sửa |
| Vòng review 1, lượt 2 | hỏng (mã thoát 1): `ruff check` E501 ở docstring `blockers` — sửa |
| Vòng review 1, lượt 3 | **đạt** (mã thoát 0): bước 1, 2, 3, 4, 5 (69 tệp, 2320 đạt, cov `packages/domain`), 8 — đạt |

Test viết trước mã: reviewer chạy 4 tệp test trên mã cũ — 17 hỏng, 179 đạt (phán quyết vòng 0, kiểm chứng (4)).

## Nợ và việc chưa làm

- NO-603 — **Đã sửa** ở NHA-17 (số mái cho hình không có mái: cảnh báo M-20 kèm tên trường, không còn bỏ im lặng).
- NO-604 — **Đã sửa** ở NHA-17 (cốt diềm nhập trên tầng chưa có cốt chặn `decision:<hình>`; diềm ≤ cốt sàn là lỗi M-02).
- NO-700 — Câu FE của `building.decisions` (AppFront `drawingSetText.ts`) chỉ nói "hình không còn trong bản duyệt";
  từ NHA-17 lý do còn gồm cốt diềm nhập trên tầng chưa có cốt, nên câu chỉ người duyệt đi tìm một hình đã mất, và FE
  không đoán trước được chặn (nút bật, 422 sau khi bấm). Cần câu nhắc thêm "cốt diềm trên tầng chưa có cốt", và câu
  riêng cho mã M-20 (nay ra câu chung "mã M-20"; `values` là tên trường `RoofSpec` bị bỏ). Chủ: AppFront. P2. Mở.
- NO-701 — M-02 (kể cả mức lỗi "diềm dưới sàn") chỉ kiểm khi tầng có cả cốt lẫn chiều cao (`_wall_top`); tầng có cốt
  mà chưa có chiều cao thì cốt diềm nhập thấp hơn sàn vẫn qua. Nguyên nhân: M-02 so với đỉnh tường. Chủ: NHA-06b. P3. Mở.
  **Đóng 30/11/2026** (NHA-35): `m02_eave` nhận đỉnh tường rỗng và vẫn báo lỗi khi diềm không cao hơn cốt sàn; `_roof_asks` không còn đòi chiều cao.
- NO-702 — Hệ đơn vị quyết ở hai nơi trên hai tập chữ khác nhau: `set_analysis.solve_set` trên mọi hình của mọi trang
  (cả mặt bằng tổng thể, ghi chú), `propose_building` trên mặt bằng + mặt cắt; bộ sát ngưỡng có thể bị lọc `1,500` ở
  màn loại hình mà không ở khối ngôi nhà (hay ngược lại). Chưa thấy trên dữ liệu (50/50 bộ cùng `metric`). Nguyên nhân:
  chưa có chỗ lưu hệ đơn vị của bộ để truyền xuống. Chủ: lát feet-inch kế tiếp (NHA-16/17). P3. Mở.
  **Đóng 01/12/2026** (NHA-50): publish đếm hệ đơn vị một lần (`solve_set`), lưu `drawing_sets.units_*`; `propose_building` dùng số đó.
