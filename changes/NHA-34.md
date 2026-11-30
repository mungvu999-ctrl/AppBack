# NHA-34 — kết quả ráp mái và mái tầng thấp ra dây `GET …/building` (NO-595, NO-600, NO-627, NO-662, NO-650)

Lát hai repo theo mẫu NHA-11b / NHA-15: AppFront (`feature/nha-34-assembly-wire`, PR 131) mở **trước**, AppBack (nhánh
này) ghim `tools/contract/APPFRONT_SHA` vào đầu nhánh FE.

## Kế hoạch (viết trước mã)

1. **Dây (BE)**: `SetBuildingOut` thêm hai khoá tuỳ chọn (W2: vắng, không `null`):
   - `assembly`: `{<levelRef tầng mang mái>: {code, hits}}` từ `building.assembly`;
   - `lowerRoofs`: `{<levelRef tầng dưới>: {code, hits, upperRef}}` từ `building.lowerRoofs`.
   `code` là `AssemblyCode`, `hits` chỉ còn mã luật (M-04, gợi ý M-14). Không ra dây: bộ ba `runId`/`revision`/
   `heightMm`, `levelId`, `fingerprint`, `roofIds`, `userRemoved`, `stackRevisions`, `shiftMm`, `error`, số liệu luật.
2. **Đọc an toàn** (mẫu `_stored_entries`): `_stored_entries` nhận mô hình và tên log; mục hỏng bị bỏ kèm một dòng
   `set_assembly_unreadable` / `set_lower_roofs_unreadable` (`level_ref`, loại lỗi); không phải map hay không mục nào
   đọc được → khoá vắng. Không 500.
3. **NO-600**: `FloorAssembly` (và `LowerRoof` kế thừa) bỏ qua khoá lạ (`extra="ignore"`); `settle` bước 2: mái máy
   dựng còn đó, chưa sửa, mà chưa có dấu vân lần ghi trước → lấy dấu vân của chính mái đó làm mốc (khớp tường →
   `BUILT`, lệch → `ROOF_STALE`) và lưu lại cho lượt sau.
4. **Test trước**: miền (`test_assembly.py`: khoá lạ đọc được, thiếu trường vẫn hỏng; NO-600 hai dạng "chưa có lịch
   sử"); route DB thật (`test_set_building_routes.py`: dây đúng hình dạng — tên `__C01_assembly` để mẫu golden mang hai
   khoá; mục hỏng + khoá lạ + `lowerRoofs` không phải map; map rỗng → vắng).
5. **Hợp đồng**: `run.sh openapi` → `docs/contracts/openapi.json`; `tools/contract/strict/houseProposal.ts` thêm hai
   khoá (mã kết quả là enum đủ 11 mã, mã luật M-04/M-14); `APPFRONT_SHA` ghim đầu nhánh FE.
6. **FE** (PR 131): `SetBuildingSchema` (vẫn `.strict()`) nhận hai khoá, giải từng mục như `stacking`; bước "Đã xác nhận
   bộ hồ sơ" hiện câu theo tầng: mái chính, mái tầng thấp + M-14, X-01/02/03/06 và luật chưa kiểm.

## Không làm

- Không lọc mục ráp cũ (tầng đã xoá/loại sau lượt ráp) như `stale_uppers` của chồng tầng (NO-801).
- Không đưa số liệu luật (M-04: cốt đọc / cốt tính) lên dây; câu FE không có số (NO-802).
- Không đổi lượt ráp, không migration, không tự đọc lại màn FE khi lượt ráp xong (NO-800).
- Mái AI **đã sửa** mà chưa có lịch sử vẫn ra `ROOF_STALE` (không biết hình lúc máy dựng; NO-803).

## Kết quả

**Dây** (`GET /api/projects/{project_id}/drawing-sets/{set_id}/building`, chỉ bộ `confirmed` có hai khoá này):

