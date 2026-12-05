"""Hàm khoá object của `packages.storage.keys`: bố cục, luật id và loại ảnh do server đặt."""

import re
from collections.abc import Callable

import pytest

from packages.core import ids, object_keys
from packages.storage import keys

PROJECT = "prj_01ARZ3NDEKTSV4RRFFQ69G5FAV"
FLOOR = "L-ABCDEFGHIJ"
UPLOAD = "upl_01ARZ3NDEKTSV4RRFFQ69G5FBW"
RUN = "run_01ARZ3NDEKTSV4RRFFQ69G5FCX"
USER = "usr_01ARZ3NDEKTSV4RRFFQ69G5FDY"
ULID = "01ARZ3NDEKTSV4RRFFQ69G5FEZ"
MODEL = "mdl_01ARZ3NDEKTSV4RRFFQ69G5FGA"
DATASET_VERSION = "dsv_01ARZ3NDEKTSV4RRFFQ69G5FHB"
BAKE = "bak_01ARZ3NDEKTSV4RRFFQ69G5FJC"
SET = "dws_01ARZ3NDEKTSV4RRFFQ69G5FKD"
FILE = "dwf_01ARZ3NDEKTSV4RRFFQ69G5FME"
EXPORT = "mex_01ARZ3NDEKTSV4RRFFQ69G5FNF"


def test_keys_follow_charter_layout() -> None:
    """Mỗi hàm dựng khoá ra đúng bố cục hiến chương (BE-00 §8)."""
    upload = f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}"
    assert keys.upload_original(PROJECT, FLOOR, UPLOAD, "png") == f"{upload}/original.png"
    assert keys.upload_page(PROJECT, FLOOR, UPLOAD, 0) == f"{upload}/pages/0.png"
    assert keys.run_artifact(PROJECT, FLOOR, UPLOAD, RUN, "preprocess", "mask.png") == (
        f"{upload}/runs/{RUN}/preprocess/mask.png"
    )
    assert keys.library_object("sofa-2-cho", "preview.png") == "library/sofa-2-cho/preview.png"
    assert keys.model_artifact(MODEL, "weights.safetensors") == f"ml/models/{MODEL}/weights.safetensors"
    assert keys.dataset_object(DATASET_VERSION, "manifest.json") == f"ml/datasets/{DATASET_VERSION}/manifest.json"
    assert keys.avatar(USER, ULID, "png") == f"users/{USER}/avatar/{ULID}.png"


def test_prefixes_end_with_slash() -> None:
    """Tiền tố dự án và lượt tải kết thúc bằng `/`."""
    assert keys.project_prefix(PROJECT) == f"projects/{PROJECT}/"
    assert keys.upload_prefix(PROJECT, FLOOR, UPLOAD) == f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/"


def test_avatar_name_follows_ulid_rule_of_core(monkeypatch: pytest.MonkeyPatch) -> None:
    """NO-076: đột biến luật thân ULID của `packages.core.ids` thì tên ảnh đại diện đổi theo — không mẫu chép tay."""
    assert keys.avatar(USER, ULID, "png") == f"users/{USER}/avatar/{ULID}.png"
    monkeypatch.setattr(ids, "_ULID_RE", re.compile("X{26}"), raising=False)
    with pytest.raises(ValueError, match="tên ảnh đại diện"):
        keys.avatar(USER, ULID, "png")


def test_key_rules_come_from_core() -> None:
    """NO-060: `storage` dùng đúng luật khoá của `packages.core.object_keys`, không giữ bản riêng.

    Mẫu biên của luật nằm ở `packages/core/tests/test_object_keys.py`.
    """
    assert keys.check_key is object_keys.check_key
    assert keys.check_prefix is object_keys.check_prefix


def test_upload_layout_comes_from_core() -> None:
    """NO-077: tiền tố dự án và lượt tải lên là đúng hàm của `packages.core.object_keys` — một nguồn với `ml_contracts`.

    Mẫu biên của bố cục nằm ở `packages/core/tests/test_object_keys.py`.
    """
    assert keys.project_prefix is object_keys.project_prefix
    assert keys.upload_prefix is object_keys.upload_prefix


