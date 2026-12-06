# Review merge fix/no-885-drawing-removal → main

- Ngày: 2026-12-06 (tên tệp giữ ngày 2026-12-05 theo phiên gọi) · Reviewer: phiên /merge-review độc lập · Commit đầu nhánh: `21f10a502e7c` · PR #185
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47541119790 (workflow CI, `pull_request`,
  `headSha` = `21f10a502e7c…`, kết luận `success`); cùng PR: CodeQL run 47541119777, `commits` run 47541119774 — mọi job
  `pass` (`gh pr checks 185`: build, changes, commits, contract, coverage, integration + 5 shard, lint, ml + 3 shard,
  perf, typecheck, unit + 2 shard, analyze actions/python, CodeQL). `verify --fast` **không chạy** trên máy theo lệnh chủ
  dự án (quyết 2026-12-05: cấm chạy cổng trên máy vì tốn RAM); không tính là thiếu bằng chứng vì CI đầy đủ xanh trên đúng SHA.
- Cổng: job `typecheck` bước 8 `python -m apps.api.core.openapi --out /tmp/openapi.json --compare docs/contracts/openapi.json`
  đạt (openapi.json khớp mã); job `contract`: Bản đồ đủ 115/115, H1 2600 mẫu, H3/H4/H5, h2 0/118 hỏng — đạt;
  `case_gate`: 115 thao tác, `drawings_read_removal` và `drawings_remove_drawing` đạt (C16 của DELETE miễn có lý do).
- Độ phủ (job `coverage` 145741180365, cùng SHA): tổng dòng 99,39% · nhánh 97,54% | gói bị chạm: `apps/api/drawings`
  99,71%/97,67% · `apps/api/drawing_sets` 99,38%/97,02% · `apps/api/spatial_write` 99,81%/97,69% · `tools` 99,08%/96,56%;
  `coverage_gate: đạt`.

## Phạm vi và điều kiện dừng sớm

- `git status --porcelain` rỗng; nhánh khớp `origin/fix/no-885-drawing-removal`. 3 commit `origin/main..HEAD`
  (`152aabd4`, `82f6eaef`, `21f10a50`), dòng đầu đúng mẫu, đủ trailer `Prompt: NO-885`; job `commits` đạt.
- `git diff origin/main...HEAD`: 27 tệp, +1087/−75; logic không phải test/sinh ≈ 330 dòng (< 400, không MNT-05).
- `changes/NO-885.md` có; `changes/qa2-upload.md` đóng NO-885 và NO-886 ("Đã sửa 2026-12-05").
- Không `pragma`, `noqa` trần, `type: ignore`, skip/xfail mới, không hạ ngưỡng; `uv.lock`, `pyproject.toml`, `docs/charter/*`
  (đã bỏ khỏi repo từ `5e08d45f`; đối chiếu bản lịch sử), `APPFRONT_SHA` không đổi.
- **File "cấm"**: `docs/contracts/openapi.json`, `tools/contract/schema-map.ts`, `tools/contract/strict/drawingRemoval.ts`,
  `tools/contract/runner_client.py` — phiên điều phối đã ủy quyền cho lát này. Kiểm: openapi.json là bản xuất khớp mã (bước
  8 `--compare` đạt), schema-map/strict theo đúng mẫu `strict/houseProposal.ts` có sẵn, `RUNNER_FILES` chép thêm tệp strict;
  đếm 114 → 115 ở `tools/contract/tests/test_check.py` và `tools/tests/test_charter.py` khớp. Không REJECT.
- Sở hữu (R-27): nhánh chạm `apps/api/drawings`, `spatial_write`, `drawing_sets` — đúng các chủ ghi ở dòng NO-885/NO-886
  của `changes/qa2-upload.md` (giao FIX theo nợ).

## Đối chiếu yêu cầu chủ dự án

