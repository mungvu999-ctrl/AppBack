# NHA-42 — nhận diện đồ đạc mặc định bật (làm lại PR #45 trên `main`)

Chủ dự án duyệt làm lại PR #45 (BENCH3D-FURN-ON, mở 03/11/2026, cũ ~4 tuần) thành nhánh mới.

- `detectFurniture` của cài đặt dự án (N5/N6) mặc định `true`: dự án chưa có dòng (`read.py`) và dòng tạo mới (ORM
  `default`/`server_default`) đều dựng đồ AI. Người dùng vẫn tắt được; có hiệu lực từ lượt xử lý sau.
- Migration mới `r20261130_nha_42` (nối `r20261125_nha_06b`, một head) thay `r20261103_furn_default_on` của #45 (nối
  head cũ, sẽ sinh hai head): chỉ đổi `server_default` sang `true`; dòng `project_settings` đã lưu giữ nguyên giá trị.
- L2-N05: docstring `BuildStepPayload.detect_furniture`, test ghim và `tools/bench/README.md` nay ghi mặc định thống
  nhất `True` (K-20 đã chốt), thay ghi chú "lệch, chờ K-20".
- Không đổi API, hợp đồng (`openapi.json` không nêu mặc định), FE đi PR riêng ở AppFront.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.

| Bước | Trạng thái |
|---|---|
| cổng nhanh 01/12 (ruff, mypy, lint-imports, pytest cả bộ, migrate_check, openapi) | đạt |
| CI đầy đủ | xem PR |

## Nợ và việc chưa làm

Không có.