@pytest.mark.parametrize(
    ("name", "build"),
    [
        ("run_prefix", lambda: keys.run_artifact(PROJECT, FLOOR, UPLOAD, RUN, "preprocess", "mask.png")),
        ("model_prefix", lambda: keys.model_artifact(MODEL, "mask.png")),
    ],
)
def test_run_and_model_layout_comes_from_core(
    monkeypatch: pytest.MonkeyPatch, name: str, build: Callable[[], str]
) -> None:
    """NO-081: `run_artifact`, `model_artifact` dựng tiền tố bằng đúng hàm của `packages.core.object_keys`.

    Một nguồn với `ml_contracts`: tên là hàm lõi (`is`), và đột biến nó thì khoá dựng ra đổi theo.
    Mẫu biên của bố cục (và luật bước pipeline) nằm ở `packages/core/tests/test_object_keys.py`.
    """
    assert getattr(keys, name) is getattr(object_keys, name)
    monkeypatch.setattr(keys, name, lambda *_: "khac/")
    assert build() == "khac/mask.png"


@pytest.mark.parametrize(
    ("build", "match"),
    [
        (lambda: keys.project_prefix("prj_lowercase"), "prj_"),
        (lambda: keys.upload_prefix(PROJECT, "W-ABCDEFGHIJ", UPLOAD), "id tầng"),
        (lambda: keys.upload_prefix(PROJECT, FLOOR, PROJECT), "upl_"),
        (lambda: keys.upload_original(PROJECT, FLOOR, UPLOAD, "PNG"), "đuôi tệp"),
        (lambda: keys.upload_original(PROJECT, FLOOR, UPLOAD, "a" * 9), "đuôi tệp"),
        (lambda: keys.upload_page(PROJECT, FLOOR, UPLOAD, -1), "số trang"),
        (lambda: keys.run_artifact(PROJECT, FLOOR, UPLOAD, RUN, "sniff", "x.png"), "bước pipeline"),
        (lambda: keys.run_artifact(PROJECT, FLOOR, UPLOAD, UPLOAD, "preprocess", "x.png"), "run_"),
        (lambda: keys.run_artifact(PROJECT, FLOOR, UPLOAD, RUN, "preprocess", "a/b.png"), "tên object"),
        (lambda: keys.run_artifact(PROJECT, FLOOR, UPLOAD, RUN, "preprocess", ".."), "tên object"),
        (lambda: keys.library_object("Sofa", "x.png"), "id thư viện"),
        (lambda: keys.library_object("a" * 65, "x.png"), "id thư viện"),
        (lambda: keys.model_artifact(DATASET_VERSION, "w.bin"), "mdl_"),
        (lambda: keys.dataset_object(MODEL, "w.bin"), "dsv_"),
        (lambda: keys.avatar(USER, "khong-phai-ulid", "png"), "ULID"),
        (lambda: keys.avatar(USER, ULID, "gif"), "ảnh đại diện"),
    ],
)
def test_builders_reject_wrong_ids(build: Callable[[], str], match: str) -> None:
    """Id hay tên sai luật → `ValueError` với thông điệp nêu đúng luật."""
    with pytest.raises(ValueError, match=match):
        build()


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        (f"users/{USER}/avatar/{ULID}.png", "png"),
        (f"users/{USER}/avatar/{ULID}.jpg", "jpeg"),
        (f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/0.png", "png"),
        (f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/12.png", "png"),
        (f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/12-{ULID}.png", "png"),
        (f"users/{USER}/avatar/{ULID}.pdf", None),
        (f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/original.png", None),
        (f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/0.jpg", None),
        (f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/sub/0.png", None),
        (f"users/{USER}/avatar/sub/{ULID}.png", None),
        (f"users/{USER}/avatar/{ULID}", None),
        (f"users/{USER}/avatar/{ULID}.png.png", None),
        (f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/0", None),
        (f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/007.png", None),
        (f"projects/prj_lowercase/floors/{FLOOR}/uploads/{UPLOAD}/pages/0.png", None),
        ("library/sofa/preview.png", None),
    ],
)
def test_server_chosen_kind_only_for_keys_the_server_names(key: str, expected: str | None) -> None:
    """NO-011: ảnh đại diện và ảnh trang do server đặt đuôi sau khi đã kiểm magic bytes; `original.*` thì không."""
    assert keys.server_chosen_kind(key) == expected


@pytest.mark.parametrize(
    ("floor", "expected"),
    [("L-" + "A" * 10, "png"), ("L-" + "Z9" * 32, "png"), ("L-" + "A" * 9, None), ("L-" + "A" * 65, None)],
)
def test_server_chosen_kind_follows_level_id_length(floor: str, expected: str | None) -> None:
    """NO-073: id tầng dài 10 và 64 là khoá trang do server đặt; 9 và 65 thì không (biên `is_spatial_id`)."""
    page = f"projects/{PROJECT}/floors/{floor}/uploads/{UPLOAD}/pages/0.png"
    assert keys.server_chosen_kind(page) == expected


@pytest.mark.parametrize(
    ("module", "rule", "key"),
    [
        (object_keys, "is_spatial_id", f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/0.png"),
        (ids, "is_id", f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/0.png"),
        (ids, "is_id", f"users/{USER}/avatar/{ULID}.png"),
    ],
)
def test_server_chosen_kind_reads_id_rules_of_core(
    monkeypatch: pytest.MonkeyPatch, module: object, rule: str, key: str
) -> None:
    """NO-073: đột biến luật id mà hàm dựng khoá dùng thì khoá đó thôi là khoá server đặt.

    Chốt một nguồn: `server_chosen_kind` hỏi đúng `is_id`/`is_spatial_id` của `packages.core.ids`
    (qua bố cục của `packages.core.object_keys`, NO-077) như hàm dựng, không hỏi regex chép tay.
    """
    assert keys.server_chosen_kind(key) is not None
    monkeypatch.setattr(module, rule, lambda *_: False)
    assert keys.server_chosen_kind(key) is None


SHA = "a" * 64


def test_dataset_object__accepts_multi_segment_sample_path() -> None:
    """NO-263: đường mẫu `{split}/{sample_id}/{filename}` (ba đoạn) là tên hợp lệ; manifest một đoạn vẫn đúng."""
    assert keys.dataset_object(DATASET_VERSION, "train/s1/image.png") == (
        f"ml/datasets/{DATASET_VERSION}/train/s1/image.png"
    )
    assert keys.dataset_object(DATASET_VERSION, "manifest.jsonl") == f"ml/datasets/{DATASET_VERSION}/manifest.jsonl"


@pytest.mark.parametrize("name", ["", "/a", "a/", "a//b", "a/../b", "../a", "a/./b", "a/b c", "a\b"])
def test_dataset_object__rejects_unsafe_names(name: str) -> None:
    """NO-263: từng đoạn đều qua `is_segment`; đoạn rỗng, `.`/`..`, ký tự lạ → `ValueError`."""
    with pytest.raises(ValueError, match="tên object"):
        keys.dataset_object(DATASET_VERSION, name)


def test_upload_chunk__layout_and_rules() -> None:
    """NO-215: khoá khúc `chunks/{i}/{sha256}` dựng ở `keys`, cạnh `upload_original`/`upload_page`."""
    assert keys.upload_chunk(PROJECT, FLOOR, UPLOAD, 3, SHA) == (
        f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/chunks/3/{SHA}"
    )
    for index, sha in [(-1, SHA), (0, "A" * 64), (0, "a" * 63), (0, "../" + "a" * 61)]:
        with pytest.raises(ValueError, match="khúc"):
            keys.upload_chunk(PROJECT, FLOOR, UPLOAD, index, sha)


def test_upload_page_revision__is_a_server_chosen_png() -> None:
    """NO-217: trang đã nắn `pages/{i}-{ULID}.png` do server đặt → `server_chosen_kind` trả `png`; khoá lạ thì không."""
    base = f"projects/{PROJECT}/floors/{FLOOR}/uploads/{UPLOAD}/pages/"
    key = keys.upload_page_revision(PROJECT, FLOOR, UPLOAD, 2, ULID)
    assert key == f"{base}2-{ULID}.png"
    assert keys.server_chosen_kind(key) == "png"
    for bad in (f"{base}2-khong-phai-ulid.png", f"{base}02-{ULID}.png", f"{base}2-{ULID}.jpg", f"{base}-{ULID}.png"):
        assert keys.server_chosen_kind(bad) is None
    with pytest.raises(ValueError, match="số trang"):
        keys.upload_page_revision(PROJECT, FLOOR, UPLOAD, -1, ULID)
    with pytest.raises(ValueError, match="ULID"):
        keys.upload_page_revision(PROJECT, FLOOR, UPLOAD, 0, "x")


def test_dataset_version_prefix__is_the_prefix_of_every_dataset_object() -> None:
    """NO-263: tiền tố phiên bản dataset là một nguồn với `dataset_object`; id sai mẫu → `ValueError`."""
    prefix = keys.dataset_version_prefix(DATASET_VERSION)
    assert prefix == f"{keys.DATASETS_PREFIX}{DATASET_VERSION}/"
    assert keys.dataset_object(DATASET_VERSION, "train/s1/image.png").startswith(prefix)
    with pytest.raises(ValueError, match="dsv_"):
        keys.dataset_version_prefix(MODEL)


def test_lighting_bake_object__lives_under_its_prefix_inside_the_project() -> None:
    """Khoá bake ánh sáng: `projects/{prj}/lighting-bakes/{bak}/{name}`; id hay tên sai luật → `ValueError`."""
    prefix = keys.lighting_bake_prefix(PROJECT, BAKE)
    assert prefix == f"projects/{PROJECT}/lighting-bakes/{BAKE}/"
    assert prefix.startswith(keys.project_prefix(PROJECT))
    assert keys.lighting_bake_object(PROJECT, BAKE, "baked.glb") == f"{prefix}baked.glb"
    with pytest.raises(ValueError, match="bak_"):
        keys.lighting_bake_prefix(PROJECT, MODEL)
    with pytest.raises(ValueError, match="prj_"):
        keys.lighting_bake_object(UPLOAD, BAKE, "baked.glb")
    with pytest.raises(ValueError, match="tên object"):
        keys.lighting_bake_object(PROJECT, BAKE, "a/b.glb")


def test_model_export_object__lives_under_its_prefix_inside_the_project() -> None:
    """Khoá lượt xuất GLB: `projects/{prj}/model-exports/{mex}/{name}`; id hay tên sai luật → `ValueError`."""
    prefix = keys.model_export_prefix(PROJECT, EXPORT)
    assert prefix == f"projects/{PROJECT}/model-exports/{EXPORT}/"
    assert keys.model_export_object(PROJECT, EXPORT, "model.glb") == f"{prefix}model.glb"
    with pytest.raises(ValueError, match="mex_"):
        keys.model_export_prefix(PROJECT, BAKE)
    with pytest.raises(ValueError, match="prj_"):
        keys.model_export_object(UPLOAD, EXPORT, "model.glb")
    with pytest.raises(ValueError, match="tên object"):
        keys.model_export_object(PROJECT, EXPORT, "a/model.glb")


def test_model_export_pack_object__shared_layout_many_segment_rel() -> None:
    """Gói dùng chung theo `version` (không thuộc dự án): `model-export-packs/{version}/{rel}`, `rel` nhiều đoạn."""
    assert keys.model_export_pack_object("m1-01-pack-r1", "textures/oak.png") == (
        "model-export-packs/m1-01-pack-r1/textures/oak.png"
    )


@pytest.mark.parametrize(
    ("version", "rel"),
    [("a/b", "manifest.json"), ("..", "manifest.json"), ("r1", "../x/manifest.json"), ("r1", "a//b.png"), ("r1", "")],
)
def test_model_export_pack_object__rejects_bad_version_or_rel(version: str, rel: str) -> None:
    """`version` nhiều đoạn hay `..`; `rel` có `..`, đoạn rỗng hay rỗng hẳn → `ValueError`."""
    with pytest.raises(ValueError, match=r"tên object|khoá có đoạn rỗng"):
        keys.model_export_pack_object(version, rel)


def test_drawing_set_page_objects__share_one_layout_and_index_rule() -> None:
    """Ảnh trang, lớp chữ PDF (NHA-14), kết quả đọc của một trang nằm cạnh nhau; số trang âm → `ValueError`."""
    file_prefix = keys.drawing_set_file_prefix(PROJECT, SET, FILE)
    builders = {
        keys.drawing_set_page: "pages/2.png",
        keys.drawing_set_page_text: "texts/2.json",
        keys.drawing_set_reading: "readings/2.json",
    }
    for build, leaf in builders.items():
        assert build(PROJECT, SET, FILE, 2) == f"{file_prefix}{leaf}"
        with pytest.raises(ValueError, match="số trang"):
            build(PROJECT, SET, FILE, -1)
