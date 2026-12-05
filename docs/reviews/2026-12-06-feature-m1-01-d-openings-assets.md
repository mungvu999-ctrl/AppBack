# Review merge feature/m1-01-d-openings-assets → main (lát M1-d, PR #198)

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#198
  (base `main` = b866ced1) · Commit đầu nhánh: 497e4bd2cf2a.
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47554757641 (`pull_request`,
  headSha 497e4bd2cf2a = đầu nhánh, `conclusion: success`, 20/20 job đạt: changes, lint, typecheck, build, perf, contract,
  unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage). `gh pr checks 198`: mọi check `pass` (cả `commits`,
  CodeQL `analyze (python|actions)`).
- Cổng tại chỗ: **không chạy** `run.sh verify` hay `--fast` (R-33b; người gọi cấm chạy cổng trên máy). Không chạy test đích:
  các khẳng định số học dưới đây tính tay từ mã và hằng `defaults.py`, đủ chắc để không cần chạy.
- Độ phủ: job `coverage` của cùng lượt, `coverage_gate: đạt` — tổng dòng 99,39 % · nhánh 97,57 %; gói bị chạm
  `packages/domain` 99,70 % / 98,72 %. Log không in số theo tệp; reviewer không tải artifact `cov-*` (không có số riêng cho
  `plan/openings.py`, `assets.py`; con số "99 %" trong mô tả PR chưa được kiểm độc lập).
- Bảng chấm: `docs/RULE.md` đã bỏ khỏi `main` (`5e08d45f`); dùng `git show 5e08d45f^:docs/RULE.md` cho §3/§5, cộng
  `docs/RULE-CODE.md`.

## Phạm vi

`git diff origin/main...origin/feature/m1-01-d-openings-assets` — 1 commit (`497e4bd2 feat(model_export): plan openings and
resolve furniture models`, trailer `Prompt: M1-01` + `Co-Authored-By`), 10 tệp, +837/−12. Mã sản phẩm: `plan/openings.py`
317, `assets.py` 107, `materials.py` +16/−1, `plan/stairs.py` +4/−11, `units.py` +5 → +449 dòng (≈ 310 dòng logic, không
tính docstring/import/dòng trống) — dưới trần 600 của lát và dưới 400 dòng logic (không MNT-05). Test +364 dòng.

Điều kiện dừng sớm: cây sạch (`git status --porcelain` rỗng ở worktree review đúng `497e4bd2`); có `changes/M1-01.md`
(mục "Lát M1-d"); dòng đầu commit đúng mẫu; không chạm `docs/charter/*`, `openapi.json`, `uv.lock`, `APPFRONT_SHA`,
`tools/verify/*`, `pyproject.toml`; không `pragma`, `noqa`, `type: ignore`, `skip`/`xfail` mới; không hạ ngưỡng. → không
REJECT sớm.

Đối chiếu nhánh cũ `feature/m1-01-model-export` (`git diff --no-index <cũ> <mới>`):
- `plan/openings.py`: cùng công thức toạ độ, cùng thứ tự hộp/pivot. Đổi đúng như mô tả PR: `_Mats` → `MaterialResolver.picker`,
  `_world` dùng chung cho hộp/pivot/điểm dò, số trần → hằng có tên. Kiểm giá trị: tay nắm `side·(leaf_t + 0,016)/2` =
  `side·(leaf_t/2 + 0,008)` như cũ; `HANDLE_INSET_M 0,09`, `SASH_STAGGER_M 0,025`, `SASH_GAP_M 0,02`, `SILL_OVERHANG_M 0,02`,
  `SILL_DEPTH_M 0,06` trùng số cũ. `operable` dict ≡ biểu thức điều kiện cũ. Không đổi hành vi.
- `assets.py`: bỏ nhánh `{x, y, z}` + `logging` (đúng: miền thuần không log, gói trên `main` chưa ghi kiểu đó); mẫu thiếu
  `sizeMm` nay `degraded minor` thay `built` âm thầm (đúng tinh thần "không kẹp âm thầm"); bỏ `.replace(".", ",")` vô hại
  (`:.0f` không có dấu chấm).
