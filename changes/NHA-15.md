# NHA-15 — mã hình và nét mái ra dây N57 (NO-670)

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §5 "Lát chạm hai repo". Trả NO-670 của `changes/NHA-13.md`. Hai repo: AppBack
(nhánh này) và AppFront (`feature/nha-15-view-code-roof-lines`, PR 123, gộp **trước**).

## Kế hoạch (viết trước mã)

1. **Dây (BE)**: `DrawingSetViewOut` thêm hai khoá tuỳ chọn (W2: vắng, không `null`):
   - `viewCode`: chuỗi khác rỗng từ `machine.viewCode`, **chỉ** khi `kind` hiện tại là `section`/`elevation`
     (Nit 4 của review NHA-13: mặt bằng `MẶT BẰNG TẦNG 1-1` cũng ra mã);
   - `roofLines`: `{hint?: "hip", hips, valleys, ridges, lines: [{kind, x1, y1, x2, y2}]}` từ `machine.roofLines` có
     `status: ok`, **chỉ** khi `kind` hiện tại là `roof`. Toạ độ kẹp vào [0, 1] (NHA-13 giữ đường chạm mép khung trong
     dung sai nên có thể lệch nhẹ ra ngoài). Trạng thái khác (`scan`, `degenerate`, `notPdf`, `missing`, `error`) → vắng.
2. **Đọc an toàn**: dữ liệu lưu lạ (thiếu trường, loại đường lạ, toạ độ không phải số, số đếm âm) → khoá vắng + một dòng
   log `set_roof_lines_unreadable`, không 500 cả bộ (mẫu `building_read._stored_entries`).
3. **Test route** `test_set_read_routes.py`: năm hình (bốn loại) → khoá đúng loại, toạ độ kẹp, `hint` vắng khi < 2 hip
   (tên `test_drawing_sets_read_set__C01_…` để mẫu golden mang hai khoá); 15 trường hợp
   không đọc được → vắng, log chỉ khi dữ liệu lạ.
4. **FE** (PR 123): `DrawingSetViewSchema` nhận hai khoá (vẫn `.strict()`), thẻ duyệt hiện "Mã hình". Nét mái chỉ nhận,
   chưa vẽ.
5. `docs/contracts/openapi.json` xuất lại bằng `run.sh openapi` (người điều phối); `tools/contract/APPFRONT_SHA` ghim lên
   commit gộp của PR 123 để bước hợp đồng giải mã mẫu mới bằng schema FE đã nới.

## Không làm

- Không đổi cách đọc mã hình hay nét mái (NO-674, NO-676 giữ nguyên); không đo; không móc `roofLines.hint` vào ráp mái
  (NO-672); không liên kết ký hiệu cắt (NO-673).
- Không vẽ nét mái lên ảnh hình ở FE (NO-692).
- Không migration, không tính lại `roofLines` khi người duyệt đổi loại sang mái (NO-675 giữ nguyên).

## Kết quả

**Dây** (`GET …/drawing-sets/{setId}`, cùng mọi lệnh ghi trả `DrawingSet`), mỗi hình có thể thêm:

```json
"viewCode": "1-1",
"roofLines": {"hint": "hip", "hips": 2, "valleys": 0, "ridges": 1,
              "lines": [{"kind": "hip", "x1": 0.0, "y1": 0.0, "x2": 0.5, "y2": 0.5}]}
```

Tệp: `apps/api/drawing_sets/set_schemas.py` (`RoofLineOut`, `RoofLinesOut`, hai trường của `DrawingSetViewOut`),
`set_read.py` (`_view_code`, `_roof_lines`), test `apps/api/drawing_sets/tests/test_set_read_routes.py` (2 test, một tham
số hoá 15 trường hợp), `packages/domain/drawing_set/set_analysis.py` (chỉ sửa chú thích "chưa lên dây"),
`docs/contracts/openapi.json`, `tools/contract/APPFRONT_SHA`.

**Số đo**: không có. Mã hình và nét mái vẫn **chưa đo** trên đường sản phẩm (NO-671, NO-676); lát này chỉ đưa tín hiệu
đã có lên dây.

## Trạng thái cổng

Phạm vi kiểm: đầy đủ — đổi hình dạng dây, chạm `packages/domain/**` (R-33b (2), (5)); cổng đầy đủ chạy trên CI.

| Bước | Trạng thái |
|---|---|
| `run.sh openapi` | đạt (mã thoát 0) |
| `run.sh verify --fast` | đạt (mã thoát 0; lượt 1 hỏng ruff format, lượt 2 hỏng E501 ở test — sửa; lượt 3: 8 bước đạt, pytest cả bộ 13038 đạt, cov `apps/api/drawing_sets`, `packages/domain`) |
| CI lượt 1 (`e47c7199`, run 46354657459) | hỏng: `ml-shards (1)` treo tới trần 20 phút ở `apps/ml` (diff không chạm; 15 lượt trước đạt) → `ml`, `coverage` hỏng/bỏ; mọi job khác đạt |
| `run.sh verify --fast` lượt 4 (vòng sửa) | đạt (mã thoát 0; 8 bước, pytest 13044 đạt; bước 7 với AppFront @ `98de23f0`) |
| CI lượt 2 (`d3f93717`, run 46359139792) | đạt (mọi job, kể cả `ml`, `contract`, `coverage`: tổng 99,35% dòng / 97,50% nhánh) |
| CI lượt 3 (ghim lại `APPFRONT_SHA`) | chờ |

