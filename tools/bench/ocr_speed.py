"""Đo tốc độ và ghi đầu ra bước đọc chữ (`RapidOcrReader.read`) trên một thư mục trang PNG.

Chạy ngoài container, trong venv có `onnxruntime-gpu` (ví dụ `F:/runs/handover-20261214/venv312-gpu`), cwd = gốc repo:

    python -m tools.bench.ocr_speed --pages DIR --out OUT.json [--repeat 3] [--device cuda|cpu]

Phiên nhận dạng dựng y như `ml` (`loader._session`, `ML_ORT_THREADS`, providers theo `--device`) trên model ghim
`rapidocrRec` của wheel; bộ dò là `_detector()` của mã đang kiểm. `OUT.json` giữ mọi mục chữ của mọi trang (lượt
đầu) và thời gian từng lượt, để `--compare A.json B.json` đối chiếu đầu ra hai phiên bản mã (F(x) với G(x)).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from tools.bench.console import say


def _load(path: Path) -> Any:
    """Ảnh RGB uint8 của một trang PNG (đường dẫn Unicode được); ảnh hỏng thì thoát."""
    bgr = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        sys.exit(f"không giải được ảnh {path}")
    return np.asarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), dtype=np.uint8)


def _reader(device: str) -> Any:
    """`RapidOcrReader` với phiên nhận dạng dựng y như `ml` trên `device`; xin CUDA mà không có thì thoát."""
    import onnxruntime as ort  # type: ignore[import-untyped]
    import rapidocr_onnxruntime  # type: ignore[import-untyped]

    ort.preload_dlls()  # thiếu bước này thì ORT ngoài container lặng lẽ rơi về CPU
    from apps.ml.runtime import loader
    from apps.ml.runtime.settings import get_ml_settings
    from apps.ml.text.reader import RapidOcrReader

    data = (Path(rapidocr_onnxruntime.__file__).parent / "models/ch_PP-OCRv4_rec_infer.onnx").read_bytes()
    providers = loader.CUDA_PROVIDERS if device == "cuda" else loader.CPU_PROVIDERS
    # Hàm riêng của `loader` có chủ ý: `load_onnx` cần kho + bản ghim, còn đây chỉ cần đúng cấu hình phiên của `ml`.
    session = loader._session(data, get_ml_settings().ml_ort_threads, providers)
    if device == "cuda" and "CUDAExecutionProvider" not in session.get_providers():
        sys.exit("phiên nhận dạng không có CUDAExecutionProvider")
    return RapidOcrReader.from_session(session)


def _items(found: Any) -> list[list[Any]]:
    """Mỗi mục chữ thành `[chuỗi, x_min, y_min, x_max, y_max, tin cậy]` để ghi JSON và so."""
    return [[t.text, t.box.x_min, t.box.y_min, t.box.x_max, t.box.y_max, t.confidence] for t in found]


def run(pages: Path, out: Path, repeat: int, device: str) -> None:
    """Đọc mọi `*.png` trong `pages` `repeat` lần (sau một lượt làm ấm), ghi đầu ra lượt đầu và thời gian ra `out`."""
    reader = _reader(device)
    files = sorted(pages.glob("*.png"))
    reader.read(_load(files[0]))  # làm ấm: phiên ORT, bộ dò, cấp phát CUDA
    result: dict[str, Any] = {"device": device, "repeat": repeat, "pages": {}}
    for path in files:
        image = _load(path)
        times = []
        for _ in range(repeat):
            start = time.perf_counter()
            found = reader.read(image)
            times.append(time.perf_counter() - start)
        result["pages"][path.name] = {"shape": list(image.shape[:2]), "seconds": times, "items": _items(found)}
        say(f"{path.name} {image.shape[1]}x{image.shape[0]} {len(found):4d} mục  {min(times):.3f}s")
    total = [sum(p["seconds"][i] for p in result["pages"].values()) for i in range(repeat)]
    result["total_seconds"] = total
    out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    say(f"tổng {len(files)} trang: {statistics.median(total):.2f}s (trung vị {repeat} lượt)")


def compare(a_path: Path, b_path: Path, conf_eps: float) -> int:
    """So từng trang: chuỗi và hộp phải giống hệt, tin cậy lệch ≤ `conf_eps`. Thoát 1 nếu có trang khác."""
    a = json.loads(a_path.read_text(encoding="utf-8"))["pages"]
    b = json.loads(b_path.read_text(encoding="utf-8"))["pages"]
    bad = 0
    worst = 0.0
    for name in sorted(set(a) | set(b)):
        ia, ib = a.get(name, {}).get("items"), b.get(name, {}).get("items")
        if ia is None or ib is None:
            say(f"{name}: thiếu ở một bên")
            bad += 1
            continue
        same = len(ia) == len(ib) and all(x[:5] == y[:5] for x, y in zip(ia, ib, strict=True))
        delta = max((abs(x[5] - y[5]) for x, y in zip(ia, ib, strict=False)), default=0.0)
        worst = max(worst, delta)
        if not same or delta > conf_eps:
            bad += 1
            say(f"{name}: KHÁC ({len(ia)} với {len(ib)} mục, Δtin cậy tối đa {delta:.2e})")
    digest = hashlib.sha256(json.dumps([a[k]["items"] for k in sorted(a)]).encode()).hexdigest()[:16]
    say(f"{len(a)} trang, {bad} trang khác, Δtin cậy lớn nhất {worst:.2e}, sha đầu ra A {digest}")
    return 1 if bad else 0


def main() -> None:
    """CLI: `--compare A B` thì so hai tệp đầu ra, không thì đo (xem docstring module)."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument("--compare", nargs=2, type=Path)
    parser.add_argument("--conf-eps", type=float, default=0.0)
    args = parser.parse_args()
    if args.compare:
        sys.exit(compare(args.compare[0], args.compare[1], args.conf_eps))
    run(args.pages, args.out, args.repeat, args.device)


if __name__ == "__main__":
    main()
