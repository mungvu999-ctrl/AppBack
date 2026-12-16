"""Trí nhớ ref làm ấm (PERF-14): ghi nguyên tử theo họ, đọc lại có kiểm, lỗi đĩa hay nội dung chỉ cảnh báo."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Final

import pytest

from apps.ml.runtime import warm_refs
from apps.ml.runtime.tests.helpers import enable_warm_refs, storage_ref, used_pinned_ref
from apps.ml.runtime.warm_refs import REF_MAX_BYTES, remember_ref, remembered_refs
from packages.ml_contracts.families import ModelFamily
from packages.ml_contracts.payloads import ModelRef

WALLS: Final = "wallSegmentation"
OBJECTS: Final = "openingAndFurnitureDetection"


@pytest.fixture
def warm_refs_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Trí nhớ bật, thư mục ref tạm của riêng test."""
    return enable_warm_refs(monkeypatch, tmp_path)


def classic_ref(family: ModelFamily = WALLS) -> ModelRef:
    """Dạng cổ điển của họ: lượt không nạp model nào."""
    return ModelRef(version_id=None, family=family, weights_key=None, pinned_name=None, checksum_sha256="")


def warnings_of(caplog: pytest.LogCaptureFixture) -> list[tuple[str, object]]:
    """`(thông điệp, họ)` của các cảnh báo `warm_refs` đã ghi."""
    records = [record for record in caplog.records if record.name == warm_refs.__name__]
    return [(record.message, record.__dict__["family"]) for record in records]


def test_remember_ref_round_trips_one_file_per_family(warm_refs_dir: Path) -> None:
    """Ref storage và ref ghim đọc lại nguyên vẹn; mỗi họ một tệp, không tệp tạm nào sót lại."""
    walls, objects = storage_ref(b"walls"), used_pinned_ref()
    remember_ref(walls)
    remember_ref(objects)
    assert remembered_refs() == {WALLS: walls, OBJECTS: objects}
    assert sorted(path.name for path in warm_refs_dir.iterdir()) == [f"{OBJECTS}.json", f"{WALLS}.json"]


