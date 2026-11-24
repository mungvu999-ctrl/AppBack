# `deploy/models` - đưa trọng số đã huấn luyện vào bản triển khai (K-40)

Ảnh `ml` chỉ chứa trọng số ghim của nhà cung cấp (`packages/ml_contracts/pinned.py`: `mitB0`, `mitB1`, `yolov8n`,
`yolov8s`, `rapidocrRec`). Trọng số tự huấn luyện đi đường khác: nạp vào registry (`model_versions`, object dưới
`ml/models/<id>/` trong kho) rồi kích hoạt theo họ. `manifest.json` là bản kê khai cho đường đó; `deploy.sh` gọi
`deploy/scripts/seed_models.sh` với nó sau khi đổi dịch vụ, trước smoke.

**Mặc định `"models": []`: không nạp gì**, pipeline dùng bản đang kích hoạt trong registry (trọng số ghim trong ảnh).
Bản chính thức cho F1 chưa được chọn ở đây: việc đó chờ K-17c (chọn bằng số đo), không thuộc K-40.

## Thêm một bản

Thêm **một dòng** vào `models` (bash đọc từng dòng; nhãn không chứa `"` hay `\`):

```json
{"family": "openingAndFurnitureDetection", "label": "ten-ban", "sha256": "<64 hex>", "weightsFormat": "onnx", "source": "ten-tep.onnx", "license": "AGPL-3.0", "active": true}
```

- `family`: `wallSegmentation` | `openingAndFurnitureDetection` | `dimensionReading`.
- `source`: URL `https://...`, `file:///...`, hoặc tên tương đối so với `APPBACK_MODEL_SOURCE_BASE` (gốc kho riêng, không
  commit vào repo). Trọng số không nằm trong git.
- `active: true`: kích hoạt cho họ sau khi đánh giá xong (cần `onnx`); `false`: chỉ nạp vào registry.
- `license`: ghi giấy phép để G7.1 đọc; bản nguồn phi thương mại/AGPL đủ cho F1, chặn F2.

## Chạy

Cần token quản trị (`APPBACK_ADMIN_TOKEN`, trong môi trường hay `appback.env`; token truy cập có hạn, cấp ngay trước
lúc triển khai). Token không vào đối số lệnh hay log.

```bash
bash deploy/scripts/seed_models.sh            # nạp + kích hoạt, idempotent
bash deploy/scripts/seed_models.sh --check    # chỉ đọc: bản active phải đúng sha manifest (thoát 1 nếu THIẾU/LỆCH)
docker compose run --rm --no-deps api python -m apps.api.admin_ml_registry.cli verify-active
```

- Kiểm sha256 tệp tải về **trước** khi tải lên; lệch thì thoát 1, không ghi gì. Chạy lần hai không ghi gì.
- Đánh giá `failed` hay quá hạn (`SEED_EVAL_TIMEOUT_S`, mặc định 600 giây) thì thoát 1 và **không** kích hoạt.
- `verify-active` (deploy.sh chạy sau seed): mỗi họ đang active dạng `weights_key` phải còn object trong kho và đúng
  sha. Thiếu object thì `ml` không tự tụt về đường cổ điển: lượt `failed` với `MODEL_NOT_FOUND`.
- Lùi: `PUT /api/admin/ml/model-families/<họ>/active` về bản cũ (hoặc sửa manifest rồi seed lại).
