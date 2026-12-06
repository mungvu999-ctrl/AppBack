# Review merge fix/no-884-image-orientation → main

- Ngày: 2026-12-06 · Reviewer: phiên /merge-review độc lập (không phải phiên viết mã) · PR: mungvu999-ctrl/AppBack#197 ·
  Commit đầu nhánh: 58ce6798f88a (`gh pr view 197 --json headRefOid` = `origin/fix/no-884-image-orientation`) · merge-base
  = `origin/main` a596bdc8ead5 (nhánh không lệch `main`).
- Phạm vi review: `git diff origin/main...origin/fix/no-884-image-orientation`: 1 commit, 6 tệp, +400/−2. Mã sản phẩm: `orientation.py`
  mới 212 dòng thô, logic thật khoảng 110 dòng, cộng 11 dòng ở `assess.py`. Chưa tới ngưỡng `MNT-05`.
- Phạm vi kiểm: CI — https://github.com/mungvu999-ctrl/AppBack/actions/runs/47548773616 (`pull_request`, headSha 58ce6798 =
  đầu nhánh, `conclusion: success`). Mọi check của `gh pr checks 197` đều đạt:
  - lint, typecheck, build, perf, contract;
  - unit + 2 shard, integration + 5 shard, ml + 3 shard, coverage;
  - `commits` (run 47548773523), CodeQL (47548773541), bench-replay (47548773547).

  Reviewer không chạy `verify` hay `verify --fast` trên máy (ràng buộc của chủ dự án, R-33b), và không chạy bộ test.
- Độ phủ: lấy từ job `coverage` (145764906811) của đúng lượt CI trên, kết quả `coverage_gate: đạt`.
  - Tổng: dòng 99,38 %, nhánh 97,55 %.
  - Gói bị chạm `packages/vision`: 99,46 % / 97,27 %. `apps/api/quality` (không đổi): 100 % / 100 %.
  - `case_gate`: 114 thao tác, 0 cảnh báo (PR không thêm thao tác).
- Bảng chấm: dùng `git show 5e08d45f^:docs/RULE.md` cho §3/§5, cộng `docs/RULE-CODE.md` trên `origin/main`.
- Hợp đồng FE: reviewer đọc `src/api/schemas/quality.ts` và `useInputQualityGate.ts` của AppFront tại `APPFRONT_SHA`
  190bf3e0 bằng `gh api`. Kết quả ghi ở mục "Đã soát".

## Phạm vi

Thêm mã thứ tám `ORIENTATION_ROTATED` vào `QUALITY_CODES`, nối cuối danh sách:
- mức `attention`, vùng cả ảnh;
- `Finding.metrics = {"orientationDeg": 90.0|270.0}` khi rõ chiều, `{}` khi không rõ chiều.

Phép đo mới nằm ở `packages/vision/quality/orientation.py`: heuristic hướng dòng chữ, không dùng OCR, chạy trên ảnh xám có
cạnh dài ≤ 4.000 px. Ghi nợ mới NO-895/896/897 và đổi trạng thái NO-884 trong `changes/qa2-upload.md`.

Điều kiện dừng sớm: không vướng điều nào.
- Nhánh đã đẩy, PR head trùng `origin`. Có `changes/FIX-NO884.md`.
- Commit đúng mẫu: dòng đầu `feat(quality): warn when a drawing image lies sideways (NO-884)` (≤ 72 ký tự). Khối trailer
  `Prompt: FIX-NO884` + `Co-Authored-By` là đoạn cuối, có dòng trống trước, `%(trailers:key=Prompt)` in ra `FIX-NO884`
  (R-36b). Mã prompt `FIX-NO<n>` theo cùng khuôn các nhánh giải nợ đang mở: FIX-NO873, FIX-NO459, FIX-NO811.
- Không chạm `docs/charter/*`, `openapi.json`, `APPFRONT_SHA`, `uv.lock`, `pyproject.toml`, `tools/**`.
- Không có `pragma`, `noqa`, `type: ignore`, hay `skip`/`xfail` mới.
- Không thêm thư viện: chỉ dùng `cv2` và `numpy`, đã có sẵn trong gói.

## Finding

