import { z } from 'zod';

/**
 * Thân 200 của `GET /api/projects/{project_id}/floors/{floor_id}/drawing/removal` (NO-885), ghim chặt cho cổng H1.
 *
 * FE chưa có schema cho route này (hộp xác nhận "N chỗ sửa tay sẽ mất" là việc của phiên FE), nên golden giải bằng
 * bản strict của harness: đúng một khoá `manualEditCount`, số nguyên ≥ 0. Thay bằng schema FE khi FE có.
 *
 * Cấm nới bằng `.passthrough()` (B0-07 [9]).
 */
export const DrawingRemovalStrictSchema = z
  .object({
    manualEditCount: z.number().int().min(0),
  })
  .strict();
