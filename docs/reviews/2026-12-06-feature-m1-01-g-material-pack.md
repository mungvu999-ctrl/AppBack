# Review merge feature/m1-01-g-material-pack → main (lát M1-g, PR #201)

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#201
  (base `main` ở 9d102953) · Commit đầu nhánh: e911115dbc78.
- Phạm vi kiểm: CI — workflow `CI` https://github.com/mungvu999-ctrl/AppBack/actions/runs/47619449966 (`pull_request`,
  headSha e911115dbc78 = đầu nhánh, `conclusion: success`, 20/20 job đạt; reviewer chờ bằng `gh run watch --exit-status`,
  mã thoát 0). **Nhưng** workflow riêng của job `commits` https://github.com/mungvu999-ctrl/AppBack/actions/runs/47619449953
  **hỏng** (mã thoát 1, `tools.ci.commits | hỏng`) — xem finding #1.
- Cổng tại chỗ: **không chạy** `run.sh verify --fast` (R-33b; người điều phối cấm chạy cổng trên máy cho phiên này). Reviewer
  chỉ chạy lại `.githooks/commit-msg` trên tiêu đề PR (mã thoát 1, "tối đa 72 ký tự") và một dòng `PurePosixPath` để kiểm
  finding #2.
- Độ phủ: job `coverage` của lượt 47619449966, `coverage_gate: đạt` — tổng dòng 99,40 % · nhánh 97,58 %; gói bị chạm
  `packages/domain` 99,71 % / 98,73 %, `apps/worker/model_export` 100 % / 100 %, `apps/api/model_export` 98,91 % / 95,00 %.
- Bảng chấm: `git show 5e08d45f^:docs/RULE.md` §3/§5, cộng `docs/RULE-CODE.md`.

## Phạm vi

Diff: `git diff origin/main...origin/feature/m1-01-g-material-pack` — 1 commit (`e911115d feat(model_export): material pack
format, cache fetch, import CLI`, trailer `Prompt: M1-01` + `Co-Authored-By`), 9 tệp, +753/−11: `packages/domain/model_export/
pack.py` 80, `plan/schema.py` +24/−11, `apps/worker/model_export/pack.py` 143, `apps/api/model_export/cli.py` 97, test 388 dòng,
`changes/M1-01.md` +32. Mã sản phẩm ≈ 340 dòng — dưới 400 dòng logic (không MNT-05).

Điều kiện dừng sớm: đọc bằng `git show`/`git diff` trên ref đã fetch (không checkout); có `changes/M1-01.md` (mục "Lát M1-g",
NO-910); dòng đầu commit đúng mẫu (61 ký tự), trailer đúng; không chạm `docs/charter/*`, `openapi.json`, `uv.lock`,
`APPFRONT_SHA`, `tools/verify/*`, `pyproject.toml`; không `pragma`, `type: ignore`, `skip`/`xfail` mới; `noqa: S603` duy nhất có
mã và lý do (test ranh giới, như các test boundary khác) → không REJECT sớm.

Đã kiểm theo miền:
- **SEC**: manifest đọc từ kho có trần 4 MiB (`read_all_capped`); `parse_manifest` kiểm dạng (object, `version`, sha256 hex
  thường 64, đường trong gói, không tự liệt kê `manifest.json`); CLI dựng khoá kho (`check_key`: không đoạn rỗng/`.`/`..`, chỉ
  `[A-Za-z0-9._-]`) cho **mọi** tệp trước khi đọc tệp hay chạm kho; worker chỉ tải tệp có trong manifest, kiểm sha256 sau tải,
  sai thì xoá. Lỗ còn lại ở `inside_pack` — finding #2.
- **CON**: ghi cache qua `<tệp>.<pid>.part` + `os.replace` — Celery prefork chạy một task mỗi tiến trình nên pid đủ riêng; gói
  theo phiên bản bất biến (CLI từ chối manifest khác ở cùng phiên bản, ghi manifest sau cùng). `prune_cache` — finding #3 và
  NO-910.