- Sửa lỗi cầu thang: kiểm trên `main` — `_stair` cũ gọi `materials.resolve(None, role, …)` mỗi hộp, `_resolve_ref` gọi
  `book.add` mỗi lần thiếu gói → một `degraded major` mỗi mặt bậc. `picker` nhớ theo vai trò trong một thực thể; test
  `test_stairs_plan__missing_editor_tread_recorded_once` khẳng định đúng `["material", "stair"]`. Sửa ở gốc cho cả hai caller
  không mang vật liệu (cầu thang, ô mở), R-19 đạt. `units.rounded` thay `_r3` ở hai nơi (R-07).
- Biên tin cậy: `Opening` (`spatial/model.py:269-290`) bắt buộc `offsetMm ≥ 0`, `widthMm/heightMm > 0`, `sillHeightMm ≥ 0`,
  `kind ∈ {door, window}`, `doorStyle` chỉ với cửa đi lùa; `Furniture.boundingBox` bắt buộc, `model.src` đúng mẫu
  `^/items/[a-z0-9_-]+/model\.glb$` — nên truy cập `o["…"]`/`f["boundingBox"]` không ném với dữ liệu hợp lệ. Tường < 20 mm bị
  `wall_plan` loại → `_frame` không chia 0. `models/{mid}.glb`: `mid` từ regex `[a-z0-9_-]+` hoặc từ bảng mặc định của gói
  (tin cậy) và phải có trong `models.json` → không path traversal.

Các module mới chưa ai gọi trong mã sản phẩm (`build.py` đến ở M1-e theo `changes/M1M2-PLAN.md`) — đúng cách lát xếp chồng,
không tính là mã chết.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | LOG-02 / R-13 | Ô mở hẹp/thấp hợp lệ (trên `MIN_OPENING_MM` = 50) sinh hộp **kích thước âm** mà sổ vẫn ghi `built info`. Cửa đi: `cw = w − 2·0,045` → rộng ≤ 90 mm cho cánh âm; cửa lùa: kính `cw/2 − 2·0,05` → rộng < 290 mm âm. Cửa sổ: kính `(w − 0,1)/n − 0,02` → rộng < 120 mm (1 cánh) / < 140 mm (2 cánh) âm, cao < 120 mm âm. Ví dụ cửa sổ thông gió 100 x 100 mm: kính `(−0,02, 0,008, −0,02)`. Blender dựng hộp scale âm (lật pháp tuyến) và báo cáo không nói gì. Không test biên này. | `plan/openings.py:251, 268, 304, 312`; `_skip_reason` `:100` | Ngưỡng tối thiểu theo assembly (vd cửa đi ≥ `2·DOOR_LINING_M + ε`, lùa ≥ `2·(2·WINDOW_FRAME_W_M) + 2·DOOR_LINING_M`, cửa sổ ≥ `2·WINDOW_FRAME_W_M + SASH_GAP_M` mỗi cánh): dưới ngưỡng → chỉ khoét + `degraded minor` "ô mở quá nhỏ để dựng khung"; thêm test hai ca. |
| 2 | P3 | LOG-06 | Cửa đi `swing="fixed"` (hợp lệ theo `Opening.swing`) rơi vào `_leaves` như cánh bản lề trái, pivot `operable: "hinge"` — trong khi cửa sổ `fixed` được ghi `operable: "fixed"`. Người dùng Blender/SketchUp sẽ thấy cánh cố định xoay được. | `plan/openings.py:277, 283` | `operable = "fixed"` khi `swing == "fixed"` (giữ một cánh), thêm test. |
| 3 | P3 | R-11 / R-10 | `CUT_ONLY_KINDS = ("gap", "void", "opening")` và mặc định `o.get("kind") or "opening"` không thể xảy ra: `Opening.kind: Literal["door", "window"]` là bắt buộc ở biên (`spatial/model.py:274`), không nguồn nào trên nhánh cũ lẫn mới sinh ba kiểu này. Test `test_openings_plan__gap_void_cutter_only` kiểm dữ liệu mà hợp đồng cấm. | `plan/openings.py:47-48, 70, 79-81`; `tests/test_openings.py:204-211` | Xoá nhánh + test (R-11), hoặc ghi rõ nguồn sẽ sinh các kiểu này (nếu M1-e đọc tài liệu Pascal thô) trong docstring hằng. |
| 4 | P3 | R-02 | Docstring hằng tả sai số liệu: `HANDLE_SIZE_M` "nhô khỏi mặt cánh 8 mm" — tâm cách mặt 8 mm, dày 16 mm nên nhô **16 mm** (mặt trong áp sát cánh); `SILL_OVERHANG_M` "nhô khỏi mặt tường phía phòng 20 mm" — tâm cách mặt tường 20 mm, sâu 60 mm nên bậu nhô **50 mm** và ngập 10 mm vào tường. `SILL_DEPTH_M` dùng cho hai đại lượng (độ sâu bậu và phần dài thêm `w + SILL_DEPTH_M`). M1-e (Blender) đọc các mô tả này. | `plan/openings.py:38-39, 44-46, 288, 315-316` | Sửa câu chữ ("tâm cách mặt …"), tách `SILL_EXTRA_LEN_M` nếu hai số có thể khác nhau. |
| 5 | P3 | R-34 | `changes/M1M2-PLAN.md` §3 liệt kê NO-M1-8 ("dữ liệu cũ có ô mở vượt tường") là nợ còn hiệu lực, cấp mã ở "lát chạm tới"; lát này chính là nơi sinh `degraded major` "ô mở vượt đầu/cao tường" nhưng không cấp `NO-9xx` (đã cấp cho NO-M1-2/4/11/12). | `changes/M1-01.md:89-98`; `plan/openings.py:141-150` | Thêm `NO-908` theo khuôn "Nguyên nhân gốc … Chủ … Mức … Mở." (hoặc ghi "hết hiệu lực" kèm lý do nếu `PUT layer` H4 đã chặn dữ liệu mới và chỉ còn dữ liệu cũ). |
| 6 | Nit | R-10 | `if self._skip(f, mid, level, book) or mid is None` — vế `mid is None` chỉ để thu hẹp kiểu cho mypy, `_skip` đã trả `True` khi `mid is None`. | `assets.py:88` | Có thể để `_skip` trả `str | None` (id mẫu đã kiểm) thay `bool`; không bắt buộc. |

