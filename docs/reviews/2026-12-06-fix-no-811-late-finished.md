# Review merge fix/no-811-late-finished → main

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#187 ·
  Commit đầu nhánh: 43eb2a772b38 · merge-base với `main`: 7eeeb237d656 (`origin/main` = a596bdc8, chỉ thêm commit
  `docs/reviews/*` sau merge-base; PR `MERGEABLE`).
- Phạm vi review: `git diff origin/main...origin/fix/no-811-late-finished` — 1 commit, 5 tệp, +165/−10 (logic sản phẩm
  ~30 dòng ở `tasks.py`, còn lại docstring, test, `changes/*`). Đọc thêm toàn bộ `apps/worker/training_bridge/jobs.py` và
  `tasks.py` trên nhánh để soát các đường cùng chạm job `failed` (R-19).
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47538926237 (`pull_request`, headSha
  43eb2a77 = đầu nhánh, `conclusion: success`). `gh pr checks 187`: 24/24 check đạt — changes, commits, lint, typecheck,
  build, perf, contract, unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage, CodeQL (actions, python).
  `verify --fast` **không chạy** tại chỗ, không chạy bộ test trên máy — theo lệnh chủ dự án cho phiên này (R-33b).
- Độ phủ (job `coverage` của lượt CI trên, cùng SHA, `coverage_gate: đạt`): tổng dòng 99,38 % · nhánh 97,54 % — gói bị
  chạm `apps/worker/training_bridge` 99,52 % / 100,00 %. `case_gate`: 114 thao tác, 52 task/lịch, 0 cảnh báo, đạt.
- Bảng chấm: `docs/RULE.md` và `docs/charter/*` đã xoá khỏi `main` (`5e08d45f`); dùng `git show 5e08d45f^:docs/RULE.md`
  cho §1/§3/§5 và `git show 5e08d45f^:docs/charter/CASE.md` cho định nghĩa J06, cộng `docs/RULE-CODE.md`.

## Phạm vi

Sửa NO-811 (`changes/NHA-46.md`): runner trả claim khi gửi `finished`; nếu `finished` phải thử lại quá
`training_heartbeat_timeout_s`, `sweep_lost_training_jobs` chốt job `failed` `TRAINING_HEARTBEAT_LOST` và lượt thử lại sau
đó bị bỏ theo nhánh "job đã kết thúc" → mất bản model. Nhánh thêm `_sweep_verdict_revisable`: `finished(succeeded)` được
đi tiếp đường `_finish_succeeded` cũ khi job `failed` với đúng mã `TRAINING_HEARTBEAT_LOST`, `artifacts_purged_at IS NULL`
và `now - ended_at < training_purge_after_s`. Mọi trạng thái cuối khác giữ hành vi cũ.

Điều kiện dừng sớm: không vướng. Nhánh trên origin: mọi commit đã đẩy, PR head = 43eb2a77 (bước "cây bẩn" áp cho nhánh
trên origin, không áp cho worktree cục bộ của phiên khác). `changes/FIX-NO811.md` có. Commit: dòng đầu
`fix(training_bridge): let a late finished revise a lost heartbeat` (65 ký tự) đúng mẫu; trailer `Prompt: FIX-NO811` đọc
được bằng `%(trailers:key=Prompt)` (R-36b), cùng tiền lệ `Prompt: NO-488` trên `main`; job `commits` đạt. Không chạm
`docs/charter/*`, `openapi.json`, `APPFRONT_SHA`, `uv.lock`, `pyproject.toml`, `tools/**`. Diff không có `pragma`,
`noqa`, `type: ignore`, `skip`/`xfail`. Sở hữu: chỉ sửa `apps/worker/training_bridge` (đúng chủ ghi ở NO-811) và
`changes/*` (R-27).

