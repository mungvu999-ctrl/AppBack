# NHA-40 — bật bộ hồ sơ cho người dùng thật, đóng NO-805, NO-806, NO-807 (30/11/2026)

Chủ dự án yêu cầu "giải quyết các vấn đề tồn đọng và bật cho người dùng thực tế (hiện có mk tôi thôi)".

## Đã làm

- **Bật `DRAWING_SET_ENABLED`** (§6 câu 7 của `docs/thiet-ke-bo-ho-so.md`: chủ quyết bật). `deploy/compose/env.example`
  đặt `true`; `deploy/compose/base.yml` thêm biến vào `&app-env` (mặc định `false` khi không đặt). Trước đây biến chỉ
  tới container qua `env_file` của prod, nên stack dev/ci/f14 dựng từ `env.example` không bật được (stack `nha10` phải
  chép đè). Mã vẫn mặc định tắt (`settings.py` không đổi). Chặn an toàn giữ nguyên: mái AI chưa được bấm duyệt thì tầng
  không "Sẵn sàng" (M-10; đo 0/7 lọt ở `changes/NHA-10h.md`). Độ đúng mái còn thấp (loại mái đúng 9/20, recall mái dốc
  3/19, `changes/NHA-10h.md`): người dùng sẽ phải sửa mái khá thường xuyên.
- Chưa có máy chủ thật: job `staging` của workflow Deploy tự bỏ qua ("chưa cấu hình"); không có `production`. Bật thật
  = dựng stack từ nhánh này, hay đặt `DRAWING_SET_ENABLED=true` trong `/etc/appback/appback.env` khi có máy chủ.
- **NO-805 đóng**: `_mark_failed` (mái chính `assembly.py` và mái tầng thấp `lower_roofs.py`) gọi `forget_restored`
  trên lịch sử cũ trước khi ghi mục hỏng mang `revision` mới, nên lần phục hồi xảy ra trước lượt hỏng không bị mất.
  Test `test_assemble_sees_a_restore_made_before_a_failed_sweep`.
- **NO-807 đóng**: gốc là `_due` chọn việc ngoài khoá — lượt quét thứ hai có thể chọn sau khi lượt đầu commit
  (`Counter()`) hay hết `lock_timeout` (`DEFERRED`). Test giờ khẳng định bất biến (một mái, một lần ghi, một lượt
  `BUILT`) với mọi thứ tự hợp lệ thay vì ép cả hai lượt `BUILT`.
- **NO-806 đóng (không làm)**: không review bù 12 PR gộp ngày 30/11 — chủ đã chọn bỏ review; mọi PR qua đủ CI bắt buộc
  và CI trên nhánh chính sau gộp xanh.
- Nhãn mái nháp do máy soạn **không** được nâng thành đáp án: dùng máy chấm máy thì số đo vô nghĩa. Số mái trên DN3 vẫn
  chỉ mang tính tham khảo tới khi có người gắn nhãn (§6 câu 2).

## Lệch khỏi R-37

PR 161 gộp ngày 30/11/2026 (`8eacd1b7`, squash) khi CI xanh, **không có phán quyết `/merge-review`**, theo lệnh chủ
"Gộp khi CI xanh" (cùng lựa chọn bỏ review đã ghi ở `changes/NHA-39.md`). Mọi job CI bắt buộc của PR đều qua.

## Trạng thái cổng

Phạm vi kiểm: fast + CI — CI của PR.

| Bước | Trạng thái |
|---|---|
| cổng nhanh (ruff, mypy, lint-imports, pytest 33 tệp bị ảnh hưởng — 840 đạt, openapi) | đạt |
| CI đầy đủ | xem PR |

## Nợ và việc chưa làm

Còn mở, đều chờ dữ liệu hay nhãn, không đóng được bằng mã: NO-740, NO-741, NO-744 (mẫu PDF thật TCVN3/VNI), NO-760
(ngưỡng đo trên bộ thật), NO-790 (nhãn chiều cao tầng trên cùng), NO-751 (độ trễ đọc nét mái trên PDF CAD thật — đo
được từ lượt dùng thật đầu tiên), NO-702 (chưa gặp trên dữ liệu).
