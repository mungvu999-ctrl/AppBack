# QA2-SHARE-SEC — đổi vai thành viên, hạn mức tạo dự án, bật telemetry bản web

- SHR-02: `PATCH /api/projects/{project_id}/members/{user_id}` (`members_update_member`), thân `{"role": "engineer"|"viewer"|null}`,
  cổng `project.settings.edit`, trả `UserOut` có `projectRole` mới; giữ bất biến người sửa cuối như N4 (422 `MEMBER_LAST_EDITOR`).
  Kind nhật ký mới `member.role_change` (mỗi `op` có `logged = true` cần đúng một kind). Đếm dòng hợp đồng 112 → 113, logged 31 → 32.
- `docs/contracts/openapi.json` xuất lại bằng `run.sh openapi` như PR #176 (QA-BE); `tools/contract/schema-map.ts` thêm mục SHR-02.
- SEC-11: #25 tạo dự án có hạn mức theo người `PROJECT_CREATE_RATE_LIMIT`/`PROJECT_CREATE_RATE_WINDOW_S` (mặc định 60 / 3600 s,
  cùng mức N3), quyền trước hạn mức; case C11.
- LOG-01: `deploy/docker/web.Dockerfile` dựng AppFront với `VITE_TELEMETRY_ENABLED=true`.

## Nợ và việc chưa làm

- Không có.
