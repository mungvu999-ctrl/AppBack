# Review merge chore/no-888-fe-removal-schema → main

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập · Commit đầu nhánh: `9736e5f40a6c` · PR #203
- Phạm vi kiểm: CI (không fast) — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47622161243 (workflow CI,
  `pull_request`, `headSha` = `9736e5f40a6c…`, kết luận `success`); cùng SHA: `commits` run 47622161241, CodeQL run
  47622161263. `gh pr checks 203`: **mọi job pass** — analyze (actions/python), CodeQL, build, changes, commits, contract,
  coverage, integration + 5 shard, lint, ml + 3 shard, perf, typecheck, unit + 2 shard. Lượt 47621741413 trên `549f2f42`
  bị huỷ do push mới, không tính. `verify --fast` **không chạy** trên máy theo lệnh chủ dự án (2026-12-05); không tính là
  thiếu bằng chứng vì CI đầy đủ xanh trên đúng SHA.
- Cổng: job `contract` (145997319553) — "Bước 7 — AppFront @ ea5663951efa3ee8fd1c1abf045d295cc024c4dd": Smoke đạt (30
  module schema, 115 mục), Bản đồ đủ 115/115, đã mount 118/115, H1 2600 mẫu đạt, H1 ngữ cảnh 69 mẫu, H3/H4/H5 đạt;
  `tools.ci.h2`: 118 thao tác, 2663 ví dụ, 0/118 hỏng — đạt. Không có lệch bản đồ do nâng SHA.
- Độ phủ (job `coverage` 145997319532, cùng SHA): tổng dòng 99,39% · nhánh 97,58% | gói bị chạm: `tools` 99,08% / 96,56%;
  `coverage_gate: đạt`; `case_gate`: 115 thao tác, 0 cảnh báo, đạt.

## Phạm vi và điều kiện dừng sớm

