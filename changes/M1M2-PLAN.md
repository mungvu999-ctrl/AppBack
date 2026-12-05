# M1-01 + M2-QL — kế hoạch làm lại theo lát nhỏ (thay PR #186)

Ngày 2026-12-05. Gốc: `origin/main` `7eeeb237`. Nhánh tham khảo (không merge/rebase/cherry-pick khối):
`feature/m1-01-model-export` (`07a957d9`, M1 đã qua review lượt 2 về mã) và `origin/feature/m2-ql-suggestions`
(`16515025`, M1 + M2 + vòng sửa review M2). Tách khỏi main ở `d1deb23c`; main đã đi thêm 334 commit.

## 1. Đối chiếu với main

| Phần nhánh cũ | Trên main hiện tại | Cách làm lại |
|---|---|---|
| Quyền `model.export` | **Đã có** (`permissions/matrix.py`, dùng bởi `share_links` xuất phía FE) | Dùng lại, không thêm quyền |
| Số thao tác N49–N52 | **Đã bị dùng** (main tới N61: N50 `lighting_bake_read_availability`, N52 house proposal…) | Đánh số lại **N62** start, **N63** latest, **N64** tải tệp, **N65** `GET /api/suggestion-rules` |
| `docs/charter/*`, shim `tools.charter.pending_bind_rows`, `docs/reviews/pending/charter-*.md` | Charter đã bỏ; `tools/charter.py` đọc Loại/khoá từ `cases.toml` + `openapi.json` | Bỏ hẳn shim/tệp chờ. Hợp đồng = openapi + `cases.toml` + mô tả PR. Miễn H1 N64 vào `H1_EXEMPT`/`INFRA_OPS` như `lighting_bake_download_file` |
| Ghim `APPFRONT_SHA` nhánh FE chưa vào master (P1 review M1 lượt 2, M2 F3) | AppFront master chưa có `modelExport.ts`/`suggestionRules.ts` | **Không** đổi `APPFRONT_SHA`. Schema strict của harness `tools/contract/strict/{modelExport,suggestionRules}.ts` + `RUNNER_FILES` (tiền lệ `refresh.ts`, `houseProposal.ts`, và `drawingRemoval.ts` của PR #185) |
| Migration `r20261107_m1_01`, `r20261108_m2_ql` | Head main `r20261205_qa2_upload` | Tạo lại bằng `new_revision`, id mới theo ngày làm, `down_revision` = head lúc làm; CHECK `entity_type` cũ của M2 vẫn đúng (handover) |
| `packages/core/ids.py` (`mex`), `object_keys`, `storage/keys.py` | main thêm `dws/dwf/dwv` | Thêm `mex`, khoá `model-exports/…`, `model-export-packs/…` |
| Hàng `bake`, `file_chunks` của LB-01, `lock_project_scope`, `arc_points` | Còn nguyên | Dùng lại, task `bake.model_export.compile` tự lên hàng `bake` |
| H2 (#34 đổi cao tầng kéo tường) | **Chưa có**: #34 nay có `If-Match` (BUG-36), `version += 1`, chưa đụng tài liệu | Làm lại trên `patch_floor` mới, đi qua `write_layer`; `_actor_name` của router chuyển sang writer |
| H4 (ô mở vượt đầu tường) | Một nửa: `offset_mm` đã `NonNegativeMm`; vế `offset + width ≤ dài + 1` chưa có | Làm lại `_check_opening_spans` trong `_attempt` |
| `FurnitureVariant` thêm `straight/curved/spiral` | Chưa có | Đi cùng lát cầu thang |
| `spatial_write/writer.py`, `spatial_read/*`, `domain/spatial/document.py` | Đổi nhiều (`scaleAccepted`, `layer_counts(…, dimensions)`); PR #185 đang sửa `writer.py` (`clear_layer`), `router.py`, `schema-map.ts` | Lát chạm `spatial_write` (H2, H4, writer M2) **chờ #185 merge** rồi cắt từ main mới. Viết lại theo writer mới, không chép diff |
| Gói miền `model_export`, worker, API, `suggestions` | Không có gì trùng | Chép theo tệp, sửa import/khuôn cho khớp main, chạy ruff/1–2 test đích |

Thứ tự dữ liệu giữa hai phần: `suggestions/ruleset.py` nhập `model_export.snapshot.canonical_json` → lát miền M2 đứng
trên lát M1-b. Compiler không nhập `suggestions` (đã gỡ vòng ở vòng sửa F14) → lát compiler M2 chỉ cần M1.

## 2. Các lát

Số dòng = dòng mã sản phẩm thô (cả docstring) theo nhánh cũ, không tính test, JSON golden, openapi. Mỗi lát có test của
chính nó (độ phủ gói chạm ≥ 90/90), mục `changes/M1-01.md` hoặc `changes/M2-QL.md` tương ứng, trailer `Prompt: M1-01`/`M2-QL`.

### M1-01 (nguồn: `feature/m1-01-model-export`)

| Lát | Nội dung | ~Dòng | Đứng trên |
|---|---|---|---|
| M1-a | Migration bảng `model_exports` + model DB, id `mex_`, khoá lưu trữ, payload task, `apps/api/model_export/state.py` (trạng thái + chuyển trạng thái dùng chung api/worker) | 285 | main |
| M1-b | Miền lõi: `units`, `records`, `quality`, `version`, `snapshot`, `plan/schema`, `defaults` + phụ thuộc `shapely` (pyproject, `uv.lock` qua `run.sh lock`) | 495 | M1-a |
| M1-c | Kế hoạch tường/sàn/cầu thang: `plan/walls`, `plan/slabs`, `plan/stairs` + `FurnitureVariant` cầu thang | 495 | M1-b |
| M1-d | Ô mở + tra mẫu + vật liệu: `plan/openings`, `assets`, `materials` | 615 | M1-c |
| M1-e | `build.py` (lắp kế hoạch) + `compile_plan.bpy` (Blender thực thi kế hoạch) — một lát để review hai đầu của lược đồ kế hoạch | 635 | M1-d |
| M1-f | Gói vật liệu: `apps/worker/model_export/{pack,blender,settings}`, CLI `apps/api/model_export/cli.py` nạp gói, `settings.py` api | 325 | M1-e |
| M1-g | Task worker `tasks.py` (dựng, tải lên, báo cáo, huỷ/quá hạn `killpg`) + lịch quét `jobs.py` (treo, dọn bản cũ) | 510 | M1-f |
| M1-h | API N62–N64: `service`, `router`, `schemas`, `errors`, `snapshot_source`, `cases.toml`; `H1_EXEMPT`/`INFRA_OPS` N64; strict `modelExport.ts` + `schema-map.ts`; `PATH_VALUES` `export_id`; xuất openapi | 450 + tools | M1-g |
| H2 | #34 đổi `heightMm` kéo tường theo tầng qua `write_layer` (khoá, revision, nhật ký); 422 `FLOOR_HEIGHT_BELOW_OPENING` | 85 | main sau #185 |
| H4 | `PUT layer` chặn ô mở mới/đổi vượt đầu tường (`offset + width > dài + 1 mm`), bỏ qua tường cong và dữ liệu cũ không chạm | 50 | main sau #185 |

→ Khi M1-h ổn: nhắn phiên điều phối mở phiên FE M1 (hợp đồng N62–N64 = openapi + `strict/modelExport.ts`).

### M2-QL (nguồn: `origin/feature/m2-ql-suggestions`, bản sau vòng sửa review)

| Lát | Nội dung | ~Dòng | Đứng trên |
|---|---|---|---|
| M2-a | Gói `packages/domain/suggestions`: `model` (params theo kind, `check_override`, `Suggestion`, `SuggestionsMeta`), `ruleset` + `rule_params.json` đủ 19 luật (`rulesetSha` cố định ngay), `rules/base`, sổ luật với mọi luật `pending` | 520 | M1-b |
| M2-b | `rules/geom`, `messages`, L1 (`rooms`), C1/C2/D2 (`openings`) | 500 | M2-a |
| M2-c | `rules/placement` (vết chân `data/model_bbox.json`, `place`, `check_collisions`, `footprint_ratio`) + F1 (`furniture`) | 600 | M2-b |
| M2-d | R1–R4 (`walls`) + F2/F3 (`kitchen`) | 415 | M2-c |
| M2-e | P1–P3, D1, D3–D5 (`items`) + `reconcile`/`apply_state`/`flag_collisions` + ca vàng ch-04, ch-06, syn-penthouse | 595 | M2-d |
| M2-f | Nền ghi/đọc: migration CHECK `entity_type` + `suggestion` (`VersionEntityType`, `CHANGE_ENTITY_TYPES`), `FurnitureOrigin`, `document.py` khoá đề xuất, `spatial_read` codec/documents/wire/graph (N15/N16 thêm `suggestions?`, `suggestionsMeta?`, `suggestionsEnabled?`, `FurnitureOut.origin?`) | 255 | M2-e + main sau #185 |
| M2-g | Writer: `suggestionState` → `apply_state` → `reconcile` trong `_attempt`, lỗi 422 `SUGGESTION_*`, nhật ký `suggestion` cho 409; route N65 `GET /api/suggestion-rules` (ETag `rulesetSha`, 304); strict `suggestionRules.ts`; openapi | 415 + tools | M2-f |
| M2-h | Compiler phần chung: đổi M2 trong `assets` (`fit_scale`, F0/F4 neo hộp bao cho đồ tài liệu), `materials` (vật liệu toàn cục), `defaults`, `build`, `snapshot.suggestion_keys`, `snapshot_source`, `tasks` | 430 | M1-h + M2-g |
| M2-i | `plan/suggestions.py` phần 1: khung (`LevelCtx`, `Parts`, ghi sổ, `suggestions_plan`) + skirting/wallTile/cornice/casing/sash/railing | 590 | M2-h |
| M2-j | `plan/suggestions.py` phần 2: cabinetRun, curtain, rug, item, ceilingLight, modelPick + phần `compile_plan.bpy` của M2 | 300 | M2-i |

→ Khi M2-g ổn: nhắn phiên điều phối mở phiên FE M2 (N65, trường N15/N16, `entityType: "suggestion"` trong 409).

Tổng 20 PR. Mỗi PR nêu PR gốc trong mô tả khi xếp chồng.

## 3. Nợ cũ còn hiệu lực (sẽ cấp mã mới `NO-9xx` trong `changes/` của lát chạm tới)

**Hết hiệu lực:** NO-M1-1 (đã sửa), NO-M1-9 và NO-M2-1 (charter đã bỏ, không còn cơ chế chờ duyệt),
NO-M2-13 (nhánh quá lớn — chính kế hoạch này giải), P1 `APPFRONT_SHA` của hai review (thay bằng strict harness).

**Còn hiệu lực:**
- `[mặc định]` NO-M1-2 (đồ chỉ có `kind` → mẫu mặc định, M2 F1 gỡ một phần), NO-M1-3 (phong cách cục bộ/concept AI chỉ ở
  trình duyệt), NO-M1-4 (mái, ô mở tường cong, cầu thang không thẳng → `skipped major`), NO-M1-12 (mẫu thư viện máy chủ
  chưa vào gói xuất — phần lớn đồ tự bày lệch editor).
- `[phát hành]` NO-M1-10 (nhập thử SketchUp/Blender D1–D3), NO-M2-5 (lỗi một luật làm hỏng mọi lượt lưu — **đề xuất sửa
  luôn ở M2-g**: bọc `reconcile`, log, giữ danh sách cũ), NO-M2-6 (concept AI chưa vào `reconcile`).
- `[sau]` NO-M1-5 (Blender cùng uid worker), NO-M1-6 (H2 nhận "kế thừa" theo trùng số), NO-M1-7 (tường chồng thẳng hàng
  → 31/69 ca `degraded`), NO-M1-8 (dữ liệu cũ có ô mở vượt tường), NO-M1-11 (`kind: "sofa"`), NO-M2-3, NO-M2-4,
  NO-M2-7 (`versions` chưa chụp lớp đề xuất), NO-M2-8 (hai bảng cỡ mẫu không ai so), NO-M2-9, NO-M2-10, NO-M2-11,
  NO-M2-12.
- FE (ghi vào bàn giao phiên FE, không vào `changes/` BE): NO-M1-13 (`SwapModelCard`), NO-M1-14 (lượt lưu hỏng rồi rời
  trang), NO-M2-2 (enum strict `VERSION_ENTITY_KINDS` của FE chưa có `suggestion`).

Dải mã nợ: phiên này xin dùng **NO-900 … NO-929** (phiên be-small-debts giữ 890–899).

## 4. Cách chạy cổng và review

- Không chạy `verify`/`--fast` trên máy. Chỉ ruff/format + 1–2 tệp test đích khi gỡ lỗi (`run.sh shell`).
- CI chỉ chạy cho PR có base `main` (`ci.yml` `pull_request.branches: [main]`). PR xếp chồng (base = lát trước, để diff
  review đúng lát) → chạy CI bằng `gh workflow run ci.yml --ref <nhánh>` (cổng đầy đủ), đọc bằng `gh run view`.
  Khi lát gốc vào main: rebase lát kế lên main, đổi base PR về `main`, CI PR tự chạy.
- Mỗi PR: `/merge-review` (phiên review riêng), phán quyết ở `docs/reviews/`. Không merge.
- `openapi.json` + `schema-map.ts`: phiên này xuất cho lát M1-h, M2-f, M2-g.

## 5. Cần phiên điều phối quyết

1. **Lớp đề xuất mặc định bật cho tầng revision 0** (§8.1 thiết kế cũ). Trên main hiện tại, luồng bộ hồ sơ (NHA) ghi tầng
   mới qua `write_layer` → mỗi lượt sẽ chạy `reconcile`, và FE chưa có M2 sẽ nhận 409 `entityType: "suggestion"` mà enum
   strict từ chối. **Đề xuất:** M2-g giữ "vắng `suggestionsEnabled` = tắt" (không suy từ revision 0); bật mặc định là
   một PR nhỏ riêng sau khi FE M2 vào master.
2. **CI cho PR xếp chồng** bằng `workflow_dispatch` như mục 4 (hay chỉ mở PR khi lát gốc đã vào main?).
3. **Sửa NO-M2-5 ngay ở M2-g** (đề xuất: có).
4. Số N62–N65 và dải nợ NO-900…929.

## 6. Phiên điều phối đã duyệt (2026-12-05)

1. Vắng `suggestionsEnabled` = tắt, không suy từ revision 0; bật mặc định là PR nhỏ riêng sau khi FE M2 vào master — ghi
   thành nợ mở trong `changes/M2-QL.md`.
2. PR xếp chồng + `gh workflow run ci.yml --ref <nhánh>`; **tối đa 3 lát chưa vào main** một lúc, đủ 3 thì dừng và báo
   danh sách PR đã APPROVE + CI xanh.
3. Sửa NO-M2-5 ở M2-g, có test cho luật ném lỗi.
4. N62–N65, dải NO-900…929 (kiểm `git grep` trên origin/main và các nhánh mở trước mỗi lần cấp mã). Lát không vượt
   700 dòng; lát thêm thư viện ghi rõ trong PR.
