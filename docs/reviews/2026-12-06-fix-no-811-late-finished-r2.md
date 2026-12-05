## Rà lại delta 7f091655 (2026-12-06)

Phạm vi: chỉ `git diff 43eb2a77 origin/fix/no-811-late-finished` (PR #187, một commit 7f091655), đối chiếu finding ở trên.
Delta thật (bỏ `docs/reviews/*`): 4 tệp — `apps/worker/training_bridge/jobs.py` (+40/−16), `tasks.py` (+4/−2),
`tests/test_jobs.py` (+95/−17), `changes/FIX-NO811.md` (+20/−1). Đọc thêm trên đầu nhánh: `run_finish_training_job`,
`_lock_job`, `_sweep_verdict_revisable` (`tasks.py:93-100, 342-391`) và mọi chỗ dùng `artifacts_purged_at` (`git grep`: chỉ
`jobs.py`, `tasks.py`; API bỏ cột này khỏi `TrainingJobOut`). Reviewer độc lập, không sửa mã, không merge, không comment PR.

- Commit `7f091655`: dòng đầu `fix(training_bridge): claim artifact purge under row lock first` (63 ký tự) đúng mẫu;
  `%(trailers:key=Prompt)` = `FIX-NO811`. Không chạm file cấm; diff không thêm `pragma`, `noqa`, `type: ignore`, `skip`/`xfail`.
  Sở hữu: chỉ `apps/worker/training_bridge` + `changes/*` (R-27).
- Cổng (CI, không chạy trên máy — R-33b; reviewer không chạy test nào cho PR này):
  https://github.com/mungvu999-ctrl/AppBack/actions/runs/47549901007 (`pull_request`, headSha 7f091655177b = đầu nhánh,
  `conclusion: success`); `commits` run 47549900964 cùng SHA đạt. `gh pr checks 187`: **24/24 đạt** (lúc bắt đầu rà còn
  `contract` pending; đã chờ tới khi lượt `completed`).
- Độ phủ (job `coverage` cùng lượt, `coverage_gate: đạt`): tổng dòng 99,38 % · nhánh 97,54 %; `apps/worker/training_bridge`
  99,53 % / 100,00 %. `case_gate`: 114 thao tác, 52 task/lịch, 0 cảnh báo, đạt.

| # | Trạng thái | Ghi chú |
|---|---|---|
| 1 (P2, đua finish/purge xoá trọng số của bản vừa `succeeded`) | Đã sửa đúng | `_purge_one` (`jobs.py:262-302`) giữ chỗ bằng `UPDATE … SET artifacts_purged_at = mark WHERE id AND status IN ('failed','cancelled') AND ended_at < cutoff AND artifacts_purged_at IS NULL`, commit, rowcount 0 → `False`, **rồi** mới `delete_prefix` ngoài giao dịch (K36 giữ). Lập luận tuần tự hoá với `run_finish_training_job` (`tasks.py:374-391`, job đọc qua `_lock_job` … `FOR UPDATE`, `_sweep_verdict_revisable` kiểm `artifacts_purged_at IS NULL` ở `:357`) đúng trong cả hai thứ tự: (a) **purge commit trước** — `FOR UPDATE` của finish chờ/đọc bản dòng đã commit, thấy mốc dọn → không sửa được, rơi về nhánh J06 `job_finished` (bỏ); (b) **finish giữ khoá trước** — `UPDATE` của purge chờ khoá hàng; finish commit `succeeded` thì Postgres (READ COMMITTED, EvalPlanQual) đánh giá lại `WHERE` trên bản mới, `status` không còn trong `_PURGEABLE` → rowcount 0, không xoá; finish rollback → purge giữ chỗ trên bản cũ, đúng. Mỗi lượt giữ chỗ là một giao dịch một dòng → không deadlock với thứ tự khoá BE-00 §9. Hệ quả: tính đúng của đường thường không còn phụ thuộc đồng hồ hai worker hay độ dài giao dịch finish (gốc của finding cũ). Bất biến "`succeeded` không bao giờ bị đụng" nay do SQL giữ, không chỉ do docstring; job bị đổi khỏi `failed|cancelled` vì lý do khác cũng không bị xoá. `stat` trọng số chạy trước khoá (`tasks.py:374`) không làm hỏng (a): `info` có thể cũ nhưng nhánh sửa đã bị chặn bởi mốc dọn. Ngoại lệ còn lại chỉ ở đường kho lỗi — xem mới #2. |
| 2 (P3, ràng buộc `sum(FINISHED_BACKOFF_S) < training_purge_after_s`) | Đã sửa đúng | `test_finished_backoff_fits_in_purge_window` (`test_jobs.py:642-645`) đọc `get_training_settings()` thật; cận dưới cho biến môi trường vẫn là việc của chủ `admin_ml_jobs` như đề xuất cũ (không bắt buộc). |
| 3 (P3, thiếu dẫn quyết định chủ dự án đổi máy trạng thái) | Còn mở (đã minh bạch) | `changes/FIX-NO811.md:38-40` ghi thẳng: hướng sửa do phiên điều phối giao, **không có** câu duyệt riêng của chủ dự án; kèm lập luận J06 vẫn giữ. Ghi đúng sự thật là đủ phần "dẫn"; còn việc có cần chủ duyệt trước merge hay không là quyết định của phiên gọi/chủ dự án — reviewer giữ P3, không chặn. |
| 4 (Nit, log `training_heartbeat_lost_revised` trước kết quả/commit) | Không sửa | `tasks.py:381` giữ nguyên, changes không nhắc. Nit, không chặn. |