| # | Mức | ID | Mô tả | Vị trí | Đề xuất |
|---|---|---|---|---|---|
| 1 | P2 | R-34 / LOG-06 | NO-884 được ghi "đóng"/"Đã sửa", nhưng triệu chứng QA-03 ("ảnh xoay 90° chỉ báo nghiêng 0,0°") vẫn còn ở **phần lớn** ảnh nằm ngang. Theo bảng số của chính tác giả: trên tập sạch DN3- 196/288 ảnh (68 %) không được báo; DW- 562/816; dev 592/832. Tác giả có nêu giới hạn này trong báo cáo, kèm việc 180° không tách được. Nhưng không có dòng `NO-` nào **mở** để theo dõi phần còn lại, và docstring module không ghi ngưỡng phát hiện hay đường nâng cấp (R-05). Hệ quả: sổ nợ báo đã giải quyết một lỗi người dùng vẫn gặp khoảng 2/3 số lần. Skill quy định: nợ tác giả đã nêu mà thiếu dòng NO thì xếp P2. | `changes/FIX-NO884.md:57`; `changes/qa2-upload.md:31`; `packages/vision/quality/orientation.py:1-17` | Thêm một dòng `NO-<mới>` (Chủ `packages/vision`, P3, Mở) ghi: tỉ lệ phát hiện đo được (~31 % trên DN3-), 180° không báo, nguyên nhân gốc (heuristic hình học trên chữ dài ở vùng giữa trang), đường nâng (vd. OSD/OCR hướng trang, hay bộ phân loại 4 lớp học từ ảnh render xoay). Đổi NO-884 thành "đã sửa một phần → NO-<mới>". Thêm 1–2 câu R-05 vào docstring module. Mã mới phải tránh các mã đã dùng ở nhánh mở: 888–891, 895–903 và dải 900–929 dành cho M1/M2. |
| 2 | P2 | OPS-03 | Rollback không an toàn với dữ liệu đã ghi. `report_to_json` lưu `ORIENTATION_ROTATED` vào cột jsonb `quality_assessments.report`. Lúc đọc, `_findings_out` sắp xếp bằng `QUALITY_CODES.index(code)` và không có chốt chặn nào. Nếu lùi về bản trước PR này, hoặc API cũ đọc dòng do worker mới ghi trong lúc `compose up` chưa xong, `index` ném `ValueError`. Mọi lượt đọc chất lượng của tầng có phát hiện này khi đó thành 500, cho tới khi đo lại. Lỗ hổng có từ G3-35, nhưng PR này là lần đầu ghi thêm một giá trị mới mà bản cũ không biết. Không xếp P1 vì: chỉ xảy ra khi lùi phiên bản; không mất hay hỏng dữ liệu; sửa tiến hoặc đo lại là khắc phục được. | `apps/api/quality/assessments.py:207` (đọc); `packages/vision/quality/assess.py:51, 188-192` (ghi) | Ở `apps/api/quality`, do chủ module làm: cho khoá sắp chịu được mã lạ, vd. `QUALITY_CODES.index(c) if c in QUALITY_CODES else len(QUALITY_CODES)`, hoặc bỏ mã lạ và ghi log như `report_to_json`. Thêm test đọc một dòng có mã lạ. Trước khi merge, ghi dòng `NO-` (Chủ `apps/api/quality`, P2, Mở) trong `changes/FIX-NO884.md` (R-38), vì PR không được sửa file của module khác (K27). |
| 3 | P3 | R-07 / MNT-03 / PERF-06 | `orientation_gray` chép gần nguyên `working_gray`: `cvtColor` toàn ảnh, so cạnh dài, `INTER_AREA`, chỉ khác hằng số. Hệ quả là mỗi lần `assess` đổi ảnh RGB **độ phân giải gốc** sang xám hai lần. Ở trần 40 MP, mỗi lần cấp phát thêm 40 MB và tốn thêm một lượt `cvtColor`. | `packages/vision/quality/orientation.py:86-94`; `packages/vision/preprocess/geometry.py:56-65`; `assess.py:150, 188` | Tách một hàm dùng chung `downscale_gray(gray, long_edge_px)` trong `preprocess/geometry.py` (cùng chủ `packages/vision`). `assess` đổi sang xám đúng một lần rồi thu về 2.000 px và 4.000 px từ cùng ảnh xám đó. |
| 4 | P3 | TEST-02 / R-14 | Hai luật chống báo nhầm không có test nào giữ: dải bỏ mép 12 % (chính luật được thêm sau khi xem ca nhầm của DW-) và sàn 50 ký tự. Lưới chữ tổng hợp phủ cả trang, nên đặt `_EDGE_BAND = 0` hay `_MIN_LONG_CHARS = 0` thì cả 13 test vẫn đạt. Lần sửa thông số sau có thể làm hỏng đúng ca DW-438/514 mà không bị phát hiện. | `orientation.py:41, 43, 145, 202-205`; `packages/vision/quality/tests/test_orientation.py` | Thêm hai test. (a) Trang đứng có một dải khung tên chữ xoay dọc nằm trong 10 % mép phải: phải cho `quarter_turn is False`, không có `ORIENTATION_ROTATED`. Cùng dải đó đặt ở giữa trang thì kết quả phải đổi. (b) Trang chỉ có ít dòng dọc, dưới 50 ký tự: phải cho `None`. |
| 5 | P3 | R-05 / TEST-02 | Cách báo số đo nhìn chung trung thực: có công bố DW- bị nhiễm, độ phủ thấp, 180° không tách được. Còn bốn chỗ làm người đọc dễ hiểu lạc quan hơn thực tế. (a) Số "không dải mép" (DN3- 3/144, DW- 16/408; phát hiện 43–49 %) đo bằng "đặc trưng mô phỏng", chỉ trên ảnh 0°, mẫu số khác. Vì vậy không so trực tiếp được với bảng xoay thật (0°+180°). (b) Không nói số DN3- không có dải được xem **trước hay sau** khi chốt 12 %, và 12 % có phải chọn từ nhiều giá trị đã quét trên DW- không. Nếu đã quét hoặc đã xem trước, DN3- cũng không còn sạch hoàn toàn. (c) Tiêu đề "0/288 (0 %)": cận trên 95 % khoảng 1 % (quy tắc ba). Hai ảnh 0° và 180° của cùng một trang không độc lập, nên mẫu thật chỉ là 144 trang / 18 bộ. (d) Script đo không nằm trong repo và không được dẫn đường, nên không ai chạy lại được bảng. | `changes/FIX-NO884.md:22-37` | Bổ sung vào `changes/FIX-NO884.md`: thứ tự các bước (chốt thông số → chạy DN3- → xem DW- → thêm dải), các giá trị dải đã thử, cận trên khoảng tin cậy, và đường dẫn hay lệnh của script đo. Script có thể nằm ngoài repo, nhưng phải ghi rõ vị trí. Chạy lại cột "không dải" bằng lượt xoay thật để cùng mẫu số với bảng chính. |
| 6 | P3 | TEST-05 / PERF | Chưa có bằng chứng thời gian cho đường tốn nhất. `test_perf.py` của CI chạy `assess` trên `make_drawing`, ảnh không có chữ. Vì vậy `estimate_orientation` dừng ngay ở `_glyphs` (dưới 20 ký tự). Thời gian ba lượt chuỗi gần như không đổi so với `main` (23,9 s so với 23,6 s), nhưng con số này không nói được gì về nhánh có chữ. Số của tác giả (trung vị 0,09 s, tối đa 0,32 s) đo trên ảnh **render sạch**, không ghi máy đo. Trên ảnh chụp hay ảnh quét, `is_mark` gom mọi đốm nhiễu dưới 0,45 cỡ chữ, rồi `_marks_beside` lặp tới khoảng 48 bước qua toàn bộ đốm đó. | `orientation.py:110, 169-175`; `packages/vision/quality/tests/test_perf.py:84` | Thêm một ca perf: trang chữ dày, xoay 90°, ở 4.000 px, có nhiễu Gauss. Ghi thời gian `estimate_orientation`. Nếu đốm nhiễu làm chậm, chặn `marks` theo diện tích tối thiểu hay theo khoảng cách tới dòng trước khi lặp. |
| 7 | P3 | TEST-03 | `tools/bench/score/case.py:20` coi mọi mã **ngoài** `GENERIC` là tín hiệu "đã báo riêng" (`_signal`). `ORIENTATION_ROTATED` không nằm trong `GENERIC`, nên mỗi lần báo nhầm trên ảnh đứng (0,24–0,49 %) sẽ chấm một lỗi im lặng thành "đã báo". Ca `giong-01` cũng sẽ đạt nhờ "hoặc đã báo". PR không bàn đến phía bench. | `tools/bench/score/case.py:20, 111-120` | Quyết định mã này là cảnh báo ảnh chung hay riêng. Ghi một dòng `NO-` cho chủ `tools/bench` nếu cần thêm vào `GENERIC`, hoặc ghi lý do giữ ngoài. |
| 8 | Nit | MNT-04 | Docstring `QUALITY_CODES` vẫn viết "hai mã cuối thêm cho G3-35", nhưng giờ hai mã đó không còn ở cuối. | `packages/vision/quality/assess.py:55` | Viết lại: "mã 6–7 thêm cho G3-35, mã 8 cho NO-884, đều nối sau…". |
| 9 | Nit | R-01 | Docstring module `orientation.py` dài 17 dòng, vượt khuôn 1–12 dòng. | `orientation.py:1-17` | Chuyển phần số đo hay lịch sử chọn ngưỡng sang `changes/FIX-NO884.md`, giữ ba luật chính. |

