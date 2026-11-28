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
