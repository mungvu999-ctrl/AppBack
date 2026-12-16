"""Hằng mặc định của bộ xuất M1 (chốt 07/11/2026): kích thước dựng, ngưỡng bỏ, vật liệu trung tính.

Mọi độ dài tính bằng mét, trừ tên kết thúc bằng `_MM`.
"""

from typing import Final

STRUCTURAL_SLAB_M: Final = 0.15
"""Sàn kết cấu dày 150 mm."""

FINISH_FLOOR_M: Final = 0.02
"""Sàn hoàn thiện dày 20 mm."""

CEILING_MAX_M: Final = 2.7
CEILING_BELOW_TOP_M: Final = 0.25
"""Trần cao `min(2700, height - 250)` mm."""


def ceiling_height_m(level_height_m: float) -> float:
    """Trần mặc định theo cao tầng `H` (m): `min(2.7, H - 0.25)` — trần không chạm đáy sàn tầng trên."""
    return min(CEILING_MAX_M, level_height_m - CEILING_BELOW_TOP_M)


MIN_WALL_LENGTH_MM: Final = 20
"""Tường ngắn hơn 20 mm → skipped major."""
MIN_OPENING_MM: Final = 50
"""Ô mở rộng/cao ≤ 50 mm → skipped major."""
MIN_ROOM_AREA_M2: Final = 0.2
"""Phòng < 0,2 m² → skipped major."""
WALL_JOIN_TOL_MM: Final = 30
"""Đầu tường chạm tường khác khi khoảng cách ≤ t/2 + 30 mm."""
SLIVER_AREA_M2: Final = 1e-6
"""Mảnh đa giác nhỏ hơn ngần này (m²) bị bỏ sau phép boolean 2D (chân tường, sàn, trần)."""

STAIR_MAX_RISER_MM: Final = 175
"""Số bậc = ceil(rise / 175)."""
STAIR_LEVEL_TOL_MM: Final = 10
"""Tầng trên khớp khi elevation = elev + height ± 10 mm."""
STAIR_MIN_SIDE_MM: Final = 100
"""Hộp bao cầu thang có cạnh < 100 mm (suy biến) → skipped major."""

# Bộ cửa đi bản lề
DOOR_LINING_M: Final = 0.045
"""Khung lót 45 mm x dày tường."""
DOOR_TRIM_W_M: Final = 0.07
DOOR_TRIM_T_M: Final = 0.016
"""Nẹp 70 x 16 mm hai mặt."""
DOOR_LEAF_T_M: Final = 0.04
"""Cánh dày 40 mm."""
DOOR_THRESHOLD_M: Final = 0.02
"""Ngưỡng 20 mm."""
SLIDING_DOOR_PANELS: Final = 2
"""Cửa lùa / cửa xếp: 2 tấm."""

# Cửa sổ
WINDOW_FRAME_W_M: Final = 0.05
WINDOW_FRAME_D_M: Final = 0.07
"""Khung 50 x 70 mm."""
GLASS_T_M: Final = 0.008
"""Kính 8 mm."""
WINDOW_SILL_T_M: Final = 0.03
"""Bậu đá 30 mm phía trong."""

NEUTRAL_COLORS: Final = {
    "wall_interior": "#f2ede3",
    "wall_exterior": "#f2ede3",
    "wall_cap": "#f2ede3",
    "floor": "#c8c8c4",
    "ceiling": "#ffffff",
    "slab": "#a9a9a4",
    "frame": "#e8e4dc",
    "glass": "#dfeef2",
    "metal": "#9a9ea3",
    "door_leaf": "#e8e4dc",
    "stone": "#e4e1da",
    "wall_partition": "#f2ede3",
    "window_frame": "#e8e4dc",
    "window_glass": "#dfeef2",
    "stair_tread": "#e4e1da",
    "stair_side": "#d6d3cc",
}
"""Vật liệu trung tính theo vai trò: tường trắng ngà, sàn xám nhạt, trần trắng.

Không chọn gỗ/gạch theo công năng (đó là thiết kế, M4).
"""
NEUTRAL_LABELS: Final = {
    "wall_interior": "Tường trong (mặc định)",
    "wall_exterior": "Tường ngoài (mặc định)",
    "wall_cap": "Đỉnh tường (mặc định)",
    "floor": "Sàn (mặc định)",
    "ceiling": "Trần (mặc định)",
    "slab": "Sàn kết cấu (mặc định)",
    "frame": "Khung cửa (mặc định)",
    "glass": "Kính (mặc định)",
    "metal": "Kim loại (mặc định)",
    "door_leaf": "Cánh cửa (mặc định)",
    "stone": "Đá (mặc định)",
    "wall_partition": "Tường ngăn (mặc định)",
    "window_frame": "Khung cửa sổ (mặc định)",
    "window_glass": "Kính cửa sổ (mặc định)",
    "stair_tread": "Mặt bậc (mặc định)",
    "stair_side": "Thành cầu thang (mặc định)",
}
NEUTRAL_PBR: Final = {
    "glass": (0.05, 0.0, 0.9),
    "window_glass": (0.05, 0.0, 0.9),
    "metal": (0.35, 1.0, 0.0),
    "stone": (0.5, 0.0, 0.0),
}
"""(roughness, metallic, transmission) khác mặc định (0.9, 0, 0) cho kính và kim loại."""
