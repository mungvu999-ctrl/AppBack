# Review merge feature/m1-01-f-compile-plan-bpy → main (lát M1-f, PR #200)

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#200
  (xếp chồng, base `feature/m1-01-e-build-plan` = PR #199 ở 9e15f1d9, đã APPROVE) · Commit đầu nhánh: df963293de2f.
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47557862295 (`workflow_dispatch` trên
  nhánh, headSha df963293de2f = đầu nhánh, `conclusion: success`, 20/20 job đạt: changes, lint, typecheck, build, perf,
  contract, unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage). Reviewer chờ lượt chạy xong bằng `gh run watch
  --exit-status` (mã thoát 0).
- Cổng tại chỗ: **không chạy** `run.sh verify --fast` (R-33b; người điều phối cấm chạy cổng trên máy cho phiên này). Bằng
  chứng cổng chỉ lấy từ CI trên đúng SHA đầu nhánh. Không có Blender trên máy hay CI: `compile_plan.bpy` chỉ được review
  bằng đọc mã, đối chiếu từng khoá với bộ sinh `build.py`/`plan/*`/`materials.py`/`assets.py`.
- Độ phủ: job `coverage` của cùng lượt, `coverage_gate: đạt` — tổng dòng 99,40 % · nhánh 97,57 %; gói bị chạm
  `packages/domain` 99,71 % / 98,70 %, `apps/worker/model_export` 100 % / 100 % (`blender.py`; `.bpy` ngoài độ phủ như
  `lighting_bake/bake_glb.bpy`).
- Bảng chấm: `git show 5e08d45f^:docs/RULE.md` §3/§5, cộng `docs/RULE-CODE.md`.

## Phạm vi

Diff: `git diff origin/feature/m1-01-e-build-plan...origin/feature/m1-01-f-compile-plan-bpy` — 1 commit (`df963293
feat(model_export): run plan.json in Blender, scope names by level`, trailer `Prompt: M1-01` + `Co-Authored-By`), 12 tệp,
+469/−8: `compile_plan.bpy` 366 dòng (307 dòng không trống/không chú thích), `blender.py` 28, `__init__.py` 4,
`build.py` +1/−1, `plan/schema.py` +11/−4, `version.py` +1/−1, test 43 dòng, `changes/M1-01.md` +16. Mã sản phẩm ≈ 350 dòng
không trống — dưới trần 600 của lát và dưới 400 dòng logic (không MNT-05).

Điều kiện dừng sớm: cây sạch (worktree review riêng ở df963293, `git status --porcelain` rỗng); có `changes/M1-01.md`
(mục "Lát M1-f"); dòng đầu commit đúng mẫu, trailer đúng; không chạm `docs/charter/*`, `openapi.json`, `uv.lock`,
`APPFRONT_SHA`, `tools/verify/*`, `pyproject.toml`; không `pragma`, `noqa`, `type: ignore`, `skip`/`xfail` mới; không hạ
ngưỡng → không REJECT sớm.

Đối chiếu nhánh cũ: `git diff feature/m1-01-model-export:apps/worker/model_export/compile_plan.bpy df963293:…` chỉ khác
(a) docstring (bỏ tham chiếu HOP-DONG-M1, thêm đoạn hợp đồng tên theo tầng, ngưỡng `DEGENERATE_M2`), (b) `with open(...)`,
(c) `PRISMS[(level, name)]` và `cutters_by_target[(level, target)]`. Phần còn lại trùng từng byte với bản đã chạy trên f14 ở
nhánh cũ (ngưỡng suy biến "đo trên nt-02, 07/11"). Mô tả PR khớp diff.

### Các điểm người điều phối yêu cầu xét

1. **`.bpy` đọc đúng mọi khoá bộ sinh tạo ra** — đối chiếu từng khoá:
   - `levels[]`: `id`, `name`, `elevation`, `height` đọc đúng (`hidden` không đọc — tầng ẩn chỉ có Empty `Level_<id>` không
     con, chấp nhận).
   - `materials{}`: `color` (3 số sRGB 0..1 từ `hex_rgb`, đổi tuyến tính), `roughness`, `metallic`, `transmission` (→
     `Transmission Weight`, đúng tên ở Blender 4.5.15 mà `worker.Dockerfile` ghim), `maps.base|rough|normal`, `sizeM`,
     `editorRef`/`prov`/`label` → custom props. Đủ.
   - `prisms[]`: `name`, `level`, `group`, `kind`, `appId`, `rings`, `caps` (chỉ số vào các vòng nối liền — khớp
     `cap_triangles`; vòng không điểm khép nên không có cạnh độ dài 0), `z0`/`z1`, `faceMaterials.side|top|bottom` và
     `sideByRoom[].ring|edgeIndex|material` (cạnh `i` = đỉnh `i`→`i+1`, đúng quy ước `_side_by_room`), `props`. Hướng mặt:
     vòng ngoài CCW/lỗ CW (`polygon_rings`) cho pháp tuyến bên ra ngoài; nắp trên CCW, nắp dưới đảo. Đúng.
   - `cutters[]`: `level` (mới), `target`, `box.c|size|angle`; khoá tra `(level, target)` khớp `PRISMS[(level, name)]`.
     Hộp khoét đặt theo `matrix_world` của nhóm cha (= cao độ tầng), cùng hệ với lăng trụ. Đúng.
   - `assemblies[]`: `name`, `level`, `group`, `appId`, `props`; `pivots[].name|at|angle|props`; `boxes[].name|parent|c|
     size|angle|pitch|material|props`. `pitch` quay `-pitch` quanh Y rồi `angle` quanh Z → đầu +X nâng lên, đúng docstring
     `schema.py`. Cửa: `parent` là gốc hoặc pivot; cầu thang: `parent` = tên assembly, không pivot. Đúng.
   - `instances[]`: `name`, `level`, `model`, `at`, `rotZ`, `scale`, `props` (không có `group` → mặc định `Furniture`).
     Đúng với `AssetResolver.resolve_furniture`.
   - `stamps` → custom props của `Building`. `records` của plan không đọc (task gộp) — đúng thiết kế.
2. **Hộp kích thước 0 hoặc âm** — không tới được từ `build_plan` hôm nay: ô mở bỏ assembly khi `min(size) <= 0`
   (`openings.py:84`), hộp khoét có `w > MIN_OPENING_MM`, `thicknessM > 0` (`wall_plan` bỏ tường dày ≤ 0), `h >
   MIN_OPENING_MM`; cầu thang có `going = length/(risers-1) > 0`, rộng ≥ `STAIR_MIN_SIDE_MM`; chiều cao là `PositiveMm` ở
   biên API. Nhưng cả `validate_plan` lẫn `.bpy` không kiểm: hộp cỡ âm thành khối lộn trong (pháp tuyến vào trong), hộp
   cỡ 0 thành mặt suy biến; với hộp khoét, toán hạng lộn trong làm EXACT DIFFERENCE sai. Xem finding #1.
3. **Rò tài nguyên Blender** — không rò đáng kể: `bpy.data.meshes.remove(cutter.data)` (mặc định `do_unlink=True`) xoá luôn
   đối tượng dùng mesh đó, nên `_cutters` rỗng trước tường kế tiếp; mesh cũ của lăng trụ bị xoá sau boolean; collection
   `_cutters` bị xoá sau vòng lặp (kể cả khi không có hộp khoét); đối tượng nhập từ glTF bị xoá, chỉ giữ mesh dùng chung
   cho bản sao. Một `BMesh` không `free()` tường minh (Nit #6). Ảnh vật liệu nạp trùng (finding #3).
4. **`EXECUTOR_SHA` khớp tệp** — reviewer tự băm: `git show df963293:apps/worker/model_export/compile_plan.bpy | sha256sum`
   = `c6f1cca218c3afad0f93b09a2e556f55f4929d4624d4cadff0a0fa89f72705d8` (cả khi bỏ `\r`) = hằng trong `version.py:17`.
   `test_version.py` chặn khi quên cập nhật.
5. **Hợp đồng tên theo tầng** — `_fan_cutters` gắn `level` cho mọi hộp khoét; `_check_cutters` kiểm trùng `(level, name)` và
   đích cùng tầng; test phủ: đích sai tầng, thiếu `level`, trùng tên trong tầng, cùng tên hai tầng hợp lệ, và
   `validate_plan(build_plan(...))` với hai tầng chung id. Trùng tên trong tầng không tới được từ bộ sinh: id W4 là
   `<tiền tố>_<ULID>` (`packages/core/ids.py`), hậu tố mảnh `_<k>` không thể đụng id khác.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | LOG-02 | `validate_plan` (cổng duy nhất trước Blender) không phủ hết tiền điều kiện mà `.bpy` dựa vào: `size` của hộp/hộp khoét > 0, `z1 > z0` của lăng trụ, `level` của lăng trụ/assembly/instance có trong `levels[].id` (`LEVELS[level]` ném `KeyError`), `boxes[].parent` thuộc {tên assembly, tên pivot} (`nodes[...]` ném `KeyError`). Hôm nay bộ sinh không tạo ca sai (xem điểm 2), nhưng `plan.json` là hợp đồng biên giữa domain và bộ thực thi: sai sẽ ra traceback Blender mã 1 (task chỉ thấy "Blender hỏng") hoặc tệ hơn, hộp khoét lộn trong khoét sai mà không lỗi. | `plan/schema.py:104-118`; `compile_plan.bpy:118`, `:215-224`, `:268` | Thêm vào `validate_plan`: mọi `size` > 0, `z1 > z0`, `level` ∈ tập id tầng, `parent` hợp lệ; mỗi luật một ca trong `test_validate_plan__rejects`. |
| 2 | P3 | OBS-01 | `geometry.json` (`open`, `degenerateObjects`) ghi `name`, `appId`, `kind` nhưng không ghi tầng. Theo chính hợp đồng mới của lát (tên chỉ duy nhất trong tầng, Blender đổi tên trùng thành `.001`), task M1-h gộp kết quả kiểm vào sổ (`records[].level`) không còn cách nào biết đối tượng hở thuộc tầng nào ngoài tra ngược theo `appId`. | `compile_plan.bpy:206-207`, `:269-270`, `:352` | Ghi `levelId` vào custom props của lăng trụ/hộp (cũng có ích cho FE) và thêm `"level"` vào `info`. |
| 3 | P3 | PERF-05 | `bpy.data.images.load(path)` không `check_existing=True`: nhiều vật liệu dùng chung một tệp ảnh (hay `base` và `rough` cùng tệp) nạp thành nhiều datablock, GLB nhúng (và mã hoá lại JPEG) mỗi bản một lần — tệp to hơn, xuất chậm hơn. | `compile_plan.bpy:77` | Cache theo `(rel, colorspace)` trong `image_node` (hoặc `check_existing=True` khi colorspace trùng). |
| 4 | P3 | LOG-02 | `world_uv` tra cỡ lặp bằng `SIZES.get(mats[i].name)`. Blender 4.5 cắt tên datablock ở 63 byte, còn `MaterialRef` cho phép `library:` + 64 ký tự (72 ký tự, `spatial/model.py:97`): khoá dài bị cắt thì tra hụt → UV dùng cỡ 1,0 thay vì `sizeM` của gói (vân gạch/gỗ sai tỉ lệ, không lỗi, không bản ghi). Hai khoá dài trùng 63 byte đầu còn thành `.001`. | `compile_plan.bpy:83`, `:103`, `:324` | Tra theo đối tượng vật liệu, không theo tên: ghi `mat["sizeM"]` (custom prop) hay giữ dict `{mat.as_pointer(): size}`. |
| 5 | P3 | R-34 / TEST-01 | `.bpy` chưa chạy thật lần nào ở nhánh này (CI không có Blender); `changes/M1-01.md` ghi "chạy thử trên stack f14 khi có task (lát M1-h)" nhưng không có dòng `NO-` — R-34 đòi mọi việc hoãn có dòng nợ. Rủi ro thấp vì phần mã khác nhánh cũ (đã chạy trên f14) chỉ là khoá tra theo tầng. | `changes/M1-01.md` (mục "Lát M1-f"), `compile_plan.bpy` | Thêm `NO-930`: chạy `compile_plan.bpy` trên plan mẫu hai tầng chung id (f14), khẳng định `model.glb` mở được, hộp khoét đúng tầng, `geometry.json` `open = []`; chủ M1-01 (M1-h), P3, Mở. |
| 6 | Nit | MNT-02 | `box_mesh(...).to_mesh(mesh)` không `free()` BMesh (CPython giải phóng khi hết tham chiếu, nhưng mọi chỗ khác `free()` tường minh). | `compile_plan.bpy:237` | Giữ biến, `bm.free()` sau `to_mesh`. |
| 7 | Nit | PERF-01 | `view_layer.update()` sau **mỗi** hộp của assembly (và mỗi đối tượng trong `world_uv`); mỗi lần thêm đối tượng làm dựng lại quan hệ depsgraph → O(N²) theo số đối tượng. Lần cập nhật sau hộp không cần: gán `matrix_world` của pivot đã ghi thẳng ma trận thế giới. Chưa đo. | `compile_plan.bpy:271`, `:318` | Đo trên toà lớn ở M1-h; nếu đáng, đặt `obj.matrix_basis = parent.matrix_world.inverted() @ root.matrix_world` và chỉ `update()` một lần mỗi assembly. |
| 8 | Nit | SEC-07 | `os.path.join(PACK, rel)` không kiểm chứa: `rel` tuyệt đối hay có `..` sẽ nạp tệp ngoài gói vào GLB. Hôm nay `maps.*` đến từ gói (máy chủ) và `model` là `models/<[a-z0-9_-]+>.glb` nên an toàn. | `compile_plan.bpy:71`, `:284` | Phòng thủ chiều sâu: `validate_plan` từ chối đường tuyệt đối/`..` ở `maps.*` và `instances[].model`. |
| 9 | Nit | R-02 | Docstring `validate_plan` chưa nêu hai luật mới (trùng tên trong tầng, đích khác tầng). | `plan/schema.py:105-106` | Bổ sung câu. |

Miền không chạm: CON (tiến trình Blender một lượt, không trạng thái dùng chung), RES (không gọi ra ngoài; quá hạn/huỷ
thuộc task M1-h), DB (không migration), API HTTP/openapi (không đổi). SEC: không biên HTTP; xem Nit #8.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 5 (Nit #8) | 1,25 |
| CON | 15% | 5 | 0,75 |
| LOG | 15% | 4 (P3 #1, #4) | 0,60 |
| PERF | 10% | 4 (P3 #3) | 0,40 |
| RES | 10% | 5 | 0,50 |
| DB, API | 10% | 5 | 0,50 |
| TEST | 7% | 4 (P3 #5) | 0,28 |
| OBS, OPS | 5% | 4 (P3 #2) | 0,20 |
| MNT | 3% | 5 (Nit #6, #9) | 0,15 |

Tổng: 4,63 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1/P2, tổng 4,63 ≥ 4,0, CI xanh 20/20 trên đúng df963293 (độ phủ `packages/domain` 99,71 % / 98,70 %,
`apps/worker/model_export` 100 %). `compile_plan.bpy` là bản port trung thành của bộ thực thi đã chạy trên f14 ở nhánh cũ,
chỉ đổi khoá tra sang `(level, name)`; mọi khoá mà `build.py`/`plan/*` sinh ra đều được đọc đúng tên, đúng hệ toạ độ, đúng
chiều mặt; không rò collection/đối tượng phụ; `EXECUTOR_SHA` khớp tệp (reviewer tự băm). Hợp đồng tên theo tầng chốt Nit
#6 của review #199, có test hai tầng chung id qua `validate_plan(build_plan(...))`.

Điều kiện: lát này chỉ vào `main` sau khi #199 (base) vào trước, rồi đổi base PR sang `main`. P3 #1–#5 không chặn; theo
R-38, trước khi merge cấp dòng `NO-930…` trong `changes/M1-01.md` cho các P3 chưa sửa (ít nhất #5 — chạy thật trên f14),
hoặc sửa #1 (`validate_plan`) và #4 (tra `sizeM` theo đối tượng) ngay ở lát M1-h.

Phiên này không sửa mã, không merge.
