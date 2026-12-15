"""Làm ấm `ml` (PERF-03 P3, PERF-14): tắt được bằng `ML_WARMUP=0`, lỗi không làm chết worker, lượt giả chạy thật,
model lượt thật vừa dùng (ref nhớ) được nạp sau cùng qua `load_onnx` thật."""

import logging
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Final

import onnx
import onnxruntime as ort  # type: ignore[import-untyped]  # onnxruntime 1.30 không có py.typed
import pytest
from onnx import TensorProto, helper

from apps.ml import warmup
from apps.ml.runtime import warm_refs
from apps.ml.runtime.errors import MODEL_CHECKSUM_MISMATCH, MODEL_NOT_FOUND
from apps.ml.runtime.loader import clear_session_cache, load_onnx
from apps.ml.runtime.settings import reset_ml_settings_cache
from apps.ml.runtime.tests.helpers import add_model, enable_warm_refs, put_sync, storage_ref, used_pinned_ref
from apps.ml.runtime.warm_refs import remember_ref
from packages.core.clock import SystemClock
from packages.messaging.tasks import runner
from packages.ml_contracts.payloads import ModelRef
from packages.ml_contracts.pinned import PINNED
from packages.storage.local import LocalDiskStorage

OBJECTS: Final = "openingAndFurnitureDetection"


def _identity_session() -> ort.InferenceSession:
    """Phiên ORT nhỏ `Identity` có trục lô và trục rộng động, như model rec của OCR."""
    x = helper.make_tensor_value_info("x", TensorProto.FLOAT, ["N", 3, "W"])
    y = helper.make_tensor_value_info("y", TensorProto.FLOAT, ["N", 3, "W"])
    graph = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g", [x], [y])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    onnx.checker.check_model(model)
    return ort.InferenceSession(model.SerializeToString(), providers=["CPUExecutionProvider"])


@pytest.fixture
def warm_refs_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Làm ấm và trí nhớ ref bật, thư mục ref tạm của riêng test."""
    return enable_warm_refs(monkeypatch, tmp_path)


@pytest.fixture
def warm_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, warm_refs_dir: Path) -> Iterator[LocalDiskStorage]:
    """Bật làm ấm (`warm_refs_dir`), `ML_MODELS_DIR` tạm có tệp `yolov8n.onnx`, kho đĩa thật rỗng, cache phiên sạch."""
    monkeypatch.setenv("ML_MODELS_DIR", str(tmp_path))
    (tmp_path / "yolov8n.onnx").write_bytes(b"\x08")
    storage = LocalDiskStorage(tmp_path / "objects", SystemClock(), None)
    monkeypatch.setattr(warmup, "infer_context", lambda: SimpleNamespace(storage=storage))
    monkeypatch.setattr(warmup, "_warm_ocr_detector", lambda: None)
    clear_session_cache()
    yield storage
    clear_session_cache()


class Loads:
    """Thay `warmup.load_onnx`: ghi lại `ModelRef` được xin theo thứ tự, trả một phiên nhỏ thật."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Gắn vào `warmup` ngay khi dựng."""
        self.refs: list[ModelRef] = []
        self.session = _identity_session()
        monkeypatch.setattr(warmup, "load_onnx", self)

    async def __call__(self, _storage: object, ref: ModelRef, *, models_dir: Path) -> ort.InferenceSession:
        """Chữ ký của `load_onnx` mà `warm_up` gọi."""
        self.refs.append(ref)
        return self.session


def test_dummy_feed_fills_dynamic_axes() -> None:
    """Trục lô động → 1, trục khác động → `DYNAMIC_DIM`, trục cố định giữ nguyên."""
    feed = warmup.dummy_feed(_identity_session())
    assert feed is not None
    assert feed["x"].shape == (1, 3, warmup.DYNAMIC_DIM)


@pytest.mark.usefixtures("warm_env")
def test_warm_up_is_off_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """`ML_WARMUP=0` (mặc định của test, CI, `ml-train`): không nạp gì, không chạy gì — kể cả ref đã nhớ từ trước."""
    remember_ref(storage_ref(b"walls"))
    monkeypatch.setenv("ML_WARMUP", "0")
    reset_ml_settings_cache()
    loads = Loads(monkeypatch)
    called: list[str] = []
    monkeypatch.setattr(warmup, "_warm_ocr_detector", lambda: called.append("ocr"))
    assert warmup.warm_up() == []
    assert (loads.refs, called) == ([], [])


@pytest.mark.usefixtures("warm_env")
def test_warm_up_loads_pinned_and_runs_a_dummy_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    """Chưa nhớ gì (volume mới): bản ghim có tệp ONNX nạp qua `load_onnx` với checksum ghim."""
    loads = Loads(monkeypatch)
    assert warmup.warm_up() == ["yolov8n", "ocrDetector"]
    assert [ref.pinned_name for ref in loads.refs] == ["yolov8n"]
    assert loads.refs[0].checksum_sha256 == PINNED["yolov8n"].onnx_sha256


