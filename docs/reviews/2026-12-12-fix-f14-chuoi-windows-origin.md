# Review merge fix/f14-chuoi-windows-origin → main

- Ngày: 2026-12-12 · Reviewer: phiên /merge-review — **cùng phiên đã viết mã** (không độc lập; phán quyết dưới đây dựa trên
  điều kiện dừng sớm khách quan, không dựa trên đánh giá chất lượng) · PR: mungvu999-ctrl/AppBack#209 ·
  Commit đầu nhánh: fdc28c3b8009 (= đầu `origin/fix/f14-chuoi-windows-origin`).
- Phạm vi review: `git diff origin/main...HEAD` — 1 commit, 2 tệp (`tools/f14/chuoi.sh`, `docs/SETUP.md`), +24/−9.
  Cây sạch, không commit chưa đẩy.
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/48806482616 trên fdc28c3b: **`lint` hỏng**
  (bước 5 `tools.ci.audit`: `audit-allowlist: CVE-2026-126360: đã hết hạn (2026-12-06)`); mọi job khác (typecheck, build,
  perf, contract, unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage), `commits`, CodeQL đều đạt.
  `verify --fast` **chưa chạy** (diff không chạm `.py`).
- Độ phủ: không áp dụng — diff chỉ chạm shell và tài liệu.

## Dừng sớm (bước 2)

Không có `changes/F-14.md` cho prompt `F-14` mà trailer `Prompt: F-14` khai (BE-00 §13.2) → **REJECT**, không review tiếp.
Các finding dưới đây ghi từ lần đọc diff để tác giả sửa một lượt.

## Finding
| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P1 | R-34 / BE-00 §13.2 | Thiếu `changes/F-14.md`. | — | Thêm `changes/F-14.md` (3–10 dòng: phạm vi, bước cổng không áp dụng, nợ). |
| 2 | P1 | Cổng CI | `lint` đỏ trên đúng SHA đầu nhánh. Nguyên nhân **không phải diff này**: mục miễn `CVE-2026-126360` (K-51) hết hạn 2026-12-06, nên mọi PR mở sau ngày đó đều đỏ cho đến khi sàn `opentelemetry-api>=1.45.2` vào `main`. | `tools/ci/audit-allowlist.toml:22-25` | Người điều phối đưa sàn `opentelemetry-api>=1.45.2` vào `pyproject.toml` + `uv.lock` (phương án A của K-51) trên nhánh riêng, rồi chạy lại CI của PR này. Không gia hạn mục miễn trong PR này. |
| 3 | P3 | TEST | Đường mặc định (`PUBLIC_BASE_URL=18080`, `E2E_DEV_SERVER=1` trên Vite `dev:be`) chỉ được kiểm phần chặn sớm; chuỗi đầy đủ chỉ chạy với `F14_WEB_ORIGIN=1`. | `tools/f14/chuoi.sh:109-111` | Chạy `run` một lần với `pnpm dev:be` đang mở, ghi kết quả vào `changes/F-14.md`. |
| 4 | Nit | RES | `curl -s -o /dev/null "$ORIGIN"` không đặt `--max-time`; localhost bị từ chối thì thoát ngay, nhưng cổng treo sẽ chặn. | `tools/f14/chuoi.sh:110` | Thêm `--max-time 5`. |

## Điểm
Không chấm (dừng sớm ở bước 2).

## PHÁN QUYẾT: REJECT
Nhánh thiếu `changes/F-14.md`, và CI chưa xanh trên đầu nhánh. Muốn được duyệt thì phải: (1) thêm `changes/F-14.md`;
(2) CI xanh toàn bộ trên SHA đầu nhánh mới, tức là sau khi sàn `opentelemetry-api` vào `main` (finding 2, việc của
người điều phối); (3) chạy lại `/merge-review` trong một phiên **khác** phiên viết mã. Finding 3 và 4 không chặn merge.
