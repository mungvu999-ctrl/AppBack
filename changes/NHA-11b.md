# NHA-11b — kết quả chồng tầng ra dây, FE áp độ dời làm căn ban đầu của tầng trên

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §2.B, §3 nhóm X (X-06 → "Người dùng tự căn"), §5 "Lát chạm hai repo". Nối tiếp
`changes/NHA-11a.md` mục "Để NHA-11b" 1–2. Hai repo: AppBack (nhánh này, xếp trên PR 132) và AppFront
(`feature/nha-11b-stacking-shift`).

## Kế hoạch (viết trước mã)

1. **Dây (BE)**: `SetBuildingOut.stacking?` = map `levelRef` tầng trên → `FloorStackOut {lowerRef, shiftMm?: {x, y},
   confidence, trusted, hits: [mã X], unchecked: [mã X]}`. `shiftMm` vắng khi không trả lời (W2, không `null`).
   `trusted` = có độ dời và không vi phạm X-06 — thuộc tính `FloorStack.trusted` dùng chung với `_store` (R-07).
   Không ra dây: `revisions`, `basis`, `conflict`, `support_basis`, `error`, số liệu của vi phạm.
2. **Đọc**: `building_read.read_building` trả thêm `building.stacking` đã lưu (đọc thô từ dòng bộ, mọi trạng thái;
   chỉ bộ `confirmed` mới có). Mục lưu không còn khớp `FloorStack` → bỏ riêng mục đó kèm một dòng log (mẫu `frozen_proposal`),
   không 500 cho cả màn duyệt.
3. **Test route** `test_set_building_routes.py`: một cặp tin được + một cặp X-06 ra đúng hình dạng; mục hỏng → khoá vắng
   + log; không lưu gì → khoá vắng (đã có `test_no_proposal_is_an_absent_key`).
4. **FE** (PR riêng, gộp trước): nới `SetBuildingSchema` nhận `stacking` tuỳ chọn (vẫn `.strict()`); hàm thuần đổi
   `stacking` + hình của bộ (đích `floorId`) → độ dời tầng trên theo id tầng, **chỉ cặp `trusted`**; `floorDisplayTransformsOf`
   dùng độ dời này thay cho phép căn tự đoán của tầng đó, nối theo phép căn của tầng dưới. Trang 3D (bridge) đọc các bộ
   `confirmed` của dự án lúc mở trang. Chỉ hiển thị: không ghi gì vào dữ liệu tầng, nên không đè chỉnh sửa của người dùng.
5. Không migration, không trường dây khác (lowerRoofs, gợi ý M-14, mã hình giữ nguyên NO-662/NO-670).
   `docs/contracts/openapi.json` do người điều phối xuất lại (bước openapi của CI đỏ tới lúc đó).

## Kết quả

**Dây** (`GET …/drawing-sets/{setId}/building`, khoá mới tuỳ chọn, vắng khi chưa có):

```json
"stacking": {
  "<levelRef tầng trên>": {"lowerRef": "<levelRef tầng dưới>", "shiftMm": {"x": 0, "y": 350},
                           "confidence": 0.79, "trusted": true, "hits": ["X-01"], "unchecked": ["X-03", "X-04", "X-05"]},
  "<cặp X-06>":           {"lowerRef": "…", "confidence": 0.0, "trusted": false, "hits": ["X-06"], "unchecked": ["X-01", "…"]}
}
```

Tệp: `apps/api/drawing_sets/building_schemas.py` (`ShiftMmOut`, `FloorStackOut`, `SetBuildingOut.stacking`,
`set_building_out(…, stacking)`), `building_read.py` (`_stored_entries`, `read_stacking`, `read_building` trả bộ ba), `set_router.py`
(docstring), `stacking.py` (`_store` dùng `FloorStack.trusted`), `packages/domain/drawing_set/stacking.py`
(`FloorStack.trusted`), `tools/contract/strict/houseProposal.ts` (bản ghim chặt cho cổng H1 nhận `stacking`, công tắc tắt
thì không có), test `apps/api/drawing_sets/tests/test_set_building_routes.py` (3 test mới, 1 tham số hoá 3 trường hợp).

