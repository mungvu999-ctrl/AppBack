import { z } from 'zod';

/**
 * Thân 200 của N52 `GET /api/suggestion-rules` (M2-QL), ghim chặt cho cổng H1.
 *
 * FE ở `APPFRONT_SHA` chưa có `SuggestionRulesWireSchema` (chỉ ở nhánh FE M2 `62fa3cd8`, `spatial.ts`); bản này chép
 * phần kiểm của nó (bỏ `.transform` danh sách → bản đồ, không đổi điều kiện). `kind` lấy đúng `SuggestionKind` của
 * AppBack `apps/api/spatial_read/wire.py`. FE M2 vào master và ghim lại thì đổi mục bản đồ sang schema FE và xoá
 * tệp này (`changes/M2-QL-R.md`).
 *
 * Cấm nới bằng `.passthrough()` (B0-07 [9]).
 */
const SUGGESTION_KINDS = [
  'skirting',
  'wallTile',
  'cornice',
  'casing',
  'sash',
  'railing',
  'cabinetRun',
  'curtain',
  'rug',
  'ceilingLight',
  'item',
  'modelPick',
] as const;

export const SuggestionRulesStrictSchema = z
  .object({
    ruleset: z.string().min(1),
    rulesetSha: z.string().regex(/^[0-9a-f]{64}$/),
    rules: z.array(
      z
        .object({
          id: z.string().regex(/^[A-Z][A-Z0-9]{0,5}$/),
          version: z.number().int().min(1),
          majorSince: z.number().int().min(1),
          kind: z.enum(SUGGESTION_KINDS),
          nameVi: z.string().min(1),
          editor: z.enum(['render', 'mirror', 'list']),
          params: z.record(z.unknown()),
          overridable: z.array(z.string().regex(/^[a-z][A-Za-z0-9]{0,39}$/)),
        })
        .strict(),
    ),
  })
  .strict();