## Đã soát, không có finding

**SEC.** Đầu vào chỉ là ảnh đã qua `load_raster` có trần điểm ảnh. Phép đo bị chặn ở 4.000 px. Không có I/O, log hay bí mật.

**CON.** Hàm thuần, không có trạng thái dùng chung. Tham số `@cache` trong test là tuple bất biến, mảng trả ra không bị sửa
(`_rotated` chép, `np.stack`/`hstack` chép), nên chạy song song được.

**LOG.**
- Ảnh rỗng hay không chữ (dưới 20 ký tự): `None`.
- Chia an toàn: `np.maximum(chars, 1)`; `size` ≥ 5; kích thước ảnh nhãn > 0.
- Tâm ký tự rơi vào nền gán nhãn 0, và nhãn 0 bị loại (`is_line[0] = False`).
- Quy ước 90/270 thống nhất giữa docstring, `_top_side`, `_marks_beside` và test (`np.rot90(k=-1)` = xoay theo chiều kim đồng hồ).
- Ca dấu nằm giữa hai dòng cách đều được bỏ đối xứng.
- Ảnh lộn ngược không bị báo, đúng quyết định của phiên điều phối.

**PERF.**
- Đỉnh bộ nhớ thêm ở 4.000 px khoảng 11 MP: hai ảnh nhãn int32, mỗi ảnh khoảng 45 MB, cộng vài mặt nạ 11 MB. Tổng khoảng
  120–150 MB tạm, nhỏ hơn ảnh RGB 40 MP (120 MB) mà `assess` vốn đang giữ.
