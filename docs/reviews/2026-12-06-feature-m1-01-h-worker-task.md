# Review merge feature/m1-01-h-worker-task → main (lát M1-h, PR #202)

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#202
  (xếp chồng, base `feature/m1-01-g-material-pack` = PR #201 ở 42829acf, review riêng) · Commit đầu nhánh: 880a98012314.
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47621625793 (`workflow_dispatch` trên
  nhánh, headSha 880a98012314 = đầu nhánh, `conclusion: success`, 20/20 job đạt: changes, lint, typecheck, build, perf,
  contract, unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage). Reviewer chờ bằng `gh run watch 47621625793
  --exit-status` (mã thoát 0).
- Cổng tại chỗ: **không chạy** `run.sh verify --fast` (R-33b; người điều phối cấm chạy cổng trên máy cho phiên này). Bằng
  chứng cổng chỉ lấy từ CI trên đúng SHA đầu nhánh. Không có Blender trên máy hay CI: thay đổi `compile_plan.bpy` review
  bằng đọc mã; số đo 152 s → 17,7 s và "GLB trùng từng byte" là số của tác giả, reviewer không tái lập được.
- Độ phủ: job `coverage` của cùng lượt, `coverage_gate: đạt` — tổng dòng 99,40 % · nhánh 97,59 %; gói bị chạm
  `apps/worker/model_export` 100 % / 100 %, `packages/domain` 99,71 % / 98,73 %. `case_gate: đạt` —
  `run_model_export` bắt buộc J01, J02, J03, J05, J06, tìm thấy đủ.
- Job `commits` không chạy cho `workflow_dispatch` và PR xếp chồng không có check: reviewer chạy `.githooks/commit-msg`
  trên thông điệp commit 880a9801 (mã thoát 0) và trên tiêu đề PR `feat(model_export): M1-01-h worker task, real Blender
  run` (57 ký tự, mã thoát 0).
- Bảng chấm: `git show 5e08d45f^:docs/RULE.md` §3/§5 (tệp đã bị xoá khỏi `main` ở 5e08d45f), cộng `docs/RULE-CODE.md`.

## Phạm vi

Diff: `git diff origin/feature/m1-01-g-material-pack...origin/feature/m1-01-h-worker-task` — 1 commit (`880a9801
feat(model_export): worker task run_model_export, real Blender run`, trailer `Prompt: M1-01` + `Co-Authored-By`), 12 tệp,
+1306/−8: `tasks.py` 315, `report.py` 138, `settings.py` 36, `cases.toml` 6, `compile_plan.bpy` +18/−8, `version.py` ±1,
fixture 49, test 711 (gồm `fake_blender.py` 81), `changes/M1-01.md` +39. Mã sản phẩm không tính docstring/chú thích/dòng
trống: `tasks.py` 230 + `report.py` 97 + `settings.py` 18 = 345 dòng logic — dưới 400 (không MNT-05).

Điều kiện dừng sớm: cây sạch (review bằng `git show`/`git diff` trên ref `origin/...`, worktree review riêng từ
`origin/main`); có `changes/M1-01.md` (mục "Lát M1-h"); dòng đầu commit đúng mẫu, trailer đúng; không chạm
`docs/charter/*`, `openapi.json`, `uv.lock`, `APPFRONT_SHA`, `tools/verify/*`, `pyproject.toml`, `conftest.py`; không
`pragma`, `noqa`, `skip`/`xfail` mới; một `# type: ignore[attr-defined]` có mã (test khói, y hệt
`lighting_bake/tests/test_smoke.py:83`); không hạ ngưỡng → không REJECT sớm.

### Các điểm đã kiểm

1. **Khuôn LB-01** (`apps/worker/lighting_bake/tasks.py`): `claim` → session ngắn → Blender trong session riêng, giết cả
   nhóm khi quá hạn/huỷ, `asyncio.shield(proc.wait())` gặt con, `-SIGKILL` lạ → `DEPENDENCY_UNAVAILABLE` (thử lại),
   `fail_model_export` đọc dự án **trước** `fail`, xoá tiền tố **sau** commit và chỉ khi `fail` trả `True`; mã chung của
   `define_task` (`TASK_TIMEOUT` → `MODEL_EXPORT_TIMEOUT`, còn lại → `MODEL_EXPORT_FAILED`). `_on_failed` chạy trên
   `runner()` như LB-01. Môi trường con lọc (không DSN, không khoá S3, `CUDA_VISIBLE_DEVICES=""`). Đúng khuôn.
2. **NO-903** (`_settle`, `tasks.py:223-246`): `finish` trả `False` → đọc lại dòng; xoá tiền tố chỉ khi `None` (dòng đã
   mất), `superseded`, `failed`; `done` giữ nguyên. Đối chiếu `state.finish` (`UPDATE … WHERE status = 'running'`) và
   `state.claim` (nhận `queued|running`): đúng các ca. Test `J05` (superseded giữa chừng → xoá) và `J05_done_elsewhere`
   (worker khác `done` → không xoá). Xem finding #4 (ca `failed`/dòng mất chưa có test) và #3 (ghi đè object).
3. **Phân loại lỗi** đối chiếu `packages/messaging/tasks.py:_handle`: `PermanentError` → `on_failed(code)`; ngoại lệ lạ
   (vd. `KeyError` từ `geometry.json` dị dạng) → `INTERNAL` → `MODEL_EXPORT_FAILED`, không thử lại — không có vòng chạy
   lại Blender ngoài ý muốn. `validate_plan` trước Blender, ảnh chụp đọc có trần (`read_all_capped`).
4. **`compile_plan.bpy`** (ba pha gốc → pivot → hộp): mọi pivot là con trực tiếp của gốc (`empty(pv["name"], root, …)`),
   hộp là con của gốc hoặc pivot, nên một `view_layer.update()` sau mỗi pha đủ để setter `matrix_world` đọc ma trận cha đã
   tính; `nodes` là cùng một dict giữa ba pha. Một lần `update()` trước vòng `world_uv` thay lần trong từng đối tượng.
   Đúng (chốt Nit #7 của review M1-f). `EXECUTOR_SHA`: reviewer tự băm `git show 880a9801:…/compile_plan.bpy | tr -d '\r'
   | sha256sum` = `7f9164840f80b75189d7241afd3dea6f12e2bddceecb6b84ca034b5954f3db5b` = hằng `version.py:17`.
5. **Test** (K23 luật lai): Postgres, kho đĩa, gói trong kho, cache, `validate_plan` thật; chỉ tiến trình con thay bằng
   `fake_blender.py` và `build_plan` (trừ ca `J01_real_build`, `J03_bad_snapshot` dùng bản thật). Test khói đi đường
   Celery thật (`apply` → `_on_failed` → `runner()` → `failed` + tiền tố rỗng). Trần thời gian tiêm nhỏ (0,5 s).
6. **Sổ nợ**: NO-903, NO-909 đóng có bằng chứng trong diff; NO-911, NO-912, NO-913 mới đủ nguyên nhân gốc/chủ/mức/trạng
   thái. NO-913 (P2, chuỗi đầu-cuối f14) giao người điều phối sau lát API — chấp nhận được (route N62–N64 chưa có).

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 | LOG-01 / TEST-04 | **Lệch khoá tầng giữa `compile_plan.bpy` và `report.py`.** Blender thật ghi `info = {"name", "level": obj.get("levelId"), "appId", "kind"}` cho `open`/`degenerateObjects` (`compile_plan.bpy:369`), còn `_geometry_record` đọc `item.get("levelId")` → mọi bản ghi `geometry` từ Blender thật có `level = ""`. Bản ghi hộp cửa (không `appId`, id = tên đối tượng có thể mang hậu tố `.001` theo NO-912) vì vậy không còn cách nào biết thuộc tầng nào — trong `report.json` lẫn `report_summary` lưu DB. Test không bắt được vì cả hai phía giả đều theo khoá sai: `test_geometry_records__severity_by_kind` dựng `"levelId": "L-1"`, `fake_blender.py` không ghi khoá tầng nào. (Đây chính là chỗ finding #2 của review M1-f yêu cầu, bpy đã sửa nhưng phía đọc lệch tên.) | `apps/worker/model_export/report.py:71-74`; `apps/worker/model_export/tests/test_report.py:70-72`; `apps/worker/model_export/tests/fake_blender.py:71`, `:74`; đối chiếu `compile_plan.bpy:369` | Đọc `item.get("level")` (khớp hợp đồng `geometry.json` của `.bpy`, cùng tên trường `level` với `Record`); `fake_blender` ghi `info` đúng hình của `.bpy` (`name`, `level`, `appId`, `kind`); test dùng `"level"` và khẳng định `level` trong `report_summary` ở `J01_blocked_mit`/`J01_degraded`. |
| 2 | P2 | RES-03 / CON-06 | **Dọn cache có thể đánh hỏng một lượt đã dựng xong.** `prune_cache` chạy sau `_upload` và **trước** `_settle` (`tasks.py:278`), không bọc. Review M1-g (mới #1, thuộc NO-910) đã chỉ ra `_dir_bytes` vẫn ném `FileNotFoundError` từ `rglob` khi worker khác `rmtree` cùng phiên bản cũ, và đặt điều kiện "khi M1-h nối `prune_cache` vào task: khoá tệp … hoặc bọc … `suppress`" — lát này nối mà không xử lý. Khi xảy ra: ngoại lệ lạ → `INTERNAL` → `on_failed` → `fail` + **xoá tiền tố** của lượt vừa dựng đúng; tương tự với mọi `OSError` khác của việc dọn dẹp (quyền, đĩa). Việc phụ không được quyết định kết quả lượt chính. | `apps/worker/model_export/tasks.py:278`; `apps/worker/model_export/pack.py:136-157` | Dời `prune_cache` ra sau `_settle` và bọc `try/except OSError` + `_log.warning("model_export_prune_failed", …)` (hay `suppress` quanh cả lượt duyệt một phiên bản trong `_dir_bytes`); thêm test monkeypatch `prune_cache` ném `FileNotFoundError` → lượt vẫn `done`, object còn. Gốc còn lại vẫn là NO-910. |
| 3 | P3 | CON-02 | Ca NO-903 "worker khác đã `done`": lượt muộn vẫn `_upload` đè `report.json`/`CREDITS.txt`/`model.glb` lên tiền tố dùng chung **sau** khi lượt kia đã chốt `glb_bytes`/`report_summary` trong DB. `report.json` khác chắc chắn (`stats.seconds`); GLB chỉ trùng nếu Blender xuất tất định (tác giả đo trùng byte trên ba kế hoạch, chưa phải bảo đảm). Hiếm (cần hai lượt giao chồng nhau cùng id), không mất dữ liệu người dùng. `J05_done_elsewhere` khẳng định tên khoá còn nhưng không khẳng định nội dung/cỡ khớp DB. | `apps/worker/model_export/tasks.py:209-213`, `:277`, `:223-246` | Đọc lại trạng thái ngay trước `_upload` (bỏ ghi khi không còn `running`) để thu hẹp khe; hoặc ghi dòng nợ chấp nhận có lý do (GLB tất định, `report.json` chỉ khác thống kê). |
| 4 | P3 | TEST-01 | `_settle` có bốn ngả theo trạng thái đọc lại nhưng chỉ hai có test (`superseded`, `done`). Ngả `failed` (lịch quét `MODEL_EXPORT_STALLED` đóng lượt trong lúc dựng — đúng ca mà LB-01 ghi chú) và ngả dòng mất (dự án xoá, CASCADE) — mà `changes/M1-01.md` nêu là hành vi — chưa có test; độ phủ dòng/nhánh 100 % không bắt được vì cả ba nằm trong một biểu thức `in`. | `apps/worker/model_export/tests/test_tasks.py:362-406`; `tasks.py:245-246` | Tham số hoá `J05` qua `_during_build`: `state.fail(..., MODEL_EXPORT_STALLED)` và xoá dự án → khẳng định tiền tố rỗng, dòng không bị ghi đè. |
| 5 | P3 | OPS-02 / R-02 | Docstring `DEFAULT_TIMEOUT_S` nói "Dưới soft timeout 300 s của task", nhưng không có trần 300 s nào: `TASK_SOFT_TIME_LIMIT_S` mặc định 3300 (`packages/messaging/settings.py:53`, áp cho mọi task; LB-01 dùng 3000 với đúng lý do này). Trần 270 s vì vậy không có căn cứ ghi lại; `changes/M1-01.md` còn dùng nó để gọi 152 s là "sát trần". Người vận hành chỉnh theo docstring sẽ hiểu sai. | `apps/worker/model_export/settings.py:16-17` | Sửa docstring nêu đúng căn cứ (SLA sản phẩm cho một lượt xuất, hay dưới 3300 s của Celery) hoặc đặt trần theo khuôn LB-01; nếu 270 s là chủ ý SLA thì ghi rõ. |
| 6 | P3 | R-07 / MNT-03 | `_spawn`, `_kill_group`, `_child_env`, `_log_tail` lặp gần nguyên văn `lighting_bake/tasks.py`. Đã có NO-911 (gốc: không có runner Blender dùng chung, R-27 cấm sửa module LB-01) — chấp nhận, không cần dòng mới. | `apps/worker/model_export/tasks.py:96-145` | Theo NO-911. |
| 7 | Nit | PERF-04 | Nhiều I/O đồng bộ trong hàm async: mở log Blender (`tasks.py:120`, LB-01 dùng `to_thread`), ghi `plan.json` (`:273`), `_outputs` (đọc khúc JSON của GLB, `json.dumps` report lặp), đọc giấy phép MIT (`:192`), `prune_cache` duyệt `rglob` cả cache. Worker prefork một task/tiến trình nên tác động thấp. | `apps/worker/model_export/tasks.py:120`, `:192`, `:195-206`, `:273`, `:278` | Gói phần nặng (`_outputs`, `prune_cache`) vào `asyncio.to_thread`. |
| 8 | Nit | LOG-02 | `"MIT" in i["props"]["license"]` khớp chuỗi con: giấy phép như `"LIMITED"` cũng kéo nguyên văn MIT vào `CREDITS.txt` (thừa, vô hại). | `apps/worker/model_export/report.py:103` | So theo mã SPDX (`license == "MIT"` hay tách token). |
| 9 | Nit | LOG-02 | Trần 1 MiB của `report.json` chỉ cắt `records`; `geometry.open` (tên đối tượng hở) không bị cắt nên report vẫn vượt trần được khi rất nhiều đối tượng hở. | `apps/worker/model_export/report.py:128-129` | Cắt luôn `geometry.open` (giữ bộ đếm) hay giới hạn số tên. |
| 10 | Nit | R-02 | Docstring `quality_of` nói "bất kỳ lỗi hình nào → `blocked`" và có tham số `geometry_issues`, nhưng worker không dùng tham số đó mà đổi lỗi hình thành bản ghi theo loại (hộp cửa suy biến → `major` → `degraded`, test `J01_degraded`). Hợp đồng ghi ở hai nơi khác nhau. | `packages/domain/model_export/quality.py:16-21` (ngoài diff); `report.py:31-32` | Bỏ `geometry_issues` và sửa docstring theo luật của `report.py` (kiến trúc → `critical`, khác → `major`). |
| 11 | Nit | MNT-06 | `tasks.py` nhập `file_chunks` từ `apps.worker.lighting_bake.tasks` — kéo cả mô-đun task của LB-01 (đăng ký `bake.lighting.run`) vào mọi nơi nhập `model_export.tasks`. Hàm thuần đọc tệp, đúng chỗ là `packages/storage`. | `apps/worker/model_export/tasks.py:38` | Gộp vào NO-911 (runner/tiện ích Blender dùng chung). |

Miền không chạm: DB (không migration), API HTTP/openapi (không đổi; route N62–N64 thuộc lát API). SEC: không biên HTTP;
đầu vào là `snapshot.json`/gói do máy chủ ghi, đọc có trần, đường gói qua `inside_pack` của lát M1-g, môi trường Blender
lọc bí mật — không finding.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 5 | 1,25 |
| CON | 15% | 4 (P3 #3) | 0,60 |
| LOG | 15% | 3 (P2 #1; Nit #8, #9) | 0,45 |
| PERF | 10% | 5 (Nit #7) | 0,50 |
| RES | 10% | 3 (P2 #2) | 0,30 |
| DB, API | 10% | 5 | 0,50 |
| TEST | 7% | 4 (P3 #4) | 0,28 |
| OBS, OPS | 5% | 4 (P3 #5) | 0,20 |
| MNT | 3% | 4 (P3 #6; Nit #10, #11) | 0,12 |

Tổng: 4,20 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1, tổng 4,20 ≥ 4,0 (ma trận `docs/RULE.md` §5), CI xanh 20/20 trên đúng 880a9801 (`apps/worker/model_export`
100 % dòng / 100 % nhánh, tổng 99,40 % / 97,59 %, `case_gate` đạt đủ J01/J02/J03/J05/J06). Task bám đúng khuôn LB-01,
NO-903 sửa đúng gốc theo hợp đồng `state.finish`, sửa O(N²) ở `.bpy` đúng về thứ tự cập nhật cha–con, `EXECUTOR_SHA` khớp
tệp. Hai P2 có hệ quả thật (dữ liệu tầng của bản ghi hình học luôn rỗng; dọn cache có thể xoá đầu ra của lượt đã dựng
đúng) không chặn theo ma trận nhưng R-38 đòi xử lý trước merge — xem điều kiện.

Điều kiện để merge:
1. PR #201 (base) vào `main` trước, rồi đổi base PR #202 sang `main` và để CI của PR chạy xanh trên SHA đầu nhánh
   (gồm job `commits`).
2. P2 #1 và #2: **sửa ngay ở lát này** (mỗi sửa vài dòng + một test, đề xuất ở bảng) — khuyến nghị mạnh; nếu không sửa
   thì ghi dòng nợ `NO-931` (#1), `NO-932` (#2) mức P2 trong `changes/M1-01.md` trước khi merge (R-38), kèm sub-agent xử
   lý theo R-35.
3. P3 #3, #4, #5: sửa hoặc ghi dòng nợ (`NO-933…`) trước khi merge (R-38). #6 đã có NO-911. Nit không chặn.

Nếu chỉ thêm dòng nợ (tài liệu), phiên recheck chỉ cần xem diff `changes/` và CI xanh; nếu sửa mã #1/#2, recheck đọc
delta và lượt CI mới.

Phiên này không sửa mã, không merge, không đổi PR.

## Rà lại delta 59fb3865 (2026-12-06)

Phạm vi: `git diff 880a9801 59fb3865` — 2 commit (`c802c0c6 fix(model_export): tolerate concurrent prune while sizing the
cache`, `59fb3865 fix(model_export): level key, prune after finish, re-read before upload`), 9 tệp, +136/−37 (mã sản phẩm:
`tasks.py` +31/−13, `pack.py` ±7, `report.py` ±2, `settings.py` +3/−1; còn lại test và `changes/M1-01.md`). Commit đầu
nhánh: 59fb38650693. Không chạy cổng trên máy (R-33b).

- CI: https://github.com/mungvu999-ctrl/AppBack/actions/runs/47622812035 (`workflow_dispatch`, headSha 59fb38650693 = đầu
  nhánh), reviewer chờ bằng `gh run watch 47622812035 --exit-status` (mã thoát 0): `conclusion: success`, **20/20 job đạt**.
  Job `coverage`: `coverage_gate: đạt` — tổng dòng 99,40 % · nhánh 97,59 %; `apps/worker/model_export` 100 % / 100 %.
  `case_gate: đạt` — `run_model_export` J01, J02, J03, J05, J06 đủ.
- Job `commits` không chạy với dispatch: reviewer chạy `.githooks/commit-msg` trên thông điệp c802c0c6 và 59fb3865 — cả
  hai mã thoát 0, trailer `Prompt: M1-01` đúng.
- Điều kiện dừng sớm: không `pragma`/`noqa`/`skip`/`xfail` mới (chỉ còn `# type: ignore[attr-defined]` có mã ở
  `test_smoke.py:85`, đã xét ở trên), không chạm tệp cấm.

| # | Trạng thái | Ghi chú |
|---|---|---|
| 1 (P2, khoá tầng `levelId`/`level`) | Đã sửa đúng gốc | `_geometry_record` đọc `item.get("level")`, khớp `info = {"name", "level": obj.get("levelId"), …}` ở `compile_plan.bpy:369` (đã đối chiếu trên 59fb3865). `fake_blender.py` giờ ghi `level` cho `open`/`degenerateObjects` đúng hình `.bpy`; `test_geometry_records__severity_by_kind` dùng `level`; `J01_blocked_mit` khẳng định `(severity, level) == ("critical", "L-1")` qua đường worker đầy đủ — lệch tên sẽ đỏ test. |
| 2 (P2, `prune_cache` trước `_settle`, không bọc) | Đã sửa đúng gốc | `_prune` chạy **sau** `_settle` và bắt `OSError` → `model_export_prune_failed` (chỉ tên lớp lỗi, không đường dẫn); lượt đã chốt không thể bị `on_failed` xoá vì dọn cache. Gốc ở `_dir_bytes` (CON-06 review M1-g) cũng sửa: `os.walk` bỏ qua thư mục biến mất (onerror mặc định), `os.stat` `FileNotFoundError` bị nuốt từng tệp, `.part` vẫn bỏ. Test `J01_prune_fails` (prune ném `FileNotFoundError` → `done`, đủ 4 object); `test_prune_cache__drops_other_versions_over_cap` vẫn phủ symlink gãy. |
| 3 (P3 CON-02, lượt muộn ghi đè object của lượt `done`) | Đã sửa (thu hẹp khe) | `_still_mine` đọc lại trạng thái **trước** `_upload`; không còn `running` → không ghi kho, không `finish`; `superseded|failed`/dòng mất → xoá tiền tố, `done` → giữ nguyên. `J05_done_elsewhere` nay khẳng định tiền tố chỉ còn `snapshot.json` (lượt muộn không ghi gì). Khe còn lại xem Nit mới #1. |
| 4 (P3 TEST-01, `_settle` thiếu ngả `failed`/dòng mất) | Đã sửa đúng | `J05` tham số hoá `superseded`/`failed` (`state.fail(..., MODEL_EXPORT_STALLED)`)/`deleted` (xoá dự án, CASCADE), khẳng định trạng thái dòng và tiền tố rỗng (cả `snapshot.json`). Ngả `finish` False của `_settle` (trạng thái đổi **giữa lúc** ghi kho) có `J05_during_upload`. Bốn ngả của `_still_mine` (`running`, `None`, `superseded|failed`, `done`) đều có test thật trên Postgres. |
| 5 (P3 OPS-02, docstring trần 270 s) | Đã sửa đúng | Docstring nêu căn cứ thật: đo NO-909 (17,7 s cho 1 596 hộp) và SLA người dùng chờ; đối chiếu `TASK_SOFT_TIME_LIMIT_S` 3300 (`packages/messaging/settings.py:53`, `deploy/compose/base.yml:19`) — đúng. |
| 6 (P3 R-07) | Giữ NO-911 | Không đổi. |
| 7–11 (Nit) | Không sửa | Như dự kiến; không chặn. |

Kiểm lỗi mới do delta:

- Thứ tự `_still_mine` → `_upload` → `_settle` → `_prune`: `return` sớm nằm trong `TemporaryDirectory` nên thư mục tạm
  vẫn được dọn; nhánh `return` bỏ qua `_prune` (lượt sau dọn) — vô hại. `_settle` gọi lại `_still_mine` khi `finish` trả
  `False`: vì `_FINISH` là `UPDATE … WHERE status = 'running'`, `False` nghĩa là đã rời `running`, nên ngả `True` ở đây chỉ
  xảy ra khi một lần nhận lại (`claim` nhận cả `running`) chen giữa — khi đó không xoá gì, đúng.
- Lượt rời `running` trước khi ghi kho trả về bình thường (không ném) → không đi `on_failed`, không ghi `fail` chồng lên
  `superseded`/`done` — đúng.
- `_dir_bytes`: `os.stat` theo symlink như `is_file()` cũ; không đổi ngữ nghĩa cho cache do worker tự ghi.
- Docstring tiếng Việt đủ cho mọi hàm mới (`_still_mine`, `_prune`, `_status_of`, `_changes` và ba hàm con,
  `upload_then_supersede`, `broken_prune`) — R-01.

Finding mới:

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | Nit | CON-02 | Khe CON-02 thu từ "thời gian chạy Blender" xuống "thời gian ghi kho", chưa đóng hẳn: `claim` nhận cả `running` (`state.py:33-36`), nên khi Celery giao lại cùng id cho worker thứ hai, cả hai cùng thấy `running` ở `_still_mine` và một lượt có thể ghi đè object ngay sau khi lượt kia `finish`. Tên `_still_mine` vì thế nói quá: `running` không chứng minh lượt là của worker này. Cần hai lượt chồng nhau cùng id **và** khớp đúng khe ghi kho; nội dung cùng nguồn (cùng ảnh chụp, cùng gói) — không mất dữ liệu người dùng. | `apps/worker/model_export/tasks.py:224-234`, `:293-295` | Không cần sửa ở lát này. Muốn đóng hẳn: mã lượt nhận (`attempt`/token) trong `claim` + `finish … WHERE attempt = :a`, hoặc ghi vào tiền tố theo lượt nhận rồi trỏ dòng tới đó. Có thể gộp vào ghi chú của NO-903. |
| 2 | Nit | LOG-02 | `os.walk` mặc định `onerror=None` nuốt cả `PermissionError` khi đọc thư mục, không chỉ thư mục biến mất → `_dir_bytes` đếm thiếu, cache có thể vượt trần mà không có log. Cache do chính worker ghi nên khó xảy ra. | `apps/worker/model_export/pack.py:140` | Truyền `onerror` bỏ qua riêng `FileNotFoundError`, còn lại ghi log/ném. |

Điểm sau delta:

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 5 | 1,25 |
| CON | 15% | 5 (Nit mới #1) | 0,75 |
| LOG | 15% | 5 (Nit #8, #9, Nit mới #2) | 0,75 |
| PERF | 10% | 5 (Nit #7) | 0,50 |
| RES | 10% | 5 | 0,50 |
| DB, API | 10% | 5 | 0,50 |
| TEST | 7% | 5 | 0,35 |
| OBS, OPS | 5% | 5 | 0,25 |
| MNT | 3% | 4 (P3 #6 = NO-911; Nit #10, #11) | 0,12 |

Tổng: 4,97 / 5

**Kết luận: giữ APPROVE, điểm 4,97/5.** Hai P2 và ba P3 (#3, #4, #5) đều đã sửa đúng gốc, có test khẳng định; delta không
gây P0–P3 mới (hai Nit mới không chặn); CI 20/20 xanh trên đúng 59fb3865, `apps/worker/model_export` phủ 100 % / 100 %.
Còn mở: P3 #6 (NO-911, đã chấp nhận), Nit #7–#11 và Nit mới #1–#2. Điều kiện merge còn lại: PR #201 vào `main` trước, đổi
base PR #202 sang `main` và để CI của PR (gồm job `commits`) xanh trên SHA đầu nhánh.

Phiên rà lại này không sửa mã, không merge, không đổi PR.
