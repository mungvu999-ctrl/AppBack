"""`document_to_json`, `entity_ids`, `layer_counts` trên toà mẫu A14 (NO-220)."""

from typing import Final

from packages.domain.spatial import sample_layer
from packages.domain.spatial.document import LayerCounts, document_to_json, entity_ids, layer_counts
from packages.domain.spatial.model import SpatialLayer

_REVIEWABLE: Final = ("walls", "openings", "rooms", "furniture")


def test_document_to_json_writes_layer_and_dimensions_but_no_axes() -> None:
    """Khoá ngoài là `layer`/`axes`/`dimensions`; `axes` luôn `[]` ở v1."""
    layer = sample_layer(0)
    document = document_to_json(layer, (), ())
    assert set(document) == {"layer", "axes", "dimensions"}
    assert document["axes"] == []
    assert document["dimensions"] == []
    assert document["layer"] == layer.model_dump(mode="json", by_alias=True, exclude_none=True)


def test_entity_ids_is_the_set_of_entity_ids() -> None:
    """Tầng 1 của A14: tập id bằng id của `layer.entities()`, không trùng nhau."""
    layer = sample_layer(0)
    assert entity_ids(layer) == frozenset(entity.id for entity in layer.entities())
    assert len(entity_ids(layer)) == len(tuple(layer.entities()))


def test_layer_counts_has_no_area_without_rooms() -> None:
    """Lớp rỗng: 0 tường, 0 đã duyệt, diện tích `None` (khác 0 m²)."""
    empty = sample_layer(0).model_copy(update={"walls": (), "rooms": (), "openings": (), "furniture": ()})
    assert layer_counts(empty) == LayerCounts(walls_total=0, walls_reviewed=0, area_m2=None, unreviewed=0)


def _restamped(layer: SpatialLayer, **update: object) -> SpatialLayer:
    """Mọi tường, ô mở, phòng, đồ đạc của `layer` mang cùng trường duyệt `update`."""
    return layer.model_copy(
        update={name: tuple(i.model_copy(update=update) for i in getattr(layer, name)) for name in _REVIEWABLE}
    )


def test_layer_counts_unreviewed_counts_ai_items_of_every_list__bug29() -> None:
    """BUG-29: `unreviewed` = mục `source="ai"` chưa duyệt trên tường, ô mở, phòng, đồ đạc (và kích thước); duyệt
    hay người vẽ thì không tính."""
    layer = _restamped(sample_layer(0), source="ai", reviewed=False)
    total = sum(len(getattr(layer, name)) for name in _REVIEWABLE)
    assert total > len(layer.walls) > 0
    assert layer_counts(layer).unreviewed == total
    assert layer_counts(_restamped(layer, reviewed=True)).unreviewed == 0
    assert layer_counts(_restamped(layer, source="human")).unreviewed == 0