@pytest.mark.usefixtures("warm_env")
def test_warm_up_loads_remembered_refs_last(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ref nhớ của họ khác nạp **sau** bản ghim: LRU 3 phiên của `load_onnx` giữ lại model lượt thật sẽ xin."""
    walls = storage_ref(b"walls")
    remember_ref(walls)
    loads = Loads(monkeypatch)
    assert warmup.warm_up() == ["yolov8n", str(walls.version_id), "ocrDetector"]
    assert [ref.pinned_name for ref in loads.refs[:1]] == ["yolov8n"]
    assert loads.refs[1:] == [walls]


@pytest.mark.usefixtures("warm_env")
@pytest.mark.parametrize("pinned", [False, True], ids=["storage", "pinned"])
def test_warm_up_remembered_ref_replaces_the_pinned_models_of_its_family(
    monkeypatch: pytest.MonkeyPatch, pinned: bool
) -> None:
    """Họ đã có ref nhớ (storage hay ghim) thì chỉ ref đó được nạp: bản ghim khác của họ không ai dùng, chỉ đẩy phiên
    đang dùng khỏi LRU. Ref ghim vào log bằng tên ghim, ref storage bằng `version_id`."""
    objects = used_pinned_ref() if pinned else storage_ref(b"objects", family=OBJECTS)
    remember_ref(objects)
    loads = Loads(monkeypatch)
    assert warmup.warm_up() == ["yolov8n" if pinned else str(objects.version_id), "ocrDetector"]
    assert loads.refs == [objects]


def test_warm_up_remembered_ref_goes_through_load_onnx_into_the_session_cache(
    warm_env: LocalDiskStorage, tmp_path: Path
) -> None:
    """`load_onnx` thật: ref nhớ được kiểm checksum, nạp, chạy lượt giả; lượt thật sau đó trúng cache, không đọc kho."""
    data = add_model().SerializeToString()
    walls = storage_ref(data)
    put_sync(warm_env, str(walls.weights_key), data)
    remember_ref(walls)
    assert warmup.warm_up() == [str(walls.version_id), "ocrDetector"]
    empty = LocalDiskStorage(tmp_path / "empty", SystemClock(), None)
    session = runner().run(load_onnx(empty, walls, models_dir=tmp_path))
    assert session.get_inputs()[0].name == "x"


def _failure(record: logging.LogRecord) -> tuple[object, object]:
    """`(model, mã lỗi)` của một cảnh báo `ml_warmup_failed`."""
    error = record.exc_info[1] if record.exc_info else None
    return record.__dict__["model"], getattr(error, "code", None)


def test_warm_up_remembered_ref_failures_only_warn(
    warm_env: LocalDiskStorage, warm_refs_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Case lỗi qua `load_onnx` thật: model đã xoá khỏi kho, lệch checksum, tệp nhớ hỏng → cảnh báo, worker vẫn lên."""
    gone, swapped = storage_ref(b"gone"), storage_ref(b"declared", family=OBJECTS)
    put_sync(warm_env, str(swapped.weights_key), b"other bytes")
    remember_ref(gone)
    remember_ref(swapped)
    (warm_refs_dir / "dimensionReading.json").write_bytes(b"{")
    with caplog.at_level(logging.WARNING):
        assert warmup.warm_up() == ["ocrDetector"]
    unreadable = [record.__dict__["family"] for record in caplog.records if record.name == warm_refs.__name__]
    assert unreadable == ["dimensionReading"]
    assert [_failure(record) for record in caplog.records if record.message == "ml_warmup_failed"] == [
        (str(gone.version_id), MODEL_NOT_FOUND),
        (str(swapped.version_id), MODEL_CHECKSUM_MISMATCH),
    ]


@pytest.mark.usefixtures("warm_env")
def test_warm_up_failure_only_warns(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Case lỗi: model hỏng và bộ dò hỏng chỉ ghi cảnh báo — `warm_up` không ném, worker vẫn lên."""

    async def broken_load(*_: object, **__: object) -> ort.InferenceSession:
        """Nạp hỏng như một tệp ONNX sai checksum."""
        raise RuntimeError("hỏng")

    def broken_detector() -> None:
        """Bộ dò dựng hỏng."""
        raise RuntimeError("hỏng")

    monkeypatch.setattr(warmup, "load_onnx", broken_load)
    monkeypatch.setattr(warmup, "_warm_ocr_detector", broken_detector)
    with caplog.at_level(logging.WARNING, logger=warmup.__name__):
        assert warmup.warm_up() == []
    assert [record.message for record in caplog.records].count("ml_warmup_failed") == 2


def test_warm_session_skips_non_float_inputs() -> None:
    """Đầu vào không phải float → `dummy_feed` trả `None`, không chạy lượt giả nào."""
    spec = SimpleNamespace(name="ids", type="tensor(int64)", shape=[1, 8])

    def run(*_: object) -> None:
        """Không được gọi: không dựng được tensor giả cho đầu vào nguyên."""
        raise AssertionError("không được chạy")

    session = SimpleNamespace(get_inputs=lambda: [spec], run=run)
    assert warmup.dummy_feed(session) is None
    warmup._warm_session(session)


def test_warm_ocr_detector_runs_one_white_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bộ dò OCR được dựng và dò một trang trắng `WARMUP_PAGE_PX` vuông, 3 kênh."""
    pages: list[tuple[object, tuple[int, ...], int]] = []
    detector = object()
    monkeypatch.setattr(warmup, "_detector", lambda: detector)
    monkeypatch.setattr(warmup, "_detect", lambda det, page: pages.append((det, page.shape, int(page.min()))))
    warmup._warm_ocr_detector()
    assert pages == [(detector, (warmup.WARMUP_PAGE_PX, warmup.WARMUP_PAGE_PX, 3), 255)]


def test_worker_process_init_warms_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """Receiver `worker_process_init` gọi `warm_up` một lần cho mỗi con prefork."""
    calls: list[str] = []

    def fake_warm_up() -> list[str]:
        """Ghi lại lượt gọi."""
        calls.append("warm")
        return []

    monkeypatch.setattr(warmup, "warm_up", fake_warm_up)
    warmup._warm_on_start(sender=None)
    assert calls == ["warm"]
