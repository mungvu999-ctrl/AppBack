# Review merge feature/m1-01-i-sweep-jobs → main (lát M1-i, PR #204)

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#204
  (xếp chồng, base `feature/m1-01-h-worker-task` = PR #202 ở 59fb3865, review riêng) · Commit đầu nhánh: 0103ec98f9d3.
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47622853204 (`workflow_dispatch` trên
  nhánh, headSha 0103ec98f9d3 = đầu nhánh, `conclusion: success`, 20/20 job đạt: changes, lint, typecheck, build, perf, contract, unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage). Reviewer chờ bằng `gh run watch 47622853204 --exit-status`
  (mã thoát 0).
- Cổng tại chỗ: **không chạy** `run.sh verify --fast` (R-33b; người điều phối cấm chạy cổng trên máy cho phiên này). Bằng
  chứng cổng chỉ lấy từ CI trên đúng SHA đầu nhánh.
- Độ phủ: job `coverage` của cùng lượt, `coverage_gate: đạt` — tổng dòng 99,40 % · nhánh 97,59 %; gói bị chạm
  `apps/api/model_export` 99,45 % / 96,88 % (log không in theo tệp), `apps/worker/model_export` 100 % / 100 %. `case_gate: đạt` —
  `sweep_model_exports` bắt buộc J01, J06, tìm thấy đủ.
- Job `commits` không chạy cho `workflow_dispatch` và PR xếp chồng không có check: reviewer chạy `.githooks/commit-msg`
  trên thông điệp commit 0103ec98 (mã thoát 0) và trên tiêu đề PR `feat(model_export): M1-01-i sweep job for stalled,
  resend, prune` (64 ký tự ≤ 72, mã thoát 0).
- Bảng chấm: `git show 5e08d45f^:docs/RULE.md` §3/§5 (tệp đã bị xoá khỏi `main` ở 5e08d45f), cộng `docs/RULE-CODE.md`.
  `docs/charter/*` (BE-00 §7) không có trong repo công khai: khuôn việc nền đối chiếu bằng mã `apps/api/lighting_bake/jobs.py`
  và test `apps/api/lighting_bake/tests/test_state_jobs.py`.

## Phạm vi

Diff: `git diff 59fb3865 0103ec98` — 1 commit (`0103ec98 feat(model_export): sweep_model_exports beat job,
stalled/resend/prune`, trailer `Prompt: M1-01` + `Co-Authored-By`), 5 tệp, +380/−5: `jobs.py` 149, `settings.py` 35,
`tests/test_jobs.py` 172, `tests/test_state.py` +5/−3, `changes/M1-01.md` +18/−3. Mã sản phẩm < 150 dòng logic (không
MNT-05).

Điều kiện dừng sớm: cây sạch (review bằng `git show`/`git diff` trên SHA, verdict viết ở worktree tạm từ `origin/main`); có
`changes/M1-01.md` (mục "Lát M1-i"); dòng đầu commit đúng mẫu, trailer đúng; không chạm `docs/charter/*`, `openapi.json`,
`uv.lock`, `APPFRONT_SHA`, `tools/verify/*`, `pyproject.toml`, `conftest.py`; không `pragma`, `type: ignore`, `skip`/
`xfail` mới; `# noqa: S603` ở `test_state.py` là dòng cũ có mã (không đổi); không hạ ngưỡng → không REJECT sớm.

### Các điểm đã kiểm

1. **Khuôn LB-01** (`apps/api/lighting_bake/jobs.py`): một giao dịch, chốt `failed` trước gửi lại (test khẳng định
   `old_queued` 3 giờ bị chốt, không bị gửi: `resent == 1`), `_RESEND` `ORDER BY … LIMIT … FOR UPDATE SKIP LOCKED`, đẩy
   `updated_at`, `send_task` đăng ký `on_after_commit` rồi `after_commit_idle` trước khi trả, object xoá **sau** commit,
   kho nhập trễ qua `open_worker_storage` (`minio` kéo `argon2`). `@periodic(SWEEP_TASK, every=5 phút)`; beat dò
   `apps.api.*.jobs` (`packages/messaging/schedules.py:102`). Đúng khuôn.
2. **Ranh giới nhập**: `jobs.py` chỉ nhập `packages.*`, `state`, `settings`; test ranh giới (`test_state.py`) tham số hoá
   thêm `apps.api.model_export.jobs` dưới chặn gói web/crypto và khẳng định không kéo `apps.api.core`.
3. **Đối chiếu máy trạng thái** (`state.py`): `claim` nhận `queued|running` và đặt lại `started_at` mỗi lần nhận → trần
   `running` đo từ lần nhận cuối (`COALESCE(started_at, updated_at)`), đúng như LB-01 sau sửa. Lượt bị chốt khi worker còn
   sống: `_still_mine` (đọc lại trước `_upload`) và `_settle` (`finish → False`) xoá tiền tố khi `failed`/`superseded` —
   nên xoá sau commit của lịch quét không bỏ rác khi worker ghi muộn. `claim` của tin nhắn gửi lại khi lượt đã
   `done|failed|superseded` trả `None` (no-op); hàng `bake` chạy `--concurrency 1` (`deploy/compose/base.yml:339`) nên
   bản gửi lặp nằm chờ không chạy song song cùng một id.
4. **Dọn bản cũ**: `_PRUNE_DONE` xếp `row_number()` theo dự án, `created_at DESC, id DESC`, giữ `keep` bản mới nhất mọi
   chất lượng, đánh dấu bằng `report_summary.pruned` (đúng: bản `blocked` có `glb_bytes = NULL` mà vẫn còn
   `report.json`/`CREDITS.txt`/`snapshot.json`). `_CLEAN_SUPERSEDED` dọn `snapshot.json` của lượt bị thay khi còn `queued`
   sau trần `running` (lượt bị thay khi đang chạy đã được worker dọn; lượt worker chết rồi bị thay cũng được dọn ở đây).
   Lượt quét thứ hai là no-op (test khẳng định `(0, 0, 0)`).
5. **Test** (K23 luật lai): Postgres, Redis (hàng `bake` thật, `queued_payloads`), kho đĩa thật; J01 gọi hàm lịch thật
   (đồng bộ, Celery test app, biến môi trường tiến trình trỏ DB/kho test) như test khói LB-01. `case_gate` đòi J01, J06
   cho `@periodic` — có `test_sweep_model_exports__J01`, `__J06`. DB dùng chung theo tiến trình xdist, chạy tuần tự trong
   tiến trình (`packages/testing/fixtures/db.py:346`) nên câu quét cả bảng không chạm dữ liệu test khác.
6. **Sổ nợ**: lát không mở/đóng dòng nợ; sửa chữ "M1-i" → "M1-j" cho lát API ở NO-902 và mục M1-c (đổi tên lát, đúng).
   Mã nợ cao nhất đã dùng trong dải 900–929 trên `origin/main` lẫn 0103ec98: **NO-913** (NO-929 chỉ xuất hiện ở câu khai
   dải; NO-930 thuộc FIX-NO811, ngoài dải; NO-931…933 chỉ là gợi ý trong review M1-h, chưa cấp) → mã kế tiếp **NO-914**.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | RES-04 / CON-04 | **Một lần xoá object hỏng bỏ rác vĩnh viễn phần còn lại.** Dòng đã commit `failed`/`pruned` rồi mới lặp `delete_prefix` tuần tự, không bắt lỗi: kho chập chờn ở mục *k* → ngoại lệ thoát khỏi lượt quét, các mục *k+1…n* (và chính *k*) không bao giờ được xoá vì lượt sau không còn chọn lại dòng đã đánh dấu. LB-01 chịu cùng rủi ro cho lượt `failed`, nhưng ở đây áp thêm cho mọi bản `done` bị dọn (mỗi bản tới 256 MiB GLB + 64 MiB snapshot). Không mất dữ liệu người dùng, chỉ rò dung lượng kho. Cùng lớp lỗi với NO-930 (giữ chỗ trước, xoá sau). | `apps/api/model_export/jobs.py:136-137` | Tối thiểu: bọc từng `delete_prefix` `try/except Exception` + `_log.warning("model_export_sweep_delete_failed", extra={"export_id": …})` rồi đi tiếp. Gốc (không có lượt thử lại): ghi dòng nợ `NO-914` (vd. cột/khoá đánh dấu "đã xoá object" chỉ đặt sau khi xoá xong, hay lượt quét rác theo tiền tố không có dòng sống). |
| 2 | P3 | TEST-01 | **Thiếu ca âm cho trần `running`.** J06 chỉ có một lượt `running` và nó bị chốt (`started_at = created_at` 1 giờ trước); không có lượt `running` trẻ hay lượt `running` có `created_at` cũ nhưng vừa được nhận lại — đúng ca `test_sweep_spares_a_retry_whose_first_attempt_is_old` của LB-01 và ca `young_running` ở J01 của LB-01. Đột biến "chốt mọi `running`" hay "đo từ `created_at`" vẫn qua test. | `apps/api/model_export/tests/test_jobs.py:57-105` | Thêm một lượt `running` `created_at` 1 giờ trước, `state.claim` lại lúc này (hoặc `started_at=now - 5 phút`) → khẳng định vẫn `running`, object còn, `result.failed` không đổi. |
| 3 | P3 | OPS-02 / R-02 | Docstring `model_export_running_max_age_s` nói "trên trần 300 s của task" — không có trần 300 s: Blender bị giết ở `MODEL_EXPORT_TIMEOUT_S` = 270 s (`apps/worker/model_export/settings.py:16`), cả task chỉ bị Celery chặn ở soft 3300 s (`packages/messaging/settings.py:53`). Chính chữ "300 s" này đã bị review M1-h (#5) chỉ ra và sửa ở phía worker. Hai trần nằm ở hai module (API không được nhập worker) và không gì ràng buộc: người vận hành nâng `MODEL_EXPORT_TIMEOUT_S` lên ~15 phút thì lịch quét chốt `STALLED` lượt đang chạy đúng. | `apps/api/model_export/settings.py:21-22` | Sửa docstring: "trên `MODEL_EXPORT_TIMEOUT_S` (270 s Blender) + đọc gói/tải lên; nâng trần Blender thì nâng trần này"; ghi cùng câu ở docstring `DEFAULT_TIMEOUT_S` phía worker (hay `docs/SETUP.md`). |
| 4 | P3 | PERF-03 | **Lịch quét quét cả bảng mỗi 5 phút, bảng chỉ lớn dần.** Không chỉ mục nào có `status`; dòng không bao giờ bị xoá (bản `done` đã dọn, `superseded` của mỗi lần N62 thay lượt, `failed` ở lại mãi). `_PRUNE_DONE` còn `row_number()` trên **mọi** dòng `done` của mọi dự án — gồm cả dòng đã `pruned` — rồi mới lọc. Hiện bảng nhỏ nên chưa đau, nhưng chi phí tăng tuyến tính theo lịch sử, không theo việc cần làm. | `apps/api/model_export/jobs.py:44-69` | Lọc `NOT pruned` **trước** khi xếp hạng (tương đương: dòng đã dọn luôn cũ hơn mọi dòng còn giữ khi `keep` không giảm) để chi phí theo số dòng chưa dọn; khi lát API thêm migration, cân nhắc chỉ mục partial `(status, updated_at) WHERE status IN ('queued','running','superseded')`. Không sửa ở lát này thì ghi dòng nợ `NO-915`. |
| 5 | P3 | DB-05 / R-34 | **Trạng thái mới "`done` + `pruned`" chưa ghi giao kèo cho lát API.** Dòng đã dọn vẫn `status = 'done'` nên vẫn nằm trong unique partial `uq_model_exports_fingerprint` (`queued, running, done`): N62 cùng dấu vân sẽ trả lại lượt không còn tệp (N64 hỏng), hoặc chèn mới đụng chỉ mục. Nhánh cũ xử lý ở N49 (`service.py:9`, `:134-137`: dòng `pruned` → `superseded` rồi mở lượt mới), nhưng lát này không để lại dấu nào trong `changes/M1-01.md` rằng M1-j phải mang luật đó. | `apps/api/model_export/jobs.py:54-62`; `changes/M1-01.md` (mục "Lát M1-i") | Ghi một câu ở mục "Lát M1-i" (hay dòng nợ `NO-916`, chủ M1-01 lát M1-j): N62 coi dòng `report_summary.pruned` là không còn cache, chuyển `superseded` trước khi chèn; N63/N64 trả lỗi rõ (410/404) cho bản đã dọn. |
| 6 | Nit | MNT-02 | Test nhập fixture `bake_broker` từ `apps.api.lighting_bake.tests._helpers` — mô-đun test riêng của prompt khác (CLAUDE.md "Thêm fixture": fixture dùng chung đặt ở `packages/testing/fixtures/<việc>.py`). Đổi tên/xoá ở LB-01 sẽ làm hỏng test M1-01. | `apps/api/model_export/tests/test_jobs.py:13` | Dời `bake_broker` sang `packages/testing/fixtures/` (FIX điều phối, R-27) hay dựng fixture riêng ở `packages/testing/fixtures/model_export.py`. |
| 7 | Nit | TEST-02 | Test dùng `SystemClock` thật (LB-01 dùng `fake_clock`); biên vài phút nên không chập chờn, nhưng ca "vừa quá 10 phút/2 giờ/15 phút" không kiểm được chính xác. | `apps/api/model_export/tests/test_jobs.py:30` | Dùng `fake_clock` cho hai test lõi (J01 hàm lịch thật vẫn cần giờ hệ thống). |
| 8 | Nit | CON-02 | `_PRUNE_DONE`/`_CLEAN_SUPERSEDED` không `SKIP LOCKED`: hai lượt quét chồng nhau (lượt trước xoá kho lâu hơn 5 phút) có thể cùng `RETURNING` một dòng → xoá tiền tố hai lần, đếm `pruned` đôi. Vô hại (xoá idempotent). | `apps/api/model_export/jobs.py:54-69` | Không cần sửa; hoặc thêm `FOR UPDATE SKIP LOCKED` ở truy vấn con như `_RESEND`. |
| 9 | Nit | MNT-03 | SQL chốt/gửi lại, `_send_later`, `_resend` gần nguyên văn `lighting_bake/jobs.py` — khuôn việc nền mỗi module tự có (như `drawings`, `floors`), chấp nhận. | `apps/api/model_export/jobs.py:44-52`, `:81-95` | Không cần sửa. |

Miền không chạm: SEC (không biên HTTP; id/khóa kho lấy từ DB, `model_export_prefix` của lát trước), API/openapi (không
đổi), migration (không).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 5 | 1,25 |
| CON | 15% | 5 (Nit #8) | 0,75 |
| LOG | 15% | 5 | 0,75 |
| PERF | 10% | 4 (P3 #4) | 0,40 |
| RES | 10% | 4 (P3 #1) | 0,40 |
| DB, API | 10% | 4 (P3 #5) | 0,40 |
| TEST | 7% | 4 (P3 #2; Nit #7) | 0,28 |
| OBS, OPS | 5% | 4 (P3 #3) | 0,20 |
| MNT | 3% | 5 (Nit #6, #9) | 0,15 |

Tổng: 4,58 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1/P2, tổng 4,58 ≥ 4,0 (ma trận `docs/RULE.md` §5), CI xanh 20/20 trên đúng 0103ec98 (`apps/api/model_export`
99,45 % dòng / 96,88 % nhánh, tổng 99,40 % / 97,59 %, `case_gate` đạt J01/J06 cho `sweep_model_exports`). Lịch quét bám
đúng khuôn LB-01 (một giao dịch, chốt trước gửi lại, `SKIP LOCKED`, gửi và xoá sau commit), khớp máy trạng thái `state.py`
và các ngả dọn của worker M1-h; dọn bản cũ đánh dấu bằng `report_summary.pruned` đúng cả ca `blocked`; lượt quét lặp là
no-op có test.

Điều kiện để merge:
1. PR #201 rồi #202 vào `main` trước; rebase nhánh lên `main`, đổi base PR #204 sang `main`, để CI của PR chạy xanh trên
   SHA đầu nhánh mới (gồm job `commits`).
2. P3 #1–#5: sửa ở lát này hoặc ghi dòng nợ trong `changes/M1-01.md` trước khi merge (R-38) — mã kế tiếp trong dải là
   `NO-914` (gợi ý: #1 → NO-914, #4 → NO-915, #5 → NO-916, #2/#3 nếu không sửa → NO-917, NO-918). #2, #3 và câu giao kèo
   của #5 mỗi việc vài dòng — khuyến nghị sửa luôn. Nit không chặn.

Nếu chỉ thêm dòng nợ (tài liệu), phiên recheck chỉ cần xem diff `changes/` và CI xanh; nếu sửa mã, recheck đọc delta và
lượt CI mới.

Phiên này không sửa mã, không merge, không đổi PR.
