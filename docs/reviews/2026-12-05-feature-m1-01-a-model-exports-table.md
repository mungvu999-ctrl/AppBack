# Review merge feature/m1-01-a-model-exports-table → main

- Ngày: 2026-12-05 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#193 ·
  Commit đầu nhánh: f82eb400ad03 (một commit; merge-base = `origin/main` 7eeeb237, nhánh không lệch `main`).
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47541759461 (workflow CI, headSha
  f82eb400, `conclusion: success`, `gh run watch --exit-status` mã thoát 0); `gh pr checks 193` mã thoát 0, 24/24 đạt
  (CI: build, changes, contract, coverage, integration + 5 shard, lint, ml + 3 shard, perf, typecheck, unit + 2 shard;
  Commits run 47541759393; CodeQL run 47541759375 analyze ×2). Không chạy `verify`/`--fast` trên máy: chủ dự án cấm
  (tốn RAM), phạm vi kiểm = CI của PR (R-33b). PR #190 (cùng commit) không dùng làm bằng chứng.
- Độ phủ (job `coverage` của lượt CI trên, cùng SHA, `coverage_gate: đạt`): tổng dòng 99,38 % · nhánh 97,54 % — gói bị
  chạm `apps/api/model_export` 100 % / 100 % · `packages/core` 100 % / 100 % · `packages/db` 97,80 % / 95,90 % ·
  `packages/messaging` 100 % / 100 % · `packages/storage` 99,39 % / 96,75 % · `packages/testing` 99,63 % / 98,43 %.
  `case_gate`: 114 thao tác đã mount, 0 cảnh báo (lát này không thêm thao tác).
- Bảng chấm: `docs/RULE.md` đã bỏ khỏi `main` ở `5e08d45f`; dùng `git show 5e08d45f^:docs/RULE.md` cho §3 (ID) và §5
  (trọng số, ma trận), cộng `docs/RULE-CODE.md`.

## Phạm vi

13 tệp, +627/−1. Mã sản phẩm ~277 dòng (migration 68, model 57, `state.py` 95, payload 30, `keys.py` +21, `ids.py`
+3/−1), còn lại test (164), factory (53), `changes/` (135). Dưới 400 dòng logic, đúng trần ≤ 700 của
`changes/M1M2-PLAN.md`. Cây worktree review sạch; commit `feat(model_export): add model_exports table, ids, keys, state`
đúng mẫu, có trailer `Prompt: M1-01`; có `changes/M1-01.md`. Không chạm `docs/charter/*`, `openapi.json`, `uv.lock`,
`pyproject.toml`, `APPFRONT_SHA`, `tools/**`. Không `pragma`, `noqa` trần, `type: ignore`, `skip`/`xfail` mới.

Đối chiếu tiền lệ LB-01 (`lighting_bake` trên `main`): migration, model, `state.py`, factory, khoá lưu trữ đi đúng khuôn
đã duyệt; khác biệt có chủ đích là `supersede`, `quality`/`report_summary`/`glb_bytes`, và chỉ mục duy nhất partial theo
`(project_id, fingerprint)` thay vì "một lượt sống mỗi dự án".

- Migration `r20261205_m1_01`: `down_revision = r20261205_qa2_upload` (head duy nhất của `main`); trên `main` không
  revision nào khác trỏ tới nó (các nhánh khác trỏ tới chỉ là bản cũ/xếp chồng của chính M1-01) → một head. Expand thuần
  (bảng mới), downgrade `drop_table`. Tên CHECK/chỉ mục trong migration (`op.f`) khớp naming convention của model
  (`status_values` → `ck_model_exports_status_values`); bước model-khớp-DB của CI đạt.
- `state.py`: mỗi `UPDATE` lọc trạng thái nguồn, `RETURNING` để biết có đổi hay không — không read-modify-write, tin nhắn
  lặp/đến muộn là no-op (CON-01/02 đạt). SQL tham số hoá (không nối chuỗi). Không `commit` bên trong.
- `keys.py`: `model_export_prefix/object` kiểm id `mex`/`prj` và tên một đoạn; `model_export_pack_object` cho `rel`
  nhiều đoạn nhưng đi qua `check_key` (chặn `''`, `.`, `..`, ký tự lạ, độ dài) — test phủ `..`, `//`, rỗng (SEC path
  traversal đạt). Payload `bake.model_export.compile` kiểm `mex_` + ULID ở biên hàng đợi.