- **RES**: lỗi kho giữa lúc tải lan ra để hàng đợi thử lại, không để tệp dở (test `_CutStorage`). CLI — finding #4.
- **TEST**: kho đĩa thật (`LocalDiskStorage`), có negative case cho manifest hỏng/vượt trần/khác phiên bản, bảng thiếu/sai
  sha/không phải JSON/không phải object, tệp vắng/ngoài manifest/sai sha/khoá không nhận, đứt mạng, cache trúng; CLI: sha
  sai, thiếu tệp, phiên bản và đường không làm khoá được, phiên bản đã có (manifest khác, manifest dài hơn), nạp lại trùng hệt.
- **DB/API**: không migration, không đổi openapi; CLI không phải op HTTP.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 (chặn theo luật cổng: CI đỏ) | BE-00 §13.2 / R-33 | Tiêu đề PR `feat(model_export): M1-01-g material pack format, cache fetch, import CLI` dài **73** ký tự > 72 → job `commits` (lượt 47619449953) hỏng; reviewer chạy lại `.githooks/commit-msg` trên tiêu đề: mã thoát 1. Squash dùng tiêu đề PR làm dòng đầu commit trên `main`, nên đây không chỉ là job đỏ mà là dòng đầu sai mẫu sẽ vào lịch sử `main`. | PR #201 (tiêu đề) | `gh pr edit 201 --title "feat(model_export): M1-01-g material pack, cache fetch, import CLI"` (66 ký tự), rồi chạy lại job `commits` (`gh run rerun 47619449953` hoặc đẩy lại) cho tới khi xanh trên e911115d. Không cần sửa mã. |
| 2 | P3 | SEC-07 | `inside_pack` — nay là bộ gác đường dùng chung cho manifest (CLI, worker) và `validate_plan` (trước `os.path.join(PACK, rel)` của `compile_plan.bpy`, Nit #8 review M1-f) — nhận `"//srv/x"` và `"\\\\srv\\x"`: POSIX giữ đúng hai gạch đầu nên `PurePosixPath("//srv/x").parts[0] == "//"` (reviewer chạy: `('//', 'srv', 'x')`), khác `"/"`, qua kiểm; `Path(root) / "//srv/x"` = `//srv/x` thoát khỏi gốc. Hôm nay bị chặn ở tầng sau: CLI dựng khoá kho (đoạn rỗng → `ValueError`) trước khi đọc tệp; worker chỉ xét đường có trong manifest mà chỉ CLI ghi. Nhưng `_cached` của worker gọi `is_file()` + băm `pack.root / rel` **trước** khi dựng khoá, và `validate_plan` cho qua đường đó tới Blender. | `packages/domain/model_export/plan/schema.py:132-138`; `apps/worker/model_export/pack.py:80-86` | Dùng `PurePosixPath(...).is_absolute()` (đúng cho `"//x"`) hay `parts[0] not in ("/", "//")`; thêm ca `"//srv/x"` và `r"\\srv\x"` vào `test_parse_manifest__rejects` và `test_validate_plan__rejects`. Trong `_cached`, dựng khoá kho trước khi chạm hệ tệp. |
| 3 | P3 | CON-06 | `prune_cache` cộng cỡ bằng `f.stat()` trên kết quả `rglob` mà chỉ `rmtree` được bọc `suppress(OSError)`: worker khác `os.replace` tệp `.part` (hay đang `prune`) giữa `is_file()` và `stat()` → `FileNotFoundError` lan ra khỏi `prune_cache`. Cũng đếm luôn `.part` đang tải dở của tiến trình khác. Cùng gốc với NO-910 (cache dùng chung không khoá giữa tiến trình) nhưng NO-910 chỉ nêu ca xoá phiên bản cũ, không nêu ca ngoại lệ này. | `apps/worker/model_export/pack.py:137` | Cộng cỡ từng tệp trong `suppress(FileNotFoundError)` (hay `os.walk` + `try`), thêm test xoá một tệp giữa lúc quét (monkeypatch `Path.stat`); bổ sung ca này vào NO-910. |
| 4 | P3 | LOG-04 | CLI chỉ bắt `ValueError`/`OSError`; lỗi kho là `AppError` (`DEPENDENCY_UNAVAILABLE` khi MinIO chết, `PAYLOAD_TOO_LARGE` khi tệp > `PACK_MAX_FILE_BYTES` — `packages/storage/local.py:102`) → traceback thay cho dòng "nạp gói thất bại". Docstring `verify_pack` hứa "để lượt ghi không dừng giữa chừng" nhưng không kiểm cỡ tệp, nên tệp quá trần làm lượt dừng sau khi đã ghi một phần (không hỏng worker vì manifest ghi sau cùng). CLI cũng nhận manifest > 4 MiB mà worker sẽ từ chối (`MANIFEST_MAX_BYTES` chỉ ở worker) → gói nạp "thành công" nhưng mọi lượt xuất `MODEL_EXPORT_PACK_MISSING`. | `apps/api/model_export/cli.py:29-42`, `:85-89`; `apps/worker/model_export/pack.py:38` | Dời `MANIFEST_MAX_BYTES` vào `packages/domain/model_export/pack.py` (một nguồn); `verify_pack` kiểm `len(data) <= MANIFEST_MAX_BYTES` và `stat().st_size <= PACK_MAX_FILE_BYTES` mỗi tệp; `main` bắt thêm `AppError` in mã lỗi. Mỗi ca một test. |
| 5 | Nit | PERF-04 | `load_pack` đọc bảng bằng `read_bytes()` + `json.loads` đồng bộ trong hàm async, trong khi băm sha cùng tệp thì đẩy `asyncio.to_thread` — không nhất quán (bảng nhỏ nên tác động thấp). | `apps/worker/model_export/pack.py:121` | Đọc + parse trong `asyncio.to_thread`. |
| 6 | Nit | LOG-02 | `plan_files` dựng `set`: đường không băm được (list/dict ở `maps.*` hay `instances[].model`) → `TypeError` thay cho `ValueError` mà `validate_plan` hứa (trước lát này là `AttributeError`, nên không phải hồi quy về loại). | `packages/domain/model_export/plan/schema.py:141-144` | Duyệt list, kiểm `inside_pack` trước khi gom vào set. |
| 7 | Nit | MNT-04 | `test_state_imports_without_web_or_crypto_packages` kiểm ranh giới nhập của `state.py` nhưng nằm trong `test_cli.py`. | `apps/api/model_export/tests/test_cli.py:122-135` | Chuyển sang `tests/test_state.py`. |
| 8 | Nit | PERF-06 | CLI đọc mỗi tệp hai lần (băm khi kiểm, đọc lại khi `put`) và có khe TOCTOU giữa hai lần (worker vẫn bắt được nhờ kiểm sha sau tải; nạp lại cùng manifest sửa được). | `apps/api/model_export/cli.py:39`, `:68-74` | Chấp nhận được cho CLI người vận hành; nếu muốn, băm trong lúc stream và so trước khi ghi manifest. |

Miền không chạm: DB (không migration), API HTTP/openapi (không đổi), OBS (không log mới trong worker; `fetch_files` trả danh
sách cho task M1-h ghi log).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25% | 4 (P3 #2) | 1,00 |
| CON | 15% | 4 (P3 #3) | 0,60 |
| LOG | 15% | 4 (P3 #4, Nit #6) | 0,60 |
| PERF | 10% | 5 (Nit #5, #8) | 0,50 |
| RES | 10% | 5 | 0,50 |
| DB, API | 10% | 5 | 0,50 |
| TEST | 7% | 5 | 0,35 |
| OBS, OPS | 5% | 3 (P2 #1) | 0,15 |
| MNT | 3% | 5 (Nit #7) | 0,15 |

Tổng: 4,35 / 5

## PHÁN QUYẾT: REQUEST CHANGES

Mã đạt chuẩn (tổng 4,35, không P0/P1, workflow `CI` xanh 20/20 trên đúng e911115d, độ phủ gói chạm ≥ 95 % nhánh), nhưng
skill `merge-review` §3: job CI đỏ → `REQUEST CHANGES`. Job `commits` hỏng vì tiêu đề PR 73 ký tự, và tiêu đề đó sẽ thành
dòng đầu commit squash trên `main` (BE-00 §13.2).

Để được duyệt:
1. Đổi tiêu đề PR #201 về ≤ 72 ký tự đúng mẫu (gợi ý ở finding #1) và chạy lại job `commits` tới khi xanh trên e911115d
   (không đổi mã thì không cần chạy lại workflow `CI`).
2. Theo R-38, trước khi merge ghi dòng nợ trong `changes/M1-01.md` cho các P3 chưa sửa: #2 (`inside_pack` nhận `//`),
   #3 (bổ sung ca ngoại lệ vào NO-910), #4 (CLI: `AppError`, trần cỡ tệp/manifest) — hoặc sửa ngay (mỗi sửa nhỏ, có test).
   Nếu chỉ đổi tiêu đề PR + thêm dòng nợ (chỉ tài liệu), phiên recheck chỉ cần xem job `commits` xanh và diff `changes/`.

Phiên này không sửa mã, không merge, không đổi PR.

## Rà lại delta 42829acf (2026-12-06)

Phạm vi: `git diff e911115d 42829acf` (1 commit `fix(model_export): reject UNC pack paths, shared size caps in CLI`, trailer
`Prompt: M1-01`, 10 tệp, +132/−46) trên `origin/feature/m1-01-g-material-pack`, đối chiếu finding ở trên. Không chạy cổng
trên máy (R-33b). Bằng chứng cổng trên đúng HEAD 42829acf5e83:
- Workflow `CI` https://github.com/mungvu999-ctrl/AppBack/actions/runs/47620793247 — `success`, 20/20 job đạt (chờ bằng
  `gh run watch --exit-status`, mã thoát 0). Độ phủ: tổng dòng 99,40 % · nhánh 97,58 %; `apps/api/model_export` 98,98 % /
  95,83 %, `apps/worker/model_export` 100 % / 100 %, `packages/domain` 99,71 % / 98,73 %; `coverage_gate: đạt`, `case_gate: đạt`.
- Workflow `Commits` https://github.com/mungvu999-ctrl/AppBack/actions/runs/47620793233 — `success`. Tiêu đề PR nay
  `feat(model_export): M1-01-g material pack, cache fetch, import CLI` (66 ký tự). `gh pr checks 201`: mọi check đạt.

| # | Trạng thái | Ghi chú |
|---|---|---|
| 1 (P2, tiêu đề PR 73 ký tự) | Đã sửa | Tiêu đề 66 ký tự, job `commits` xanh trên 42829acf. |
| 2 (P3 SEC-07, `inside_pack` nhận `//`) | Đã sửa đúng | `PurePosixPath(...).is_absolute()` đúng cho cả `/x` lẫn `//srv/x` (gốc `//`); `\srv\x` đổi thành `//srv/x` nên cũng bị chặn. Test: `//srv/x.jpg` ở `test_parse_manifest__rejects`, `//srv/x.glb` và `\srv\x.jpg` ở `test_validate_plan__rejects`. `_cached` dựng khoá kho (`check_key`: chỉ đoạn thường) trước `is_file()`/băm → đường đã qua khoá luôn nằm trong `pack.root`. |
| 3 (P3 CON-06, `prune_cache` race) | Sửa phần lớn; phần còn lại thuộc NO-910 | `_dir_bytes` bỏ `.part`, `suppress(FileNotFoundError)` quanh `is_file()`/`stat()` từng tệp. Còn lại: `rglob` (Python 3.12 chỉ nuốt `PermissionError` khi `scandir`) vẫn ném `FileNotFoundError` nếu một thư mục con biến mất giữa lúc duyệt — tức hai worker cùng `prune` một phiên bản cũ. Đây đúng là gốc và hướng sửa của NO-910 (khoá tệp quanh `prune` / cache riêng mỗi worker), `prune_cache` chưa có người gọi (task M1-h) → không cần dòng nợ mới; xem mới #1. |
| 4 (P3 LOG-04, CLI) | Đã sửa đúng | `MANIFEST_MAX_BYTES` một nguồn ở `packages/domain/model_export/pack.py` (worker và CLI cùng nhập); `verify_pack` từ chối manifest quá trần và tệp > `PACK_MAX_FILE_BYTES` trước khi chạm kho; manifest ghi với `max_bytes=MANIFEST_MAX_BYTES`; `main` bắt `AppError`. Test `test_main__over_size_caps` (hai trần) và `test_main__storage_down` (`DEPENDENCY_UNAVAILABLE` → thoát 1, không traceback). |
| 5 (Nit, đọc bảng đồng bộ) | Đã sửa | `_read_table` chạy qua `asyncio.to_thread`, nuốt `OSError`/`ValueError` → `None` → bảng rỗng + bản ghi như cũ. |
| 6 (Nit, `plan_files` dựng set) | Đã sửa | Trả list; `model=["a.glb"]` nay ra `ValueError` "ngoài gói" (có test). Thứ tự kiểm theo thứ tự xuất hiện, vẫn tất định. |
| 7 (Nit, test ranh giới sai tệp) | Đã sửa | Chuyển nguyên văn sang `tests/test_state.py`. |
| 8 (Nit, CLI đọc hai lần) | Giữ, chấp nhận | Worker kiểm sha sau tải; nạp lại cùng manifest sửa được. |

Finding mới:

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 (thuộc NO-910) | CON-06 | `_dir_bytes` vẫn để `FileNotFoundError` từ `rglob` lan ra khi thư mục con bị worker khác `rmtree` giữa lúc duyệt (cùng `prune` một phiên bản cũ). Không có người gọi hôm nay. | `apps/worker/model_export/pack.py` (`_dir_bytes`, `prune_cache`) | Khi M1-h nối `prune_cache` vào task: khoá tệp quanh `prune` như hướng sửa NO-910, hoặc bọc cả lượt duyệt một phiên bản trong `suppress(FileNotFoundError)`. |
| 2 | Nit | TEST-02 | Test dùng symlink treo để giả "tệp biến mất giữa lúc duyệt", nhưng `is_file()` trên symlink treo trả `False` không ném — nhánh `suppress(FileNotFoundError)` thực ra không được chạm; docstring nói quá phép kiểm. | `apps/worker/model_export/tests/test_pack.py:186-187` | Monkeypatch `Path.stat` ném `FileNotFoundError` cho một tệp, hoặc sửa docstring cho đúng điều được kiểm. |

Delta không gây lỗi mới: docstring đủ (R-01), không trùng lặp (trần manifest một nguồn), không `pragma`/`type: ignore`/`skip`;
`noqa: S603` chỉ chuyển tệp cùng lý do.

Điểm sau delta: SEC 5 (1,25) · CON 4 (0,60) · LOG 5 (0,75) · PERF 5 (0,50) · RES 5 (0,50) · DB/API 5 (0,50) · TEST 5 (0,35) ·
OBS/OPS 5 (0,25) · MNT 5 (0,15) → **4,85 / 5**.

**Kết luận recheck: APPROVE.** Không P0/P1/P2; CI 20/20 và `Commits` xanh trên đúng 42829acf; P3 còn lại nằm trong gốc và
hướng sửa của NO-910 (đã có dòng nợ), Nit không chặn. Merge do phiên gọi thực hiện (squash, tiêu đề PR hiện tại).
