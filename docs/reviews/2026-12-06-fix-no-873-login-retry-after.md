# Review merge fix/no-873-login-retry-after → main

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#189 ·
  Commit đầu nhánh: 3347c73db1cf (= `headRefOid` của PR). Merge-base = `origin/main` trừ 4 commit `docs(reviews)` sau đó
  (không chạm `apps/api/auth`, `packages/core`, `changes/QA-BE.md`); `gh pr view`: `MERGEABLE`.
- Phạm vi review: `git diff origin/main...origin/fix/no-873-login-retry-after` — 1 commit, 6 tệp, +159/−14 (logic sản phẩm
  ~45 dòng). Đọc nhánh qua `git show origin/<nhánh>:<tệp>`, không checkout, không đổi worktree nào.
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47538937792 (workflow `CI`, `pull_request`,
  `headSha` 3347c73d = đầu nhánh, `conclusion: success`): changes, lint, typecheck, build, perf, contract, unit + 2 shard,
  integration + 5 shard, ml + 3 shard, coverage đều đạt. Workflow `Commits` (run 47538937734, cùng SHA) đạt; CodeQL
  (actions, python) đạt. `verify --fast` **không chạy** tại chỗ theo lệnh chủ dự án cho phiên review này (R-33b; không chạy
  bộ test trên máy).
- Độ phủ (job `coverage` của lượt CI trên, cùng SHA, `coverage_gate: đạt`): tổng dòng 99,38 % · nhánh 97,54 % — gói bị chạm
  `apps/api/auth` 99,77 % / 97,76 %, `packages/core` 100,00 % / 100,00 %. `case_gate`: 114 thao tác, 0 cảnh báo; `auth_login`
  đủ C01, C02, C03, C11, C16, C24, C27.
- Bảng chấm: `docs/RULE.md` đã xoá khỏi `main` (`5e08d45f`); dùng `git show 5e08d45f^:docs/RULE.md` cho §1/§3/§5, cộng
  `docs/RULE-CODE.md`. Hiến chương cũng đã xoá ở `5e08d45f`; W9 và §11 đối chiếu bằng `git show 5e08d45f^:docs/charter/BE-00.md`.
- Đối chiếu FE (chỉ đọc, `F:/App/AppFront` nhánh `test/nha-10g-golden-sync` @ 7d3829d1): `signIn` là `POST` trên `authHttp`
  không `idempotent`/`idempotencyKey` (`src/api/client.ts:1184`, `src/lib/http/client.ts:418`), nên `shouldRetryRequest`
  không tự thử lại 429 đăng nhập; `useAuthScreen.ts:697` khoá cứng `LOCKOUT_SECONDS`. Không có đường FE nào chờ theo
  `Retry-After` 900 s → không gãy hợp đồng hiện hành.

## Phạm vi

- `packages/core/errors.py`: tham số `lockout` cho `ErrorCode.error`/`AppError`; tách `_check_retry_after`; 429 khoá được
  `retry_after` tới `MAX_LOCKOUT_RETRY_AFTER` = 3600, mọi 429/503 khác giữ 1–10 (W9); `lockout` ngoài 429 → `ValueError`.
- `apps/api/auth/login_guard.py`: Lua `_ADMIT` trả `max(TTL lock, TTL fail)` cho nhánh 1 (đang khoá) và 3 (vừa khoá);
  nhánh 2 (hạn mức mềm theo email) giữ TTL bộ đếm email; `lockout_retry_after` kẹp [1, 3600].
- Test: 3 test tích hợp Redis thật mới + 1 tham số hoá thuần ở `apps/api/auth/tests/test_login.py`, thêm assert vào 2 test
  cũ; 3 test thuần ở `packages/core/tests/test_errors.py`.
- `changes/FIX-NO873.md` (mới), `changes/QA-BE.md` (đổi trạng thái NO-873 thành "Đã sửa", không xoá dòng — đúng R-34).

