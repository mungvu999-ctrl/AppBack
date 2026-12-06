import { z } from 'zod';

import { isoInstantSchema } from '@/api/schemas/common';

/**
 * Thân 200/202 của N62 `POST /api/projects/{project_id}/model-exports` và N63 `GET …/model-exports/latest` (M1-01),
 * ghim chặt cho cổng H1 (W16).
 *
 * FE chưa có schema cho các route này (phiên FE M1 làm sau khi hợp đồng ổn), nên golden giải bằng bản strict của
 * harness — cũng là hợp đồng FE chép theo. `quality` chỉ có khi `done`, `failureCode` chỉ khi `failed`; trường không
 * có giá trị thì vắng khoá, không `null` (W2). Thay bằng schema FE khi FE có.
 *
 * Cấm nới bằng `.passthrough()` (B0-07 [9]).
 */
const MODEL_EXPORT_STATUSES = ['queued', 'running', 'done', 'failed', 'superseded'] as const;
const MODEL_EXPORT_QUALITIES = ['ready', 'degraded', 'blocked'] as const;
const MODEL_EXPORT_SEVERITIES = ['minor', 'major', 'critical'] as const;

const SnapshotRevisionStrictSchema = z
  .object({ levelId: z.string().min(1), levelName: z.string(), revision: z.number().int().nonnegative() })
  .strict();

const ModelExportIssueStrictSchema = z
  .object({
    severity: z.enum(MODEL_EXPORT_SEVERITIES),
    reason: z.string().min(1),
    count: z.number().int().positive(),
  })
  .strict();

export const ModelExportStrictSchema = z
  .object({
    id: z.string().regex(/^mex_[0-9A-HJKMNP-TV-Z]{26}$/),
    status: z.enum(MODEL_EXPORT_STATUSES),
    quality: z.enum(MODEL_EXPORT_QUALITIES).optional(),
    stale: z.boolean(),
    fingerprint: z.string().min(1),
    currentFingerprint: z.string().min(1),
    snapshotRevisions: z.array(SnapshotRevisionStrictSchema),
    counts: z.record(z.string(), z.number().int().nonnegative()),
    issues: z.array(ModelExportIssueStrictSchema),
    createdAt: isoInstantSchema,
    startedAt: isoInstantSchema.optional(),
    endedAt: isoInstantSchema.optional(),
    failureCode: z.string().min(1).optional(),
    glbBytes: z.number().int().nonnegative().optional(),
  })
  .strict()
  .refine((row) => (row.quality !== undefined) === (row.status === 'done'), {
    message: 'quality chỉ có khi lượt xuất đã xong',
    path: ['quality'],
  })
  .refine((row) => (row.failureCode !== undefined) === (row.status === 'failed'), {
    message: 'failureCode chỉ có khi lượt xuất hỏng',
    path: ['failureCode'],
  });
