"""`validate_plan`: dạng `plan.json` giao cho bộ thực thi Blender."""

import copy
from collections.abc import Callable
from typing import Any

import pytest

from packages.domain.model_export.plan.schema import validate_plan

MAT = {
    "label": "x",
    "editorRef": None,
    "color": [1, 1, 1],
    "roughness": 0.9,
    "metallic": 0.0,
    "transmission": 0.0,
    "sizeM": 1.0,
    "maps": {"base": None, "normal": None, "rough": None},
    "prov": "default",
}
OK: dict[str, Any] = {
    "schemaVersion": 1,
    "units": "m",
    "levels": [{"id": "L-1"}, {"id": "L-2"}],
    "materials": {"m": {**MAT, "maps": {"base": "textures/oak.jpg", "normal": None, "rough": None}}},
    "prisms": [
        {
            "name": "Wall_W-1",
            "level": "L-1",
            "rings": [[[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]],
            "z0": 0.0,
            "z1": 3.0,
            "caps": [[0, 1, 2]],
            "faceMaterials": {
                "side": "m",
                "top": "m",
                "bottom": "m",
                "sideByRoom": [{"edgeIndex": 0, "ring": 0, "material": "m"}],
            },
        }
    ],
    "cutters": [{"target": "Wall_W-1", "level": "L-1", "appId": "D-1", "box": {"size": [0.9, 0.4, 2.1]}}],
    "assemblies": [
        {
            "name": "Door_D-1",
            "level": "L-1",
            "boxes": [
                {
                    "name": "Door_D-1_Leaf",
                    "parent": "Door_D-1_Leaf0",
                    "size": [0.8, 0.04, 2.0],
                    "material": "m",
                    "pitch": 0.5,
                    "props": {"a": 1},
                }
            ],
            "pivots": [{"name": "Door_D-1_Leaf0", "at": [0, 0, 0], "angle": 0.0, "props": {}}],
        }
    ],
    "instances": [{"name": "Furniture_F-1", "level": "L-1", "model": "models/sofa.glb"}],
    "records": [],
    "stamps": {},
}


def _bad(mutate: Callable[[dict[str, Any]], object]) -> dict[str, Any]:
    """Bản chép của `OK` sau khi áp `mutate`."""
    p = copy.deepcopy(OK)
    mutate(p)
    return p


def test_validate_plan__ok() -> None:
    """Kế hoạch hợp lệ đi qua."""
    validate_plan(OK)


@pytest.mark.parametrize(
    ("mutate", "msg"),
    [
        (lambda p: p.pop("stamps"), "thiếu khoá"),
        (lambda p: p.update(schemaVersion=2), "schemaVersion"),
        (lambda p: p["materials"]["m"].pop("prov"), "thiếu: prov"),
        (lambda p: p["prisms"][0]["faceMaterials"].update(top="nope"), "nope"),
        (lambda p: p["prisms"][0]["faceMaterials"]["sideByRoom"][0].update(material="sbr"), "sbr"),
        (lambda p: p["assemblies"][0]["boxes"][0].update(material="box"), "box"),
        (lambda p: p["cutters"][0].update(target="Wall_X"), "Wall_X"),
        (lambda p: p["cutters"][0].update(level="L-2"), "ở tầng L-2"),
        (lambda p: p["cutters"][0].pop("level"), "cutters D-1: tầng lạ None"),
        (lambda p: p["prisms"].append(copy.deepcopy(p["prisms"][0])), "trùng tên trong tầng L-1"),
        (lambda p: p["prisms"][0].update(level="L-9"), "tầng lạ L-9"),
        (lambda p: p["instances"][0].update(level="L-9"), "tầng lạ L-9"),
        (lambda p: p["prisms"][0].update(z1=0.0), "z1 0.0 không lớn hơn z0"),
        (lambda p: p["cutters"][0]["box"].update(size=[0.9, 0.0, 2.1]), "cutter D-1: kích thước"),
        (lambda p: p["assemblies"][0]["boxes"][0].update(size=[-0.1, 0.04, 2.0]), "Leaf: kích thước"),
        (lambda p: p["assemblies"][0]["boxes"][0].update(parent="Nope"), "parent lạ Nope"),
        (lambda p: p["instances"][0].update(model="../../etc/passwd"), "ngoài gói"),
        (lambda p: p["instances"][0].update(model="/abs/sofa.glb"), "ngoài gói"),
        (lambda p: p["materials"]["m"]["maps"].update(base=r"C:\x\oak.jpg"), "ngoài gói"),
        (lambda p: p["materials"]["m"]["maps"].update(base=r"a\..\..\x.jpg"), "ngoài gói"),
        (lambda p: p["instances"][0].update(model=""), "ngoài gói"),
        (lambda p: p["instances"][0].update(model=None), "ngoài gói: None"),
        (lambda p: p["instances"][0].update(model=["a.glb"]), "ngoài gói"),
        (lambda p: p["instances"][0].update(model="//srv/x.glb"), "ngoài gói"),
        (lambda p: p["materials"]["m"]["maps"].update(base=r"\\srv\x.jpg"), "ngoài gói"),
        (lambda p: p["prisms"][0].update(caps=[[0, 1, 3]]), "caps"),
        (lambda p: p["prisms"][0].update(caps=[[0, 1]]), "caps"),
        (lambda p: p["prisms"][0].update(caps=[[0, 1, True]]), "caps"),
        (lambda p: p["assemblies"][0]["boxes"][0].update(pitch="1"), "pitch"),
        (lambda p: p["assemblies"][0]["boxes"][0].update(pitch=True), "pitch"),
        (lambda p: p["assemblies"][0]["pivots"][0].update(props=[]), "props"),
    ],
)
def test_validate_plan__rejects(mutate: Callable[[dict[str, Any]], object], msg: str) -> None:
    """Mỗi bất biến bị phá → `ValueError` nêu đúng chỗ sai."""
    with pytest.raises(ValueError, match=msg):
        validate_plan(_bad(mutate))


def test_validate_plan__same_name_on_two_levels_ok() -> None:
    """Cùng tên lăng trụ ở hai tầng hợp lệ; hộp khoét tầng nào trỏ lăng trụ tầng đó."""
    p = copy.deepcopy(OK)
    p["prisms"].append({**copy.deepcopy(p["prisms"][0]), "level": "L-2"})
    p["cutters"].append({**copy.deepcopy(p["cutters"][0]), "level": "L-2", "appId": "D-2"})
    validate_plan(p)
