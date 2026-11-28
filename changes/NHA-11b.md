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
   chỉ bộ `confirmed` mới có). Mục lưu không còn khớp `FloorStack` → bỏ cả khoá kèm một dòng log (mẫu `frozen_proposal`),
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
`set_building_out(…, stacking)`), `building_read.py` (`stored_stacking`, `read_building` trả bộ ba), `set_router.py`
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
  đây vì `changes/NHA-11a.md` thuộc PR 132.
- NO-680 — Độ dời chỉ áp ở trang 3D (`editor3d`, `pascal-page/bridge`); di động `/m/du-an/:id` và so phiên bản trực
  quan dựng `standardSceneOf` không có `stackShifts` nên tầng trên ở đó vẫn theo phép tự đoán (lệch hợp đồng "mọi đường
  vào một cảnh"). Nguyên nhân: các đường vào đó không đọc bộ hồ sơ. Chủ: AppFront (`screens/system/MobileViewer`,
  `screens/export/VersionHistory`). P3. Mở.
- NO-681 — Không có `revisions` trên dây nên FE không biết độ dời đã cũ: người dùng sửa tầng thì tới lượt quét sau (chu
  kỳ 60 s + lượt chạy tầng) cảnh vẫn áp độ dời tính trên tài liệu cũ; người dùng cũng chưa chỉnh/lưu được độ dời của
  mình (NHA-11a "Để NHA-11b" mục 3, cần chỗ lưu + luật không ghi đè kiểu M-11). Chủ: lát sau (BE + FE). P3. Mở.
- NO-682 — Trang 3D chờ đọc bộ hồ sơ trước khi dựng cảnh (song song với các lượt đọc khác): bộ `confirmed` không có bản
  đóng băng thì route `building` tính lại đề xuất (tới `DEADLINE_S` 12 s) và trang mở chậm theo; chỉ đọc trang đầu N58
  (20 bộ mới nhất). Chủ: AppFront `pascal-page/bridge/stackShifts.ts` (+ BE nếu cần route nhẹ chỉ trả `stacking`). P3. Mở.