Điều kiện dừng sớm: không vướng. Nhánh trên `origin` đủ commit (PR head = `origin/fix/no-873-login-retry-after`), cây bẩn
của worktree điều phối không thuộc phạm vi (theo lệnh chủ dự án). Có `changes/FIX-NO873.md`. Commit `3347c73d`: dòng đầu
`fix(auth): send the real login lockout wait in Retry-After` đúng mẫu, ≤ 72 ký tự; khối trailer `Prompt: FIX-NO873` +
`Co-Authored-By` là đoạn cuối, có dòng trống trước, không dòng trống bên trong (`%(trailers:key=Prompt)` in `FIX-NO873`;
R-36b). Không chạm `docs/charter/*`, `openapi.json`, `APPFRONT_SHA`, `uv.lock`, `pyproject.toml`, `tools/**`. Không `pragma`,
`noqa`, `type: ignore`, `skip`/`xfail` mới, không hạ ngưỡng.

Kiểm lập luận cốt lõi (LOG/CON): với `lock` còn và `fail` còn, hết `lock` thì lượt kế `INCR` → `fails > trần` → đặt lại `lock`
(nhánh `EXPIRE` chỉ chạy khi `fails == 1`, nên TTL bộ đếm không bị kéo dài) → chờ thật tới hết `fail`; với `lock` dài hơn
`fail` thì hết `fail` vẫn bị `EXISTS lock` chặn → chờ tới hết `lock`. Vậy `max(TTL lock, TTL fail)` đúng cho cả hai thứ tự;
`fail` vắng (TTL −2) thì `max` rơi về TTL `lock`. Toàn bộ trong một kịch bản Lua nên không thêm vòng mạng, không có
read-modify-write mới.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P3 | R-19 · LOG-06 | Gốc của NO-873 là "W9 kẹp 10 s che thời gian chờ thật của hạn mức trên `POST` không idempotent" (hiến chương cũ §11 ghi đúng danh sách bị ảnh hưởng: #1 đăng nhập, N8–N10 10/900 s, N13, N14). Nhánh chỉ sửa đường khoá đăng nhập; hạn mức IP của đăng nhập (30/60 s) và khôi phục mật khẩu vẫn đi `ratelimit.retry_after` (kẹp 10 s) — `changes/FIX-NO873.md:14` ghi là "không đổi" nhưng không có dòng nợ hay lý do giữ. Hệ quả: cùng `POST /api/auth/login`, cùng mã `RATE_LIMITED`, có 429 nói thời gian thật (khoá) và 429 nói số đã kẹp (IP), FE không phân biệt được; khi NO-890 làm FE đếm ngược theo header, 429 theo IP sẽ đếm 10 s rồi lại gặp 429. Không nâng mức theo luật "auth" (§1): hạn mức không đổi, số kẹp luôn ≤ chờ thật nên không mở thêm lượt thử. | `changes/FIX-NO873.md:14`; `apps/api/core/ratelimit.py:92-94` (không đổi); `apps/api/auth/login_guard.py:123` | Hoặc ghi một dòng `NO-<kế tiếp>` (chủ `apps/api/core` + `apps/api/auth_recovery`, P3, mở) cho các hạn mức `POST` còn kẹp, hoặc ghi rõ trong `changes/FIX-NO873.md` vì sao chỉ khoá đăng nhập cần thời gian thật (vd FE chỉ đếm ngược ở màn đăng nhập), để NO-890 biết 429 theo IP vẫn là số kẹp. |
| 2 | P3 | R-07 · MNT-03 | `lockout_retry_after` là bản chép của `apps/api/core/ratelimit.retry_after` chỉ khác trần (`max(1, min(ttl_s, TRẦN))`), và trần lại sống ở `packages/core/errors.py`. Hai hàm kẹp cùng một luật W9 ở hai module khác chủ; đổi luật kẹp (vd TTL âm) phải nhớ sửa hai nơi. | `apps/api/auth/login_guard.py:126-133`; `apps/api/core/ratelimit.py:92-94` | Đặt một hàm `clamp_retry_after(ttl_s, *, lockout=False)` cạnh hai trần ở `packages/core/errors.py` (cùng chỗ `_check_retry_after` đọc trần), `login_guard` gọi nó; `ratelimit.retry_after` chuyển sang gọi hàm chung qua FIX cho chủ `apps/api/core` (K27) — hoặc ghi nợ nếu không làm trong lát này. |
| 3 | P3 | R-33 · K25 | Mục "Trạng thái cổng" chỉ có câu `Phạm vi kiểm: fast + CI — CI của PR.`: không bảng trạng thái theo mã thoát thật, không đường dẫn lượt CI, và khẳng định đã chạy `fast` không kèm bằng chứng (CLAUDE.md "Báo cáo trạng thái cổng (E.10)"). | `changes/FIX-NO873.md:23-25` | Thay bằng bảng bước/trạng thái và link `https://github.com/mungvu999-ctrl/AppBack/actions/runs/47538937792` (đúng SHA 3347c73d); bỏ chữ `fast` nếu không có mã thoát của lượt `--fast`. |
| 4 | Nit | LOG-02 | `Retry-After` của nhánh 1/3 được docstring/ghi chú gọi là "thời gian **thật** tới lượt được thử", nhưng nó bỏ qua hạn mức mềm theo email: nếu bộ đếm `emailfail` đã chạm trần và IP này chưa `known`, hết `fail` thì lượt kế lại nhận 429 (nhánh 2). Số trả về là cận dưới, không sai hướng. | `apps/api/auth/login_guard.py:41-45, 126-132` | Sửa câu chữ thành "thời gian tối thiểu …", hoặc lấy thêm `TTL emailfail` khi `email_fails >= ARGV[4] and known == 0` trong nhánh khoá. |
| 5 | Nit | OPS-02 | `MAX_LOCKOUT_RETRY_AFTER` = 3600 kẹp im lặng: `login_failure_window_s`, `login_lock_s`, `login_email_failure_window_s` là `PositiveInt` không trần, cấu hình > 3600 sẽ làm `Retry-After` nói ít hơn thời gian khoá mà không ai biết. | `packages/core/errors.py:27`; `apps/api/auth/settings.py:39-42` | Dùng khuôn sẵn có cùng tệp (`Annotated[int, Field(ge=1, le=MAX_…)]` như `access_token_ttl_s`) với `le=MAX_LOCKOUT_RETRY_AFTER` cho ba trường này — cấu hình sai thì lỗi lúc khởi động (fail-closed). |
| 6 | Nit | R-01 | `ErrorCode.error` nhận thêm tham số có nghĩa nghiệp vụ (`lockout`) nhưng vẫn không docstring; `AppError` docstring cũng không nhắc `lockout`. Luật chỉ được ghi ở hàm riêng `_check_retry_after`. Thiếu docstring có từ trước nên không nâng mức. | `packages/core/errors.py:113`, `:159-160` | Một câu cho `error`: "`lockout=True` chỉ cho 429 khoá, nới trần `Retry-After` lên `MAX_LOCKOUT_RETRY_AFTER` (NO-873); xem `_check_retry_after`." |
| 7 | Nit | TEST-02 | `test_lock_retry_after_when_the_lock_outlives_the_counter` khẳng định `119 <= Retry-After <= 120` cho lượt **thứ hai** sau khi khoá; dải 1 s phụ thuộc lượt thứ nhất (có băm argon2 hồ sơ `test`) xong trong < ~1,5 s trên CI. Đạt ở CI lần này, nhưng là chỗ dễ chập chờn khi runner chậm. | `apps/api/auth/tests/test_login.py:328-329` | Nới cận dưới theo ý nghĩa test (khoá thắng bộ đếm): `30 < Retry-After <= 120` — vẫn phân biệt được vế `max` đúng (TTL `fail` ≤ 30). |

Đã soát, không có finding:
- **SEC**: hạn mức và khoá không đổi; chống dò giữ nguyên (cùng kịch bản Lua cho email lạ/có thật; `record_failure` đếm cả
  email lạ nên TTL nhánh 2 không lộ email tồn tại); `Retry-After` chính xác không cho kẻ dò thêm lượt nào (họ vốn biết cửa sổ
  900 s tính từ lượt đầu của chính họ); log vẫn chỉ `emailKey` (K11).
- **CON**: thay đổi nằm trong một kịch bản Lua nguyên khối; không đọc-rồi-ghi mới.
- **PERF/RES**: thêm hai lệnh `TTL` trong cùng kịch bản, không thêm vòng mạng; `redis_errors()` → 503 giữ nguyên.
- **DB/API**: không migration; `openapi.json` không mô tả `Retry-After`; FE hiện không thử lại `POST` đăng nhập và bỏ qua header
  (đối chiếu ở trên) nên không gãy; phần FE đếm ngược đúng đã có `NO-890` (mã duy nhất trên mọi nhánh `origin`, đủ: nợ, gốc,
  chủ AppFront `screens/auth`, P3, Mở — R-34). 503 bị cấm `lockout` (test `test_lockout_is_only_for_429`), nên lý do của W9
  (FE tự thử lại GET/idempotent ≤ 15 s) không bị phá.
- **TEST**: đường chính dùng Redis thật (K23) cho cả lượt vừa khoá, lượt đập khoá đang có, vế `max` còn lại, hạn mức email
  (`10 < x <= 900`); negative cho lõi: 0, −1, 3601, `None`, `bool`, `lockout` trên 503/404; biên `lockout_retry_after` −2, 0,
  11, 900, 10⁶. Tên test theo lối sẵn có của tệp.
- **OBS**: log `login_throttled` không đổi.
- **R-27**: FIX do điều phối giao cho NO-873 (chủ ghi ở `changes/QA-BE.md`: `apps/api/auth` + hợp đồng W9, mà W9 được thi hành ở
  `packages/core/errors.py`); không sửa tệp của chủ khác ngoài phạm vi đó.

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 4 (P3 #1; Nit #4) | 0,60 |
| PERF | 10 % | 5 | 0,50 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 5 (Nit #7) | 0,35 |
| OBS, OPS | 5 % | 5 (Nit #5) | 0,25 |
| MNT | 3 % | 4 (P3 #2, #3; Nit #6) | 0,12 |

Tổng: 4,82 / 5

## PHÁN QUYẾT: APPROVE

Không có P0/P1/P2. CI đầy đủ xanh trên đúng SHA đầu nhánh 3347c73d (workflow `CI` run 47538937792, `Commits` run 47538937734),
độ phủ `apps/api/auth` 99,77 % / 97,76 %, `packages/core` 100 % / 100 %, tổng 99,38 % / 97,54 %; commit đúng mẫu, không chạm
file cấm, nợ FE có dòng `NO-890` đủ trường. Lập luận `max(TTL lock, TTL fail)` đúng cho cả hai thứ tự hết hạn và được test với
Redis thật. Ba P3 không chặn, nên xử lý trước khi merge hoặc ghi nợ (R-38): #1 ghi dòng nợ (hay lý do) cho các hạn mức `POST`
còn kẹp 10 s; #2 gom luật kẹp về một hàm ở `packages/core/errors.py`; #3 sửa mục trạng thái cổng có link CI. Điều kiện merge
(do phiên gọi thực hiện): squash một prompt giữ trailer `Prompt: FIX-NO873`; nếu đẩy thêm commit thì CI phải xanh lại trên SHA
mới và delta cần rà lại.