| # | Yêu cầu | Kết quả | Bằng chứng |
|---|---|---|---|
| 1 | DELETE xoá sạch lớp qua `spatial_write`, tăng `revision`, ghi `floor_change_log` đúng | Đạt | `remove.py:143` gọi `clear_layer` → `write_layer` thường (`writer.py:313-335`): `_bump` +1, `_write_log` `__deleted__` dưới tên người gỡ, `claim_entity_ids` trả id, `set_layer_counts` về 0; trục/gốc/tỉ lệ giữ. Test `test_clear.py` (rev 3, `__deleted__` tên người gỡ, id trả, đếm 0), `test_remove_with_confirmation_clears_the_layer` (rev 2) |
| 2 | FE biết N trước; DELETE 409 kèm N khi chưa xác nhận | Đạt | `GET …/drawing/removal` → `{"manualEditCount"}` (`router.py:163-170`); DELETE `?manualEditCount` 0..2^31−1, đếm lại **dưới khoá** `floors FOR UPDATE` rồi 409 `MANUAL_EDITS_UNCONFIRMED` `count` trước mọi thay đổi (`remove.py:128-132`). Test thiếu/ít hơn → 409 count 1, bản vẽ và lớp còn nguyên; C02 −1/2147483648/abc/1.5 → 422 |
| 3 | Không hoàn tác được: docstring + nhật ký hoạt động | Đạt (nghĩa hẹp) | Docstring module/hàm `remove.py:14`, `remove_floor_drawing`, route DELETE, `clear_layer`; nhật ký `floor.drawing_remove` vẫn ghi khi có gì bị gỡ (C18). Dòng hoạt động không phân biệt "đã xoá lớp"/số chỗ sửa mất — xem #5 |
| 4 | `assembly.py`, `stacking.py` bỏ lượt tải `removed_at` | Đạt | `_due`, `_newer_set_on_floor`, `lock_floor` đọc lại `removed_at` bằng câu mới sau khoá (`assembly.py:379-416`); `stacking._storeys`, cả `lower_roofs._floors` (qua `lock_floor`). Test cho từng nơi, kể cả gỡ chen giữa `_due` và khoá |
| 5 | NO-886 `confirm._view_rows` | Đạt | `confirm.py:109-112`; test `test_confirm_into_floor_whose_drawing_was_removed_needs_no_replace` |
| 6 | Đóng NO-885, NO-886 trong `changes/` | Đạt | `changes/qa2-upload.md:35,39-40`; `changes/NO-885.md` |

## Soi kỹ theo yêu cầu phiên gọi

- **Thứ tự khoá (BE-00 §7, bản lịch sử)**: `floors FOR UPDATE` → (đếm, chỉ đọc) → `pipeline_runs` (huỷ, như trước) →
  `uploads` → `drawings` → `floor_documents FOR UPDATE` (`clear_layer`; `_locked_floor` lấy `FOR SHARE` trên dòng đã giữ
  `FOR UPDATE` — không chờ) → `floor_entity_ids` → `project_floor_summaries` → `projects` (`touch_project` trong
  `_commit`). `set_upload_state`/`touch_project` sau đó chỉ ghi lại đúng dòng đã khoá (`_write_one` cùng khoá
  `(project_id, floor_level_id)`), `record_activity` chỉ chèn dòng mới — hợp lệ với ngoại lệ "sau `touch_project` chỉ ghi
  dòng đã khoá". Khi `clear_layer` không áp (`applied=False`) thì `touch_project` đầu tiên là ở cuối — vẫn đúng thứ tự.
- **Đồng thời với pipeline/ráp mái**: pipeline persist khoá tầng trong `lock_run` rồi mới kiểm lượt; lượt gỡ huỷ lượt sống
  dưới cùng khoá nên kết quả muộn bị bỏ. Ráp mái/mái tầng thấp: `lock_floor` khoá bộ rồi tầng `FOR SHARE` (chờ lượt gỡ), đọc
  lại `removed_at` bằng câu mới (READ COMMITTED) → bỏ qua; `revision` tăng cũng làm lệch bộ ba. Lượt gỡ không khoá
  `drawing_sets` nên không có vòng chờ mới.
- **Idempotency**: DELETE lặp sau khi gỡ: `_manual_edits_at_stake` = 0 khi không còn gì để gỡ → 204 bất kể query, không
  đụng lớp, không thêm nhật ký. 409 là `AppError` → `_abort` xoá claim (`routing.py:333-350`), nên lượt xác nhận gửi lại
  cùng `Idempotency-Key` với query mới chạy thật (digest có query đã sắp, `idempotency.py:86`).
- **Mốc `since_drawing_removal`**: `max(uploads.removed_at)` của tầng; dòng `uploads` chỉ bị xoá khi `receiving`
  (`jobs.py:98`), mà lượt `receiving` không bao giờ được đánh `removed_at` → mốc không mất. `clear_layer` chỉ chạy khi
  `marked or drawing` và `drawing` luôn thuộc lượt tải gỡ được của chính tầng (`_checked_upload`), nên dòng xoá sạch luôn có
  `changed_at == removed_at` và bị loại bởi `>`. `_Instant` cho `removed_at`, `changed_at`, `ended_at`, `at` cùng một
  `datetime` (µs, `timestamptz` hai phía) — đúng. `human_removals` lọc ở câu `DISTINCT ON` nên bia mộ trước mốc hết hạn,
  bia mộ sau mốc còn (test `test_human_removals_expire_with_drawing_removal`).