**FE** (AppFront `feature/nha-11b-stacking-shift`): `SetBuildingSchema.stacking` (vẫn `.strict()`);
`stackShiftsOf` (chỉ `trusted` + có `shiftMm` + cả hai hình có đích tầng) và `floorDisplayTransformsOf(graph, stackShifts)`
(độ dời thay phép tự đoán của tầng đó, nối theo phép căn của tầng dưới, đi từ dưới lên; kết quả đồng nhất → tầng giữ
nguyên); trang 3D đọc các bộ `confirmed` (N58 → N57 + `building`) lúc mở trang, lỗi → không căn.

## Lệch khỏi prompt

1. `shiftMm` "null" trên dây là **vắng khoá** (W2 của repo: trường tuỳ chọn vắng, không `null`).
2. "Không đè căn tay của người dùng": FE không có chỗ lưu căn tay; độ dời chỉ dùng khi **hiển thị** (giống phép căn
   theo trục sẵn có), không ghi vào dữ liệu tầng, nên chỉnh sửa của người dùng không bị đè. Người dùng sửa tầng → lượt quét
   sau chồng lại trên tài liệu mới (NHA-11a, theo `revisions`). Khoảng trễ giữa hai lượt: NO-681.
3. `tools/contract/strict/houseProposal.ts` sửa thêm (không thuộc danh sách cấm của `CLAUDE.md`) để golden của route này
   không hỏng khi có `stacking`.

## Trạng thái cổng

Phạm vi kiểm: đầy đủ — chạm `packages/domain/**`, `tools/**`, hình dạng dây (R-33b (2), (5)); chạy trên CI.

| Bước | Trạng thái |
|---|---|
| `bash tools/verify/run.sh verify --fast` | chưa chạy (Docker tắt, không khởi động lại theo prompt) |
| `bash tools/verify/run.sh verify` | chưa chạy (Docker tắt) — dựa vào CI (`gh workflow run ci.yml` trên nhánh) |
| `py -3 -m py_compile` các tệp đổi (chỉ kiểm cú pháp, không phải cổng) | đạt (mã thoát 0) |
| CI lượt 46197687982 (`4c216157`…`docs`) | hỏng: `lint` (ruff PT018 ở test mới — đã sửa), `typecheck` chỉ vì bước 8 openapi lệch (mypy --strict đạt); unit, integration, ml, contract, coverage, perf, build: đạt |
| CI bước openapi | hỏng tới khi người điều phối chạy `run.sh openapi` (không sửa tay `openapi.json`) |

## Nợ và việc chưa làm

- NO-650 (NHA-11a) — phần dây + FE căn tầng đã làm ở lát này; còn màn duyệt hiện X-01/02/03/06 và `unchecked`. Ghi ở
  đây vì `changes/NHA-11a.md` thuộc PR 132. **Đã sửa** ở NHA-34 (phần màn: bước "Đã xác nhận" hiện câu X và luật chưa
  kiểm).
- NO-680 — Độ dời chỉ áp ở trang 3D (`editor3d`, `pascal-page/bridge`); di động `/m/du-an/:id` và so phiên bản trực
  quan dựng `standardSceneOf` không có `stackShifts` nên tầng trên ở đó vẫn theo phép tự đoán (lệch hợp đồng "mọi đường
  vào một cảnh"). Nguyên nhân: các đường vào đó không đọc bộ hồ sơ. Chủ: AppFront (`screens/system/MobileViewer`,
  `screens/export/VersionHistory`). P3. Mở.
- NO-681 — ~~Không có `revisions` trên dây nên FE không biết độ dời đã cũ~~ — **phần độ dời cũ đã sửa** ở vòng review:
  route đọc so `revisions`/tầng hiện tại (`stale_uppers`) và hạ mục cũ về `trusted: false`. Còn mở: người dùng chưa
  chỉnh/lưu được độ dời của mình (NHA-11a "Để NHA-11b" mục 3, cần chỗ lưu + luật không ghi đè kiểu M-11). Chủ: lát sau
  (BE + FE). P3. Mở một phần.
