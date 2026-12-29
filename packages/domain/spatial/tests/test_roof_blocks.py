"""Khối mái → node Pascal (MAI-01): mặt trên của các mảnh, dựng lại bằng công thức hình học của Pascal, phải trùng mặt
khối."""

import math
from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from packages.domain.spatial.model import Roof
from packages.domain.spatial.roof_blocks import RoofBlock, RoofSide, block_nodes, block_surface_mm

UP, DOWN, LEFT, RIGHT = (0, -1), (0, 1), (-1, 0), (1, 0)
WALL = 220


def _tan(degrees: float) -> float:
    """Tan của góc theo độ."""
    return math.tan(math.radians(degrees))


def _sides(degrees: float, eave: float, *ways: tuple[int, int]) -> dict[tuple[int, int], RoofSide]:
    """Các mặt cùng dốc cùng mép."""
    return {way: RoofSide(_tan(degrees), eave) for way in ways}


def _trimmed(node: Mapping[str, Any], x: float, z: float, half: tuple[float, float]) -> bool:
    """Điểm nằm trong góc bị `trim` vát."""
    trim = node.get("trim") or {}
    for name, sx, sz in (("frontLeft", -1, 1), ("frontRight", 1, 1), ("backLeft", -1, -1), ("backRight", 1, -1)):
        cut_x, cut_z = trim.get(f"{name}X", 0.0), trim.get(f"{name}Z", 0.0)
        if cut_x > 0 and cut_z > 0 and (half[0] - sx * x) / cut_x + (half[1] - sz * z) / cut_z < 1:
            return True
    return False


def _surface(nodes: Sequence[Mapping[str, Any]], at: tuple[float, float]) -> float | None:
    """Cao độ (mm) mặt cao nhất tại `at` (mm), theo `getModuleFaces` và phần chìa của tấm mái Pascal."""
    head, tops = nodes[0]["position"], []
    for node in nodes[1:]:
        px, py, pz = node["position"]
        dx, dz, turn = at[0] / 1000 - head[0] - px, at[1] / 1000 - head[2] - pz, node["rotation"]
        x, z = dx * math.cos(turn) - dz * math.sin(turn), dx * math.sin(turn) + dz * math.cos(turn)
        half = node["width"] / 2, node["depth"] / 2
        tan = 0.0 if node["roofType"] == "flat" else _tan(node["pitch"])
        reach = node["wallThickness"] / 2 + node["overhang"] * math.cos(math.atan(tan)) + 1e-6
        if abs(x) > half[0] + reach or abs(z) > half[1] + reach or _trimmed(node, x, z, half):
            continue
        run = {
            "gable": half[1] - abs(z),
            "shed": half[1] - z,
            "hip": min(half[0] - abs(x), half[1] - abs(z)),
            "flat": 0.0,
        }[node["roofType"]]
        tops.append((head[1] + py + node["wallHeight"] + tan * run) * 1000)
    return max(tops, default=None)


BLOCKS = {
    "gable": RoofBlock(0, 0, 12000, 8000, _sides(30, 3000, UP, DOWN), overhang_mm=600),
    "gable-across": RoofBlock(0, 0, 8000, 12000, _sides(30, 3000, LEFT, RIGHT), overhang_mm=600),
    "hip": RoofBlock(0, 0, 12000, 8000, _sides(25, 3000, UP, DOWN, LEFT, RIGHT), overhang_mm=700),
    "shed": RoofBlock(0, 0, 6000, 3000, _sides(10, 2800, LEFT)),
    "uneven": RoofBlock(0, 0, 12000, 8000, {UP: RoofSide(_tan(35), 3600), DOWN: RoofSide(_tan(20), 2900)}),
    "two-pitch-hip": RoofBlock(
        0,
        0,
        12000,
        8000,
        _sides(30, 3000, UP, DOWN) | {LEFT: RoofSide(_tan(49), 3000), RIGHT: RoofSide(_tan(49), 3000)},
    ),
    "wing": RoofBlock(0, 0, 5000, 7000, _sides(30, 3000, LEFT, RIGHT, DOWN)),
    "mansard": RoofBlock(0, 0, 14000, 9000, _sides(70, 3000, UP, DOWN, LEFT, RIGHT), cap_mm=6300),
    "plate": RoofBlock(0, 0, 4000, 3000, {}, cap_mm=3300),
}


