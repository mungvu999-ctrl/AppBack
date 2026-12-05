import { z } from 'zod';

import { isoInstantSchema } from '@/api/schemas/common';

/**
 * Thân 200/202 của N49 `POST …/model-exports` và N50 `GET …/model-exports/latest` (M1-01), ghim chặt cho cổng H1.
 *
 * FE ở `APPFRONT_SHA` chưa có `src/api/schemas/modelExport.ts` (chỉ ở nhánh FE M2 `62fa3cd8`); bản này chép đúng
 * `ModelExportSchema` ở đó để golden vẫn được giải. FE M2 vào master và ghim lại thì đổi mục bản đồ sang schema FE
 * và xoá tệp này (`changes/M2-QL-R.md`).
 *
 * Cấm nới bằng `.passthrough()` (B0-07 [9]).
 */
const SnapshotRevisionSchema = z
  .object({ levelId: z.string().min(1), levelName: z.string(), revision: z.number().int().nonnegative() })
  .strict();

const ModelExportIssueSchema = z
  .object({
    severity: z.enum(['minor', 'major', 'critical']),
    reason: z.string().min(1),
    count: z.number().int().positive(),
  })
  .strict();

export const ModelExportStrictSchema = z
  .object({
    id: z.string().regex(/^mex_[0-9A-HJKMNP-TV-Z]{26}$/),
    status: z.enum(['queued', 'running', 'done', 'failed', 'superseded']),
    quality: z.enum(['ready', 'degraded', 'blocked']).optional(),
    stale: z.boolean(),
    fingerprint: z.string().min(1),
    currentFingerprint: z.string().min(1),
    snapshotRevisions: z.array(SnapshotRevisionSchema),
    counts: z.record(z.string(), z.number().int().nonnegative()),
    issues: z.array(ModelExportIssueSchema),
    createdAt: isoInstantSchema,
    startedAt: isoInstantSchema.optional(),
    endedAt: isoInstantSchema.optional(),
    failureCode: z.string().min(1).optional(),
    glbBytes: z.number().int().nonnegative().optional(),
  })
  .strict()
  .refine((row) => (row.quality !== undefined) === (row.status === 'done'), {
    message: 'quality chỉ có khi lần xuất đã xong',
    path: ['quality'],
  })
  .refine((row) => (row.failureCode !== undefined) === (row.status === 'failed'), {
    message: 'failureCode chỉ có khi lần xuất hỏng',
    path: ['failureCode'],
  });
