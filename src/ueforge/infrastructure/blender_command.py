"""How a found Blender is started: the real executable, or a Python that has the `bpy` module."""

from __future__ import annotations

import re
from pathlib import Path
from typing import List

BPY_SHIM = Path(__file__).resolve().parents[1] / "runners" / "_bpy_as_blender.py"


def blender_argv(blender_bin: str) -> List[str]:
    name = blender_bin.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if re.fullmatch(r"python[\d.]*(\.exe)?", name):
        return [blender_bin, str(BPY_SHIM)]
    return [blender_bin]