Đối chiếu J06 (CASE.md: "giao lặp — idempotent: không nhân đôi phiên bản, thông báo, bản ghi"): vẫn giữ — lượt
`finished(succeeded)` muộn là lần xử lý **thành công đầu tiên**, không phải bản lặp; sau khi đã sửa thành `succeeded` (hay
`failed` mã thật), bản lặp tiếp theo không còn thoả `_sweep_verdict_revisable` và bị bỏ như cũ
(`test_finish_training_job__J06` vẫn chạy nhánh đó). Hợp đồng `TrainingJobSchema` (HOP-DONG-MOI §8) giữ được: `_close`
xoá `failure_code`, đặt `result_model_version_id`, `ended_at` mới ≥ `started_at`.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 | CON-01 / R-19 | Nhánh biến `failed` thành trạng thái **không còn cuối** nhưng không vá lịch dọn — đường duy nhất khác đọc job `failed` rồi xoá dữ liệu. `run_purge_training_job_artifacts` chọn ứng viên bằng `SELECT` thường, không khoá (`status IN ('failed','cancelled') AND ended_at < cutoff`), rồi `_purge_one` gọi `storage.delete_prefix(...)` **không kiểm lại trạng thái** và `UPDATE … WHERE artifacts_purged_at IS NULL` không lọc `status`. Docstring mới khẳng định "lịch dọn chỉ chọn job quá hạn đó, nên nó không thể đang xoá tiền tố này" — chỉ đúng khi hai bên thấy cùng một thời điểm: `finish` kiểm hạn ở `Tf < ended_at + P` dưới khoá dòng, nhưng nếu giao dịch của nó (ghi bản, `request_evaluation`, `arm_cancel_key`, commit) còn chưa commit khi lượt dọn đọc ở `Tp > ended_at + P` (READ COMMITTED vẫn thấy `failed`), hay đồng hồ worker lệch Δ so với beat, lượt dọn sẽ xoá trọng số của một bản vừa ghi `succeeded` và còn đặt `artifacts_purged_at` lên job `succeeded` — phá bất biến "`succeeded` không bao giờ bị đụng" ở `jobs.py:18`. Cửa sổ hẹp (cỡ thời gian giao dịch + lệch đồng hồ, lịch dọn chạy mỗi giờ; với mặc định, lượt thử lại cuối rơi ~46 phút sau `ended_at`, phải trễ thêm ~14 phút mới chạm biên) nên không xếp P1, nhưng hệ quả là bản model `succeeded` trỏ tới object đã xoá — đúng thứ NO-811 muốn tránh, và không có test đồng thời nào cho cặp finish/purge (R-13). | `apps/worker/training_bridge/tasks.py:342-355` (khẳng định ở `:348`); `apps/worker/training_bridge/jobs.py:260-276`, `:279-288` | Tuần tự hoá hai bên bằng khoá dòng thay vì so đồng hồ: trong `_purge_one`, **trước** `delete_prefix`, chạy `UPDATE training_jobs SET artifacts_purged_at = now WHERE id = :id AND status IN ('failed','cancelled') AND artifacts_purged_at IS NULL AND ended_at < :cutoff` (commit, rowcount = 0 → bỏ), rồi mới xoá ngoài giao dịch (K36 giữ nguyên). `_sweep_verdict_revisable` đã kiểm `artifacts_purged_at IS NULL` dưới `FOR UPDATE`, nên một trong hai bên luôn thua sạch. Thêm test: job đã bị đánh dấu dọn giữa lúc `stat` và lúc khoá → `finished` bị bỏ; job vừa `succeeded` → `_purge_one` không xoá. Sửa ngay trong PR này, hoặc ghi một dòng `NO-<nnn>` (Chủ: `apps/worker/training_bridge`, Mức P2, Mở) ở `changes/FIX-NO811.md` trước khi merge (R-38). |
| 2 | P3 | OPS / R-05 | Hiệu lực của bản sửa phụ thuộc `sum(FINISHED_BACKOFF_S)` (3070 s) nằm trong `training_purge_after_s`, nhưng ràng buộc chỉ nằm trong docstring: `training_purge_after_s` là `PositiveInt` không cận dưới (`apps/api/admin_ml_jobs/settings.py:23`), không test nào đỏ khi ai đó hạ hạn dọn hay kéo dài thang lùi. Hạ xuống dưới ~45 phút thì NO-811 quay lại im lặng. | `apps/worker/training_bridge/tasks.py:75-79` | Thêm một test trong `training_bridge` khẳng định `sum(FINISHED_BACKOFF_S) < TrainingSettings().training_purge_after_s` (mặc định); cận dưới cho biến môi trường là việc của chủ `apps/api/admin_ml_jobs` → ghi nợ nếu muốn. |
| 3 | P3 | LOG-06 | NO-811 ghi rõ hướng sửa "cần chủ quyết vì đổi J06"; `changes/FIX-NO811.md` chỉ ghi "phiên điều phối … giao NO-811", không dẫn quyết định của chủ dự án về việc cho trạng thái cuối `failed` được sửa lại. Reviewer thấy J06 theo CASE.md vẫn giữ (xem Phạm vi), nhưng đổi máy trạng thái là điểm chủ đã giữ quyền quyết. | `changes/NHA-46.md:39-40` (diff); `changes/FIX-NO811.md:3` | Thêm một dòng vào `changes/FIX-NO811.md` dẫn ngày/nơi chủ dự án duyệt hướng sửa; nếu chưa có thì xin duyệt trước khi merge. |
| 4 | Nit | OBS-01 | `training_heartbeat_lost_revised` được log ở mức `warning` **trước** khi biết kết quả và trước commit: nhánh trọng số hỏng cũng log "revised" rồi chốt `MODEL_CHECKSUM_MISMATCH`; giao dịch rollback (Redis lỗi ở `arm_cancel_key`) thì mỗi lượt thử lại log thêm một dòng cho thay đổi không xảy ra. Không test nào khẳng định dòng log này. | `apps/worker/training_bridge/tasks.py:378-379` | Log sau `_finish_succeeded` kèm `status`/`failure_code` kết quả (hoặc đăng ký `on_after_commit`), và khẳng định nó bằng `caplog` trong `test_late_finished_revises_a_heartbeat_lost_verdict`. |