@pytest.mark.parametrize("name", BLOCKS)
def test_pieces_rebuild_the_block_surface(name: str) -> None:
    """Mọi dạng: mặt trên các mảnh trùng mặt khối (≤ 25 mm) ở ít nhất 97 % lưới điểm phủ cả khối, không hở chỗ nào, và
    `Roof` nhận các node. Phần còn lại là dải ~10 cm dọc hip gần đỉnh: Pascal không cho vát hết chiều sâu mảnh."""
    block = BLOCKS[name]
    nodes = block_nodes([block], roof_id="RF-42XGK649NKN3ZVXP", wall_thickness_mm=WALL)
    Roof(id="RF-42XGK649NKN3ZVXP", level_id="L-0000000001", nodes=nodes, confidence=0.9, source="ai", reviewed=False)
    points = [
        (block.x1_mm * (i + 0.013) / 40, block.y1_mm * (j + 0.007) / 40) for i in range(1, 40) for j in range(1, 40)
    ]
    gaps = [abs((_surface(nodes, at) or -math.inf) - (block_surface_mm(block, at) or 0.0)) for at in points]
    assert sum(gap > 25 for gap in gaps) <= 0.03 * len(gaps)
    assert max(gaps) < 200
    assert _surface(nodes, (-50.0, 100.0)) is None


def test_simple_forms_stay_one_piece() -> None:
    """Hai mái, bốn mái, một mái đều dốc là đúng một mảnh Pascal cùng dạng để người duyệt sửa được; mái một dốc giữ
    tường hồi (Pascal tự bỏ khi mái có nhiều mảnh)."""
    for name, form in (("gable", "gable"), ("hip", "hip"), ("shed", "shed"), ("plate", "flat")):
        _, piece = block_nodes([BLOCKS[name]], roof_id="r", wall_thickness_mm=WALL)
        assert piece["roofType"] == form
    assert block_nodes([BLOCKS["shed"]], roof_id="r", wall_thickness_mm=WALL)[1]["wallShell"] == "include"


def test_blocks_keep_their_own_height_and_raised_block_has_walls() -> None:
    """Nhiều khối: mỗi khối giữ cao độ riêng; khối nổi có tường đỡ đúng `wall_mm` mà mặt mái không đổi."""
    main = BLOCKS["gable"]
    top = RoofBlock(4000, 2500, 8000, 5500, _sides(20, 6000, UP, DOWN), overhang_mm=600, wall_mm=1500)
    nodes = block_nodes([main, top], roof_id="r", wall_thickness_mm=WALL)
    assert nodes[2]["wallHeight"] == pytest.approx(1.5 + 0.6 * _tan(20), abs=1e-6)
    assert _surface(nodes, (6000, 4010)) == pytest.approx(block_surface_mm(top, (6000, 4010)), abs=1)
    assert _surface(nodes, (1000, 1000)) == pytest.approx(block_surface_mm(main, (1000, 1000)), abs=1)
    assert top.lifted(100).eave_mm == 6100
    assert BLOCKS["mansard"].lifted(-100).cap_mm == 6200


@pytest.mark.parametrize(
    "blocks",
    [
        [],
        [RoofBlock(0, 0, math.inf, 8000, _sides(30, 3000, UP))],
        [RoofBlock(0, 0, 9000, 8000, _sides(86, 3000, UP))],
        [RoofBlock(0, 0, 100, 8000, _sides(30, 3000, UP))],
        [RoofBlock(0, 0, 9000, 8000, {})],
        [RoofBlock(0, k * 9000, 9000, k * 9000 + 8000, _sides(30, 3000, UP)) for k in range(33)],
    ],
    ids=["none", "infinite", "too-steep", "too-narrow", "plate-without-height", "too-many"],
)
def test_impossible_blocks_are_refused(blocks: list[RoofBlock]) -> None:
    """Khối không dựng được → `ValueError`, tầng gọi quay về mái theo đường bao."""
    with pytest.raises(ValueError, match="mái"):
        block_nodes(blocks, roof_id="r", wall_thickness_mm=WALL)


def test_surface_outside_the_block() -> None:
    """Ngoài chữ nhật không có mặt mái."""
    assert block_surface_mm(BLOCKS["gable"], (-1, 0)) is None
