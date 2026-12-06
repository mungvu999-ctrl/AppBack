# Review merge feat/assemble-on-last-run → main

- Ngày: 2026-12-05 · Reviewer: phiên /merge-review (độc lập, không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#182 ·
  Commit đầu nhánh: 3b5168ff (merge `origin/main` 7eeeb237 vào commit tác giả 4480580f; gộp sạch, không xung đột)
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47533558322 (headSha 3b5168ff).
  `gh pr checks 182`: 24/25 đạt (lint, typecheck, unit/integration/ml shards, coverage, contract, perf, build, CodeQL,
  bench-replay); **hỏng 1: `commits`** — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47533558279 —
  `tên nhánh không hợp lệ: feat/assemble-on-last-run`.
- Cổng tại chỗ: **chưa chạy** — chủ dự án yêu cầu (2026-12-05) không chạy cổng trên máy (tốn RAM), chỉ dùng CI của PR.
  Hai lượt thử `verify --fast` đều không cho kết quả: lượt 1 bị ngắt khi app khởi động lại, lượt 2 thoát 1 vì Docker
  Desktop không chạy (lỗi hạ tầng, chưa chạy test nào), lượt 3 dừng tay theo yêu cầu trên. Bằng chứng cổng = lượt CI ở dòng
  trên (lint, typecheck, unit/integration/ml, coverage đều đạt trên đúng SHA đầu nhánh).
- Độ phủ (job `coverage` cùng SHA): tổng dòng 99,38 % · nhánh 97,54 % — gói bị chạm `apps/worker/pipeline_quality`
  99,81 % / 99,09 % · `packages/messaging` 100 % / 100 %. `coverage_gate: đạt`.
- Bảng chấm: `docs/RULE.md` đã bị xoá khỏi `main` ở `5e08d45f`; dùng `5e08d45f^:docs/RULE.md` cho §3 và §5.
- Test "chập chờn" PR nêu (`spatial_write/test_large`, `users/test_concurrency`, `auth_recovery/test_e2e`): đều đạt trong
  các job integration của CI trên SHA này; diff không chạm ba module đó. Hỏng tại chỗ của tác giả là do tải máy khi chạy cả
  bộ (khớp quan sát ở review #184), không do diff.

## Phạm vi

2 commit (1 commit tác giả + 1 merge `main`), 5 tệp, +109/−0 (logic ~27 dòng: `_kick_assembly` 12, gọi 1, `send_periodic_now`
12, import 2; còn lại test và `changes/ASSEMBLE-KICK.md`). Cây sạch. Dòng đầu commit đúng Conventional Commits, có trailer
`Prompt: ASSEMBLE-KICK`; tên nhánh không mang mã prompt nên job `commits` không đòi trailer khớp. Không `pragma`, `noqa`
trần, `type: ignore`, `skip`/`xfail` mới; `noqa: BLE001` có lý do. Không chạm `docs/charter/*`, `openapi.json`, `uv.lock`,
`APPFRONT_SHA`. Không migration, không đổi API.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P1 | R-33b / BE-00 §13.2 | **Job CI `commits` đỏ:** tên nhánh `feat/assemble-on-last-run` không khớp `_BRANCH_RE` (`^(feature\|fix\|chore\|docs\|refactor\|test)/…`). Lỗi có từ lượt CI đầu (run 47128345530) và còn trên SHA hiện tại. Không liên quan đến mã. | `tools/ci/commits.py:23`, nhánh PR | Đổi tên nhánh thành `feature/assemble-on-last-run` (GitHub "Rename branch" giữ PR #182), rồi chạy lại job `commits`. Chủ dự án tự làm. |
| 2 | P3 | PERF-xx | Mỗi lượt `completed` gửi một lượt quét **toàn bộ** (`_due` trên mọi bộ đã xác nhận + `stack_sets` + mái tầng thấp). Khi nhiều tầng xong dồn dập, số lượt quét tăng theo số lượt chạy thay vì 1/phút. Chi phí đo được nhỏ (quét rỗng ~0,03 s so với lượt chạy trung vị 12 s), nhưng tăng theo số bộ khi nhiều bộ (docstring `assembly.py` đã ghi `shortcut`). | `apps/worker/pipeline_quality/service.py:283` | Khi đi tiếp NO-527: gộp các lượt gửi gần nhau (khoá Redis `SET NX EX` vài giây, hoặc `countdown`), hay quét chỉ bộ có tầng vừa đổi. |
| 3 | P3 | LOG-xx | Chỉ gửi sớm khi lượt `completed`; lượt `failed` (cũng là trạng thái cuối mà `_due` nhận) và lúc xác nhận bộ sau khi mọi tầng đã xong vẫn đợi beat tới 60 s. Đúng phạm vi PR (một phần nhỏ của NO-527), nhưng `changes/ASSEMBLE-KICK.md` không nói. | `apps/worker/pipeline_quality/service.py:281-283` | Ghi một câu vào `changes/ASSEMBLE-KICK.md` hay dòng NO-527 rằng hai đường này còn đợi beat. |
| 4 | Nit | R-07 | `send_periodic_now` lặp khối `try … except BROKER_CONNECTION_ERRORS → DEPENDENCY_UNAVAILABLE` của `send_task` (4 dòng). | `packages/messaging/celery_app.py:233-237` | Tách hàm riêng `_send(name, args, countdown)` dùng chung nếu có thêm biến thể thứ ba. |

Đã soát, không có finding:
- **CON:** lượt gửi nằm sau `session_scope` commit và `after_commit_idle`, nên lượt quét thấy lượt chạy đã ở trạng thái
  cuối (K17). Hai lượt quét chồng nhau (lượt gửi sớm + beat, hay hai tầng xong cùng lúc) có thể chọn cùng một tầng;
  `_assemble_floor` đọc lại mọi thứ dưới khoá (bộ → tầng → tài liệu `FOR UPDATE`), và `write_roofs` không ghi khi danh
  sách mái không đổi (J06), nên lượt sau không đổi `revision`, kết quả không khác.
- **RES:** lỗi broker → `AppError DEPENDENCY_UNAVAILABLE` → bị `_kick_assembly` bắt và log `assemble_kick_failed` kèm
  `run_id`; lượt pipeline vẫn `completed`, beat còn làm lưới an toàn. Producer có `socket_timeout`/`socket_connect_timeout`
  (`celery_app.py:185-188`), nên lời gọi đồng bộ trong hàm async bị chặn có giới hạn — cùng khuôn với các chỗ gọi
  `send_task` khác trong worker.
- **Gửi đúng việc:** `@periodic` dựng `body()` không đối số; `send_periodic_now` gửi không `args`, hàng suy từ tiền tố
  (`default.`), test broker thật khẳng định một thông điệp `task=default.drawing_set.assemble`, `eta=None` trên hàng `default`.
- **TEST:** đường chính dịch vụ thật (`run_quality` trên DB thật, chỉ thay điểm gửi broker): `completed` gửi đúng một lần,
  giao lặp `skipped` không gửi; broker từ chối → chỉ log; `send_periodic_now` với Redis thật và broker không nối được
  (C13). Fake đúng tầng (K23).
- **Ranh giới import:** worker nhập `apps.api.drawing_sets.assembly` chỉ lấy hằng tên task; `lint-imports` đạt trong
  job `lint`.
- **SEC, DB/API, OBS:** không bề mặt mới; log có cấu trúc, không lộ bí mật.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 4 (P3 #3) | 0,60 |
| PERF | 10 % | 4 (P3 #2) | 0,40 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 5 | 0,35 |
| OBS, OPS | 5 % | 1 (P1 #1, cổng CI đỏ) | 0,05 |
| MNT | 3 % | 5 | 0,15 |

Tổng: 4,55 / 5

## PHÁN QUYẾT: REQUEST CHANGES

Mã đạt: không P0/P1 trong mã, CI đạt mọi job xây/kiểm/độ phủ trên SHA 3b5168ff, điểm 4,55. **Điểm chặn duy nhất là
tên nhánh** (finding #1, job `commits` đỏ). Để được `APPROVE`: đổi tên nhánh thành `feature/assemble-on-last-run`
(PR #182 đi theo), job `commits` chạy lại và đạt trên SHA đầu nhánh, mọi job khác vẫn xanh. Không cần sửa mã; P3 #2, #3
có thể để cho phần còn lại của NO-527.
