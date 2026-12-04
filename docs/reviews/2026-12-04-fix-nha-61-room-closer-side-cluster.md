# Review merge fix/nha-61-room-closer-side-cluster → main

- Ngày: 2026-12-04 · Reviewer: phiên /merge-review (độc lập, không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#183 ·
  Commit đầu nhánh: 4779a01e96cb (base `main` 6804eab3, nhánh không lệch `main`)
- Phạm vi kiểm: fast + CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47372223023 (headSha 4779a01e,
  kết luận `success`; 25/25 check của `gh pr checks 183` đạt, kể cả CodeQL, bench-replay, perf, contract, commits)
- Cổng tại chỗ: `bash tools/verify/run.sh verify --fast` mã thoát 0 (chạy tại chỗ: ruff format, ruff check, mypy --strict, lint-imports, pytest 37 tệp bị ảnh hưởng 1106 passed; coverage_gate `apps/worker/pipeline_build` dòng 98,60 % · nhánh 94,93 % — đạt)
- Độ phủ (job `coverage` của lượt CI trên, cùng SHA): tổng dòng 99,37 % · nhánh 97,53 % — gói bị chạm
  `apps/worker/pipeline_build` dòng 98,60 % · nhánh 94,93 %
- Kiểm đột biến (bản chép `/tmp/w` qua `run.sh shell`, worktree không đổi): bỏ lọc cụm phụ ở `_gap_closers` → `test_gap_closers__side_cluster_frame_not_closed_to_envelope` hỏng; bỏ vùng (cụm chính trên cả tờ) → `test_gap_closers__main_cluster_is_per_plan_region` hỏng; bỏ luật cụm phụ ở C5 → ca `side-perpendicular` hỏng; bỏ `_hosted_both_ends` → ca `side-collinear` hỏng; tính cả tường mang ô mở là cụm phụ → `test_close_envelope_gaps__closer_skips_part_under_bridged_wall[two-shoulders]` hỏng. Mọi nhánh mới đều có test bắt được.
- Bảng chấm: `docs/RULE.md` đã bị xoá khỏi `main` ở `5e08d45f`; dùng bản ngay trước đó (`5e08d45f^:docs/RULE.md`) cho
  §3 (ID hạng mục) và §5 (trọng số, ma trận).

## Phạm vi

4 commit, 7 tệp, +174/−16 (logic ~70 dòng: `clusters.side_walls`, lọc đầu tự do trong `rooms._gap_closers`, luật cụm
phụ trong `geometry.close_envelope_gaps` + `_hosted_both_ends`, `_touches_any`; `TOUCH_SLACK_MM` chuyển sang
`constants`). Không chạm tệp cấm (`docs/charter/*`, `openapi.json`, `uv.lock`, `APPFRONT_SHA`, `tools/verify/*`), không
`pragma`/`noqa` trần/`type: ignore`/`skip`/`xfail` mới, không hạ ngưỡng. Mọi commit đúng mẫu và có trailer
`Prompt: NHA-61`; có `changes/NHA-61.md`. Tệp thuộc `apps/worker/pipeline_build` — đúng chỗ các prompt NHA sửa.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | LOG-02 | Luật cụm phụ chỉ lọc **đầu nguồn** của đoạn khép (`free = … & ~side[owner]`); đích vẫn tra trên mọi tim (`STRtree(centrelines).query(tips[free], …)`), nên đầu tự do của vách cụm chính hướng vào khung gạch chéo (≤ `ROOM_GAP_EVIDENCE_MM`) vẫn sinh đoạn khép vào khung → phòng có thể bị cắt giả (C5 không dựng tường vì chạm cụm phụ, nhưng phòng đã chia). Đọc từ mã, chưa có ca thật đo. | `apps/worker/pipeline_build/rooms.py:233-237` | Đo trên bộ phát lại 78 trang việc bỏ thêm `target` thuộc cụm phụ (`side[target]`); không lợi thì ghi một dòng vào NO-881. |
| 2 | P3 | MNT-04 | Số đo cũ sau commit sửa NO-882: docstring C5 ghi "mất 3/35 đoạn trên tường thật" (sau `4779a01e` là 1/35); `changes/NHA-61.md` ghi "đoạn trên tường thật 54 → 45 (… C5 36 → 32)" trong khi cùng đoạn và mô tả PR chốt 47 (C5 34); thân commit `4779a01e` ghi "77 CAD pages" (nơi khác 78). | `apps/worker/pipeline_build/geometry.py:1552`; `changes/NHA-61.md:19-20` | Chỉnh về số cuối (54 → 47, C5 36 → 34, mất 1/35 so với chỉ R1) ở lát sau; thân squash lấy từ mô tả PR (đã đúng). |
| 3 | Nit | R-34 | Dòng nợ NO-880, NO-881 không ghi trạng thái/mức/chủ như các tệp `changes/` khác ("mở, nhỏ, chủ …"). Đánh giá của reviewer: NO-881 ≈ P2 (đánh đổi đã đo, lợi ròng), NO-880 ≈ P3 — không chặn (R-35/R-38 chỉ chặn P0/P1). | `changes/NHA-61.md:31-34` | Thêm "(mở, P2, chủ `apps/worker/pipeline_build`)" / "(mở, P3, chủ `apps/ml` huấn luyện)". |
| 4 | Nit | TEST-02 | Ca `built=True` chỉ khẳng định `result.walls != tuple(walls)`: không phân biệt tường mới với kéo dài tường chủ (`_extend_host`, khe 1 m < `_ENVELOPE_DOOR_MIN_MM`). Ca `False` thì chặt. | `apps/worker/pipeline_build/tests/test_envelope_closers.py:377` | Khẳng định khe (5000→6000, y = 1000) được phủ bởi một tim tường trong kết quả. |
| 5 | Nit | MNT-03 | `side_walls` tìm lại cụm dài nhất của từng vùng, trong khi `region_labels` đã lấy đúng cụm đó làm hạt (dài nhất, hoà lấy chỉ số nhỏ) — vòng `main` thừa nhưng vô hại. `_touches_any` tạo `shapely.Point` trong vòng trong và quét tuyến tính mọi tường cụm phụ cho mỗi khe — cùng bậc O(khe × tường) với `_bridge_hosts`/`_clash` sẵn có trong vòng, không đổi bậc. | `apps/worker/pipeline_build/clusters.py:142-148`; `geometry.py:1623-1626` | Tuỳ ý: dựng điểm một lần ngoài vòng; giữ vòng `main` nếu muốn không phụ thuộc thứ tự hạt của `region_labels`. |

Đã soát, không có finding: SEC (không I/O, không đầu vào người dùng mới), CON (hàm thuần, không trạng thái dùng chung),
RES, DB/API (không migration, không đổi hợp đồng FE — `openapi.json` không đổi, job `contract` đạt), OBS. Ca biên:
`side_walls` rỗng có chặn trước `max(widths)`; `_gap_closers` < 2 tường trả sớm; hoà độ dài xác định theo chỉ số;
`side_reach` lấy trước vòng, tường C5 mới không bao giờ là cụm phụ; tường mang ô mở loại khỏi `side_reach` nhưng vẫn
tham gia gom cụm (đúng ý docstring). Đánh đổi (đoạn trên tường thật 54 → 47 để bỏ 43 đoạn ma, DW-524 hồi quy) được đo,
ghi trong mô tả PR và NO-881 — không phải vá triệu chứng (R-19): gốc là model tường (NO-880), PR chặn đường lan của nó.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 4 | 0,60 |
| PERF | 10 % | 5 | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 5 | 0,35 |
| OBS, OPS | 5 % | 5 | 0,25 |
| MNT | 3 % | 4 | 0,12 |

Tổng: 4,82 / 5

## PHÁN QUYẾT: APPROVE

Không P0/P1, điểm 4,82 ≥ 4,0. CI 25/25 xanh trên đúng SHA đầu nhánh, cổng nhanh tại chỗ mã thoát 0, độ phủ gói bị chạm 98,60 % / 94,93 %, test mới giết được cả năm đột biến của luật mới. Thay đổi đúng phạm vi, có docstring, không trùng lặp (`TOUCH_SLACK_MM` gom về `constants`, `side_walls` dùng chung cho `rooms` và C5), đánh đổi được đo và ghi nợ. Finding 1–2 (P3) và Nit 3–5 không chặn merge; nên dọn ở lát sau của NHA-61/NO-881 (số đo cũ trong docstring và `changes/NHA-61.md`, trạng thái/mức cho NO-880/881, cân nhắc lọc đích cụm phụ). Merge: squash (một prompt, R-36), thân commit lấy từ mô tả PR.