- `git status --porcelain` chỉ có tệp phán quyết này (chưa tracked); `HEAD` = `origin/chore/no-888-fe-removal-schema` =
  `9736e5f4`; base `origin/main` = `78515b19` (#185). Hai commit: `549f2f42 chore(contract): decode removal preview with
  the FE schema` và `9736e5f4 docs(contract): note the AppFront range behind the SHA bump` — dòng đầu đúng mẫu, cả hai có
  trailer `Prompt: NO-888`; job `commits` pass. `git diff 549f2f42..9736e5f4`: chỉ `changes/NO-888.md` +3 dòng (sửa Nit #1).
- `git diff origin/main...HEAD`: 6 tệp, +20/−20 — `changes/NO-885.md`, `changes/NO-888.md` (mới),
  `tools/contract/APPFRONT_SHA`, `tools/contract/runner_client.py`, `tools/contract/schema-map.ts`,
  `tools/contract/strict/drawingRemoval.ts` (xoá). Không MNT-05.
- `changes/NO-888.md` có. Không `pragma`, `noqa`, `type: ignore`, skip/xfail, không hạ ngưỡng; không chạm `uv.lock`,
  `pyproject.toml`, `openapi.json`, `docs/charter/*`, `tools/verify/*`.
- **Tệp "chỉ người điều phối"** `tools/contract/APPFRONT_SHA`, `tools/contract/schema-map.ts` (và `runner_client.py`,
  `strict/`): phiên điều phối ủy quyền cho phiên tác giả ở lát này. Đánh giá nội dung thay vì REJECT máy móc — nội dung
  đúng (xem dưới). Không REJECT.

## Đối chiếu việc của PR

| # | Yêu cầu | Kết quả | Bằng chứng |
|---|---|---|---|
| 1 | `drawings_read_removal` giải bằng schema FE, đúng tên export | Đạt | `schema-map.ts:147` `object('@/api/schemas/drawingRemoval', 'DrawingRemovalPreviewSchema')`; tệp FE @ `ea566395` (`gh api …/contents/src/api/schemas/drawingRemoval.ts?ref=ea566395…`) export đúng `DrawingRemovalPreviewSchema` |
| 2 | Schema FE đủ chặt so với thân BE | Đạt | FE: `z.object({ manualEditCount: z.number().int().nonnegative() }).strict()` — tương đương bản strict cũ (`int().min(0)`, `.strict()`). BE: `DrawingRemovalOut.manual_edit_count: int = Field(ge=0)` (`apps/api/drawings/schemas.py:186-192`, `WireModel` → khoá `manualEditCount`). Thêm: `ManualEditsUnconfirmedBodySchema` FE `{code, requestId, count}` `.strict()` khớp thân lỗi BE (`apps/api/core/errors.py:86` + `remove.py:132` `count=`) |
| 3 | Xoá bản strict và mục `RUNNER_FILES` | Đạt | `runner_client.py:33-38` còn `strict/refresh.ts`, `strict/houseProposal.ts`; `ls tools/contract/strict` chỉ còn hai tệp đó; `git grep -i "drawingRemoval\|DrawingRemovalStrict"` không còn tham chiếu mã (chỉ còn văn bản lịch sử trong `changes/`, `docs/reviews/`, `changes/M1M2-PLAN.md`) |
| 4 | `APPFRONT_SHA` → `ea5663951efa…` | Đạt | `ea566395` là merge commit của AppFront #161 (`MERGED` vào `master` 2026-12-06T07:11Z) và đúng đầu `master` lúc review; checks PR #161 đều pass (build, lint, typecheck, unit-shard 1–4, test-pascal) |
| 5 | Nâng SHA có kéo theo thay đổi FE làm bản đồ lệch? | Đạt — không lệch (job `contract`: Bản đồ 115/115, H1 2600 mẫu, h2 0/118 hỏng) | So cây `src/` hai SHA (git trees API, không truncated): trong `src/api/schemas/` đổi `drawingRemoval.ts` (mới), `index.ts`, `spatial.ts` (chỉ chú thích "đồ đạc"→"đồ nội thất"), `projectSettings.ts` (thêm `'office'` vào `PROJECT_BUILDING_TYPES`). `'office'` vốn đã có ở BE (`apps/api/project_settings/schemas.py:17`, BUG-58, `openapi.json:6799`) → nâng SHA còn **gỡ** một độ lệch enum tiềm ẩn. Ghim cũ `190bf3e0` là commit nhánh trước squash của AppFront #147 (compare `diverged`, ahead 17/behind 1); ghim mới nằm trên `master` — tốt hơn |
| 6 | Sổ nợ | Đạt | `changes/NO-885.md:21-22` NO-888 → "**đã sửa 2026-12-06**" dẫn AppFront #161 + `changes/NO-888.md`; `changes/NO-888.md` "Không có nợ mới". NO-889, NO-891 (P3, mở) không đổi, không thuộc lát này |
| 7 | Mẫu commit + trailer | Đạt | Dòng đầu Conventional Commits ≤ 72, `Prompt: NO-888`; job `commits` pass |

## Review theo miền

- **SEC/CON/PERF/RES/LOG**: không đổi mã chạy; không áp dụng.
- **DB/API**: không đổi `openapi.json`, không đổi thân BE; hợp đồng FE ↔ BE cho `drawings_read_removal` và 409
  `MANUAL_EDITS_UNCONFIRMED` khớp từng khoá (mục 2). Job `contract` đạt trên AppFront @ `ea566395`.
- **TEST**: không test nào tham chiếu bản strict đã xoá (`tools/contract/tests/*` chỉ dùng `strict/refresh.ts`,
  `strict/houseProposal.ts`); không cần test mới (thay nguồn schema tương đương).
- **OBS/OPS**: `APPFRONT_SHA` còn được `deploy.yml:51-89` dùng dựng ảnh web và `restore-drill.yml:25` — nâng SHA nghĩa là
  bản FE được deploy kèm 17 commit AppFront (#145–#161, sửa QA). Đó là ý định (đóng khoảng hỏng 409 của NO-885 ở FE), nhưng
  bản đầu của `changes/NO-888.md` chỉ nêu phần hợp đồng — Nit #1, đã sửa ở `9736e5f4`.
- **MNT**: chú thích `schema-map.ts:146` cập nhật đúng; R-07/R-10 đạt (bỏ một bản sao schema).

## Finding
| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | Nit | OPS / R-34 | `changes/NO-888.md` mô tả nâng `APPFRONT_SHA` như việc thuần hợp đồng, không ghi rằng SHA này còn kéo 17 commit FE khác vào cổng hợp đồng và vào ảnh web của `deploy.yml` (thay đổi schema thật duy nhất: `PROJECT_BUILDING_TYPES` + `'office'`, đã khớp BE BUG-58) | `changes/NO-888.md:7`; `.github/workflows/deploy.yml:51,83,89` | **Đã sửa** ở `9736e5f4`: `changes/NO-888.md:8-10` ghi SHA cũ là commit nhánh trước squash của #147, dải AppFront #145–#161 vào cổng hợp đồng và ảnh web `deploy.yml`, và `projectSettings.ts` thêm `'office'` khớp BE BUG-58 |

Không có P0/P1/P2/P3; Nit duy nhất đã đóng.

## Điểm
| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC – Bảo mật | 25% | 5 | 1,25 |
| CON – Concurrency & dữ liệu | 15% | 5 | 0,75 |
| LOG – Tính đúng đắn | 15% | 5 | 0,75 |
| PERF – Hiệu năng | 10% | 5 | 0,50 |
| RES – Chịu lỗi | 10% | 5 | 0,50 |
| DB, API – Migration & contract | 10% | 5 | 0,50 |
| TEST – Kiểm thử | 7% | 5 | 0,35 |
| OBS, OPS – Vận hành | 5% | 5 | 0,25 |
| MNT – Bảo trì | 3% | 5 | 0,15 |

Tổng: 5,0 / 5 (Nit không trừ điểm)

## PHÁN QUYẾT: APPROVE

Không P0/P1/P2/P3, điểm 5,0 ≥ 4,0; CI run 47622161243 xanh toàn bộ trên đúng đầu nhánh `9736e5f40a6c`. Schema FE
`DrawingRemovalPreviewSchema` đúng tên, `.strict()`, `int ≥ 0`, khớp `DrawingRemovalOut`; bản strict và mục `RUNNER_FILES`
đã bỏ sạch; `APPFRONT_SHA` trỏ đúng merge commit `master` của AppFront #161, và job `contract` chứng minh bản đồ không
lệch trên AppFront @ `ea566395` (115/115, H1 2600 mẫu, h2 0/118 hỏng); `coverage_gate`, `case_gate` đạt. Ủy quyền của
phiên điều phối cho tệp "chỉ người điều phối" (`APPFRONT_SHA`, `schema-map.ts`, `runner_client.py`, `strict/`) được dùng
đúng phạm vi. Nit #1 đã sửa ở `9736e5f4`. Merge thuộc phiên gọi; tệp phán quyết này cần được commit cùng nhánh.
