# Review merge feature/m1-01-b-domain-core → main (lát M1-b, xếp chồng trên M1-a)

- Ngày: 2026-12-05 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#194
  (base `feature/m1-01-a-model-exports-table` = PR #193) · Commit đầu nhánh: 225e66dcaa23 · Base M1-a: f82eb400ad03
  (= merge-base, nhánh không lệch base).
- Phạm vi review: đúng diff của lát, `git diff origin/feature/m1-01-a-model-exports-table...origin/feature/m1-01-b-domain-core`
  — 1 commit, 16 tệp, +873/−0. Phần M1-a (#193) không thuộc phán quyết này.
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47541799192 (`workflow_dispatch` trên nhánh,
  headSha 225e66dc = đầu nhánh, `conclusion: success`): 20/20 job đạt — changes, lint, typecheck, build, perf, contract,
  unit + 2 shard (4775 + 3963 passed), integration + 5 shard, ml + 3 shard, coverage. Job `commits` **không có** trong lượt
  dispatch (chỉ chạy theo PR vào `main`); reviewer tự kiểm thông điệp commit (xem Phạm vi). `verify --fast` **không chạy**
  trên máy (chủ dự án cấm chạy cổng trên máy cho đợt lát M1/M2, `changes/M1M2-PLAN.md` §4; R-33b).
- Độ phủ (job `coverage` của lượt CI trên, cùng SHA, `coverage_gate: đạt`): tổng dòng 99,37 % · nhánh 97,55 % — gói bị chạm
  `packages/domain` 99,67 % / 98,63 %. `case_gate`: 114 thao tác, 0 cảnh báo, đạt (lát không thêm thao tác).
- Bảng chấm: `docs/RULE.md` đã xoá khỏi `main` (`5e08d45f`); dùng `git show 5e08d45f^:docs/RULE.md` cho §3/§5, cộng
  `docs/RULE-CODE.md`.
- Thử nghiệm của reviewer: chép gói của nhánh bằng `git archive` ra scratchpad, chạy script dò nhỏ (shapely 2.2.0, cùng bản
  với `uv.lock`) — không chạy bộ test, không đổi worktree. Kết quả ghi ở finding #1. Đo độ phức tạp bằng AST (finding #2).
  Đối chiếu `EXECUTOR_SHA` với `feature/m1-01-model-export:apps/worker/model_export/compile_plan.bpy` (LF): khớp
  `ed404d46…9f7b`.

## Phạm vi

Gói thuần mới `packages/domain/model_export` (`units`, `records`, `quality`, `snapshot`, `version`, `plan/schema`,
`defaults`) + 5 tệp test + mục M1-b trong `changes/M1-01.md`. Mã sản phẩm ~537 dòng thô (cả docstring và bảng hằng
`defaults`), dưới trần ~600–700 của kế hoạch; logic thật ~300 dòng — không cần `MNT-05`. Chưa có nơi gọi (lát sau).

Điều kiện dừng sớm: không vướng. Cây làm việc sạch; nhánh đã đẩy (`origin` = PR head). `changes/M1-01.md` có (tạo ở M1-a,
lát này thêm mục). Commit `225e66dc`: dòng đầu `feat(model_export): add pure export domain core` đúng mẫu, ≤ 72 ký tự; khối
trailer `Prompt: M1-01` + `Co-Authored-By` là đoạn cuối, có dòng trống trước, không dòng trống bên trong (R-36b). Không chạm
`docs/charter/*`, `openapi.json`, `APPFRONT_SHA`, `uv.lock`, `pyproject.toml`, `tools/**`. Không `pragma`, `noqa`,
`type: ignore`, `skip`/`xfail` mới. `shapely` đã có trong `packages/domain/pyproject.toml` và `uv.lock` (2.2.0, có
`constrained_delaunay_triangles` từ 2.1). Ranh giới import: chỉ stdlib + shapely + chính gói, đúng hợp đồng
`domain-vision-isolated` (lint-imports trong job `lint` đạt).

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | LOG-02 | `cap_triangles` ném `ValueError` cho đa giác **hợp lệ** có lỗ chạm vòng ngoài (hay chạm lỗ khác) tại một đỉnh: `index.setdefault` ánh xạ toạ độ dùng chung về chỉ số của vòng đầu tiên, nên cạnh của lỗ (chỉ số riêng của lỗ) không thuộc tam giác nào → `_check_ring_edges` báo sai. Tái hiện: `Polygon([(0,0),(4,0),(4,4),(0,4)], [[(0,0),(1,2),(2,1)]])` (`is_valid=True`) → `ValueError: cạnh vòng (4, 5) thuộc 0 tam giác nắp`; hai lỗ chạm nhau tại (3,3) → `cạnh vòng (7, 8) …`. Fail-closed (không sinh nắp hỏng), nhưng docstring hứa "người gọi ghi sổ" trong khi `build.py:46` của nhánh tham khảo gọi `cap_triangles` không bắt `ValueError` → một ô thông tầng chạm góc sàn sẽ làm hỏng cả lượt dựng thay vì ghi `skipped`/`degraded`. Chưa có nơi gọi ở lát này nên không chặn. | `packages/domain/model_export/units.py:100-103, 118-130, 137` | Ở lát gọi đầu tiên (M1-e `build.py`): hoặc ánh xạ đỉnh theo `(vòng, toạ độ)` khi kiểm cạnh (đỉnh dùng chung coi là một), hoặc bắt `ValueError` và ghi sổ `skipped critical` có `reason`; thêm test cho đa giác lỗ chạm vòng ngoài. Ghi một dòng `NO-9xx` nếu để sau. |
| 2 | P3 | MNT-01 / R-08 | `validate_plan` có độ phức tạp vòng ≈ 12 (11 nhánh `if`/`for`, chưa tính comprehension) > trần 10 của R-08. Mô tả PR nói đã tách `cap_triangles` "cho đúng R-08" nhưng bỏ sót hàm này. | `packages/domain/model_export/plan/schema.py:75-98` | Tách `_check_materials(plan)` (thiếu trường + tham chiếu treo) và `_check_cutters(plan)`; `validate_plan` chỉ còn gọi lần lượt. |
| 3 | P3 | TEST-02 | `test_compiler_version__format_and_stable` chỉ khẳng định dạng và gọi lại cho cùng kết quả (hiển nhiên do `@cache`). Không test nào đỏ nếu bỏ điều kiện loại `tests/`, bỏ `EXECUTOR_SHA` khỏi băm, hay băm không theo thứ tự — tức bất biến chính của hàm ("đổi mã miền/bộ thực thi thì phiên bản đổi") không được kiểm. | `packages/domain/model_export/version.py:27-40`; `packages/domain/model_export/tests/test_version.py:9-13` | Tách `_digest(root: Path, executor_sha: str) -> str` (hàm `compiler_version` gọi với `Path(__file__).parent`), test trên cây `tmp_path`: thêm/đổi `.py` → đổi; đổi tệp trong `tests/` → không đổi; đổi `executor_sha` → đổi; CRLF/LF → bằng nhau. |
| 4 | Nit | R-07 | Danh sách đỉnh nối liền `[v for ring in rings for v in ring]` tính hai lần cho cùng `rings` (trong `_triangles` và `cap_triangles`). | `packages/domain/model_export/units.py:100, 141` | Tính một lần trong `cap_triangles`, truyền `verts` vào `_triangles`. |
| 5 | Nit | LOG-02 | `_check_caps` nhận `True`/`False` làm chỉ số (`isinstance(True, int)`), trong khi `_check_item` loại `bool` cho `pitch` — không nhất quán. | `packages/domain/model_export/plan/schema.py:68-73` | Thêm `isinstance(i, bool) or` như `_check_item`. |
| 6 | Nit | MNT-04 | `build_snapshot` nói "ảnh chụp bất biến" nhưng chỉ chép nông tầng (`dict(f)`): `layer` lồng vẫn chung tham chiếu với người gọi, sửa sau đó sẽ đổi ảnh chụp (và `snapshot_sha`) ngầm. | `packages/domain/model_export/snapshot.py:70` | Ghi rõ trong docstring là người gọi không được sửa `floors` sau khi chụp, hoặc `copy.deepcopy` nếu lát M1-h không đảm bảo được. |

Đã soát, không có finding: SEC (gói thuần, không I/O ngoài đọc mã nguồn của chính gói; không bí mật, không đường dẫn từ
người dùng), CON (`@cache` trên hàm thuần không tham số, giá trị cố định trong tiến trình; không trạng thái dùng chung khác),
PERF (`clean_ring` O(n²) có ghi ngưỡng và đường nâng đúng R-05; reviewer đo vòng 400 điểm: làm sạch 0,3 ms, tam giác hoá
17 ms), RES/DB/API (không gọi ra ngoài, không migration, không đổi openapi), OBS (không log), LOG khác (`ceiling_height_m` âm
khi H < 0,25 m không xảy ra vì `floors/schemas.py` `HEIGHT_MIN = 2000`; `to_m` với `y = 0` cho `0.0`, không `-0.0`;
`fingerprint`/`build_snapshot` xếp cùng khoá `(order, levelId)`), TEST (có negative case cho mọi nhánh lỗi của `units` và
`validate_plan`; fake `shapely.constrained_delaunay_triangles` chỉ để đi nhánh lỗi của logic phía trên, đúng K23; đường chính
dùng shapely thật), MNT (docstring đủ R-01/R-02, tiếng Việt R-04; `defaults` chưa ai dùng nhưng là đầu vào đã lên lịch của
M1-c…M1-e trong `changes/M1M2-PLAN.md`, không tính là mã chết).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 4 (P3 #1; Nit #5) | 0,60 |
| PERF | 10 % | 5 | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 4 (P3 #3) | 0,28 |
| OBS, OPS | 5 % | 5 | 0,25 |
| MNT | 3 % | 4 (P3 #2; Nit #4, #6) | 0,12 |

Tổng: 4,75 / 5

## PHÁN QUYẾT: APPROVE

Không có P0/P1/P2. CI đầy đủ xanh trên đúng SHA đầu nhánh (20/20 job, độ phủ `packages/domain` 99,67 % / 98,63 %, tổng
99,37 % / 97,55 %), commit đúng mẫu, không chạm file cấm, không thêm thư viện. Ba P3 không chặn: #1 cần xử lý muộn nhất ở lát
đầu tiên gọi `cap_triangles` (M1-e) — bắt `ValueError` thành bản ghi sổ hoặc nhận đỉnh dùng chung; #2, #3 nên sửa ngay trong
lát này hay lát kế tiếp chạm `schema.py`/`version.py`. Điều kiện merge vào `main` (do phiên gọi thực hiện): PR #193 (M1-a)
vào `main` trước; nhánh này rebase lên `main` mới và đổi base về `main` mà diff của lát không đổi (đổi nội dung → review lại);
CI của PR vào `main` (lúc đó có cả job `commits`) xanh trên SHA sau rebase.