- NO-682 — ~~Trang 3D chờ đọc bộ hồ sơ tới 12 s~~ — vòng review: lượt đọc bị cắt sau ngân sách ~2,5 s (quá hạn → không
  căn, không áp muộn). Còn mở: chỉ đọc trang đầu N58 (20 bộ mới nhất); bộ cần tính lại đề xuất (> ngân sách) thì không
  được căn ở lượt mở trang đó — cần route nhẹ chỉ trả `stacking`. Chủ: AppFront `pascal-page/bridge/stackShifts.ts` + BE.
  P3. Mở một phần.
- NO-687 — Review gác cổng AppFront PR 122 (2026-11-29, APPROVE WITH COMMENTS): đã sửa ở `cce31b1b` độ dời vượt
  ±100 m bị bỏ từng mục và "bộ mới nhất thắng" sắp theo `createdAt`. Còn lại: `loadProject` chờ lượt đọc độ dời (tới
  ~2,5 s) trước khi mở cảnh, dù độ dời chỉ là phần tuỳ chọn; mục `stacking` có khoá lạ bị bỏ cả mục (`.strict()`), nên
  BE thêm trường là mất căn kèm một báo lỗi mỗi mục; chưa có test cảnh (`toPascalScene`) với số cụ thể; N58 vẫn được
  gọi mỗi lần mở trang 3D khi cờ tắt (trả rỗng, rẻ). Chủ: AppFront `pascal-page/bridge`. P2. Mở.
- NO-690 — /merge-review BE PR 136 (2026-11-29, APPROVE): (1) bản chặt `tools/contract/strict/houseProposal.ts` để
  `shiftMm` là số nguyên không biên, trong khi AppFront bỏ mục vượt ±100 000 mm (PR 122) — **đã sửa** cùng lượt đổi
  ghim `APPFRONT_SHA` sang `0abcc48d` (PR tài liệu 137). (2) Ghi chú này còn nhắc `stored_stacking` (không có), còn tả
  bỏ cả khoá thay vì bỏ từng mục (mã bỏ từng mục), và bảng cổng cũ. Chủ: NHA-11b. P3. Mở phần (2).
  **Đóng 30/11/2026** (NHA-22): phần (2) sửa ở NHA-22: ghi chú trên nay tả đúng `_stored_entries` và bỏ từng mục.

## Vòng review (2026-11-29)

Điều phối viên gửi 11 mục (8 FE, 3 BE). BE:

1. **Đọc từng mục** (`building_read._stored_entries`): mục hỏng bị bỏ, log `set_stacking_unreadable` kèm `level_ref` và
   `error` (tên loại lỗi); mục lành vẫn ra. Không mục nào đọc được (hay `stacking` không phải map) → khoá vắng.
2. **Độ dời cũ** (NO-681): rẻ — một câu SQL dùng lại `_storeys` của lượt quét. `stacking.stale_uppers` áp đúng luật
   `_stale`: khoá không còn là tầng trên, `lowerRef` khác tầng dưới hiện tại, hay `revisions` khác tài liệu hiện tại →
   mục vẫn ra dây nhưng `trusted: false`. Chỉ chạy khi có mục đọc được.
3. **Test**: một mục lành + một mục hỏng (mục lành cũ vì bộ thử không có tầng → `trusted: false`, `shiftMm` vẫn ra);
   `set_building_out` thuần: X-06 có độ dời → `trusted: false` kèm `shiftMm`, mục đánh dấu hỏng → `trusted: false`
   không `shiftMm`, mục cũ → `false`, mục lành mới → `true`; `stale_uppers` trên Postgres thật (khớp, khoá lạ, tầng
   dưới cùng, `lowerRef` khác, `revision` đổi). Test hình dạng dây thay `stale_uppers` bằng hàm "mọi mục mới" (K23: fake
   cho logic phía trên; đường chính có test DB thật).

FE (AppFront PR 122): xem thân PR. Không có NO mới (≥ 683) — các khoảng còn lại nằm trong NO-680/681/682.

Cổng vòng này: `run.sh verify --fast` chưa chạy (Docker tắt); `py -3 -m py_compile` các tệp đổi đạt. CI 46199574879
(`3a984bf4`): hỏng `lint` (ruff format: thừa một dòng trống trong test — đã sửa) và `typecheck` chỉ vì bước 8 openapi
(mypy đạt); các job khác: xem báo cáo cuối.
