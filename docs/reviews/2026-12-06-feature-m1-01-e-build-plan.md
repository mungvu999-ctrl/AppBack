# Review merge feature/m1-01-e-build-plan → main (lát M1-e, PR #199)

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#199
  (xếp chồng, base `feature/m1-01-d-openings-assets` = PR #198 ở b82a2956) · Commit đầu nhánh: fcc093f61ec5.
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47555921386 (`workflow_dispatch` trên
  nhánh, headSha fcc093f61ec5 = đầu nhánh, `conclusion: success`, 21/21 job đạt: changes, lint, typecheck, build, perf,
  contract, unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage). Lượt 47555175343 trên SHA cũ 71025de3 bị người
  điều phối huỷ sau khi rebase lên b82a2956; `git range-diff 497e4bd2..71025de3 b82a2956..fcc093f6` chỉ khác một dòng ngữ
  cảnh trong `changes/M1-01.md`, diff riêng của lát giữ nguyên — reviewer đã tự chạy lại range-diff.
- Cổng tại chỗ: **không chạy** `run.sh verify --fast` (R-33b; người điều phối cấm chạy cổng trên máy cho phiên này). Bằng
  chứng cổng chỉ lấy từ CI trên đúng SHA đầu nhánh.
- Độ phủ: job `coverage` của cùng lượt, `coverage_gate: đạt` — tổng dòng 99,39 % · nhánh 97,57 %; gói bị chạm
  `packages/domain` 99,71 % / 98,70 %. Log không in số theo tệp; không có số riêng cho `build.py`.
- Bảng chấm: `git show 5e08d45f^:docs/RULE.md` §3/§5, cộng `docs/RULE-CODE.md`.

## Phạm vi

Diff: `git diff origin/feature/m1-01-d-openings-assets...origin/feature/m1-01-e-build-plan` — 1 commit (`fcc093f6
feat(model_export): assemble plan.json from the plan modules`, trailer `Prompt: M1-01` + `Co-Authored-By`), 5 tệp,
+571/−4: `build.py` 277 dòng (≈ 239 dòng không trống/không chú thích, gồm cả docstring), `plan/schema.py` +3/−1
(`SCHEMA_VERSION` một nguồn), `plan/slabs.py` +2/−1 (`floor_holes: Sequence`), test 272 dòng, `changes/M1-01.md` +17/−2.
Mã sản phẩm ≈ 282 dòng — dưới trần 600 của lát, dưới 400 dòng logic (không MNT-05).

Điều kiện dừng sớm: cây sạch (worktree review riêng ở fcc093f6, `git status --porcelain` rỗng); có `changes/M1-01.md`
(mục "Lát M1-e"); dòng đầu commit đúng mẫu; không chạm `docs/charter/*`, `openapi.json`, `uv.lock`, `APPFRONT_SHA`,
`tools/verify/*`, `pyproject.toml`; không `pragma`, `noqa`, `type: ignore`, `skip`/`xfail` mới; không hạ ngưỡng → không
REJECT sớm.

Đối chiếu nhánh cũ (`git diff -w 07a957d9:packages/domain/model_export/build.py <mới>`): cùng công thức, cùng thứ tự đầu ra;
khác ở (a) tách `_level` thành `_level`/`_room_prisms`/`_style_record`/`_level_row`, gom tham số vào `_Part`/`_Ctx`; (b) gõ
`WallPlan`/`StairPlan`/`SlabPlan`/`BaseGeometry` thay `Any`; (c) `zip(..., strict=True)` trong `_side_by_room` (vòng và
vòng xoay cùng độ dài — an toàn); (d) `_prisms` bắt `ValueError` (NO-900). Không thấy thay đổi hành vi ngoài (d).

### Ba điểm người điều phối yêu cầu xét

1. **Định tuyến lỗ cầu thang** — đúng hợp đồng `slab_plan` của #195. `_stairs` gom `upper_slab_holes` của tầng hiện `i`
   vào `upper_holes[tầng hiện i+1]`; `_level` truyền chúng làm `floor_holes` cho `slab_plan` (trừ khỏi sàn hoàn thiện
   trong `slab_plan`) và tự `_minus(sl.structural, floor_holes)` (sàn kết cấu); `own_ceiling_holes` của chính tầng chỉ trừ
   khỏi trần (`_room_prisms`). Mỗi lỗ trừ đúng một lần, đúng mặt. Test `test_build_plan__stair_holes_routed` khẳng định đủ
   năm mặt: sàn kết cấu L-2 có lỗ, sàn hoàn thiện L-2 có lỗ, **trần L-2 không** có lỗ, trần L-1 có lỗ, sàn hoàn thiện L-1
   không có lỗ; cùng ca tầng đơn (`upper=None`). `stairs_plan` bị thay bằng fake trả `StairPlan` — fake ở tầng logic phía
   trên, không khẳng định SQL/khoá (K23 đạt); cầu thang thật đã có test riêng ở #195.
2. **NO-900 trong `_prisms`** — bắt `ValueError` quanh `polygon_rings` + `cap_triangles`, bỏ đúng mảnh `k`, ghi
   `degraded major` "bỏ mảnh k: …", mảnh khác vẫn dựng; test dùng đa giác hợp lệ có lỗ chạm vòng ngoài tại một đỉnh.
   Đây là chặn triệu chứng, không sửa gốc (R-19), nhưng nợ gốc có dòng `NO-900` đủ trường R-34 (gốc: bảng tra đỉnh theo
   toạ độ; hướng sửa; chủ M1-01; P3; Mở) — chấp nhận ở mức P3. Hai hệ quả biên xem finding #1, #2.
3. **Tính tất định** — tầng sắp theo `(order, levelId)` (test đảo thứ tự tầng → kế hoạch `==`); tường và phòng do
   `wall_plan`/`slab_plan` tự sắp; `materials_table` sắp khoá; `upper_holes` hợp bằng `union_all` nên không phụ thuộc thứ
   tự cầu thang. Ô mở, đồ đạc, bản ghi đi theo thứ tự danh sách trong `layer` (snapshot không sắp bên trong lớp) — tất
   định theo ảnh chụp (cùng `snapshotSha` → cùng plan); docstring chỉ hứa "không phụ thuộc thứ tự tầng" nên không sai
   (xem Nit #5).

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | LOG-06 | Đường NO-900 không đi trọn: nếu `_prisms` bỏ **mọi** mảnh của một tường, `_wall_prisms` không trả lăng trụ nào cho `Wall_X`, nhưng `openings_plan` vẫn sinh hộp khoét `target = Wall_X` (nó chỉ biết `wp.pieces`). `_fan_cutters` "đích lạ giữ nguyên" → cutter trỏ tới lăng trụ không có → `validate_plan._check_cutters` ném `ValueError` → cả lượt xuất hỏng, trái với ý "bỏ mảnh, vẫn dựng". Đích lạ chỉ xảy ra đúng ở ca này (`openings_plan` không sinh cutter cho tường vắng), nên nhánh "giữ nguyên" thực chất là nhánh gây lỗi. Hiếm (chân tường hiếm có lỗ chạm đỉnh). | `build.py:132-139`, `:204`, `:212-213`; `plan/schema.py` `_check_cutters` | Trong `_fan_cutters`/`_level`: cutter không có đích → bỏ, ghi ô mở `degraded major` "tường chủ không dựng được"; sửa test `test_fan_cutters__split_wall_parts` (ca `Wall_X`). Hoặc sửa gốc NO-900 thì ca này biến mất. |
| 2 | P3 | LOG-02 | Sau `_minus` không qua `units.solid` (khác `slab_plan` luôn `solid(...)` sau boolean): mảnh vụn < `SLIVER_AREA_M2` của sàn kết cấu/trần sau khi trừ lỗ vẫn thành lăng trụ (và dễ rơi vào đường NO-900). Trần bị lỗ trần phủ hết thì biến mất không bản ghi, trong khi sàn hoàn thiện cùng ca ghi `degraded minor`. `union_all(holes)` không `grid_size` (trong `slab_plan` có). Thừa hưởng nhánh cũ. | `build.py:142-144`, `:187`, `:209` | `_minus` trả `solid(shapely.difference(geom, shapely.union_all(holes, grid_size=GRID), grid_size=GRID))`; trần rỗng sau trừ → bản ghi như sàn. |
| 3 | P3 | R-07 | Biểu thức `room_polys` chép nguyên văn `plan/openings.py:66` (`[Polygon([to_m(p) for p in r["outline"]]) for r in rooms if len(r.get("outline") or ()) >= 3]`); hai nơi có thể lệch nhau khi luật đường bao đổi (`slabs._room_polygon` đã `make_valid` + lưới, hai chỗ này không). | `build.py:203`; `plan/openings.py:66` | Một hàm `room_polygons(rooms)` (trong `units` hoặc `plan/slabs`) dùng cho cả hai; hoặc `openings_plan` nhận `room_polys` từ `build`. |
| 4 | P3 | LOG-06 | Cầu thang của tầng bị `_level` bỏ (không tường → `critical`) vẫn được `_stairs` xử lý trước: sổ ghi `stair built info "nối tầng …"` và `upper_slab_holes` vẫn khoét sàn tầng trên, nhưng assembly không vào plan (`return` sớm). Plan tự mâu thuẫn (lỗ sàn không có cầu thang, sổ nói đã dựng). Mức thấp vì tầng `critical` → `blocked`. | `build.py:147-160`, `:200-202`, `:260` | Chỉ gọi `_stairs` cho tầng có `wall_plan` dựng được (hoặc bỏ lỗ/bản ghi của cầu thang khi tầng bị bỏ); thêm một ca test. |
| 5 | Nit | LOG-06 | Thứ tự `cutters`/`assemblies`/`instances`/`records` theo thứ tự danh sách của `layer`; `fingerprint` không chứa nội dung lớp. Hai ảnh chụp cùng `revision` nhưng nguồn trả danh sách khác thứ tự sẽ cho `plan.json` khác byte (hình học như nhau). Hiện an toàn vì lớp là tài liệu JSON lưu nguyên thứ tự. | `build.py:212-218` | Ghi rõ giả định trong docstring `build_plan`, hoặc sắp ô mở/đồ đạc theo `id` khi dựng. |
| 6 | Nit | API (hợp đồng plan) | Tên lăng trụ (`Wall_<id>`, `Floor_<id>`, `Ceiling_<id>`) và `cutter.target` không kèm tầng; duy nhất chỉ nhờ id W4 (tiền tố + ULID) duy nhất toàn dự án. `validate_plan` không kiểm tên trùng; test dùng cùng `W-1`/`R-1` cho hai tầng (`test_build_plan__input_order_independent`, `..._stair_holes_routed`) nên plan test có tên trùng mà vẫn "hợp lệ". | `build.py:120`, `:174`, `:186`; `tests/test_build.py:142`, `:166` | Ở lát `compile_plan.bpy`: chốt hợp đồng (tên duy nhất toàn plan, `validate_plan` kiểm) hay thêm `level` vào cutter; test dùng id khác nhau theo tầng. |
| 7 | Nit | OBS-02 | `reason` của bản ghi NO-900 nhúng thông điệp kỹ thuật của `cap_triangles` ("cạnh vòng … thuộc 0 tam giác nắp"), trong khi `records.py` nói `reason` là câu FE hiện nguyên văn. | `build.py:75` | Câu cho người dùng ("mảnh k không dựng được nắp, đã bỏ"); chi tiết kỹ thuật vào log worker. |
| 8 | Nit | R-34 (doc) | `compile_plan.bpy` ghi "tách sang lát sau" nhưng không nói lát nào; bảng `changes/M1M2-PLAN.md` (M1-e 635 dòng gồm `.bpy`, M1-f phụ thuộc M1-e) và dòng `EXECUTOR_SHA … đến ở lát M1-e` (`changes/M1-01.md:26`) chưa cập nhật. | `changes/M1-01.md:26`, `:89` | Ghi tên lát nhận `.bpy` và sửa dòng `EXECUTOR_SHA`. |

Miền không chạm: SEC (hàm thuần, không biên HTTP/tệp/bí mật), CON (không trạng thái dùng chung ngoài `RecordBook`/
`MaterialResolver` tạo mới mỗi lần gọi), RES (không gọi ra ngoài), DB (không migration). PERF: một lượt qua tầng; mọi phép
nặng nằm ở `plan/*` đã review; `_fan_cutters` O(cutter × lăng trụ tường) của một tầng — nhỏ.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 5 | 1,25 |
| CON | 15% | 5 | 0,75 |
| LOG | 15% | 4 (P3 #1, #2, #4) | 0,60 |
| PERF | 10% | 5 | 0,50 |
| RES | 10% | 5 | 0,50 |
| DB, API | 10% | 5 (Nit #6) | 0,50 |
| TEST | 7% | 5 | 0,35 |
| OBS, OPS | 5% | 5 (Nit #7) | 0,25 |
| MNT | 3% | 4 (P3 #3) | 0,12 |

Tổng: 4,82 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1/P2, tổng 4,82 ≥ 4,0, CI xanh 21/21 trên đúng fcc093f6 (độ phủ `packages/domain` 99,71 % / 98,70 %). Lỗ cầu
thang đi đúng hợp đồng `slab_plan` mới (sàn kết cấu + hoàn thiện tầng trên; trần tầng mình; trần tầng trên không bị khoét
— có test), NO-900 được chặn ở `_prisms` và nợ gốc có dòng, kế hoạch tất định theo ảnh chụp. Port từ nhánh cũ trung thành,
chỉ tách hàm và gõ kiểu.

Điều kiện: lát này chỉ vào `main` sau khi #198 (base) được duyệt và vào trước. P3 #1–#4 không chặn; nên sửa #1 và #2 cùng
lúc (cùng chạm `_minus`/cutter) ở lát `.bpy` kế tiếp, hoặc cấp `NO-9xx` trong `changes/M1-01.md` trước khi merge (R-38).

Phiên này không sửa mã, không merge.