- Test chạy trên Postgres thật (`db_session`): đường chính claim → finish, giao lại `running`, superseded giữa chừng,
  mã hỏng/chất lượng lạ, supersede đúng phạm vi dự án, chỉ mục partial, CHECK — K23 đạt.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | CON-02 · R-02 | Docstring `finish` nói `False` khi lượt đã `superseded\|failed` ("người gọi xoá object"), nhưng `False` còn trả khi lượt **đã `done`** — chính test `test_claim_then_finish__done_with_quality_once` (finish lần 2 → `False`) chứng minh. `claim` nhận lại `running` (dòng 51–58) nên hai worker có thể cùng chạy một id nếu Celery giao lại khi worker đầu còn sống; bản tham khảo của M1-g (`07a957d9:apps/worker/model_export/tasks.py:306-317`) xoá cả tiền tố khi `finish` trả `False` → worker thua sẽ xoá `model.glb`/`report.json`/`snapshot.json` của lượt `done`. Cửa sổ hẹp (`worker_prefetch_multiplier = 1`, trần dựng 300 s ≪ `visibility_timeout` 7200 s; cùng khuôn với `lighting_bake` trên `main`) nên không chặn lát này, nhưng hợp đồng hàm được định nghĩa ở đây. | `apps/api/model_export/state.py:70` | Sửa docstring cho đúng, và trước M1-g cho `finish` phân biệt "đã `done`" với "đã bị thay/hỏng" (ví dụ khi `UPDATE` không trúng thì đọc `status` trả `Literal["done", "already_done", "stale"]`), hoặc M1-g chỉ xoá tiền tố khi trạng thái hiện tại ∈ `superseded\|failed`. Thêm test "finish lặp trên lượt `done` không dẫn tới xoá" ở lát worker. |
| 2 | P3 | DB-05 | Docstring model nói `quality` "chỉ có khi `done`", nhưng DB chỉ CHECK tập giá trị: dòng `done` với `quality IS NULL`, hay `quality` trên dòng `queued`, vẫn chèn được (factory cho phép `status="done"` không `quality`). Hiện chỉ `state.finish` ghi nên chưa sai dữ liệu. | `packages/db/models/model_export.py:3-4,47-48`; `packages/db/migrations/versions/r20261205_m1_01_model_exports.py:49-56` | Thêm CHECK `(status = 'done') = (quality IS NOT NULL)` (và tương tự `failure_code` ↔ `failed` nếu muốn) ngay trong migration expand này khi còn chưa có dữ liệu; hoặc sửa docstring cho khớp. |
| 3 | P3 | MNT-03 · R-07 | Tập chất lượng khai ba nơi: `state.QUALITIES` (`state.py:31`), `MODEL_EXPORT_QUALITIES` (`model_export.py:22`) và chuỗi CHECK; `MODEL_EXPORT_STATUSES`/`MODEL_EXPORT_QUALITIES` không ai dùng (cả trong nhánh tham khảo `07a957d9`). | `apps/api/model_export/state.py:31`; `packages/db/models/model_export.py:21-22` | `state.py` nhập `MODEL_EXPORT_QUALITIES` từ model (hoặc ngược lại), bỏ hằng không dùng. |
| 4 | P3 | TEST-02 | Test dùng `SystemClock()` thay fixture `fake_clock` (tiền lệ `lighting_bake/tests/test_state_jobs.py`), và không khẳng định mốc thời gian nào: hành vi đã ghi trong docstring "mỗi lần nhận đặt lại `started_at`" và `ended_at` của finish/fail/supersede không được kiểm. | `apps/api/model_export/tests/test_state.py:16,48-55` | Dùng `fake_clock`, khẳng định `started_at` đổi sau claim lại và `ended_at` được đặt ở mỗi chuyển kết thúc. |
| 5 | Nit | TEST-02 | Test chỉ mục partial chỉ thử `superseded` giải phóng dấu vân, chưa thử `failed` (cũng nằm ngoài vị từ). | `apps/api/model_export/tests/test_state.py:100-108` | Thêm một dòng `failed` cùng `fingerprint` trước dòng sống. |

## Kiểm sổ nợ

`changes/M1-01.md` ghi "chưa có nợ mới ở lát này"; nợ cũ M1/M2 được liệt kê ở `changes/M1M2-PLAN.md` §3 kèm lát sẽ cấp mã
`NO-9xx` — hợp lệ với kế hoạch đã duyệt. Không có nợ P0/P1 mở. Finding ở trên đều P3/Nit, không bắt buộc dòng nợ; finding
#1 nên được xử lý (hoặc ghi `NO-9xx`) chậm nhất ở lát M1-g, nơi worker gọi `finish`.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 4 | 0,60 |
| LOG | 15 % | 5 | 0,75 |
| PERF | 10 % | 5 | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 4 | 0,40 |
| TEST | 7 % | 4 | 0,28 |
| OBS, OPS | 5 % | 5 | 0,25 |
| MNT | 3 % | 4 | 0,12 |

