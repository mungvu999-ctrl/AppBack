# FIX-NO459 — bộ kiểm chữ OCR đầy đủ đọc từ ngoài repo, đóng NO-459 (05/12/2026)

Phiên điều phối giải nợ tồn đọng giao NO-459 (`changes/K-30c.md`) kèm quyết định của chủ dự án.

## Quyết định

Chủ dự án quyết **không** đưa 17 bộ còn lại của bộ kiểm chữ OCR (chữ OCR của bản vẽ bên thứ ba) vào repo: repo công
khai. Ba bộ đã có (`DM-445`, `DM-481`, `DM-528`) giữ nguyên làm hồi quy trong CI. Lát này không commit dữ liệu OCR nào.

## Đã làm

- `packages/domain/drawing_set/tests/test_ocr_corpus.py`: biến môi trường `OCR_CORPUS_DIR` trỏ vào thư mục các tệp
  `<bộ>.json` cùng khuôn với `tests/data/ocr` (sinh bằng `python -X utf8 export.py <ra> <bộ>…` ở
  `F:/runs/dwglab/muc3/ocr_corpus`; đã xuất sẵn 20 bộ ở `F:/runs/dwglab/muc3/ocr_corpus/export`, ba bộ trùng repo giống
  từng byte). Có biến thì:
  - mọi bộ ngoài repo (trừ bộ trùng tên trong repo) qua `test_no_silent_error_in_high_band`;
  - `test_external_corpus_meets_k30c`: ≥ 8 bộ, ≥ 40 mặt bằng, số tầng đúng ≥ 90 % (tiêu chí K-30c).
- Vắng biến (CI) → hai nhóm ca trên là tham số rỗng: pytest bỏ với lý do "empty parameter set", đúng ngoại lệ duy
  nhất `tools/case_gate.py` cho phép (không dùng `pytest.skip` — cổng case cấm ca bị bỏ). Ba bộ trong repo vẫn chạy đủ.
- Biến đặt mà thư mục không có `.json` → lỗi lúc thu thập test (trỏ sai đường không được im lặng thành "không kiểm gì").
- Chạy bộ đầy đủ trên máy: `run.sh shell` không gắn ổ `F:`, nên chép thư mục `export` vào container (vd. tar qua stdin)
  rồi `OCR_CORPUS_DIR=<thư mục> pytest packages/domain/drawing_set/tests/test_ocr_corpus.py`.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.

## Nợ và việc chưa làm

- NO-459 — đóng theo quyết định trên.