Kiểm các test mới (`apps/worker/training_bridge/tests/test_jobs.py`):

- `…__rival_commits_between_select_and_claim[rival_beat_mark | late_finished_succeeded]` (`:561-590`): bọc `_claims_present`
  **thật** để commit thay đổi của "bên kia" giữa `SELECT` ứng viên và lượt giữ chỗ — xen kẽ tất định, không đoán thời gian.
  Khẳng định trọng số còn, không đếm, mốc của bên kia giữ / `NULL` khi `succeeded`. Trên mã cũ (xoá trước, `UPDATE` không lọc
  `status`) cả hai tham số đều đỏ (`stat` trả `None`; ca `succeeded` còn bị ghi `artifacts_purged_at`) → chứng minh thật.
- `…__waits_for_a_late_finished_holding_the_row` (`:593-613`): đồng thời thật trên Postgres — giao dịch giữ `FOR UPDATE`, chạy
  lịch dọn ở task khác, `asyncio.sleep(0.2)`, `assert not purge.done()`, ghi `succeeded`, commit. **Không chập chờn theo hướng
  đỏ giả**: khi khoá còn giữ, purge không thể xong (lượt `UPDATE` khớp dòng nên phải chờ) bất kể máy nhanh chậm; nếu purge chưa
  kịp `SELECT` trước commit thì nó thấy `succeeded` và vẫn trả 0. Điểm yếu ngược lại: trên runner rất chậm, nhánh "chờ khoá rồi
  đánh giá lại" có thể không được đi qua và test xanh suông (kể cả với mã cũ) — xem mới #3.
- `…__storage_error_releases_the_claim` (`:616-639`): kho ném `OSError` → lỗi nổi lên, mốc về `NULL`, lượt sau dọn được (1,
  `stat` `None`). Phủ nhánh `except` và rowcount ≠ 0.
- K23: Postgres, Redis (`messaging_env`) và `LocalDiskStorage` thật; chỉ hai chỗ thay — hook xen kẽ quanh `_claims_present`
  (vẫn gọi hàm thật) và tiêm lỗi vào `delete_prefix` — đều ở tầng trên SQL/khoá, đúng luật lai. Không fake nào khẳng định SQL,
  khoá hay after-commit. Fixture dùng `fake_clock`, `tmp`/kho riêng theo test → chạy song song được.

