# Review merge feature/m1-01-j-api-routes → main

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review · PR #205 · Commit đầu nhánh: `a3fa54091e55`
  (thay `173704e860b5` trong lúc review: bản rebase lên `origin/main` `3217c71b`, có thêm `APPFRONT_SHA` và giải xung đột
  `runner_client.py`; xem §Lượt trước)
- Cổng: phạm vi fast + CI. Không chạy `verify` trên máy (R-33b). CI `47633333658` trên đúng `a3fa5409` mã thoát 0:
  20/20 job `success`. `Commits` `47633333702` đạt, `CodeQL` `47633333663` đạt.
  (https://github.com/mungvu999-ctrl/AppBack/actions/runs/47633333658)
- Độ phủ (job `coverage` của run trên): tổng 99,40% dòng · 97,60% nhánh. `apps/api/model_export` 99,74% / 97,92%,
  `apps/api/core` 99,92% / 99,67%, `packages/core` 100% / 100%, `tools` 99,08% / 96,56%.
- `case_gate`: đạt, 118 thao tác đã mount, 0 cảnh báo. `model_export_start_export` đủ C01 C04–C08 C12–C14 C17 C25
  (C16 miễn: thân `{}`). `model_export_read_latest` đủ C01 C04–C06 C08 C12 C13 C17 C25. `model_export_download_file`
  đủ C01 C04–C06 C08 C12 C13 C25.
- Hợp đồng (job `contract`): H1, H1 ngữ cảnh, H3, H4, H5 đều đạt; `tools.ci.h2` đạt (121 thao tác, 2738 ví dụ, 0 hỏng).

## Lượt trước (`173704e8`) và lần đổi HEAD

- Run `47632463810` trên `173704e8`: 19/20 job đạt, chỉ `contract` hỏng. Log có đúng một dòng H1 hỏng:
  `[H1] model_export_read_latest/C08-1.json: safeParse hỏng: path=["resource"] code=invalid_enum_value`. H3, H4, H5
  đạt; `tools.ci.h2` "chưa chạy" vì đứng sau bước hỏng. Nguyên nhân: `ERROR_RESOURCES` trong
  `src/api/schemas/errors.ts:74` của AppFront ở `190bf3e0` chưa có `modelExport` (tôi đã tự kiểm, ở `ea566395` cũng
  chưa có). Đây đúng là phụ thuộc AppFront đã biết, ngoài ra không có lỗi nào khác.
- `git range-diff 5761e24a..173704e8 3217c71b..a3fa5409`: mã của lát giữ nguyên. Không có dòng nào khác ở `apps/`,
  `packages/core`, `tools/case_gate.py`, `tools/contract/check.py`, `strict/modelExport.ts`, `openapi.json` hay test.
  Chỉ có ba chỗ đổi:
  1. `tools/contract/APPFRONT_SHA` `ea566395` → `962e40de`.
  2. `runner_client.py`: #203 đã bỏ `strict/drawingRemoval.ts`, nên chỉ còn thêm `strict/modelExport.ts`.
  3. Dòng "Phụ thuộc AppFront" trong `changes/M1-01.md`.
- `APPFRONT_SHA` là tệp chỉ người điều phối được sửa. Phiên điều phối đã báo cho phiên review rằng thay đổi này có chủ
  ý. Theo tiền lệ #203 (`docs/reviews/2026-12-06-chore-no-888-fe-removal-schema.md`), tôi chấm theo nội dung thay vì
  REJECT máy móc. Đã tự kiểm:
  - `962e40de` là đầu `master` AppFront và là merge commit của AppFront #162 (MERGED 2026-12-06T09:25Z).
  - So `ea566395...962e40de`: đi trước 1 commit, không đi sau commit nào. Chỉ đổi `src/api/schemas/errors.ts` (+1)
    và `errors.test.ts`.
  - Mọi check của PR #162 đều đạt.

  `deploy.yml` dựng ảnh web cũng theo SHA này, nhưng khoảng này chỉ chứa #162, nên không kéo thêm thay đổi FE nào khác.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | CON-01 / LOG | **N62 đọc lại dòng vừa chèn sau khi đã commit, bằng một truy vấn còn lọc trạng thái.** `_open_export` commit xong thì khoá `pg_advisory_xact_lock` đã nhả và task đã gửi. Sau đó `start_export` chạy `_LIVE` (`status IN ('queued','running','done')`) rồi gọi `.one()`. Nếu giữa hai bước có một N62 khác dấu vân chạy `supersede` và commit, hoặc worker đánh `failed` rất nhanh (vd. `MODEL_EXPORT_PACK_MISSING`), thì `.one()` ném `NoResultFound` → 500. Lượt vẫn đã được tạo và task đã gửi; client thử lại sẽ mở thêm lượt. Cửa sổ rất hẹp: lượt sau còn phải dựng snapshot và ghi kho rồi mới commit. Dù vậy về lý thuyết `test_..._concurrent_supersede` vẫn có thể chập chờn. LB-01 không gặp chuyện này vì dựng response từ giá trị trong bộ nhớ (`lighting_bake/service.py:93`). | `apps/api/model_export/service.py:179-181` | Dựng `ModelExport` từ `params` và `snap` ngay trong `_open_export` (status `queued`, `created_at = now`, `counts={}`, `issues=[]`). Hoặc `INSERT … RETURNING <cột của _SELECT>` trước khi commit rồi `_wire` từ dòng đó. Không đọc lại sau commit. |
| 2 | P3 | TEST-02 | Phép kiểm mã HTTP của C14 gần như luôn đúng. `sorted(...) in ([200, 202], [202, 202]) or all(r.status_code in (200, 202) …)`: vế `or` biến nó thành "mỗi mã thuộc {200, 202}". Vì có khoá tư vấn, kết quả đúng duy nhất là `[200, 202]`. Đột biến "lượt hai cũng trả 202" chỉ bị bắt nhờ phép kiểm id/số task phía sau. | `apps/api/model_export/tests/test_routes.py:157-159` | `assert sorted(r.status_code for r in responses) == [200, 202]`. |
| 3 | P3 | TEST-01 / API-02 | Hợp đồng N64 hứa `attachment` và `Cache-Control: private, max-age=600` (PR, docstring router), nhưng không test nào kiểm header. C01 chỉ kiểm mã và thân. Thiếu cả ca đúng của `report.json` của lượt `blocked` (được tải; chỉ `model.glb` bị 409). | `apps/api/model_export/tests/test_routes.py:244-275` | C01 thêm kiểm `content-disposition` (có `attachment` và `model.glb`), `cache-control == "private, max-age=600"`, `content-type`. Thêm một ca `blocked` + `report.json` có object → 200. |
| 4 | P3 | API-04 | Ngả 200 (trả lại lượt đã có, cache) của N62 không có trong `openapi.json`: N62 chỉ khai `202` và `422`. Client sinh từ openapi không biết thân 200. Hiện ngả này mới chỉ được ghi ở mô tả PR và ở `schema-map.ts` ("200/202"). Trong repo đã có tiền lệ khai đủ hai mã: `versions/router.py:71` `responses={200: {"model": …}}`. | `apps/api/model_export/router.py:27` | Thêm `responses={200: {"model": ModelExport}}` vào `@router.post(...)` rồi xuất lại openapi. |
| 5 | P3 | PERF-04 / CON-03 | N62 giữ giao dịch, khoá tư vấn và một kết nối của pool trong lúc `canonical_json` (đồng bộ, trên vòng sự kiện) và `storage.put` của `snapshot.json` (trần 64 MiB, có thể tới S3). LB-01 thì `rollback` trước khi ghi kho. Docstring có ghi ("đủ cho một nút bấm"), và với dự án vài tầng thì body chỉ cỡ KB–MB. Dù vậy, một dự án lớn sẽ chặn vòng sự kiện và chiếm kết nối suốt lúc tải lên. | `apps/api/model_export/service.py:136-137`, `:171-179` | Chấp nhận kèm số đo cỡ snapshot thật (bench f14), hoặc đưa `canonical_json` ra `run_in_threadpool`. Không bắt buộc ở lát này. |
| 6 | Nit | MNT-02 | Vẫn nhập fixture `bake_broker` từ `apps.api.lighting_bake.tests._helpers` (giống review M1-i #6). | `apps/api/model_export/tests/test_routes.py:18` | Dời sang `packages/testing/fixtures/` (FIX điều phối, R-27). |
| 7 | Nit | OPS / R-34 | Dòng "Phụ thuộc AppFront" ghi lần nâng `APPFRONT_SHA` nhưng không nêu ai cho phép sửa tệp "chỉ người điều phối". | `changes/M1-01.md` (mục "Lát M1-j") | Thêm "(phiên điều phối cho phép, 2026-12-06)" để có vết như #203. |

Đã kiểm, không có finding:
- **SEC**: N62 đòi `model.export` (viewer nhận 403, có C07). N63 và N64 đòi là thành viên, người ngoài nhận 404 `project` (C06). N64 lọc theo danh sách tên tệp `MODEL_EXPORT_FILES`, kiểm `is_id("mex", …)` và truy vấn theo `id AND project_id` (IDOR có test C08). Khoá kho dựng từ id đã kiểm. `content_disposition` dùng hàm chung.
- **LOG**:
  - Giao kèo M1-i được giữ: dòng `done` có `report_summary.pruned` chuyển sang `superseded` (bỏ `quality` theo CHECK `quality_iff_done`) rồi mới mở lượt mới, có test `pruned_cache`.
  - N63 không thể trả một dòng đã dọn: lịch quét giữ N bản `done` mới nhất, mà dòng mới nhất không `superseded` thì luôn nằm trong số đó.
  - N64 trả 404 khi object đã bị dọn. `failed`, `queued`, `running` → 409.
- **CON**:
  - Khoá xact theo dự án tuần tự hoá mọi N62, có test C14 và test "khác dấu vân".
  - Gửi task sau commit.
  - Ghi kho hỏng thì xoá object (có test `unexpected_error`).
- **PERF**:
  - `_LATEST` có `LIMIT 1` trên chỉ mục `(project_id, created_at)`.
  - `current_fingerprint` không đọc jsonb document.
  - `compiler_version()` và `_reader_hash()` cache theo tiến trình.
- **DB/API**:
  - Không có migration.
  - openapi chỉ thêm 3 path.
  - `RESOURCES` thêm `modelExport`, khớp FE #162.
  - `H1_EXEMPT` và `INFRA_OPS` thêm N64 theo kế hoạch §1, như N44.
- **Cỡ**: khoảng 420 dòng sản phẩm thêm (Python + TS), tính cả docstring. Trừ docstring thì dưới 400 → không có MNT-05.
- **Nợ**: mã cao nhất trong dải 900–929 trên `origin/main` và các nhánh mở là NO-914 (đã kiểm bằng `git grep`). Lát
  không nêu nợ mới. Phụ thuộc AppFront đã được giải ngay trong PR, nên không cần dòng nợ. NO-913 (chạy chuỗi f14 sau
  lát API, P2, chủ người điều phối) giờ đã chạy được và vẫn mở đúng chỗ.
- Không có `pragma`, `type: ignore`, `noqa`, `skip`/`xfail` mới. Commit đúng mẫu, có trailer `Prompt: M1-01`.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 5 | 1,25 |
| CON | 15% | 4 (P3 #1) | 0,60 |
| LOG | 15% | 5 | 0,75 |
| PERF | 10% | 4 (P3 #5) | 0,40 |
| RES | 10% | 5 | 0,50 |
| DB, API | 10% | 4 (P3 #4) | 0,40 |
| TEST | 7% | 4 (P3 #2, #3) | 0,28 |
| OBS, OPS | 5% | 5 (Nit #7) | 0,25 |
| MNT | 3% | 5 (Nit #6) | 0,15 |

Tổng: 4,58 / 5

## PHÁN QUYẾT: APPROVE

Không có finding P0, P1 hay P2. Tổng 4,58 ≥ 4,0. CI xanh 20/20 trên đúng `a3fa5409`, gồm `contract` (H1–H5, h2),
`coverage` (`apps/api/model_export` 99,74% dòng / 97,92% nhánh) và `case_gate` cho N62–N64. Lần hỏng `contract`
duy nhất của `173704e8` đúng là `resource: "modelExport"` mà AppFront chưa nhận; AppFront #162 đã giải và nhánh ghim
đúng SHA đó. N62–N64 bám khuôn LB-01 (N42–N44), giữ giao kèo `pruned` → `superseded` của M1-i, và chặn IDOR / tên
tệp lạ ở N64.

Khuyến nghị sửa trước khi merge hoặc ở lát kế, không chặn merge: #1 (dựng response không đọc lại sau commit), #2,
#3, #4 (mỗi việc vài dòng). Nếu để lại thì ghi dòng nợ `NO-915`… trong `changes/M1-01.md`. #5 cần số đo cỡ snapshot
thật.

Điều kiện merge: merge đúng `a3fa5409` (squash), hoặc một HEAD mới có CI xanh. Nếu HEAD đổi vì sửa #1–#4, phiên recheck
đọc delta và lượt CI mới.
