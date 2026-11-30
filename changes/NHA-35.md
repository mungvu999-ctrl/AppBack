# NHA-35 — bước 8 `openapi` luôn so bản commit (NO-752); M-02 kiểm diềm dưới sàn khi tầng chưa có chiều cao (NO-701)

## Kế hoạch (viết trước mã)

1. **NO-752** (`tools/verify/steps.py` `step_openapi`): bỏ điều kiện `VERIFY_BRANCH=integration`, mọi lượt (cổng nhanh
   trên máy, worker, CI) đều `--compare docs/contracts/openapi.json`. So rẻ (một lần đọc tệp) và CI đã ép chế độ so
   (`tools/ci/job.sh`), nên cổng nhanh nay khớp CI thay vì báo "đạt" khi dây lệch. Test: `test_steps_commands.py`
   tham số hoá ba giá trị `VERIFY_BRANCH` (integration, worker, vắng) đều truyền `--compare`; mã thoát khác 0 thì hỏng.
   `docs/SETUP.md` bảng bước 8 sửa theo.
2. **NO-701** (`packages/domain/drawing_set`): test hỏng trước (`test_rules.py` cho `m02_eave` không có đỉnh tường;
   `test_building.py` cho `_roof_asks` với `LevelSpec(height_mm=None)`), rồi `m02_eave` nhận `wall_top_mm: int | None`:
   rỗng thì chỉ kiểm diềm không cao hơn cốt sàn → lỗi M-02, số liệu `(cốt diềm, cốt sàn)`; `_roof_asks` gọi M-02 khi có
   cốt diềm và cốt tầng, không đòi chiều cao.

## Kết quả

- Bước 8 không còn nhánh "chỉ xuất": mọi lượt so với `docs/contracts/openapi.json`, lệch thì hỏng.
- Diềm nhập thấp hơn (hay bằng) cốt sàn của tầng chưa có chiều cao nay là lỗi M-02 chặn xác nhận; diềm cao hơn sàn mà
  chưa có chiều cao thì vẫn không cảnh báo lệch (chưa biết đỉnh tường).
- Dây API không đổi (không sinh lại `openapi.json`).

## Cổng

| Lượt | Phạm vi | Mã thoát | Ghi chú |
|---|---|---|---|
| test đích qua `run.sh shell` | `packages/domain/drawing_set/tests/`, `tools/tests/test_steps_commands.py`, ruff | 0 | 1263 đạt; 5 test mới hỏng trước khi sửa |
| `run.sh verify --fast` | cổng nhanh | chưa chạy | chạy sau khi mở PR |

Phạm vi kiểm: fast + CI — CI của PR.

## Nợ và việc chưa làm

- NO-804 — Câu FE của M-02 (`AppFront/src/lib/viewmodel/buildingRules.ts`) luôn viết "lệch đỉnh tường <số thứ hai>";
  ca mới của NO-701 (tầng chưa có chiều cao) gửi số thứ hai là **cốt sàn**, nên câu đọc thành "lệch đỉnh tường 3.300
  mm" thay vì "thấp hơn sàn". Nguyên nhân gốc: số liệu M-02 không mang loại số so. Chủ: AppFront (`buildingRules`),
  có thể kèm mã/khoá phân biệt ở BE. P3. Mở.