Đã soát, không có finding: SEC (không biên HTTP mới; payload `finished` vẫn qua `_weights_failure` — tiền tố, mẫu tên, kích
thước, `sha256` đo lại — nên một `succeeded` giả không ghi được bản rác; test trọng số hỏng sau khi bị quét có), CON khác
(`_sweep_verdict_revisable` chạy sau `_lock_job` … `FOR UPDATE`, nên đua với `_finish_lost_job`/bản `finished` lặp được tuần
tự hoá; biên `<` của finish và `<` của purge loại trừ nhau ở đúng `ended_at + P`, ca `purge_due` kiểm đúng biên đó), LOG
(`ended_at` luôn có ở trạng thái cuối theo CHECK nên `cast` an toàn; `datetime` có múi giờ qua `Clock` tiêm; job `cancelled`
do lịch quét và `finished(failed|cancelled)` muộn giữ J06; `weights_key` vắng → `MODEL_CHECKSUM_MISMATCH` thay phán đoán),
PERF (không query mới; một lần đọc settings đã cache), RES (không lời gọi ra ngoài mới; thang lùi không đổi), DB/API (không
migration, không đổi openapi; bất biến `TrainingJobSchema` giữ — ghi chú: FE dừng polling khi thấy `failed` sẽ chỉ thấy
`succeeded` khi tải lại; không có bằng chứng trong repo này nên không tính finding), TEST (đường thật: lịch quét thật →
`finished` muộn trên Postgres + kho đĩa thật, đúng K23; negative: trọng số hỏng, đã dọn, tới hạn dọn, payload `failed`, mã
lỗi khác; tham số hoá chạy song song được), MNT (docstring R-01/R-02 đủ cho hàm mới và helper test; hàm mới 14 dòng; không
trùng lặp đáng kể).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 3 (P2 #1) | 0,45 |
| LOG | 15 % | 4 (P3 #3) | 0,60 |
| PERF | 10 % | 5 | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 5 | 0,35 |
| OBS, OPS | 5 % | 4 (P3 #2; Nit #4) | 0,20 |
| MNT | 3 % | 5 | 0,15 |

Tổng: 4,50 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1, điểm 4,50 ≥ 4,0. CI đầy đủ xanh trên đúng SHA đầu nhánh (24/24 check; độ phủ `apps/worker/training_bridge`
99,52 % / 100 %, tổng 99,38 % / 97,54 %), commit đúng mẫu, không chạm file cấm, đúng ranh giới sở hữu. Bản sửa đi đúng gốc
NO-811 và có test tái hiện qua lịch quét thật. **Điều kiện trước khi merge** (do phiên gọi thực hiện, R-38): P2 #1 (đua
finish/purge xoá trọng số của bản vừa `succeeded`) phải hoặc được sửa trong PR này theo đề xuất, hoặc có dòng `NO-<nnn>`
(mã kế tiếp theo R-34 lúc ghi; Chủ `apps/worker/training_bridge`; Mức P2; Mở) trong `changes/FIX-NO811.md`. Nên bổ sung luôn
dòng dẫn quyết định của chủ dự án (#3). Mọi commit mới trên nhánh → CI của PR phải xanh lại trên SHA mới; đổi mã sản phẩm thì
xin rà lại delta.