- **Đồng hồ trong test**: test route chạy trên `fake_clock` của app (commit `21f10a50`); một chỗ dùng `datetime.now(UTC)`
  để đặt `removed_at` (`test_set_confirm_routes.py:394`) nhưng không khẳng định gì theo thời gian (xem #3).

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 | API-01 / R-34 | DELETE đổi ngữ nghĩa với FE hiện tại: tầng có chỗ sửa tay (gồm cả dấu duyệt của người) nay trả 409 `MANUAL_EDITS_UNCONFIRMED` khi không có `?manualEditCount`. FE hiện tại chưa gọi N xem trước và chưa có hộp xác nhận — chính tệp strict ghi "hộp xác nhận … là việc của phiên FE … Thay bằng schema FE khi FE có". Trong khoảng giữa hai merge, "Xoá bản vẽ" và nửa sau của "Gán cho tầng khác" (tầng cũ) hỏng 409 trên tầng đã duyệt/sửa (tầng mới đã nhận bản vẽ, tầng cũ giữ nguyên). Việc FE này không có dòng nợ: `changes/NO-885.md` ghi "Không có nợ mới" (tiền lệ: NO-484, NO-471). Yêu cầu 409 là của chủ dự án nên không phải P1. | `tools/contract/strict/drawingRemoval.ts:6-7`; `changes/NO-885.md:19-21`; `apps/api/drawings/remove.py:131-132` | **Đã ghi nợ `NO-888`** (P2, mở, AppFront + người điều phối) ở `changes/NO-885.md`: FE gọi `GET …/drawing/removal`, hỏi "N chỗ sửa tay sẽ mất", gửi `?manualEditCount=N`, xử lý 409 bằng `count` mới; thay bản strict bằng schema FE, nâng `APPFRONT_SHA`; dòng nợ nêu rõ khoảng hỏng tạm thời. |
| 2 | P3 | TEST-02 | Bất biến cốt lõi `changed_at == removed_at` (`_Instant`) không có test nào giữ: `FakeClock.now()` đứng yên (`packages/testing/fixtures/clock.py:12-13`), nên bỏ `_Instant` và gọi `clock.now()` rời rạc thì mọi test vẫn xanh, trong khi ở sản phẩm (`SystemClock`) dòng xoá sạch sẽ lọt qua mốc → mọi tường cũ thành bia mộ và chỗ sửa tay của người gỡ. | `apps/api/drawings/remove.py:41-54,133`; `apps/api/drawings/tests/test_routes_remove_layer.py:277-296` | Trong `test_new_drawing_after_removal_starts_with_no_manual_edits` (hoặc test đơn vị `remove_floor_drawing`) dùng đồng hồ tự tiến 1 µs mỗi lần `now()`; khẳng định xem trước = 0 và `human_removals` rỗng sau gỡ. Nợ: `NO-889`. |
| 3 | P3 | TEST-02 | Test dùng đồng hồ thật `datetime.now(UTC)` để đặt `removed_at` (không khẳng định theo thời gian nên không giòn, nhưng trái quy ước tiêm đồng hồ). | `apps/api/drawing_sets/tests/test_set_confirm_routes.py:394` | Dùng `fake_clock.now()` như các test NO-885 khác. Nợ: `NO-889`. |
| 4 | P3 | TEST-04 | Không có test đồng thời cho đường "đếm lại dưới khoá": lượt ghi #35 của người đang giữ `floors FOR SHARE` khi DELETE (đã xác nhận N cũ) chờ khoá → phải ra 409 `count` mới. Lập luận trong mã đúng (đếm sau `get_floor(for_update=True)`), nhưng thiếu test giữ thứ tự này nếu ai dời câu đếm lên trước khoá. | `apps/api/drawings/remove.py:128-132` | Test hai session: session A ghi lớp người chưa commit; DELETE `?manualEditCount=<N cũ>` chạy song song; commit A; khẳng định 409 `count = N+1` và lớp còn. Nợ: `NO-889`. |
| 5 | P3 | OBS-05 / LOG-06 | Nhật ký hoạt động chỉ ghi `floor.drawing_remove` như trước NO-885: không phân biệt lượt gỡ đã xoá sạch lớp, không mang số chỗ sửa tay bị bỏ — yêu cầu 3 đạt theo nghĩa "thao tác không hoàn tác có dòng nhật ký"; vết chi tiết chỉ còn ở `floor_change_log` (rev xoá sạch dưới tên người gỡ). | `apps/api/drawings/remove.py:144-154`; `apps/api/access/activity.py:48-74` | Nếu chủ dự án muốn nhật ký nói rõ: thêm `ActivityKind` riêng (vd `floor.drawing_remove_clear`) hoặc đưa N vào `object_label`; không thì ghi rõ trong `changes/NO-885.md` rằng chi tiết nằm ở `floor_change_log`. Nợ: `NO-891` (xem ghi chú dưới bảng). |
| 6 | P3 | CON-01 / LOG-02 | Xác nhận theo **số** thực thể là token yếu: (a) người khác sửa thêm một thực thể **đã đếm** sau lúc xem trước thì N không đổi, lượt gỡ đi qua mà người xác nhận chưa thấy sửa mới; (b) dấu duyệt đi chung lượt ghi có sửa hình học không để dòng nhật ký (`_write_log` chỉ ghi dấu chạm khi `diff_layers` rỗng) nên N có thể thấp hơn số mục người đã duyệt — vẫn > 0 nên vẫn hỏi; (c) mốc theo thời gian (`changed_at > removed_at`) phụ thuộc đồng hồ của từng tiến trình API, lệch đồng hồ giữa máy ⇒ một lượt sửa trong cửa sổ lệch (ms) sau lượt gỡ bị coi là trước mốc. | `apps/api/spatial_write/changes.py:173-200`; `apps/api/spatial_write/writer.py` `_write_log` | Cân nhắc trả kèm `revision` tài liệu ở N xem trước và cho DELETE nhận `?revision=` (đổi bất kỳ → 409), hoặc lấy mốc theo `floor_change_log.id`/`revision` của lượt xoá sạch thay vì thời gian. Không chặn merge. Nợ: `NO-891` |
| 7 | Nit | MNT-02 | Thêm phụ thuộc gói `drawings → spatial_write` trong khi `spatial_write.writer` đã nhập `drawings.drawings` (vòng ở mức gói, không vòng module; `lint-imports` đạt). | `apps/api/drawings/remove.py:33-34`; `apps/api/spatial_write/writer.py:33` | Chấp nhận được; nếu muốn gọn, chuyển `current_drawing` sang module trung lập. |
| 8 | Nit | API-04 | "Không hoàn tác được" đúng với lượt gỡ (không chụp phiên bản), nhưng phiên bản cũ (ảnh chụp "trước/sau" của pipeline, phiên bản người lưu) vẫn `restore_version` được — câu chữ FE không nên hứa mất vĩnh viễn tuyệt đối. | `apps/api/drawings/remove.py:14`; `apps/api/versions/service.py:214` | Ghi chú trong docstring: "chỉ khôi phục được từ phiên bản đã lưu trước đó, nếu có". Nợ: `NO-891`. |

Ghi chú mã nợ: bản nháp đầu dùng `NO-890`, trùng nhánh `fix/no-873-login-retry-after` (PR #189); tác giả đã đổi sang `NO-891` (còn trống khi kiểm mọi nhánh `origin/*`) và thêm ý #6(b) vào dòng đó. NO-887 (nhánh `m2-ql-revive`), NO-888, NO-889 không trùng.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC – Bảo mật | 25% | 5 | 1,25 |
| CON – Concurrency & dữ liệu | 15% | 4 | 0,60 |
| LOG – Tính đúng đắn | 15% | 4 | 0,60 |
| PERF – Hiệu năng | 10% | 5 | 0,50 |
| RES – Chịu lỗi | 10% | 5 | 0,50 |
| DB, API – Migration & contract | 10% | 3 | 0,30 |
| TEST – Kiểm thử | 7% | 4 | 0,28 |
| OBS, OPS – Vận hành | 5% | 4 | 0,20 |
| MNT – Bảo trì | 3% | 5 | 0,15 |

Tổng: 4,38 / 5 · P0: 0 · P1: 0 · P2: 1 · P3: 5 · Nit: 2

Ghi chú miền không finding: SEC — route mới sau `require_project("floor.upload")`, tầng tra theo `project_id` của đường
(không IDOR), query số nguyên có trần int32 ở biên, regex SQL là hằng; PERF — `manual_edit_count` một câu trên index
`(floor_pk, …)`, mốc là câu con không tương quan trên index `(floor_pk, created_at)`; RES — `clear_layer` khoá
`floor_documents` trước khi đọc `revision` nên không thua đua/không 503.

## PHÁN QUYẾT: APPROVE

Không P0/P1, điểm 4,38 ≥ 4,0 → APPROVE theo ma trận `docs/RULE.md` §5. Sáu yêu cầu của chủ dự án đều đạt trong mã và có test
dịch vụ thật; thứ tự khoá đúng BE-00 §7; openapi.json khớp mã (bước 8 `--compare` của CI) nên các tệp hợp đồng được ủy quyền
không phải lý do REJECT; CI đầy đủ xanh trên đúng `21f10a502e7c`, độ phủ mọi gói chạm ≥ 90% dòng và nhánh. Nợ đã ghi vào
`changes/NO-885.md` (commit cùng tệp này): `NO-888` = #1 (P2, FE), `NO-889` = #2–#4, `NO-891` = #5, #6, Nit #8 — nội dung khớp
finding. Các P3 xử lý ở lượt sau; #2 (NO-889) là test rẻ nhất giữ bất biến quan trọng nhất của lát này.
