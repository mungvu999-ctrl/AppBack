# M2-QL-R — nối lại nhánh `feature/m2-ql-suggestions` (M1-01 xuất GLB + M2-QL lớp đề xuất) vào `main`

- Chủ dự án quyết 2026-12-05 (NO-456): hồi sinh m2-ql. Nhánh cũ (70 commit, dừng 2026-11-08) gộp một lần bằng
  `git merge --squash` lên `origin/main` `7eeeb237` — 18 tệp xung đột, ít hơn rebase 70 commit có merge bên trong.
  Xung đột giải theo hành vi `main`: giữ `scaleAccepted`/`scaleEvidence` (ML-ACC-R10 K4), `layer_counts(…, dimensions)`,
  `if_match` của #34, bộ hồ sơ `dws/dwf/dwv`, rồi thêm phần của nhánh.
- Migration: `r20261107_m1_01` đổi `down_revision` `r20261103_bench3d_07` → `r20261205_qa2_upload` (head của `main`);
  `r20261108_m2_ql` đi sau nó → **một** head. Giữ id cũ: không có luật thứ tự ngày, đổi id phải sửa test/tài liệu.
  CHECK `_OLD` của `r20261108_m2_ql` vẫn đúng CHECK hiện tại (`main` không đổi `floor_change_log` từ `fe3d_roof`).
- Hợp đồng: `docs/charter/*` không còn (chủ dự án 2026-11-25 không khôi phục), nên bỏ shim `pending_bind_rows` và hai
  tệp `docs/reviews/pending/charter-*.md`; dòng N49–N52 chuyển sang `type`/`lock` ở `apps/api/model_export/cases.toml`
  và `apps/api/suggestion_rules/cases.toml` (cách của `main`). `docs/contracts/openapi.json` sinh lại bằng
  `run.sh openapi`. `APPFRONT_SHA` giữ `190bf3e0` của `main`: FE master chưa có schema M2, nên N49/N50/N52 giải bằng
  bản strict của harness `tools/contract/strict/{modelExport,suggestionRules}.ts` (chép từ FE `62fa3cd8`), N51 miễn H1.
- Cổng áp dụng: ruff, lint-imports, mypy, pytest bị ảnh hưởng, migration (bước 6), openapi (bước 8), hợp đồng (bước 7).

## Lệch khỏi prompt

- `docs/contracts/openapi.json`, `tools/contract/*` là việc của người điều phối; sửa ở đây vì route N49–N52 đã mount và
  cổng hợp đồng đòi dòng (tiền lệ: nhánh cũ `8a5f68d6`). `APPFRONT_SHA` không đổi.

## Nợ và việc chưa làm

- NO-887 — FE M2 (`AppFront` `feature/m2-ql-suggestions` `62fa3cd8`, 34 commit trước / 389 commit sau `master`) chưa
  vào `master`: chưa có màn xuất GLB máy chủ, bảng luật, 409 `entityType: "suggestion"` (NO-M2-2). Gốc: hai nhánh FE/BE
  dừng cùng lúc 2026-11-08. Việc: nối FE M2 vào `master`, ghim lại `APPFRONT_SHA`, đổi ba mục `schema-map.ts` sang
  schema FE, xoá `tools/contract/strict/{modelExport,suggestionRules}.ts`. Chủ: người điều phối. Mức P2. Mở.
- NO-M1-9, NO-M2-1 (charter chờ duyệt) — đóng 2026-12-05: hiến chương đã bỏ, dòng hợp đồng nay ở `cases.toml` +
  `openapi.json` theo cách của `main`.