```json
"assembly": {"dsv_top": {"code": "BUILT", "hits": ["M-04"]}, "dsv_upper": {"code": "ROOF_SHAPE_COMPLEX", "hits": []}},
"lowerRoofs": {"dsv_ground": {"code": "SHIFT_UNTRUSTED", "hits": ["M-14"], "upperRef": "dsv_upper"}}
```

Tệp: `apps/api/drawing_sets/building_schemas.py` (`FloorAssemblyOut`, `LowerRoofOut`, `_assembly_out`, hai trường của
`SetBuildingOut`), `building_read.py` (`_stored_entries` tổng quát, `_read_entries`, `read_building` trả thêm hai map),
`packages/domain/drawing_set/assembly.py` (NO-600), test `test_set_building_routes.py` (3 test), `test_assembly.py`
(1 test mới, 1 test sửa: khoá lạ nay đọc được), `docs/contracts/openapi.json`, `tools/contract/strict/houseProposal.ts`
(refine "tắt thì chỉ có `enabled`"), `tools/contract/APPFRONT_SHA` → `ef965fa3` (đầu nhánh FE PR 131 sau khi gộp
`origin/master` `fa59b23e`; commit tính năng FE là `4e4dbc3d`).

FE (AppFront PR 131, commit tính năng `4e4dbc3d`, đầu nhánh `ef965fa3`): `setBuilding.ts`, `lib/viewmodel/setBuildingAssembly.ts` (mới), `buildingRules.ts`
(M-04, M-14, X-01/02/03/06, tên ngắn X-01…X-06), `DrawingSetReview.container.tsx` (`ConfirmedStep`),
`DrawingSetStatusViews.tsx`, `useHouseBlock.ts` (`results`). Chữ thường, không màu "đã xác minh" (A5).

**Số đo**: không có; chưa chạy trên bộ thật.

## Trạng thái cổng

Phạm vi kiểm: đầy đủ — đổi hình dạng dây, chạm `packages/domain/**` (R-33b); cổng đầy đủ chạy trên CI.

| Bước | Trạng thái |
|---|---|
| `run.sh openapi` | đạt (mã thoát 0) |
| `run.sh verify --fast` (AppBack) | GATE_BE |
| `pnpm verify:fast` (AppFront, `4e4dbc3d`) | đạt (mã thoát 0; lượt 1 hỏng typecheck + 1 test — sửa; lượt 2: 28 tệp / 415 test đạt) |
| CI AppBack / AppFront | chờ |

## Nợ và việc chưa làm

- NO-595, NO-627, NO-662, NO-650 (phần màn) — **Đã sửa** ở NHA-34. NO-600 — **Đã sửa** ở NHA-34 (trừ NO-803).
- NO-800 — Bước "Đã xác nhận" đọc `…/building` một lần lúc mở; lượt ráp chạy theo chu kỳ (~60 s) sau N60 nên ngay sau
  khi bấm xác nhận thường chưa có câu nào; phải mở lại bộ. Gốc: không có tín hiệu "lượt ráp xong" cho FE. Sửa: đọc lại
  theo nhịp ngắn tới khi có `assembly`, hay đẩy qua kênh realtime. Chủ: AppFront (`ConfirmedStep`). P3. Mở.
- NO-801 — Mục `assembly`/`lowerRoofs` của tầng đã bị xoá/loại hay không còn là tầng mang mái vẫn ra dây (không lọc như
  `stale_uppers`). Gốc: lượt ráp không dọn mục mái chính cũ. Chủ: AppBack (`building_read`). P3. Mở.
- NO-802 — Câu M-04 không có số (cốt đọc, cốt tính) vì dây chỉ mang mã luật. Sửa: đưa `values` lên dây khi cần. Chủ:
  BE + FE. P3. Mở.
- NO-803 — Mái AI đã **sửa** trên tầng chưa có lịch sử ráp vẫn ra `ROOF_STALE` dù tường có thể chưa đổi. Gốc: không biết
  hình lúc máy dựng. Chủ: `packages/domain/drawing_set/assembly.py`. P3. Mở.