Lượt 3 của cổng nhanh chạy bước 7 với ghim **cũ** `0abcc48d` (`APPFRONT_SHA` đổi khi lượt đang chạy) và chưa có mẫu golden
mang hai khoá mới (review P2 #1, #2); vòng sửa thêm mẫu golden, nên bước hợp đồng của CI lượt 2 kiểm ghim mới.

`APPFRONT_SHA` từng tạm ghim commit đầu nhánh FE `98de23f0` vì PR 123 chưa gộp (lệnh gộp bị auto mode chặn). Chủ dự án
gộp PR 123 (squash `a0a279ad`, trên AppFront `master`); ghim lại `a0a279ad`. `src/api/schemas/drawingSet.ts` giống hệt
giữa `98de23f0` và `a0a279ad` nên hình dạng dây đã soát không đổi.

## Nợ và việc chưa làm

- NO-670 — **Đã sửa** ở lát này (mã hình và nét mái ra dây N57; FE nhận và hiện mã hình).
- NO-692 — FE nhận `roofLines` nhưng chưa vẽ đường mái chồng lên ảnh hình ở màn duyệt; người duyệt chưa thấy bằng chứng
  hip. Nguyên nhân gốc: lát chỉ nối dây; vẽ chồng cần quy đổi tỉ lệ khung → khung ảnh `object-contain`. Chủ: AppFront
  (`DrawingSetViewCard`). P3. **Đã sửa** 30/11/2026 — AppFront PR 125 (`526ab38d`), đã gộp vào `master`, vẽ nét mái
  máy đọc lên thẻ mái (NHA-18 ghi sổ).
- NO-693 — `tools/contract/APPFRONT_SHA` ghim commit nhánh FE `98de23f0` (AppFront PR 123 chưa gộp); `deploy.yml` dựng ảnh FE
  từ ghim này. Gộp BE trước FE thì FE `master` (schema `.strict()` cũ) không giải mã được bộ có hình mặt cắt/mặt đứng mang
  `viewCode` hay hình mái `status: ok`. Nguyên nhân gốc: lệnh gộp PR 123 bị auto mode chặn. Sửa: gộp PR 123, ghim lại commit
  gộp trên `master`. Chủ: người điều phối. P2. **Đã sửa** 2026-11-30: PR 123 gộp (`a0a279ad`), ghim lại.

- NO-694 — Hai lần gộp ngày 30/11 lệch R-37 (review PR 140, P2): BE 138 gộp ở `b4ca4674`, sau commit sửa regex mà
  phán quyết (ở `de1ad3ac`) chưa soát lại, chỉ CI kiểm; FE 123 (AppFront) gộp không có phiên `/merge-review` riêng, chỉ
  review BE 139 so hình dạng dây với schema FE. Nguyên nhân gốc: người điều phối gộp/nhờ gộp ngay khi CI xanh mà chưa chạy
  lại review cho đúng SHA cuối. Sửa: chạy `/merge-review` hậu kiểm trên `de1ad3ac..b4ca4674` và trên FE 123 (`a0a279ad`);
  từ nay mọi PR (cả AppFront) có phán quyết trên đúng SHA gộp. Chủ: người điều phối. P2. **Đã sửa** 2026-11-30: hậu kiểm
  APPROVE 5,00 cả hai (`docs/reviews/2026-11-30-posthoc-pr138-fix.md`, `…-posthoc-appfront-pr123.md` của bản sao chính,
  ngoài git); cây của commit gộp `6ad653ae` = cây `b4ca4674`, của `a0a279ad` = cây `98de23f0`. Chỉ còn Nit: `VNI-` thu hẹp
  từ `VNI[-_ ]` (tên `VNI Times`/`VNI_Times` lọt, rủi ro thấp — gộp vào NO-691); FE thiếu `.max(64)` cho `lines`.

## Vòng review 1 (2026-11-30)

Phán quyết `docs/reviews/2026-11-30-feature-nha-15-wire-roof-lines.md`: REQUEST CHANGES 4,68 (không P0/P1; chặn bởi CI đỏ
và PR 123 chưa gộp). Đã sửa: P2 #2 (đổi tên test để có mẫu golden, thêm hình mái không `hint`), P3 #3 (trạng thái lạ hay
không phải chuỗi đi đường log; liệt kê trạng thái "không đọc" `_ROOF_UNREAD`, thêm 6 trường hợp), Nit #4, #5 (số trường hợp,
bảng cổng). P2 #1: NO-693, chờ gộp PR 123.

Vòng 2: APPROVE (mã) 4,90; một Nit (#6, bảng CI) sửa cùng commit ghim lại. Gộp chỉ sau PR 123 + ghim lại + vòng 3 ngắn.
