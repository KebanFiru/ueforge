"""Pure rules of the placement checks and the Unreal rotation convention; no Blender needed."""

from __future__ import annotations

import math
from typing import List, Optional


def rotator_rows(pitch: float, yaw: float, roll: float) -> List[List[float]]:
    """FRotator (degrees) as a matrix for column vectors, in Unreal axes."""
    p, y, r = map(math.radians, (pitch, yaw, roll))
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    return [
        [cp * cy, sr * sp * cy - cr * sy, -(cr * sp * cy + sr * sy), 0.0],
        [cp * sy, sr * sp * sy + cr * cy, cy * sr - cr * sp * sy, 0.0],
        [sp, -sr * cp, cr * cp, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]


def floor_verdict(low: float, floor: Optional[float], tolerance: float, settles_from: float) -> Optional[str]:
    """`settles_from`: the game itself lowers things that hang up to this high; 0 when it does not."""
    if floor is None:
        return "has no floor under it"
    gap = low - floor
    if gap < -tolerance:
        return f"is {-gap:.0f} cm inside the floor"
    if gap > max(tolerance, settles_from):
        return f"is {gap:.0f} cm above the floor"
    return None


def top_verdict(low: float, high: float, limit: float) -> Optional[str]:
    return f"reaches {high:.0f} cm, above the limit of {limit:.0f} (Z {low:.0f}..{high:.0f})" if high > limit else None


def facing_verdict(x: float, y: float, limit_deg: float = 20.0) -> Optional[str]:
    """(x, y): where the model's front points; forward is +X."""
    angle = math.degrees(math.atan2(y, x))
    return f"faces {angle:.0f} degrees away from forward" if abs(angle) > limit_deg else None