Finding mới:

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | R-34 / OPS | Đổi thứ tự "xoá rồi đánh dấu" thành "đánh dấu rồi xoá" sinh một đường **rò kho vĩnh viễn**: tiến trình chết giữa commit giữ chỗ (`jobs.py:279-289`) và `delete_prefix` (`:293`), hoặc lượt nhả chỗ tự lỗi (`:295-300`, vd DB rớt cùng lúc kho lỗi — khi đó ngoại lệ DB thay ngoại lệ kho), để lại `artifacts_purged_at` có giá trị mà tiền tố còn nguyên; lịch dọn chọn `artifacts_purged_at IS NULL` nên không bao giờ thử lại, không có đối soát. Tác giả nêu và "chấp nhận" (lý do đứng được: rò trọng số của job hỏng, không bao giờ xoá nhầm), nhưng chỉ bằng văn xuôi ở mục sửa theo review; mục "Nợ và việc chưa làm" chỉ có NO-811. | `apps/worker/training_bridge/jobs.py:278-301`; `changes/FIX-NO811.md:35-36, 50-52` | Thêm một dòng nợ (mã kế tiếp theo R-34): "rò tiền tố khi tiến trình chết giữa giữ chỗ và xoá. Nguyên nhân gốc: đánh dấu trước xoá để tuần tự hoá với `finished` muộn. Chủ: `apps/worker/training_bridge`. Mức P3. Chấp nhận — <lý do>; đường đóng: lịch đối soát tiền tố `models/<trained>/` của job `artifacts_purged_at IS NOT NULL`." |
| 2 | Nit | CON-01 / R-02 | Docstring khẳng định "không bao giờ xoá nhầm", nhưng đường nhả chỗ trả job về đúng trạng thái "ứng viên chưa dọn" **sau khi** `delete_prefix` có thể đã xoá một phần (kể cả tệp trọng số) rồi mới lỗi. Từ đó chỉ còn lớp bảo vệ theo đồng hồ của `_sweep_verdict_revisable` (`tasks.py:357`): một `finished(succeeded)` tới muộn mà đồng hồ worker chậm hơn worker dọn sẽ sửa được job, và vì `stat` chạy trước khoá (`tasks.py:374`) `info` có thể là ảnh chụp trước lúc xoá → bản `succeeded` trỏ tới trọng số đã mất. Cần đồng thời: kho lỗi giữa chừng + lệch đồng hồ/thông điệp trễ quá hạn dọn — rất hẹp, nên chỉ Nit. | `jobs.py:274-276, 294-301`; `tasks.py:348-357, 374` | Sửa câu docstring cho đúng ("đường kho lỗi trả về lớp bảo vệ theo thời gian của `_sweep_verdict_revisable`"); nếu muốn đóng hẳn: khi nhả chỗ, giữ mốc và đặt cờ "dọn lại" riêng (hoặc chỉ nhả khi lỗi xảy ra trước lần xoá đầu tiên), để `finished` vẫn thấy job là đã dọn. |
| 3 | Nit | TEST-05 | Test đồng thời dựa `asyncio.sleep(0.2)` để purge tới lượt `UPDATE` chờ khoá. Không đỏ giả, nhưng không khẳng định purge **thật sự** đang chờ khoá; trên runner chậm test có thể xanh mà không đi qua nhánh đánh giá lại (khi đó cũng xanh với mã cũ). | `apps/worker/training_bridge/tests/test_jobs.py:604-608` | Thay ngủ cố định bằng vòng chờ có trần (vd ≤ 5 s, bước 20 ms) trên `pg_stat_activity` tới khi có backend `wait_event_type = 'Lock'` cho câu `UPDATE training_jobs`, rồi mới `assert not purge.done()` và commit — vừa nhanh hơn ở máy nhanh vừa chứng minh được nhánh chờ khoá. |
| 4 | Nit | MNT-04 | Mục "Đã làm" vẫn giữ câu cũ "lịch dọn chỉ chọn job quá hạn đó nên không thể đang xoá trọng số" — đúng là lập luận mà finding P2 cũ bác và mục sửa ngay bên dưới thay thế; người đọc sau dễ hiểu sai cơ chế. | `changes/FIX-NO811.md:16-17` | Thay bằng "lịch dọn giữ chỗ dưới khoá hàng trước khi xoá (xem mục sửa theo review)". |

Delta không gây lỗi mới ở đường thường: `_purge_one` 30 dòng thân, độ phức tạp ≈ 3 (R-08); `_PURGEABLE` gộp hằng trạng thái dùng
hai nơi (R-07); docstring tiếng Việt cho mọi hàm/helper test mới (R-01); `cutoff` tính một lần mỗi lượt và dùng lại cho cả
`SELECT` lẫn giữ chỗ (nhất quán biên `<`); lượt `UPDATE` có thể chờ một giao dịch `finished` đang giữ khoá — chỉ làm chậm lịch
dọn mỗi giờ, không chặn vòng sự kiện. Vẫn như cũ: một job kho lỗi làm hỏng cả lượt (ném lại) — hành vi trước delta, không mới.

Điểm sau delta: SEC 5 · CON 5 (P2 #1 đóng; Nit mới #2) · LOG 4 (P3 #3 còn) · PERF 5 · RES 5 · DB/API 5 · TEST 5 (Nit mới #3) ·
OBS/OPS 4 (P3 #2 đóng; P3 mới #1; Nit #4 cũ) · MNT 5 (Nit mới #4) → 1,25 + 0,75 + 0,60 + 0,50 + 0,50 + 0,50 + 0,35 + 0,20 +
0,15 = **4,80 / 5**.

**Kết luận: giữ APPROVE** — P2 #1 đã sửa đúng gốc (tuần tự hoá bằng khoá hàng, không còn so đồng hồ ở đường thường), có test
xen kẽ tất định chứng minh được trên mã cũ và một test đồng thời thật; CI 24/24 xanh trên đúng đầu nhánh 7f091655 (độ phủ
`training_bridge` 99,53 % / 100 %). Không P0/P1/P2. Nên bổ sung trước merge theo R-34/R-38: dòng nợ cho rò kho đã "chấp nhận"
(P3 mới #1); P3 #3 cũ (duyệt của chủ dự án) do phiên gọi quyết. Ba Nit không chặn. Có commit mới sau 7f091655 → CI phải xanh
lại và rà lại delta. Phiên này không sửa mã, không merge.