def test_remember_ref_replaces_atomically_and_only_on_change(
    warm_refs_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tệp của họ chỉ đổi bằng `os.replace` từ tệp tạm cùng thư mục; ref không đổi thì không ghi lại."""
    moves: list[tuple[Path, Path, bytes]] = []
    replace = os.replace

    def spying(src: str, dst: Path) -> None:
        """Ghi lại nguồn, đích và nội dung tệp tạm **trước** khi đổi tên: tệp tạm đã phải đủ byte."""
        moves.append((Path(src), dst, Path(src).read_bytes()))
        replace(src, dst)

    monkeypatch.setattr(os, "replace", spying)
    first, second = storage_ref(b"v1"), storage_ref(b"v2")
    remember_ref(first)
    remember_ref(first)
    remember_ref(second)
    target = warm_refs_dir / f"{WALLS}.json"
    assert [(src.parent, dst, data) for src, dst, data in moves] == [
        (warm_refs_dir, target, first.model_dump_json().encode()),
        (warm_refs_dir, target, second.model_dump_json().encode()),
    ]
    assert all(src != target for src, _, _ in moves)
    assert remembered_refs() == {WALLS: second}


def test_remember_ref_concurrent_writers_never_expose_a_partial_file(warm_refs_dir: Path) -> None:
    """Case đồng thời: nhiều người ghi hai ref khác nhau của một họ, người đọc luôn thấy trọn một trong hai."""
    refs = [storage_ref(b"v1"), storage_ref(b"v2")]
    remember_ref(refs[0])
    seen: list[ModelRef] = []

    def write(index: int) -> None:
        """Một tiến trình prefork ghi ref của lượt nó vừa chạy."""
        remember_ref(refs[index % 2])

    def read(_: int) -> None:
        """Một tiến trình khác khởi động lại và đọc trí nhớ giữa lúc đang ghi."""
        seen.extend(remembered_refs().values())

    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(job, index) for index in range(60) for job in (write, read)]
    for job in jobs:
        job.result()
    assert len(seen) == 60
    assert all(ref in refs for ref in seen)
    assert [path.name for path in warm_refs_dir.iterdir()] == [f"{WALLS}.json"]


def test_remember_ref_classic_forgets_the_family(warm_refs_dir: Path) -> None:
    """Họ quay về đường cổ điển thì ref cũ bị quên, họ khác giữ nguyên; quên họ chưa từng nhớ không lỗi."""
    objects = storage_ref(b"objects", family=OBJECTS)
    remember_ref(storage_ref(b"walls"))
    remember_ref(objects)
    remember_ref(classic_ref())
    remember_ref(classic_ref("dimensionReading"))
    assert remembered_refs() == {OBJECTS: objects}


@pytest.mark.parametrize(("name", "value"), [("ML_WARMUP", "0"), ("ML_BACKEND", "fake")])
def test_remember_ref_is_off_without_warmup(
    warm_refs_dir: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """`ML_WARMUP=0` (test, CI, `ml-train`) hay bộ giả: không ai đọc lại nên không ghi gì, không tạo thư mục."""
    monkeypatch.setenv(name, value)
    remember_ref(storage_ref(b"walls"))
    assert not warm_refs_dir.exists()


def test_remember_ref_disk_failure_only_warns(warm_refs_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Case lỗi: không ghi được (đường thư mục là một tệp) → cảnh báo, bước suy luận không hỏng theo."""
    warm_refs_dir.write_bytes(b"")
    with caplog.at_level(logging.WARNING, logger=warm_refs.__name__):
        remember_ref(storage_ref(b"walls"))
        remember_ref(classic_ref(OBJECTS))
    assert warnings_of(caplog) == [("ml_warm_ref_write_failed", WALLS), ("ml_warm_ref_write_failed", OBJECTS)]


def test_remembered_refs_is_empty_and_silent_on_a_fresh_volume(
    warm_refs_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Volume mới chưa có thư mục: không ref nào, không cảnh báo (trạng thái thường của lần khởi động đầu)."""
    with caplog.at_level(logging.WARNING, logger=warm_refs.__name__):
        assert remembered_refs() == {}
    assert warnings_of(caplog) == []


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{not json",
        b'{"version_id": null, "family": "wallSegmentation"}',
        storage_ref(b"walls").model_dump_json().encode().replace(b"ml/models/", b"ml/elsewhere/"),
        b" " * REF_MAX_BYTES + storage_ref(b"walls").model_dump_json().encode(),
    ],
    ids=["empty", "not-json", "missing-fields", "key-outside-version", "over-cap"],
)
def test_remembered_refs_skips_a_corrupt_file_with_a_warning(
    warm_refs_dir: Path, caplog: pytest.LogCaptureFixture, content: bytes
) -> None:
    """Case lỗi: tệp của một họ hỏng (rỗng, cắt cụt, sai hợp đồng, quá trần) → cảnh báo họ đó, họ khác vẫn đọc được."""
    objects = storage_ref(b"objects", family=OBJECTS)
    remember_ref(objects)
    (warm_refs_dir / f"{WALLS}.json").write_bytes(content)
    with caplog.at_level(logging.WARNING, logger=warm_refs.__name__):
        assert remembered_refs() == {OBJECTS: objects}
    assert warnings_of(caplog) == [("ml_warm_ref_unreadable", WALLS)]


def test_remembered_refs_unreadable_file_only_warns(warm_refs_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Case lỗi: tệp của họ không mở được (ở đây là một thư mục) → cảnh báo, không ném."""
    (warm_refs_dir / f"{WALLS}.json").mkdir(parents=True)
    with caplog.at_level(logging.WARNING, logger=warm_refs.__name__):
        assert remembered_refs() == {}
    assert warnings_of(caplog) == [("ml_warm_ref_unreadable", WALLS)]
