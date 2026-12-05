# Review merge fix/qa2-upload → main (vòng 2)

- Ngày: 2026-12-05 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#184 ·
  Commit đầu nhánh: 6f869db3f297 (base `origin/main` 483a70f6 = merge-base, nhánh không lệch `main`) · Vòng 1:
  `docs/reviews/2026-12-05-fix-qa2-upload.md` (REQUEST CHANGES ở 68e533b0).
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47522506822 (headSha 6f869db3,
  `conclusion: success`; `gh pr checks 184`: 25/25 đạt — CodeQL, analyze ×2, bench-replay, build, changes, commits,
  contract (bước 7, AppFront @ 190bf3e0), coverage, integration + 5 shard, lint, ml + 3 shard, perf, typecheck, unit + 2 shard).
- Cổng tại chỗ: `bash tools/verify/run.sh verify --fast` mã thoát **0** (chạy tại chỗ trong worktree review, log của lượt ở
  scratchpad phiên review; 14 phút 38 s pytest): bước 1, 2, 3, 4, 5, 6, 8 đạt — pytest **cả bộ** (diff có migration)
  **13 540 passed, 0 failed**; `migrate_check` đạt (đúng 1 head, upgrade/downgrade -1/downgrade base/upgrade lại, model
  khớp DB, tên CHECK khớp); `openapi --compare` đạt; `coverage_gate` đạt (tập file bị chạm 100 % / 100 %). Ghi chú:
  run.sh in "so với lát trước đã đẩy 68e533b0 (origin/pr184, review-184)" — gốc so sánh là đầu nhánh vòng 1 chứ không
  phải `main`, nhưng vì diff chạm migration nên bước 5 vẫn chạy cả bộ và bước 6/8 vẫn chạy; CI ở trên so với `main`.
  Không gặp hai lỗi tải đã biết (`spatial_write/test_large.py`, teardown Mailpit) nên không cần chạy lại.
- Độ phủ (job `coverage` của lượt CI trên, cùng SHA, `coverage_gate: đạt`): tổng dòng 99,38 % · nhánh 97,54 % — gói bị
  chạm `apps/api/drawings` 99,70 % / 97,64 % · `apps/api/auth_recovery` 99,58 % / 93,33 % · `apps/api/core` 99,92 % /
  99,67 % · `apps/api/access` 100 % / 100 % · `apps/api/project_settings` 100 % / 100 % · `packages/db` 97,76 % / 95,90 % ·
  `tools` 99,08 % / 96,56 %. Cổng case (cùng job): `case_gate: 114 thao tác đã mount, 0 cảnh báo … đạt`;
  `drawings_remove_drawing` bắt buộc C01 C04 C05 C06 C07 C08 C10 C12 C13 C16 C18 C22 C25 → tìm thấy đủ (C16 miễn) — đạt.
- Bảng chấm: `docs/RULE.md` đã bị xoá khỏi `main` ở `5e08d45f`; dùng bản ngay trước đó (`git show 5e08d45f^:docs/RULE.md`)
  cho §3 (ID hạng mục) và §5 (trọng số, ma trận). Cộng `docs/RULE-CODE.md`.