Đã kiểm và không thành finding: số `NO-904…907` trong dải NO-900…929 và không trùng trên `origin/*`; đủ trường R-34 (gốc, chủ,
mức P2/P3, "Mở"). Docstring đủ cho mọi hàm mới, kể cả hàm lồng (R-01). Hàm dài nhất `openings_plan` ≈ 33 dòng thân, `_door`
≈ 20 (R-08). Test: hai phía bản lề, hai cánh, lùa/âm tường/xếp, 4 kiểu cửa sổ × phía phòng, vượt đầu tường (cả âm), vượt cao,
dung sai 1 mm, 4 ca bỏ qua, tường xoay; `assets`: mẫu tài liệu, mặc định `kind|variant` → `kind`, lệch ±30 % hai chiều, 3 ca
bỏ qua, `sizeMm` hỏng, `{w,d,h}` — negative case đủ, không phụ thuộc thời gian/thứ tự, hàm thuần chạy song song được.

Miền không chạm: CON (hàm thuần; `picker` giữ cache cục bộ trong closure, không trạng thái dùng chung), RES (không gọi ra
ngoài), DB/API (không migration, không đổi openapi/dây), OBS (bỏ `logging` trong miền thuần — đúng ranh giới).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 5 | 1,25 |
| CON | 15% | 5 | 0,75 |
| LOG | 15% | 4 (P3 #1, #2) | 0,60 |
| PERF | 10% | 5 | 0,50 |
| RES | 10% | 5 | 0,50 |
| DB, API | 10% | 5 | 0,50 |
| TEST | 7% | 4 (P3 #1 thiếu test biên) | 0,28 |
| OBS, OPS | 5% | 5 | 0,25 |
| MNT | 3% | 4 (P3 #3, #4, #5; Nit #6) | 0,12 |

Tổng: 4,75 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1/P2, tổng 4,75 ≥ 4,0, CI xanh 20/20 trên đúng `497e4bd2`. Port `plan/openings`, `assets` trung thành với
nhánh cũ (đối chiếu từng công thức), các điểm khác nhánh cũ đúng như mô tả PR; sửa lỗi cầu thang ghi sổ trùng là sửa gốc,
có test hồi quy. Không chặn merge. Khuyến nghị (không bắt buộc):

1. #5 (R-34): thêm dòng `NO-908` cho NO-M1-8 — rẻ, nên làm trước khi merge hoặc ở lát M1-e.
2. #1 (kích thước âm) và #2 (cửa đi `fixed`): sửa trước M1-e, khi `compile_plan.bpy` bắt đầu đọc `boxes[].size` và
   `pivots[].props.operable`; nếu để sau thì cấp `NO-9xx`.
3. #3, #4, #6 tuỳ tác giả.

Phiên này không sửa mã, không merge.
