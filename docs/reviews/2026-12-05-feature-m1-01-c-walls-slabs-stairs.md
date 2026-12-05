# Review merge feature/m1-01-c-walls-slabs-stairs → main (lát M1-c, PR #195)

- Ngày: 2026-12-05 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#195
  (xếp chồng, base `feature/m1-01-b-domain-core` = PR #194, trên #193) · Commit đầu nhánh: 2402ddde50f0.
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47541802435 (`workflow_dispatch` trên nhánh,
  headSha 2402ddde50f0 = đầu nhánh, `conclusion: success`, 20/20 job đạt: changes, lint, typecheck, build, perf, contract,
  unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage). `gh pr checks 195` không có check gắn PR (PR xếp chồng,
  base không phải `main`, CI chạy bằng dispatch) — lượt dispatch trên đúng SHA là bằng chứng.
- Cổng tại chỗ: **không chạy** `run.sh verify --fast` (chủ dự án cấm chạy cổng trên máy cho phiên này; R-33b). Bằng chứng
  cổng chỉ lấy từ CI trên đúng SHA đầu nhánh.
- Độ phủ: job `coverage` của cùng lượt, `coverage_gate: đạt` — tổng dòng 99,39 % · nhánh 97,57 %; gói bị chạm
  `packages/domain` 99,69 % / 98,68 %. Log không in số theo tệp và reviewer không tải artifact `cov-*` (không có số riêng cho
  `materials.py`, `plan/{walls,slabs,stairs}.py`; con số "99 %" trong `changes/M1-01.md` chưa được kiểm độc lập).
- Bảng chấm: `docs/RULE.md` đã bỏ khỏi `main` (`5e08d45f`); dùng `git show 5e08d45f^:docs/RULE.md` cho §3/§5, cộng
  `docs/RULE-CODE.md`.

## Phạm vi

Diff đúng của lát: `git diff origin/feature/m1-01-b-domain-core...origin/feature/m1-01-c-walls-slabs-stairs` — 1 commit
(`2402ddde feat(model_export): plan walls, slabs, stairs and materials`, trailer `Prompt: M1-01` + `Co-Authored-By` sát
nhau, R-36b đạt), 14 tệp, +1362/−4. Mã sản phẩm: `materials.py` 176, `plan/walls.py` 177, `plan/slabs.py` 76,
`plan/stairs.py` 240, `units.py` +10, `defaults.py` −2 ≈ 680 dòng (≈ 443 dòng logic, không tính docstring/import/dòng
trống); test 664 dòng; 2 tệp dữ liệu bản vẽ thật (`ch-08.json` 5,3 KB, `nt-02.json` 11,7 KB — chỉ id, toạ độ, dày, cao,
`kind`; không tên người, địa chỉ hay dữ liệu cá nhân).

Điều kiện dừng sớm: cây sạch (`git status --porcelain` rỗng, worktree review ở đúng `2402ddde`); có `changes/M1-01.md`
(thêm mục "Lát M1-c"); dòng đầu commit đúng mẫu; không chạm `docs/charter/*`, `openapi.json`, `uv.lock`,
`APPFRONT_SHA`, `tools/verify/*`, `pyproject.toml`; không `pragma`, `noqa`, `type: ignore`, `skip`/`xfail` mới; không
hạ ngưỡng. → không REJECT sớm.

Đối chiếu nhánh cũ `feature/m1-01-model-export` (07a957d9) bằng `git diff -w <cũ>:<tệp> <mới>:<tệp>`:
- `plan/walls.py`, `plan/slabs.py`: chỉ đổi `_solid` → `units.solid` và hằng cục bộ → `defaults` (giá trị trùng khớp:
  `MIN_PIECE_M2 = 1e-6 = SLIVER_AREA_M2`, `0.03 = WALL_JOIN_TOL_MM/1000`, `0.02 = MIN_WALL_LENGTH_MM/1000`,
  `MIN_ROOM_M2 = 0.2 = MIN_ROOM_AREA_M2`). Không đổi hành vi.
- `plan/stairs.py`: `_stair` tách thành `_Flight` / `_flight` / `_flight_boxes`; cùng công thức (`risers`, `riser_h`,
  `going`, `angle`, `pitch`, `slope_len`), cùng thứ tự hộp (mặt bậc rồi A: cốn, kính, tay vịn; B: …), cùng điều kiện
  `pitch` chỉ khi `tilt ≠ 0`. Không đổi hành vi; test cầu thang giữ nguyên số.
- `materials.py`: chỉ dịch docstring sang tiếng Việt.
- `units` nhập `defaults` (một chiều; `defaults` chỉ nhập `typing`) — không vòng import.
- `ARC_SEGMENTS_PER_180` bỏ khỏi `defaults`: `git grep` trên nhánh không còn ai đọc (chỉ còn trong `changes/`).

Các module mới chưa ai gọi trong mã sản phẩm (`build.py` đến ở M1-e theo `changes/M1M2-PLAN.md`) — đúng cách lát xếp
chồng, không tính là mã chết. Lát lệch kế hoạch hai chỗ: `materials` dời từ M1-d sang M1-c, `FurnitureVariant` cầu thang
dời sang M1-h; chỗ thứ hai có ghi trong `changes/M1-01.md`, chỗ thứ nhất không (finding #8). Hệ quả đã ghi: tới M1-h mọi
cầu thang thật đều `skipped major` vì `FurnitureVariant` chưa có `straight`.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 | LOG-06 | Trần bị khoét bằng **lỗ sàn** của tầng. `slab_plan` dùng một danh sách `holes` cho cả sàn hoàn thiện và trần: `ceilings.append({... "geom": finish ...})` với `finish = phòng − (tường ∪ holes)`. Trong khi `stairs.py` tách rõ hai khái niệm `upper_slab_holes` (khoét **sàn** tầng trên) và `own_ceiling_holes` (khoét **trần** tầng mình). Caller ở nhánh cũ (`build.py:133-136, 160, 190`) truyền `holes` = lỗ do cầu thang tầng dưới đi lên, rồi trừ thêm `own_ceiling_holes` khỏi trần → trần tầng N bị khoét cả ở chỗ cầu thang tầng N−1 lên tới. Cầu thang không chồng thẳng (hay tầng trên cùng, không có vế đi tiếp) sẽ có lỗ trần lộ ra trên đầu cầu thang. Test `test_slab_plan__low_storey_lowers_ceiling_and_holes_are_cut` khẳng định đúng hành vi sai này. Chưa có caller trên nhánh nên sửa bây giờ rẻ nhất. | `packages/domain/model_export/plan/slabs.py:59`, `:73-74`; `tests/test_slabs.py:79` | Tách tham số: `floor_holes` (trừ khỏi sàn hoàn thiện) và `ceiling_holes` (trừ khỏi trần), hoặc trần = phòng − tường (không lỗ) để caller tự trừ `own_ceiling_holes`. Sửa docstring "trần cùng hình" và test: lỗ sàn không khoét trần, lỗ trần không khoét sàn. |
| 2 | P2 | R-34 | Lát này là "lát chạm tới" của hai nợ cũ nhưng không cấp mã `NO-9xx`: `changes/M1M2-PLAN.md` §3 nói nợ cũ "sẽ cấp mã mới `NO-9xx` trong `changes/` của lát chạm tới"; `walls.py` sinh đúng sổ "tường chồng thẳng hàng" `degraded major` (NO-M1-7 cũ: 31/69 ca bench `degraded`) và `stairs.py` sinh `skipped major` cho cầu thang không thẳng (một phần NO-M1-4 cũ). `changes/M1-01.md` vẫn ghi "Chưa có nợ mới ở lát này". | `changes/M1-01.md:45`; `plan/walls.py:160-162`; `plan/stairs.py:86-92` | Thêm dòng `NO-9xx` (trong dải NO-900…929) cho NO-M1-7 và phần cầu thang của NO-M1-4, đủ trường R-34 (gốc, chủ, mức, trạng thái). Cùng lúc ghi finding #1 (nếu không sửa ngay) và #4. |
| 3 | P2 | MNT-05 | Lát ≈ 443 dòng logic (> 400). **Waiver:** kế hoạch `changes/M1M2-PLAN.md` (chủ dự án duyệt) cho lát tới 700 dòng mã sản phẩm; lát ≈ 680. Không đáng tách thêm: bốn module dính nhau qua test (cầu thang gọi `MaterialResolver`). | toàn diff | Không cần làm gì; ghi để có vết. |
| 4 | P3 | LOG-02 | Hộp bao suy biến được dựng như cầu thang thật. `BoundingBox` chấp nhận hộp một điểm ("hộp suy biến thành một điểm vẫn đạt", `spatial/model.py:194-204`); `stair_axes` cho `length = 0` hay `width = 0` → `going = 0`, `pitch = π/2`, hộp kích thước 0, lỗ sàn/trần diện tích 0 (đã thử với shapely 2.2: không ném, chỉ ra hình rỗng), sổ vẫn ghi `built info`. Không có test cho ca này. | `plan/stairs.py:103-115`, `:155-169` | Trong `_skip_reason` (hay ngay sau `stair_axes`): dài hoặc rộng < ngưỡng (vd `MIN_OPENING_MM`) → `skipped major` "cầu thang suy biến"; thêm test. |
| 5 | P3 | PERF-05 / R-25 | Hai vòng O(W²) theo số tường của tầng (người dùng quyết định): `_footprint` gọi `_touches` với mọi tường khác cho mỗi tường (`footprints = [...]`), `_faces` duyệt mọi footprint cho mỗi mặt. Với bench (52 tường) không sao; chạy trong worker (không trên đường request) nên chưa gấp. | `plan/walls.py:149`, `:118-132` | Dùng `shapely.STRtree` (`query(..., predicate="dwithin", distance=...)`) cho cả hai chỗ, hoặc ghi ngưỡng + đường nâng cấp bằng comment theo R-05. |
| 6 | P3 | R-01 | 6 hàm test không có docstring (các tệp test khác của lát đều có). | `tests/test_stairs.py:42, 70, 87, 96, 112, 120` | Thêm docstring một câu nêu điều khẳng định. |
| 7 | Nit | R-10 / mypy | `stairs_plan(..., materials: Any, ...)` và `_stair(..., materials: Any, ...)` trong khi kiểu thật là `MaterialResolver` (không vòng import: `materials.py` không nhập `plan`); vì `Any` mà phải bọc `str(materials.resolve(...))`. | `plan/stairs.py:58`, `:203`, `:210` | Gõ `MaterialResolver`, bỏ `str(...)`. |
| 8 | Nit | LOG-06 (doc) | Lệch kế hoạch không ghi: `materials` thuộc M1-d theo `changes/M1M2-PLAN.md:38-39`, lát này làm luôn; `changes/M1-01.md` chỉ ghi phần `FurnitureVariant`. | `changes/M1-01.md:28-42` | Thêm một dòng "materials dời từ M1-d sang M1-c (cầu thang cần resolver)". |
| 9 | Nit | TEST-02 | Test gọi hàm riêng `units._cross`. | `tests/test_bench_caps.py:39` | Chấp nhận được; hoặc kiểm qua `polygon_rings`/`cap_triangles` công khai. |

Miền không chạm: SEC (không biên HTTP, không tệp người dùng, không bí mật), CON (hàm thuần, không trạng thái dùng chung
ngoài `RecordBook`/`MaterialResolver` truyền vào), RES (không gọi ra ngoài), DB/API (không migration, không đổi
openapi/dây). Tính tất định: `wall_plan`, `slab_plan` sắp đầu vào theo khoá ổn định và có test đảo/xáo thứ tự trên dữ
liệu tổng hợp và hai bản vẽ thật; `materials_table` sắp khoá.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 5 | 1,25 |
| CON | 15% | 5 | 0,75 |
| LOG | 15% | 3 (P2 #1) | 0,45 |
| PERF | 10% | 4 (P3 #5) | 0,40 |
| RES | 10% | 5 | 0,50 |
| DB, API | 10% | 5 | 0,50 |
| TEST | 7% | 5 (Nit #9) | 0,35 |
| OBS, OPS | 5% | 5 | 0,25 |
| MNT | 3% | 3 (P2 #2, #3) | 0,09 |

Tổng: 4,54 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1, tổng 4,54 ≥ 4,0, CI xanh 20/20 trên đúng `2402ddde`. Tách `_stair` và gom `units.solid`/hằng `defaults`
đúng như mô tả, không đổi hành vi so với nhánh cũ. Điều kiện trước khi chồng lát này vào `main` (R-38 — nợ do review chỉ
ra phải có dòng trước khi merge):

1. Finding #1 (P2, trần bị khoét bằng lỗ sàn): **nên sửa** ngay ở lát này hoặc chậm nhất trước M1-e (`build.py` nối
   `slab_plan`); nếu để sau thì cấp `NO-9xx` trong `changes/M1-01.md`.
2. Finding #2 (P2, R-34): thêm `NO-9xx` cho NO-M1-7 và phần cầu thang của NO-M1-4.
3. P3/Nit (#4–#9) không chặn; #4 nên đi cùng lần sửa #1.

Phiên này không sửa mã, không merge.

## Rà lại delta b7922c4c (2026-12-05)

Phạm vi: chỉ `git show b7922c4c` (7 tệp, +75/−19) trên `origin/feature/m1-01-c-walls-slabs-stairs`, đối chiếu finding ở trên
và với caller tham khảo `07a957d9:packages/domain/model_export/build.py:117-200` (bản M1-e sẽ dựa vào). Không chạy cổng trên
máy (R-33b). CI cùng SHA: https://github.com/mungvu999-ctrl/AppBack/actions/runs/47543664914 — lúc rà còn `queued` (1/15 job
xong, đạt), **chưa có kết quả**; phán quyết dưới đây phụ thuộc lượt này xanh.

| # | Trạng thái | Ghi chú |
|---|---|---|
| 1 (P2, trần bị khoét bằng lỗ sàn) | Đã sửa đúng | `slab_plan(..., floor_holes)`: trần = phòng − chân tường (`slabs.py:72-75`), hoàn thiện = trần − `floor_holes` (`:76`), kết cấu không đổi (= hợp phòng + chân tường). Đối chiếu caller tham khảo: `build._level` truyền `upper_holes` của tầng dưới làm `holes`, tự `_minus(sl.structural, holes)` và `_minus(c["geom"], own_ceiling_holes)` cho trần — tức đúng hợp đồng mới; mỗi lỗ nay bị trừ đúng một lần ở đúng mặt: lỗ cầu thang tầng N−1 khoét sàn hoàn thiện + kết cấu tầng N, lỗ cầu thang tầng N khoét trần tầng N (cả khi vế không nối tầng trên — vế vẫn lên tới cao tầng nên xuyên trần, đúng). Phòng nằm trọn trong lỗ sàn → `degraded minor`, giữ trần (hợp lý: giếng thang tầng trên vẫn có trần trừ khi cầu thang đi tiếp — khi đó `own_ceiling_holes` khoét). Test cũ khẳng định hành vi sai đã đổi (trần nguyên 3,8 × 2,8, sổ rỗng); test mới cho phòng trong lỗ. `floor_holes = []` → `union_all([])` rỗng, `difference` giữ nguyên (đi qua ở test hộp phòng). |
| 2 (P2, R-34 cho NO-M1-7 / NO-M1-4) | Sửa một phần | `NO-901` (tường chồng, gốc + hướng sửa + Chủ), `NO-902` (cầu thang không thẳng, Chủ) đã có, trong dải NO-900…929, không trùng. Thiếu trường R-34: Mức ghi "sau phát hành"/"mặc định" thay vì P0–P3 của `docs/RULE.md`, không có trạng thái ("Mở"), NO-902 không nêu nguyên nhân gốc (xem mới #1). Điều kiện chặn của R-38 ("nợ có dòng trước merge") đạt; phần trường thiếu là P3. |
| 3 (P2, MNT-05 waiver) | Không cần làm | Delta +75/−19, vẫn trong trần kế hoạch. |
| 4 (P3, hộp bao suy biến) | Đã sửa đúng | `_skip_reason`: cạnh nhỏ nhất của hộp < `defaults.STAIR_MIN_SIDE_MM` (100) → `skipped major`, trước `stair_axes` nên không còn `going = 0`/`pitch = π/2`. `boundingBox` là trường bắt buộc của `Furniture` (`spatial/model.py:316`) nên `f["boundingBox"]` không thêm lỗi mới. Test hai ca: cạnh x = 0, cạnh y = 99. |
| 5 (P3, O(W²) `walls`) | Đã sửa đúng (comment R-05) | Comment `walls.py:149-150` ghi độ phức tạp, số đo bench (52 tường/tầng < 0,1 s — reviewer không đo lại) và đường nâng `STRtree`. |
| 6 (P3, docstring test) | Đã sửa đúng | Đủ 6 hàm; nội dung khớp phép kiểm (vd 19 cổ bậc/18 mặt bậc, `upper_slab_holes == own_ceiling_holes`). |
| 7 (Nit, `materials: Any`) | Đã sửa đúng | Gõ `MaterialResolver`, `mat(role: Role)`, bỏ `str(...)`; `materials.py` không nhập `plan` nên không vòng import. |
| 8 (Nit, lệch kế hoạch `materials`) | Đã sửa đúng | Dòng "Lệch kế hoạch" trong `changes/M1-01.md`. |
| 9 (Nit, `units._cross`) | Không sửa (chấp nhận được như đã ghi) | — |

Finding mới:

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | R-34 | `NO-901`, `NO-902` (và `NO-900` của lát b) chưa đủ trường R-34: Mức không theo thang P0–P3, thiếu trạng thái, NO-902 thiếu nguyên nhân gốc. Khuôn trên `main`: "Nguyên nhân gốc: … Chủ: … Mức P3. Mở." (`changes/qa2-upload.md`, NO-886). | `changes/M1-01.md:60-69` | Viết lại ba dòng theo khuôn; NO-902 gốc: "`FurnitureVariant` chưa có kiểu cầu thang, dựng cong/xoắn chưa làm". |
| 2 | Nit | MNT-04 | Hợp đồng lỗ nay chia ba nơi: `slab_plan` tự trừ `floor_holes` khỏi sàn hoàn thiện, nhưng **người gọi** phải trừ `floor_holes` khỏi `structural` và `own_ceiling_holes` khỏi `ceilings`. Docstring nói vế trần, không nói vế kết cấu (chỉ tên test `..._cuts_finish_only` và câu "không khỏi kết cấu" trong test). Caller tham khảo làm đúng, nhưng M1-e viết ở phiên khác dễ bỏ sót. | `plan/slabs.py:54-60` (docstring), `SlabPlan` docstring `:22` | Thêm một câu: "`structural` chưa trừ `floor_holes` — người gọi trừ" (hoặc trừ luôn trong `slab_plan` cho cả kết cấu để chỉ còn trần là việc của người gọi). |
| 3 | Nit | R-07 | Ngưỡng 100 mm viết cứng trong chuỗi lý do, lặp hằng `STAIR_MIN_SIDE_MM`; đổi hằng thì sổ nói sai. | `plan/stairs.py:95`; `defaults.py` docstring hằng | `f"hộp bao cầu thang suy biến (cạnh dưới {defaults.STAIR_MIN_SIDE_MM} mm)"`. |

Delta không gây lỗi mới về hành vi: `slab_plan` ≈ 30 dòng thân, độ phức tạp ≈ 5; `_skip_reason` ≈ 4 (R-08); docstring tiếng
Việt cho mọi hàm đổi (R-01); thứ tự đầu ra vẫn theo `roomId` (trần được thêm trước kiểm hoàn thiện, cùng thứ tự sắp).

**Kết luận: giữ APPROVE** — P2 #1 đã sửa đúng và khớp caller dự kiến; P2 #2 đạt phần chặn của R-38 (nợ đã có dòng), phần
trường còn thiếu hạ thành P3 mới #1, nên sửa trước khi merge. Điều kiện: lượt CI 47543664914 trên b7922c4c xanh.
