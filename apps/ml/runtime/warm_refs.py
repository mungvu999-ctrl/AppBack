"""Trí nhớ "model vừa dùng thật" của từng họ, để lượt làm ấm sau khi `ml` khởi động lại nạp đúng model đó (PERF-14).

`ml` không đọc DB (BE-00 §2.1) nên không biết bản nào đang kích hoạt: `ModelRef` chỉ tới theo payload của từng
task. Mỗi bước suy luận chuẩn bị model xong (`tasks_util.run_step`) ghi ref ấy vào `ML_WARM_REFS_DIR/<họ>.json`;
`apps.ml.warmup` đọc lại ở `worker_process_init`. Đo trên stack thật: bước đồ đạc đầu tiên sau khi `ml` khởi động
lại mất 102 s so với trung vị 21 s vì bản storage đang kích hoạt không được làm ấm.

Mỗi họ **một tệp**, ghi tệp tạm rồi `os.replace`: các tiến trình prefork ghi cùng lúc không để lại tệp dở và
không ghi đè họ của nhau (một tệp chung thì đọc-sửa-ghi làm mất họ của tiến trình kia). Tệp chỉ là gợi ý làm ấm:
ref đọc lại vẫn đi qua `load_onnx` (checksum, luật ONNX không tin), nên tệp sai không đổi được model của lượt thật.
Mọi lỗi đĩa hay nội dung chỉ ghi cảnh báo — nhớ hỏng thì lượt đầu nạp nguội như trước, không gì khác.
"""

import logging
import os
import tempfile
from pathlib import Path
from typing import Final

from apps.ml.runtime.settings import get_ml_settings
from packages.ml_contracts.families import MODEL_FAMILIES, ModelFamily
from packages.ml_contracts.payloads import ModelRef

__all__ = ["REF_MAX_BYTES", "remember_ref", "remembered_refs"]

REF_MAX_BYTES: Final = 4096
"""Trần đọc một tệp ref (`ModelRef` JSON cỡ 300 byte): JSON dài hơn bị đọc cụt nên bị bỏ như tệp hỏng."""

_log: Final = logging.getLogger(__name__)


def _path(family: ModelFamily) -> Path:
    """Tệp ref của một họ; tên họ là hằng của hợp đồng nên không cần kiểm như tên tệp."""
    return Path(get_ml_settings().ml_warm_refs_dir) / f"{family}.json"


def _read(path: Path) -> bytes | None:
    """Tối đa `REF_MAX_BYTES` byte đầu của tệp ref; `None` khi họ chưa có tệp (trạng thái thường, không phải lỗi)."""
    try:
        with path.open("rb") as handle:
            return handle.read(REF_MAX_BYTES)
    except FileNotFoundError:
        return None


def remember_ref(ref: ModelRef) -> None:
    """Nhớ `ref` là model mà họ của nó vừa dùng; dạng cổ điển (không có model) thì quên họ đó.

    Nhớ cả dạng ghim lẫn storage: đổi bản kích hoạt về bản ghim mà không ghi lại thì ref storage cũ nằm đó mãi.
    Không làm gì khi `ML_WARMUP=0` hay bộ giả (không ai đọc lại; test và `ml-train` không ghi đĩa), và không ghi
    khi nội dung đã đúng — hàm chạy sau mỗi bước, tệp chỉ đổi khi bản kích hoạt đổi. `OSError` → cảnh báo.
    """
    settings = get_ml_settings()
    if not settings.ml_warmup or settings.ml_backend == "fake":
        return
    path = _path(ref.family)
    try:
        if ref.is_classic:
            path.unlink(missing_ok=True)
            return
        data = ref.model_dump_json().encode()
        if _read(path) == data:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        # Tên tạm duy nhất (không theo pid): `ml` và `ml-gpu` chung volume có thể trùng pid giữa hai container.
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{ref.family}.", suffix=".tmp")
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except OSError:
        _log.warning("ml_warm_ref_write_failed", extra={"family": ref.family}, exc_info=True)


def remembered_refs() -> dict[ModelFamily, ModelRef]:
    """Ref đã nhớ, theo họ ghi **trong** ref; họ chưa có tệp thì vắng, tệp hỏng hay không đọc được → cảnh báo, bỏ qua.

    `ModelRef` tự kiểm dạng (checksum 64 hex, `weights_key` dưới `ml/models/{version_id}/`, bản ghim có thật);
    model có còn trong kho và khớp checksum hay không là việc của `load_onnx` lúc làm ấm.
    """
    refs: dict[ModelFamily, ModelRef] = {}
    for family in MODEL_FAMILIES:
        try:
            data = _read(_path(family))
            if data is not None:
                ref = ModelRef.model_validate_json(data)
                refs[ref.family] = ref
        except (OSError, ValueError):  # pydantic `ValidationError` là `ValueError`
            _log.warning("ml_warm_ref_unreadable", extra={"family": family}, exc_info=True)
    return refs