- `estimate_orientation` chỉ chạy `_top_side` khi ảnh đã được kết luận nằm ngang.
- `assess` chạy trong executor có trần (`apps/api/quality/processing.py`), không chặn vòng sự kiện.
- Trần cả chuỗi 12 s vẫn đạt trong job `perf`.

**RES.** Không có lời gọi ra ngoài.

**DB/API và hợp đồng FE** (kiểm ở AppFront@190bf3e0):
- Ở `ImageQualityFindingSchema`, `code` là `z.string().min(1)` và cố ý không siết theo `IMAGE_QUALITY_FINDING_CODES`.
- Mã lạ rơi vào `default:` của `useInputQualityGate.ts:391-398`, hiện "Phát hiện chưa có mô tả". Mức `attention` không chặn nút
  tiếp tục: `requiresAcknowledgement` chỉ xét `poor`.
- `ImageQualityMeasurementSchema` có `.strict()`, nhưng `report_to_json` **không** đưa `Finding.metrics` lên dây hay vào cột
  `report`. Vì vậy `orientationDeg` không làm H1 đỏ, và cũng chưa được lưu. NO-897 đã ghi việc "lưu vào báo cáo".
- `openapi.json` không đổi.
- Chỉ số của bảy mã cũ giữ nguyên, nên thứ tự sắp ở `_findings_out` và golden của bench (`PERSPECTIVE_DETECTED`) không đổi.
- `test_boundary` đổi 7 → 8 là đúng.

**OBS.** Không có log mới, đúng với hàm thuần.

**TEST.**
- Bốn góc trên trang tổng hợp, chữ số dọc không rõ chiều, ảnh không chữ, hai hướng trộn, tích hợp `assess` (đúng một phát hiện,
  `attention`, `metrics`, `level != good`), và trần cạnh dài.
- Không dùng dữ liệu thật, không phụ thuộc thời gian.
- Fixture `@cache` theo luật PERF-01 của CLAUDE.md.

