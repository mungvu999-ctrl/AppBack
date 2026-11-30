# NHA-10h — báo cáo mái riêng: phân bố sai số, ba mốc "trước", số mái im lặng

Thiết kế: `docs/thiet-ke-bo-ho-so.md` §5 dòng NHA-10 ("Báo cáo mái riêng: phân bố sai số, ba mốc 'trước', số mái im
lặng"), chỉ số ở §2.C Câu 8, dữ liệu ở §2.G. Nhánh tách từ `main` (`4b65f15f`). Không chỉnh luật nào của sản phẩm.

- `tools/bench/muc3/roof.py`: thêm hai phần của Câu 8 mà bộ chấm NHA-10a chưa có.
  - Phân bố sai số |dự đoán - đáp án| (m) của cốt chân mái và cốt đỉnh trên các câu đã trả lời: số câu, trung vị,
    P90 theo bậc gần nhất (khoá `error_m`). Sai số tính tới đáp án gần nhất, đúng như luật chấm (chân mái **hoặc** tum).
  - Recall mái dốc tách khỏi accuracy (khoá `pitched`): trong các bộ đáp án dốc hay hỗn hợp, bao nhiêu bộ được đoán
    dốc hay hỗn hợp; tính cho dự đoán và cho cả hai mốc "trước".
  - Hai dòng mới in cuối mỗi khối của bảng chữ. Mọi dòng và khoá cũ giữ nguyên: chấm lại cùng thư mục dự đoán bằng
    `roof.py` của `main` và của nhánh này, bỏ hai phần mới thì 9/9 tệp `--json` và 9/9 bảng chữ trùng từng byte; với
    tờ ghép cũ, tệp `--json` còn trùng từng byte với tệp đã lưu của NHA-10a và NHA-10c.
- Test viết trước mã: `tools/bench/tests/test_muc3_roof.py` (12 hàm test, 23 ca; các hàm cũ sửa theo phán quyết có
  thêm sai số).
- `tools/bench/muc3/README.md`: hai dòng mới của bảng chữ.

## Dữ liệu và cách chạy

- Đáp án: `truth_review/roof_review.json`, 30 bộ Việt Nam (bằng 10, dốc 7, hỗn hợp 12, không rõ 1; 12 bộ đánh dấu
  chắc). Loại mái chấm trên 29 bộ (bỏ bộ "không rõ"), cốt chân trên 28, cốt đỉnh trên 29, recall mái dốc trên 19.
- **Đệm đọc trang mới cho phần test trên `sheets_v3`**: `readings-v3test`, 97 trang của 11 bộ. Chạy như
  `readings-v3dev` của NHA-10a: ảnh `appback-verify:local`, OCR trên **CPU** (onnxruntime 1.30.0, thiết bị CPU),
  model nhận dạng ghim của wheel nạp qua `load_onnx` có kiểm checksum, `BENCH_MUC3_ROOT` trỏ vào gốc tạm
  `F:/runs/dwglab/muc3-v3test` có `sheets` = `sheets_v3`. Vì vậy số trên `sheets_v3` so được với NHA-10a/10c. Mất 78
  phút (lâu hơn dự kiến vì chạy chung máy với hai lượt cổng nhanh). Không tải gì từ mạng.
- **`sheets_v3` không có đủ 30 bộ**: 9/20 bộ test có đáp án mái không có trang nào (DS-348, DS-391, DS-400, DS-439,
  DS-452, DS-454, DS-576, DS-836, DS-autocad-…). Ở cột "30 bộ" chúng bị đếm là **không trả lời** (đúng luật của bộ
  chấm); cột "21 bộ có trang v3" chỉ tính các bộ có ảnh (NO-634).
- Dev trên `sheets_v3` ra đúng từng byte các tệp dự đoán của NHA-10c (`pred-v3dev-10c`), trừ hai tệp chia nhóm.
- Gộp dev + test thành một nhóm bằng script ngoài repo `nha-10h-pooled.py` (gọi `run`/`render` của `roof.py`); số theo
  từng phần ở các tệp `nha-10h-roof-<nguồn>-<all|clean|exposed>.txt|json`. Mọi tệp thô ở `F:/runs/dwglab/muc3-nha00/`
  tiền tố `nha-10h`: dự đoán `nha-10h-pred-v3`, `nha-10h-pred-old`; script `nha-10h-roof.sh`, `nha-10h-compare.py`,
  `nha-10h-silent.sql` (kết quả `nha-10h-silent.txt`), số gộp `nha-10h-pooled.txt|json`.

Nguồn dự đoán, đặt cạnh nhau, không gộp:

- **v3** — đường sản phẩm trên `sheets_v3` (trang khổ A3/A2 đúng phông).
- **tờ ghép** — đường sản phẩm trên tờ ghép cũ `sheets/` (đệm `readings`, 50 tờ của 51 bộ; DS-262 không có tờ).
- **mốc 1** — không có mái; **mốc 2** — luôn đoán mái bằng (mốc phải thắng của Câu 6); **mốc 3** — bộ đoán nghiên cứu
  cũ `pred_roof` (ngoài repo, luật viết trong lúc nhìn chính các bộ này: không phải phép so ngang hàng).

**Sạch và đã lộ:** 27/30 bộ có đáp án mái nằm trong danh sách đã lộ của K-32a. Nhóm sạch chỉ có 3 bộ (DS-255 bằng,
DS-262 dốc, DS-autocad-… dốc; không bộ nào đánh dấu chắc), và DS-autocad-… không có trang `sheets_v3`. **Không kết
luận được gì trên nhóm sạch**; cột "sạch" chỉ để ghi lại. Mọi số trên nhóm đã lộ hay trên 30 bộ là số của dữ liệu đã
bị nhìn.

Ô ghi **đúng/trả lời/tổng** kèm khoảng Wilson 95 % của đúng/tổng (recall: đúng/tổng). Không ô nào được viết là
"đạt": Câu 8 chỉ cho viết khi cận dưới vượt ngưỡng, mà ngưỡng còn chờ sai số nhãn.

## Câu 8 — Đúng dạng mái: accuracy

| Nguồn | 30 bộ | 21 bộ có trang v3 | sạch, 3 bộ | đã lộ, 27 bộ |
|---|---|---|---|---|
| v3 | 9/20/29 [17–49 %] | 9/20/20 [26–66 %] | 2/2/3 [21–94 %] | 7/18/26 [14–46 %] |
| tờ ghép | 9/26/29 [17–49 %] | 6/17/20 [15–52 %] | 1/2/3 [6–79 %] | 8/24/26 [17–50 %] |
| mốc 1: không có mái | 0/0/29 | 0/0/20 | 0/0/3 | 0/0/26 |
| mốc 2: luôn mái bằng | 10/29/29 [20–53 %] | 7/20/20 [18–57 %] | 1/3/3 [6–79 %] | 9/26/26 [19–54 %] |
| mốc 3: `pred_roof` | 12/20/29 [26–59 %] | 8/13/20 [22–61 %] | 2/3/3 [21–94 %] | 10/17/26 [22–57 %] |

Theo phần, v3: dev 3/10/10 [11–60 %] (mốc 2: 3/10), test 6/10/19 [15–54 %] (mốc 2: 7/19; 9 bộ không có trang). Sai
mà chắc (loại mái sai trong câu có độ chắc >= 0,7): v3 và tờ ghép 0/0 ở mọi nhóm; mốc 3 4/13 (30 bộ).

## Câu 8 — Đúng dạng mái: recall mái dốc (báo riêng)

Đáp án dốc hay hỗn hợp; trúng khi dự đoán cũng là dốc hay hỗn hợp (gọi đúng "có phần mái dốc", dù có thể sai loại).

| Nguồn | 30 bộ (19 dốc/hỗn hợp) | 21 bộ có trang v3 (13) | sạch (2) | đã lộ (17) |
|---|---|---|---|---|
| v3 | 3/19 [6–38 %] | 3/13 [8–50 %] | 1/2 [9–91 %] | 2/17 [3–34 %] |
| tờ ghép | 0/19 [0–17 %] | 0/13 [0–23 %] | 0/2 [0–66 %] | 0/17 [0–18 %] |
| mốc 1: không có mái | 0/19 [0–17 %] | 0/13 [0–23 %] | 0/2 [0–66 %] | 0/17 [0–18 %] |
| mốc 2: luôn mái bằng | 0/19 [0–17 %] | 0/13 [0–23 %] | 0/2 [0–66 %] | 0/17 [0–18 %] |
| mốc 3: `pred_roof` | 10/19 [32–73 %] | 7/13 [29–77 %] | 2/2 [34–100 %] | 8/17 [26–69 %] |

Ba câu trúng của v3 (DS-257, DS-262 đúng dốc; DS-292 đáp án hỗn hợp, đoán dốc) đều ở độ chắc 0,4. Đường sản phẩm
không bao giờ ra mái hỗn hợp (NO-612).

**Tách 2 mái / 4 mái / 1 mái: chưa đo — cần nhãn người duyệt (§6 câu 2).** Đáp án chỉ có loại thô.

## Câu 8 — Sai số độ dốc

**Chưa đo — cần nhãn người duyệt (§6 câu 2).** Đáp án không có độ dốc; cả hai nhóm (độ dốc đọc từ chữ / suy ra) đều
chưa có số.

## Câu 8 — Sai số cốt diềm

**Chưa đo — cần nhãn người duyệt (§6 câu 2).** Đáp án không có cốt diềm. Trường gần nhất có đáp án là **cốt chân
mái** (chân mái hoặc chân mái tum, dung sai chấm 0,2 m; ngưỡng mục tiêu của cốt diềm là 0,1 m). Số dưới đây là của
trường đó, không thay cho cốt diềm.

| Nguồn | Nhóm | Đúng/trả lời/tổng | Sai số trên câu đã trả lời: n · trung vị · P90 (m) |
|---|---|---|---|
| v3 | 30 bộ | 8/16/28 [15–47 %] | 16 · 0,25 · 7,45 |
| v3 | 21 bộ có trang v3 | 8/16/19 [23–64 %] | 16 · 0,25 · 7,45 |
| v3 | sạch | 1/2/3 [6–79 %] | 2 · 0,15 · 0,30 |
| v3 | đã lộ | 7/14/25 [14–48 %] | 14 · 0,25 · 7,45 |
| tờ ghép | 30 bộ | 2/14/28 [2–23 %] | 14 · 7,38 · 11,40 |
| tờ ghép | 21 bộ có trang v3 | 0/9/19 [0–17 %] | 9 · 7,50 · 13,60 |
| tờ ghép | sạch | 0/1/3 [0–56 %] | 1 · 5,45 · 5,45 |
| tờ ghép | đã lộ | 2/13/25 [2–25 %] | 13 · 7,50 · 11,40 |
| mốc 3: `pred_roof` | 30 bộ | 18/25/28 [46–79 %] | 25 · 0,00 · 3,50 |
| mốc 3: `pred_roof` | 21 bộ có trang v3 | 12/16/19 [41–81 %] | 16 · 0,00 · 3,40 |
| mốc 3: `pred_roof` | sạch | 1/2/3 [6–79 %] | 2 · 5,00 · 10,00 |
| mốc 3: `pred_roof` | đã lộ | 17/23/25 [48–83 %] | 23 · 0,00 · 3,40 |

Mốc 1 và mốc 2 không trả lời cốt (0/0/28, n = 0). Theo phần, v3: dev 6/8/9 [35–88 %], sai số 8 · 0,00 · 3,00; test
2/8/19 [3–31 %], 8 · 3,30 · 13,60. Đuôi sai số lớn là các bộ máy ra 3,3 m (mọi mặt bằng xếp chung một tầng, ví dụ
DS-250: 3,3 so với 16,9) hay cộng thừa một tầng — cùng nhóm lỗi NO-613 đã ghi.

## Câu 8 — Sai số cốt đỉnh

| Nguồn | Nhóm | Đúng/trả lời/tổng | Sai số: n · trung vị · P90 (m) |
|---|---|---|---|
| v3, tờ ghép | 30 bộ / 21 bộ / sạch / đã lộ | 0/0/29 [0–12 %] / 0/0/20 / 0/0/3 / 0/0/26 | n = 0 |
| mốc 3: `pred_roof` | 30 bộ | 8/10/29 [15–46 %] | 10 · 0,00 · 0,60 |
| mốc 3: `pred_roof` | 21 bộ có trang v3 | 5/7/20 [11–47 %] | 7 · 0,00 · 0,60 |
| mốc 3: `pred_roof` | sạch | 1/1/3 [6–79 %] | 1 · 0,00 · 0,00 |
| mốc 3: `pred_roof` | đã lộ | 7/9/26 [14–46 %] | 9 · 0,00 · 0,60 |

Đường sản phẩm không có nguồn nào cho cốt đỉnh (NO-614), nên không có phân bố để báo. Mốc 1, mốc 2: n = 0.

## Câu 8 — IoU đường bao mái

**Chưa đo — cần nhãn người duyệt (§6 câu 2).** Đáp án không có đường bao.

## Câu 8 — Mái báo "Sẵn sàng" mà sai (mái im lặng, tầng 2)

Đếm chỉ đọc trên stack compose `nha10` (`nha10-postgres-1`, mọi câu trong `BEGIN READ ONLY`, không ghi, không khởi
động lại; stack chạy `main` + hai tệp chép đè của PR 130, xem `changes/NHA-10g.md` ở nhánh
`feature/nha-10g-flat-roof-multi-rect`). Mái đọc từ `floor_documents.document->'layer'->'roofs'`, kết quả ráp từ
`drawing_sets.building->'assembly'`; trạng thái tầng suy theo đúng `apps/api/spatial_read/readiness.py` (lượt
`completed` mới nhất chưa bị thay, cờ `sectionOnly`).

| Đếm | Số |
|---|---|
| Mái do tác vụ ráp dựng (mã `BUILT`) | 10 — 5 lượt chạy của **cùng một bộ** DS-267, mỗi lượt 2 tầng |
| Trong đó còn `source: ai`, `reviewed: false` | 7 |
| Trong đó người dùng đã duyệt (nay `source: human`, `reviewed: true`) | 3 |
| Mái AI chưa duyệt mà tầng đọc ra `ready` | **0/7** [0–35 %] |
| Mái AI trên tầng `sectionOnly` (đường duy nhất tới `ready` trước khi xét mái) | 0/7 |

Cả 7 tầng đều có lượt hoàn tất và không phải tầng mặt cắt, nên `readiness` thêm `roofUnreviewed` và trả
`needsReview`. **Số 0 có được theo cấu trúc** (luật M-10, §2.E), đúng như Câu 8 đã nói: phép đo chỉ bắt lỗi cài đặt,
và lượt này không thấy lỗi nào. Nó không nói gì về độ đúng của mái: 10 mái là 2 vị trí mái của một bộ lặp 5 lần,
chưa có đáp án đường bao để biết mái nào sai, và còn xa mức >= 30 mái sạch mà Câu 8 cần. Các bộ khác không có mái nào
(`ROOF_SHAPE_COMPLEX` 7 tầng / 6 bộ, `NO_WALLS` 3 tầng / 3 bộ — NO-625, NO-626). Đọc mã thấy một khe: `readiness` trả
`ready` cho tầng `sectionOnly` **trước** khi xét mái, nên một mái AI rơi vào tầng mặt cắt sẽ im lặng (NO-635); trên
dữ liệu thật chưa gặp.

## Sai số nhãn giữa hai người gắn nhãn

**Chưa đo — cần nhãn người duyệt (§6 câu 2).** Mới có một người gắn nhãn; ngưỡng nào của Câu 8 cũng chờ số này.

## Đọc kết quả thế nào (không viết "đạt")

1. Loại mái: trên 21 bộ có ảnh, v3 trả lời mọi bộ và đúng 9/20, mốc "luôn mái bằng" 7/20; hai khoảng Wilson chồng nhau
   gần hết, chưa nói được v3 thắng mốc phải thắng. Trên 30 bộ, 9 bộ không có ảnh kéo v3 xuống 9/29 so với 10/29.
2. Recall mái dốc là chỗ accuracy che mất: v3 3/19, tờ ghép 0/19, hai mốc 0/19, mốc 3 10/19.
3. Cốt chân mái: đổi ảnh sang `sheets_v3` kéo trung vị sai số từ 7,38 m xuống 0,25 m (30 bộ), nhưng P90 vẫn 7,45 m:
   khoảng một phần mười câu trả lời lệch hơn hai tầng nhà.
4. Cốt đỉnh: đường sản phẩm 0 câu trả lời; chỉ mốc 3 có số.
5. Nhóm sạch 3 bộ: không kết luận.

## Phạm vi kiểm

- Phạm vi kiểm: fast + CI (lượt CI ghi ở PR). Lát chỉ chạm `tools/bench/muc3/roof.py`, test của nó, README của thước
  và tệp này; không chạm mã sản phẩm, hợp đồng, migration.
- Cổng nhanh (`bash tools/verify/run.sh verify --fast`):
  - lần 1: hỏng bước 3 `mypy --strict` (một dòng test còn dựng phán quyết ba phần tử); bốn bước kia đạt, 910 test;
  - lần 2 sau khi sửa: bước 3 hỏng mà **không in lỗi nào**, lúc chạy chung máy với lượt OCR dài; `mypy --strict` chạy
    riêng trên hai tệp của lát: không lỗi;
  - lần 3, máy rảnh, cùng mã: **đạt** cả 5 bước — ruff format, ruff check, mypy --strict, lint-imports, pytest bị
    ảnh hưởng (50 tệp test, 910 test đạt; độ phủ tập file bị chạm dòng 99,25 % · nhánh 97,22 %). Bước 6/7/8 không
    chạy vì đầu vào không đổi. Cổng đầy đủ để CI chạy.
- Tệp ghi chú này viết xong sau lần 3: không chạy lại cổng (chỉ tài liệu).

- Review (2026-11-29): python-reviewer và pr-test-analyzer không có CRITICAL/HIGH. Đã sửa hai LOW chạm số đo: cốt
  dự đoán NaN/±inf nay là "không trả lời" (trước đó tính là đã trả lời mà sai và làm hỏng trung vị/P90); `type` không
  phải chuỗi không làm bộ chấm ném lỗi. Có test cho cả hai. Số trong ghi chú này không đổi: không tệp dự đoán nào chứa
  NaN hay `type` lạ. Cổng nhanh sau khi sửa: đạt năm bước (ruff format, ruff check, mypy --strict, lint-imports,
  pytest 50 tệp). Để nguyên: `pitched` mang độ tin của loại nên JSON có số "sai mà chắc" cho trường này (không in ở
  bảng chữ); phần định dạng của `_errors`/`render` lặp một ít.

## Nợ và việc chưa làm

- NO-612, NO-613, NO-614, NO-615, NO-616 (`changes/NHA-10a.md`) còn mở; báo cáo này cập nhật số của chúng, không đóng.
- NO-634 — 9/20 bộ test có đáp án mái không có trang `sheets_v3` (DS-348, DS-391, DS-400, DS-439, DS-452, DS-454,
  DS-576, DS-836, DS-autocad-…), nên báo cáo mái trên ảnh tốt chỉ phủ 21/30 bộ; cột 30 bộ đếm 9 bộ đó là không trả
  lời. Cần dựng trang `sheets_v3` cho các bộ này (`make_sheets_v3.py` ngoài repo; `render_vn` đã có ảnh của ít nhất
  DS-348, DS-391, DS-400, DS-439, DS-576) rồi đọc lại đệm. Một phần của NO-616. Chủ: lát thước. P2. Mở.
- NO-635 — `readiness` (`apps/api/spatial_read/readiness.py`) trả `ready` cho tầng có `sectionOnly` trước khi xét
  `roofUnreviewed`: mái AI chưa duyệt nằm trên tầng mặt cắt sẽ là mái im lặng. Trên stack `nha10` chưa gặp (0/7). Cần
  quyết: tầng mặt cắt không được mang mái (chặn ở ráp) hay luật mái xét trước. Chủ: `spatial_read` / `drawing_sets`.
  P3. **Đã sửa** ở NHA-26 (luật mái xét trước `sectionOnly`; `changes/NHA-26.md`).
- NO-636 — Bốn chỉ số của Câu 8 (sai số độ dốc, sai số cốt diềm, IoU đường bao, tách 2 mái / 4 mái / 1 mái) và sai số
  nhãn giữa hai người gắn nhãn chưa đo được: `roof_review.json` không có các trường đó và mới một người gắn nhãn. Cần
  nhãn chi tiết (thiết kế §6 câu 2, NHA-10b). Chủ: chủ dự án (người gắn nhãn) + NHA-10b. P2. Mở.
- NO-637 — Số mái im lặng chỉ có mẫu 10 mái, đều của DS-267 lặp 5 lượt; Câu 8 cần >= 30 mái sạch. Cần có mái trên
  các bộ khác (NO-625, NO-626) và lượt chạy trọn tầng 2 có hệ thống. Chủ: NHA-10b. P2. Mở.
- NO-638 — Gộp dev + test và nhóm "bộ có trang v3" làm bằng script ngoài repo (`nha-10h-pooled.py`) vì `roof.py`
  chỉ in theo phần của `split.json`. Lát sau cần lại thì thêm tuỳ chọn gộp vào `roof.py`. Chủ: lát thước. P3.
  **Đã sửa** ở NHA-33: `roof.py --part all`; nhóm "bộ có trang v3" = `--part all` với `--split-file` chỉ liệt kê các bộ đó.
