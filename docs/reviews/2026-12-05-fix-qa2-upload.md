# Review merge fix/qa2-upload → main

- Ngày: 2026-12-05 · Reviewer: phiên /merge-review (độc lập, không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#184 ·
  Commit đầu nhánh: 68e533b0cf04 (base `origin/main` 483a70f6, nhánh không lệch `main`)
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47512276722 (headSha 68e533b0;
  25/25 check của `gh pr checks 184` đạt, kể cả CodeQL, bench-replay, perf, contract, commits, typecheck bước 8 so
  `openapi.json`)
- Cổng tại chỗ: `bash tools/verify/run.sh verify --fast` mã thoát **1** (chạy tại chỗ, log
  `.cache/src-out/verify-fast/` của worktree review; diff chạm hợp đồng/migration nên chạy cả bộ: 1 failed, 13 532 passed,
  1 error trong 19 phút). Hỏng: `apps/api/spatial_write/tests/test_large.py::test_spatial_write_layer_accepts_a_large_floor`
  (503 trên tầng lớn) và lỗi **teardown** `apps/api/auth_recovery/tests/test_e2e.py::test_password_reset_e2e` (`TimeoutError`
  ở `MailpitInbox.clear()` gọi HTTP Mailpit, thân test đạt sau 50 s). Chạy lại riêng hai tệp trong `run.sh shell` (bản chép
  `/tmp/w`): đạt cả (6 test). Kết luận: do tải máy khi chạy cả bộ, không do diff (diff không chạm `spatial_write` hay
  fixture thư; job `integration` của CI trên cùng SHA đạt). Lượt `--fast` đầu tiên trên nhánh tên `review-184` mã thoát
  0 nhưng **không chạy test nào** (run.sh coi `origin/fix/qa2-upload` là "lát trước đã đẩy") — không dùng làm bằng chứng.
- Độ phủ (job `coverage` của lượt CI trên, cùng SHA): tổng dòng 99,37 % · nhánh 97,53 % — gói bị chạm
  `apps/api/drawings` 99,62 % / 97,22 % · `apps/api/auth_recovery` 99,58 % / 93,33 % · `apps/api/project_settings`
  100 % / 100 % · `packages/db` 97,76 % / 95,90 % · `tools` 99,08 % / 96,56 %. Cổng case: `drawings_remove_drawing` đạt
  (bắt buộc C01 C04 C05 C06 C07 C08 C10 C12 C13 C16[miễn] C22 C25).
- Thử nghiệm của reviewer (test tạm trong bản chép `/tmp/w` qua `run.sh shell`, không commit, worktree không đổi):
  tải PNG qua #5-#7 → `DELETE …/floors/{floor}/drawing` 204 → N7 `GET …/drawings/uploads/latest` 200 vẫn trả
  `{floorId, uploadId}` của tầng vừa gỡ → N51 `POST …/uploads/{uploadId}/rerun` **200** `pending`; lượt chạy của upload:
  `['pending', 'failed']`. Đây là bằng chứng cho finding #1.
- Bảng chấm: `docs/RULE.md` đã bị xoá khỏi `main` ở `5e08d45f`; dùng bản ngay trước đó (`5e08d45f^:docs/RULE.md`) cho
  §3 (ID hạng mục) và §5 (trọng số, ma trận).

## Phạm vi

2 commit, 17 tệp, +374/−19 (logic ~120 dòng: `remove.py` 53, route 16, đổi tên `bind_scale_page`, cooldown, `office`
ở schema/model/migration; còn lại test, hợp đồng, sổ). Cây sạch, có `changes/qa2-upload.md`. Không `pragma`/`noqa`
trần/`type: ignore`/`skip`/`xfail` mới, không hạ ngưỡng, không chạm `docs/charter/*`, `uv.lock`, `APPFRONT_SHA`.

- Tiêu đề PR (dòng đầu commit squash): `fix(qa): remove a floor's drawing, reset cooldown, office type` — 62 ký tự,
  đúng Conventional Commits; thân PR có `Prompt: QA2-UPLOAD`. Commit `ea1a69f4` đúng mẫu; commit `68e533b0` thiếu
  trailer `Prompt:` (xem Nit 8; squash lấy thân PR nên không chặn, job `commits` đạt).
- `docs/contracts/openapi.json`: tệp cấm theo SKILL, nhưng đây là bản xuất lại hợp lệ như #176/#181 — diff chỉ gồm
  `office` trong enum `BuildingType` đầu vào và path `DELETE /api/projects/{project_id}/floors/{floor_id}/drawing`
  (mô tả = docstring route, 204 + 422 chuẩn FastAPI); bước 8 của job `typecheck` CI so bản xuất từ mã với bản commit
  và đạt → khớp mã. `docs/contracts.toml` thêm `r20261203_qa_office` đúng khuôn `r20261024_fe3d_roof` (revision có
  `# contract:`). Chấp nhận, không tính là vi phạm.
- Migration `r20261203_qa_office`: `down_revision = r20261203_qa_ai` là head duy nhất; drop + create CHECK trên
  `project_settings` (bảng nhỏ, tập rộng hơn nên không dòng nào bị từ chối); downgrade đổi `office` → `other` trước khi
  dựng lại CHECK cũ. Model khớp migration.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P1 | LOG-06 / R-19 | **Gỡ bản vẽ không bền: "Xử lý lại" đưa bản vẽ vừa gỡ quay lại.** `remove_floor_drawing` chỉ xoá dòng `drawings` và hạ dòng đếm; dòng `uploads` (`complete`) và lượt chạy (`failed PIPELINE_CANCELLED` hay `completed`) của tầng vẫn y nguyên. N7 chọn ứng viên từ `uploads` join `floors` (`DrawingRow` chỉ `outerjoin`), nên tầng đã gỡ vẫn được liệt kê kèm `uploadId` cũ. N51 chỉ kiểm upload `complete`, không có upload mới hơn, lượt mới nhất không sống → `start_run` → worker `upsert_drawing` ghi lại đúng bản vẽ đã gỡ. FE (nhánh `fix/qa3-upload-backend`) nút "Xử lý lại" gọi `rerunLatestUploads` = lặp N7 rồi N51 cho từng tầng. Hệ quả: "Xoá bản vẽ" rồi "Xử lý lại" → bản vẽ hiện lại; "Gán cho tầng khác" rồi "Xử lý lại" → tầng cũ lấy lại bản vẽ (cùng một tệp nằm ở hai tầng) — đúng lỗi BUG-59/60 mà PR định sửa, chỉ đổi đường tái hiện. Màn Xử lý (N7) cũng vẫn hiện thẻ tiến độ cho tầng không còn bản vẽ. Test của PR không kiểm N7/N51 sau khi gỡ. Reviewer đã tái hiện: sau DELETE, N7 vẫn trả mục của tầng và N51 trả 200 `pending`. | `apps/api/drawings/remove.py:44-53`; `apps/api/drawings/latest.py:63-67`; `apps/api/drawings/rerun.py:85-90`; FE `src/screens/upload/FloorUploadScreen/floorUploadGateway.ts:314-321`, `processedNotice.ts:23` | Đánh dấu các lượt tải của tầng là đã gỡ ngay trong giao dịch gỡ (vd. cột `uploads.removed_at` hay trạng thái `removed`, migration expand), rồi N7 bỏ qua lượt tải đã gỡ và N51 trả 409 (`UPLOAD_SUPERSEDED` hay mã mới) cho chúng. Test: sau DELETE, N7 không còn mục của tầng; N51 trên lượt tải cũ → 409, không sinh lượt chạy; ca "gán cho tầng khác" (tải lên tầng B, gỡ tầng A, N7 + N51) không trả bản vẽ về A. |
| 2 | P2 | SEC-14 | Cooldown quên mật khẩu 15 → 1 phút bỏ gần hết chặn theo tài khoản: giới hạn còn lại chỉ theo IP (`recovery_ip_limit` 10 lượt / 900 s). Kẻ dùng nhiều IP gửi được tới 60 thư/giờ (1 440/ngày) vào hộp thư một nạn nhân, trước đây 4/giờ; cũng hại uy tín máy gửi thư. Lời giải thích "chống spam vẫn có `recovery_ip_limit`" không che trường hợp này. | `apps/api/auth_recovery/settings.py:23-25`; `apps/api/auth_recovery/router.py:180-189` | Giữ 60 s cho lần gửi lại đầu nhưng thêm trần theo tài khoản (vd. ≤ 5 thư/giờ theo email đã chuẩn hoá, hay cooldown tăng dần 1 → 5 → 15 phút), test bằng `fake_clock`. Không sửa trong PR này thì ghi dòng `NO-` mức P2 kèm lý do. |
| 3 | P2 | LOG-06 | Gỡ bản vẽ không đụng lớp không gian của tầng: `floor_documents` (tường/phòng do pipeline dựng từ bản vẽ đã gỡ) không có FK tới `drawings` và `remove.py` không xoá/đánh dấu gì. Với "Gán cho tầng khác", tầng cũ giữ hình học của bản vẽ thuộc tầng khác trong màn Duyệt/3D, trong khi dòng đếm nói "chưa có bản vẽ". Hành vi này chưa được quyết, không có trong `changes/qa2-upload.md`. | `apps/api/drawings/remove.py:1-12, 44-53` | Hỏi chủ dự án rồi chọn: xoá các mục nguồn pipeline của tầng khi gỡ, hay giữ có chủ đích. Ghi quyết định vào docstring và một dòng `NO-` nếu để sau. |
| 4 | P2 | R-34 | Mã nợ dùng lại: `NO-880` và `NO-881` đã có trong `changes/NHA-61.md` (PR #183, đã nằm trong nhánh này). R-34 cấm dùng lại mã; mã kế tiếp là `NO-883`. | `changes/qa2-upload.md:15, 18` | Đổi thành `NO-883`, `NO-884`. |
| 5 | P2 | OBS-05 | Gỡ bản vẽ là thao tác phá huỷ trên dự án dùng chung (mọi thành viên có `floor.upload` gỡ được bản vẽ người khác tải), nhưng không ghi nhật ký hoạt động (`logged` vắng trong `cases.toml`); lý do "như N53" không tương đương — N53 chỉ huỷ lượt chạy, còn đây gỡ bản vẽ đang dùng. Tệp gốc còn trong kho nên không phải P1. | `apps/api/drawings/cases.toml:74-79`; `apps/api/drawings/remove.py:44` | Ghi một dòng hoạt động (vd. `floor.drawing_remove`, ai/tầng nào/lúc nào), đặt `logged = true` và thêm test C18. |
| 6 | P3 | TEST-03 | `cases.toml` không khai `outside = true` cho route gỡ, dù nó qua `cancel_upload_runs` cắm cờ huỷ Redis và phát `Progress` sau commit — đúng loại hiệu ứng ngoài DB mà N53 khai `outside = true`. Vì vậy cổng case nhận C10 từ test chung, không đòi test riêng "gửi lại cùng khoá không phát lặp". Rủi ro thấp: lần gỡ thứ hai không còn lượt sống nên không phát gì. | `apps/api/drawings/cases.toml:74-79` | Thêm `outside = true` và test `…__C10_*` riêng như N53; cập nhật đếm `outside` ở `tools/tests/test_charter.py` (13 → 14). |
| 7 | P3 | TEST-03 | Không test nào đưa `office` đi hết đường API → CHECK DB (PATCH cài đặt `buildingType: "office"` → 200, đọc lại ra `office`), cũng không test downgrade `office` → `other`. Alembic không so CHECK khi kiểm lệch model/migration, nên lệch giữa model và migration sẽ không bị bắt. Test gỡ cũng không khẳng định tỉ lệ người đặt mất hiệu lực (`bind_scale_page`). | `apps/api/project_settings/tests/`; `apps/api/drawings/tests/test_routes_remove.py` | Thêm một test PATCH với `office`; thêm khẳng định `scale_page_key` được gắn trang cũ sau khi gỡ. |
| 8 | Nit | Commit (trailer `Prompt:`) | Commit `68e533b0` thiếu trailer `Prompt: QA2-UPLOAD`. Squash lấy thân PR (đã có trailer), job `commits` đạt. | commit `68e533b0` | Không cần sửa nếu squash; nếu merge thường thì sửa thân commit. |

Đã soát, không có finding: SEC-02 (route đi `protected_router` + `_upload_gate`: người ngoài → 404 `project`, viewer →
403, tầng lạ → 404 `floor`; có test C06/C07/C08), SEC-04/05 (DELETE không thân), CON (thứ tự khoá `floors` → `pipeline_runs`
giống `start_run`/`record_step`; `get_floor(for_update)` chặn lượt chạy mới trong lúc đọc `_live_upload_ids`; worker tới
muộn thấy lượt `failed` nên `upsert_drawing` không ghi; idempotent, có test C17), PERF (vòng theo lượt tải sống, thường
0–1, có lý do ghi trong mã), RES, DB-01/04 (migration chỉ nới CHECK, có downgrade), API-01 (thêm path và thêm giá trị
enum đầu vào; đầu ra `building_type` vẫn là `str`), MNT (docstring đủ, đổi tên `_bind_scale_page` → `bind_scale_page`
cập nhật mọi chỗ gọi và docstring test). Test cooldown chặt (30 s chưa cấp, 61 s cấp).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 3 (P2 #2) | 0,75 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 1 (P1 #1) | 0,15 |
| PERF | 10 % | 5 | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 4 (P3 #6, #7) | 0,28 |
| OBS, OPS | 5 % | 3 (P2 #5) | 0,15 |
| MNT | 3 % | 3 (P2 #4) | 0,09 |

Tổng: 3,67 / 5

## PHÁN QUYẾT: REQUEST CHANGES

Có một P1 chưa waiver (#1): bản vẽ đã gỡ vẫn quay lại qua N7 + N51 ("Xử lý lại" của FE), nên BUG-59/60 chưa được sửa
tận gốc. Để được duyệt:

1. Sửa #1: lượt tải của tầng đã gỡ không còn được N7 liệt kê và không chạy lại được qua N51, có test cho cả hai và cho ca
   "gán cho tầng khác".
2. Đổi `NO-880`/`NO-881` thành `NO-883`/`NO-884` (#4).
3. Với từng P2 (#2 trần thư theo tài khoản, #3 lớp không gian sau khi gỡ, #5 nhật ký hoạt động): sửa trong PR này, hoặc
   ghi một dòng `NO-` có lý do đứng được trong `changes/qa2-upload.md` (#3 cần chủ dự án quyết).
4. CI xanh lại trên SHA mới; P3/Nit không chặn.