Tổng: 4,65 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1/P2, điểm 4,65 ≥ 4,0. CI 24/24 xanh trên đúng SHA đầu nhánh f82eb400 (lượt 47541759461), độ phủ gói bị chạm
≥ 95,9 % nhánh, `apps/api/model_export` 100 %/100 %. Lát nhỏ, đúng phạm vi kế hoạch M1-a, theo đúng khuôn LB-01 đã duyệt,
migration expand thuần một head, chuyển trạng thái nguyên tử có lọc trạng thái nguồn, khoá lưu trữ chặn path traversal,
test trên Postgres thật. Finding 1–4 (P3) và 5 (Nit) không chặn merge; nên sửa #1 (hợp đồng `finish` khi lượt đã `done`)
trước hoặc cùng lát M1-g, #2 tiện làm ngay trong migration này nếu tác giả còn sửa nhánh. Merge: squash (một prompt),
thân commit lấy từ mô tả PR; sau đó rebase M1-b lên `main` và đổi base PR như `changes/M1M2-PLAN.md` §4.

## Rà lại delta d792c0ba (2026-12-05)

Phạm vi: chỉ `git show d792c0ba` (6 tệp, +82/−39) trên `origin/feature/m1-01-a-model-exports-table`, đối chiếu finding ở trên.
Không chạy cổng trên máy (R-33b). CI cùng SHA: https://github.com/mungvu999-ctrl/AppBack/actions/runs/47543660913 — lúc rà
còn `queued` (2/15 job xong, đều đạt), **chưa có kết quả**; phán quyết dưới đây phụ thuộc lượt này xanh.

| # | Trạng thái | Ghi chú |
|---|---|---|
| 1 (P3, `finish` khi lượt đã `done`) | Sửa phần docstring; phần hành vi dời M1-g | Docstring `state.py:70-73` nay nói đúng `False` cả khi đã `done` và quy định người gọi chỉ xoá object sau khi đọc lại `superseded\|failed` — đúng một trong hai hướng đề xuất. Việc của worker ghi văn xuôi trong `changes/M1-01.md` ("việc của lát M1-g"), chưa có mã `NO-9xx` (xem mới #1). |
| 2 (P3, `quality` ↔ `done`) | Đã sửa đúng | CHECK `(status = 'done') = (quality IS NOT NULL)` thêm vào cả migration expand (`op.f`, tên khớp naming convention) và `__table_args__` của model; `status` NOT NULL nên biểu thức không bao giờ NULL. Sửa migration tại chỗ hợp lệ vì revision chưa lên `main`. Factory tự gán `ready` cho `done` không kèm `quality`; test CHECK thêm `queued+ready`, `failed+degraded`. |
| 3 (P3, tập chất lượng ba nơi) | Đã sửa đúng | `state.py` nhập `MODEL_EXPORT_QUALITIES`, bỏ `QUALITIES` và `MODEL_EXPORT_STATUSES` (git grep đầu nhánh c: không còn ai dùng). Chuỗi CHECK vẫn là bản thứ hai — có docstring hằng nói rõ, chấp nhận. |
| 4 (P3, `fake_clock` + mốc thời gian) | Đã sửa đúng | Mọi test dùng `fake_clock`; khẳng định `started_at`/`ended_at`/`updated_at` sau claim→finish, finish lặp không đổi mốc, claim lại đặt lại `started_at` (factory đặt `started_at` theo giờ thật 12/2026, claim đặt 2026-01-01 → phép so sánh thật sự phân biệt), `ended_at` khi `fail`. |
| 5 (Nit, partial index với `failed`) | Đã sửa đúng | Thêm dòng `failed` cùng dấu vân trước dòng sống. |

Finding mới:

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | Nit | R-38 | Hành vi "worker không xoá tiền tố chỉ vì `finish` trả `False`" là nợ do review chỉ ra nhưng chỉ ghi văn xuôi ở mục thay đổi, không có dòng `NO-9xx` ở "Nợ và việc chưa làm" — dễ lạc khi M1-g làm ở phiên khác. | `changes/M1-01.md` (mục M1-a) | Cấp một `NO-9xx` (Chủ `apps/worker/model_export`, Mức P3, Mở) hoặc đóng ngay trong lát M1-g kèm test "finish lặp trên lượt `done` không dẫn tới xoá". |
| 2 | Nit | TEST-02 | Ca `done` **không** `quality` (vế còn lại của CHECK `quality_iff_done`) không được test: factory nay tự điền `ready` nên không tạo được dòng đó. | `apps/api/model_export/tests/test_state.py:132-149`; `packages/testing/factories/model_export.py:34-35` | Thêm một ca chèn `ModelExportRow(status="done", quality=None)` trực tiếp (hoặc `UPDATE ... SET quality = NULL` trên dòng `done`) → `IntegrityError` `ck_model_exports_quality_iff_done`. |

Delta không gây lỗi mới: SQL không đổi, docstring tiếng Việt đủ (R-01/R-04), hàm/tệp test dưới trần R-08, không `pragma`/`noqa`/`skip`.

**Kết luận: giữ APPROVE** (điều kiện: lượt CI 47543660913 trên d792c0ba xanh; hai Nit không chặn).