**MNT.**
- Mọi hàm có docstring tiếng Việt, định danh tiếng Anh.
- `estimate_orientation` có độ phức tạp vòng khoảng 10, chạm trần R-08 nhưng chưa vượt. Các hàm khác ≤ 20 dòng.
- `ink_mask` được dùng lại từ `quality.metrics` (R-06).

**Sổ nợ.**
- NO-895, NO-896, NO-897 đủ năm trường của R-34 (nợ, nguyên nhân gốc, chủ, mức P3, Mở).
- Không trùng mã với `main` (lớn nhất NO-886) hay với các PR đang mở.
- Sửa trạng thái NO-884 ở `changes/qa2-upload.md` theo R-34: đổi trạng thái, không xoá dòng.

## Đánh giá theo câu hỏi của phiên điều phối

1. **Phương pháp và cách báo số.**
   - Bảng chính cộng khớp: 93+2+145 = 240; 42+0+50 = 92; 94+3+157 = 254. Mẫu số đúng bằng 2 × số ảnh.
   - Việc dải mép được chọn sau khi xem DW- **được công bố rõ**: tên tập ghi "đã xem để chọn dải mép", có câu "không còn hoàn
     toàn độc lập", và nói DN3- là tập sạch duy nhất. Như vậy là trung thực.
   - Phần còn thiếu nằm ở finding #5: thứ tự xem DN3-, việc có quét giá trị dải không, khoảng tin cậy, cột "không dải" đo bằng
     phương pháp khác, và script không chạy lại được.
   - Tiêu đề commit chỉ dẫn số của DN3- (0 báo nhầm, 92/288 bắt được). Số này đúng, nhưng nên đọc kèm tỉ lệ bỏ sót 68 %
     (finding #1).
2. **Test tổng hợp.** Phủ tốt bốn góc và các nhánh kết luận. Thiếu test cho hai luật chống báo nhầm (#4). Độ phủ của gói đạt
   (99,46 % / 97,27 %).
3. **Thời gian trong `assess`.** Chấp nhận được so với trần chuỗi 12 s, theo số của tác giả và job perf. Nhưng job perf không
   đi qua nhánh có chữ (#6), và còn một lượt `cvtColor` toàn ảnh bị thừa (#3).
4. **Mã cũ và hợp đồng FE.** An toàn khi đi tiến: FE chịu được mã lạ, dây không đổi, thứ tự mã cũ giữ nguyên. Rủi ro còn lại là
   khi lùi phiên bản (#2) và phía bench (#7).

## Điểm

| Miền | Trọng số | Điểm | Tích |
|---|---|---|---|
| SEC | 25 % | 5 | 1,25 |
| CON | 15 % | 5 | 0,75 |
| LOG | 15 % | 3 (P2 #1) | 0,45 |
| PERF | 10 % | 4 (P3 #3, #6) | 0,40 |
| RES | 10 % | 5 | 0,50 |
| DB, API | 10 % | 5 | 0,50 |
| TEST | 7 % | 4 (P3 #4, #5, #7) | 0,28 |
| OBS, OPS | 5 % | 3 (P2 #2) | 0,15 |
| MNT | 3 % | 4 (P3 #3; Nit #8, #9) | 0,12 |

Tổng: 4,40 / 5

## PHÁN QUYẾT: APPROVE

Không có P0 hay P1, điểm 4,40 ≥ 4,0. Lượt CI đầy đủ xanh trên đúng SHA đầu nhánh 58ce6798. Độ phủ `packages/vision` đạt
99,46 % / 97,27 %. Commit đúng mẫu, không chạm file cấm, không thêm thư viện, hợp đồng FE an toàn khi đi tiến.

**Điều kiện trước khi merge (R-38):**
- Hai P2 phải có dòng `NO-` trong `changes/FIX-NO884.md`:
  - #1: nợ mở cho phần ảnh nằm ngang chưa được báo và 180°, kèm sửa trạng thái NO-884 thành "đã sửa một phần";
  - #2: nợ của `apps/api/quality` về mã lạ khi lùi phiên bản.
- Nếu thêm dòng nợ, đó là một commit mới chỉ đổi tài liệu. CI của PR phải xanh, hoặc `skipped` vì chỉ đổi tài liệu, trên SHA
  mới. Mã sản phẩm không đổi thì không cần review lại.

**Không chặn merge:** P3 #3–#7 nên sửa ở lần tiếp theo chạm `packages/vision/quality`. #5 và #7 chỉ cần bổ sung câu chữ hay
dòng nợ.

Phiên này không merge và không comment lên PR.