- Thử nghiệm của reviewer (DB thật): test tạm `apps/api/drawings/tests/test_zz_review_r2.py` chép vào bản `/tmp/w` qua
  `bash tools/verify/run.sh shell` (không commit, worktree không đổi), chạy cùng `test_routes_remove.py`: **13 passed**
  (2 của reviewer + 11 sẵn có), mã thoát 0.
  1. Tái hiện đúng kịch bản vòng 1 trên **cùng một tầng**: #5-#7 PNG (lượt chạy `pending`) → N7 liệt kê `(tầng, upload)` →
     `DELETE …/floors/{floor}/drawing` 204 → N7 trả `[]` → N51 trên upload cũ **404 `resource:"upload"`** (vòng 1: 200
     `pending`) → lượt chạy của upload vẫn đúng `[("failed","PIPELINE_CANCELLED")]` (không sinh lượt mới) →
     `uploads.removed_at` đã đặt. Sau đó tải bản mới lên cùng tầng: #7 200, N7 trả `[(tầng, upload mới)]`, N51 trên upload
     mới 200 `pending`.
  2. Lượt tải `receiving` (#5, chưa gửi khúc) có trước lúc gỡ: sau DELETE `removed_at` vẫn `NULL`; gửi khúc + #7 → 200, N7
     liệt kê nó — đúng ngữ nghĩa "bản tải mới" ghi trong docstring.

## Phạm vi

7 commit, 26 tệp, +836/−50 (so với `origin/main`). Logic mới của vòng 2 ~70 dòng (`remove.py` +31, `latest.py`/`rerun.py`
mỗi nơi 1 điều kiện, `over_quota` tách từ `rate_limit`, `_account_capped`, migration, `ActivityKind`); còn lại test, sổ,
hợp đồng. Toàn nhánh dưới 400 dòng logic. Cây sạch (`git status --porcelain` rỗng, `HEAD` = `origin/fix/qa2-upload`),
có `changes/qa2-upload.md`. Mọi commit có dòng đầu đúng Conventional Commits; không `pragma`/`noqa` trần/`type: ignore`/
`skip`/`xfail` mới trong các `.py` bị chạm; không hạ ngưỡng; không chạm `docs/charter/*`, `uv.lock`, `APPFRONT_SHA`.
`docs/contracts/openapi.json` là bản xuất lại đã chấp nhận ở vòng 1 (bước 8 của `typecheck` CI đạt trên 6f869db3).

### Đối chiếu finding vòng 1 (kiểm bằng mã + test, không dựa vào thông điệp commit)

| Vòng 1 | Trạng thái | Bằng chứng |
|---|---|---|
| #1 P1 LOG-06/R-19 — bản vẽ đã gỡ quay lại qua N7 → N51 | **Đã sửa gốc** | `remove.py:44-53` đặt `uploads.removed_at` cho mọi lượt tải không `receiving` của tầng trong cùng giao dịch, sau khi huỷ lượt sống; `latest.py:67` lọc `UploadRow.removed_at.is_(None)`; `rerun.py:60` khoá dòng upload với `removed_at IS NULL` sau khoá `floors` → 404. Thứ tự khoá `floors` → `uploads` giống #7 (`complete.py:285-288`) và N51, nên N51/#7 chạy song song với gỡ bị tuần tự hoá. Test `test_removed_drawing_does_not_come_back_through_latest_and_rerun` (ca "gán cho tầng khác"), `test_upload_after_removal_is_listed_and_rerunnable`, cộng thử nghiệm 1 của reviewer trên ca lượt chạy bị huỷ. |
| #2 P2 SEC-14 — trần thư theo tài khoản | **Đã sửa** | `router.py:221-233` `_account_capped`: `over_quota("recovery_account", email_key(email), quota=5, window=3600, store="safe", on_error="closed")`; vượt → `_plan_reset` trả `noop` → PING như cooldown. C27/C28 giữ: đếm cho **mọi** email (kể cả không có người) trước khi đọc DB, nên hai nhánh cùng một vòng Redis và cùng 204; khoá là HMAC, không email thô (K11). Test `__account_cap_stops_mail` (3 lượt cách 61 s → 2 thư, email khác không bị ảnh hưởng, token lượt 2 không bị thay). |
| #3 P2 LOG-06 — lớp không gian sau khi gỡ | **Còn, có sổ nợ** | `NO-885` (P2, mở, "cần chủ dự án quyết") ở `changes/qa2-upload.md`; docstring `remove.py:15` nêu rõ. Đúng yêu cầu vòng 1. Xem finding #1, #2 dưới. |
| #4 P2 R-34 — mã nợ dùng lại | **Đã sửa** | `NO-883`…`NO-886`, mỗi mã định nghĩa một lần trong `changes/` (NO-880/881 chỉ còn là chú thích "trước đây ghi nhầm"). |
| #5 P2 OBS-05 — nhật ký gỡ | **Đã sửa** | `ActivityKind.FLOOR_DRAWING_REMOVE` + `KIND_OPERATIONS`; `remove.py:75-84` ghi khi có lượt tải hay bản vẽ bị gỡ; `cases.toml` `logged = true`; test C18 (gỡ lần hai không thêm dòng); đếm `logged` 32 → 33. |
| #6 P3 TEST-03 — `outside = true` | **Đã sửa** | `cases.toml` `outside = true`; `__C10_same_key_replays`, `__C10_double_click_without_key` (huỷ đúng một lần, một dòng nhật ký); đếm `outside` 13 → 14. |
| #7 P3 TEST-03 — `office` qua DB, `bind_scale_page` | **Sửa một phần** | Có `test_settings_replace_settings__office_building_type` (PUT → CHECK DB → đọc lại). Vẫn chưa có khẳng định tỉ lệ người đặt mất hiệu lực sau khi gỡ, chưa có test downgrade. Xem finding #4. |
| #8 Nit trailer `Prompt:` | **Còn** | Xem finding #5 (vòng 1 bỏ sót: `ea1a69f4` cũng thiếu trailer). |

Migration `r20261205_qa2_upload`: `down_revision = "r20261203_qa_office"`; không revision nào khác trỏ tới nó, và
`r20261203_qa_office` → `r20261203_qa_ai` là chuỗi duy nhất mới → một head. Expand thuần: `add_column` timestamptz nullable,
không default (chỉ đổi metadata trên Postgres ≥ 11, khoá ngắn), không đổi CHECK `status` (dùng chung với `drawing_sets`);
downgrade `drop_column`. Model `UploadRow.removed_at: Mapped[datetime | None]` khớp. Mã cũ không biết cột vẫn chèn được.

Bỏ qua `receiving` khi đánh dấu: hợp lý. Tập trạng thái chỉ có `receiving|complete|rejected`; #7 khoá `floors` trước khi
chuyển `receiving` → `complete` nên hoặc #7 chốt trước (lượt tải thành `complete` và bị đánh dấu + lượt chạy bị huỷ), hoặc
chốt sau gỡ (là bản tải mới người dùng vừa gửi, thử nghiệm 2). Không có đường nào để một lượt tải `complete` cũ thoát dấu.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 | LOG-06 | (Mang từ vòng 1 #3, đã có sổ nợ.) Gỡ bản vẽ giữ nguyên `floor_documents` của tầng: sau "Gán cho tầng khác" tầng cũ vẫn hiện tường/phòng của bản vẽ đã chuyển đi trong màn Duyệt/3D, trong khi dòng đếm nói "chưa có bản vẽ". Chờ chủ dự án quyết. | `apps/api/drawings/remove.py:15, 67-72`; `changes/qa2-upload.md` NO-885 | Giữ `NO-885` mở cho tới khi chủ dự án quyết; không chặn merge (P2 có sổ nợ). |
| 2 | P3 | LOG-06 | Phạm vi `NO-885` thiếu `drawing_sets`: ghép mái/xếp tầng của bộ hồ sơ chọn tầng qua `DrawingSetViewRow.upload_id → uploads → floors` mà không lọc `removed_at`, nên tầng gỡ bản vẽ đến từ một bộ hồ sơ vẫn có thể nhận mái/xếp tầng khi lượt chạy khác của bộ kết thúc. Cùng họ với NO-885 (lớp không gian), không làm bản vẽ quay lại. | `apps/api/drawing_sets/assembly.py:221-235`; `apps/api/drawing_sets/stacking.py:147-155` | Ghi thêm hai chỗ này vào `NO-885` để quyết định của chủ dự án phủ cả đường bộ hồ sơ. |
| 3 | P3 | LOG-06 | (Đã có sổ nợ `NO-886`, P3.) `drawing_sets/confirm.py` coi tầng "có bản vẽ" khi có lượt tải `complete` bất kỳ, kể cả đã gỡ → xác nhận bộ vào tầng vừa gỡ vẫn 409 `FLOOR_HAS_DRAWING`; người dùng phải chọn "thay". Reviewer đã đọc mã, mô tả trong sổ đúng. | `apps/api/drawing_sets/confirm.py:109, 136-137` | Thêm `UploadRow.removed_at.is_(None)` vào `has_drawing` ở lát sau, như sổ ghi. |
| 4 | P3 | TEST-03 | Test gỡ không khẳng định tỉ lệ người đặt mất hiệu lực (`bind_scale_page` gắn `scale_page_key` vào trang cũ); không test downgrade `office` → `other`. Đổi tên/bỏ lời gọi `bind_scale_page` trong `remove.py` sẽ không làm test nào đỏ. | `apps/api/drawings/tests/test_routes_remove.py` (không có `scale_page`); `packages/db/migrations/versions/r20261203_qa_office_building_type.py:36-40` | Thêm một test: tầng có tỉ lệ người đặt chưa gắn trang → gỡ → `scale_page_key` = trang cũ / `effective_scale_source` không còn `manual`. |
| 5 | P3 | R-34 / quy tắc commit | Thân PR #184 (sẽ thành thông điệp commit squash trên `main`) đã cũ: còn ghi "Open debt … NO-880 … NO-881" (mã trùng `changes/NHA-61.md`, đã đổi thành NO-883/884), "`recovery_ip_limit` still guards abuse" (nay có trần theo tài khoản), không nhắc `uploads.removed_at`/migration `r20261205_qa2_upload`, nhật ký `floor.drawing_remove`, NO-885/886. Ngoài ra `ea1a69f4` và `68e533b0` thiếu trailer `Prompt: QA2-UPLOAD` trong thân commit (squash dùng thân PR có trailer; job `commits` đạt). | PR #184 body; commit `ea1a69f4`, `68e533b0` | Trước khi squash: sửa thân PR cho khớp `changes/qa2-upload.md` (mã nợ NO-883…886, trần SEC-14, `removed_at`, nhật ký), giữ dòng `Prompt: QA2-UPLOAD`. |
| 6 | Nit | PERF/MNT | `_mark_uploads_removed` dùng `RETURNING id` rồi `len(all())` chỉ để đếm; `result.rowcount` đủ. Vô hại (vài dòng mỗi tầng). | `apps/api/drawings/remove.py:44-53` | Tuỳ chọn. |

Đã soát, không có finding: SEC-02 (route qua `protected_router` + `_upload_gate`; C06/C07/C08), SEC-14 + C27/C28 (xem bảng
đối chiếu; Redis hỏng → 503 như hạn mức IP chạy trước đó), SEC-04/05 (DELETE không thân), CON (khoá `floors` → lượt chạy →
`uploads`; N51 và #7 cùng khoá `floors` trước; worker tới muộn thấy lượt `failed` nên `upsert_drawing` không ghi;
idempotent C10/C17), PERF (UPDATE theo `floor_pk` có index `ix_uploads_floor_pk_created_at`; vòng huỷ theo lượt tải sống,
0–1), RES, DB-01/04 (hai migration expand/nới CHECK, có downgrade, một head), API-01 (thêm path; N51 thêm một ca 404 có sẵn
mã `resource:"upload"`, không mã lỗi mới), OBS (nhật ký có actor/tầng/dự án, không lộ email), MNT (docstring đủ R-01/R-02;
`over_quota` là lõi chung thật của `rate_limit` và N8, không trùng lặp R-07).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 3 (P2 #1; P3 #2, #3) | 0,45 |
| PERF | 10 % | 5 | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 4 (P3 #4) | 0,28 |
| OBS, OPS | 5 % | 5 | 0,25 |
| MNT | 3 % | 4 (P3 #5) | 0,12 |

Tổng: 4,60 / 5

## PHÁN QUYẾT: APPROVE

Không còn P0/P1: P1 vòng 1 (bản vẽ đã gỡ quay lại qua N7 → N51) đã sửa gốc bằng `uploads.removed_at` trong cùng giao
dịch gỡ; reviewer tái hiện lại đúng kịch bản vòng 1 trên DB thật và nay N7 không còn mục của tầng, N51 trả 404, lượt tải
mới sau đó vẫn hiện ở N7 và chạy lại được. Các P2 vòng 1 đã sửa (SEC-14, R-34, OBS-05) hoặc có sổ nợ (NO-885, chờ chủ dự
án quyết). CI 25/25 xanh trên 6f869db3, `--fast` tại chỗ mã thoát 0, độ phủ và cổng case đạt. Điểm 4,60 ≥ 4,0 → APPROVE.
Việc nên làm trước khi squash (không chặn): sửa thân PR #184 theo finding #5 vì nó sẽ thành thông điệp commit trên `main`;
ghi thêm phạm vi `drawing_sets` vào NO-885 (finding #2). Finding #3, #4, #6 để lát sau.
