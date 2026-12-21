"""Default import profiles, validation constants, and naming utilities."""

from __future__ import annotations

import re
from typing import Any, Dict


VALID_INPUT_VALUE_TYPES = ("Boolean", "Axis1D", "Axis2D", "Axis3D")
VALID_MATERIAL_KINDS = ("mpc", "material_instance", "custom_hlsl")

DEFAULT_PROFILES: Dict[str, Dict[str, Any]] = {
    "static_mesh": {
        "import_mesh": True,
        "import_as_skeletal": False,
        "auto_generate_collision": False,
        "combine_meshes": False,
        "import_uniform_scale": 1.0,
        "import_materials": True,
        "import_textures": False,
        "create_physics_asset": False,
        "import_animations": False,
        "bake_anim": False,
    },
    "skeletal_mesh": {
        "import_mesh": True,
        "import_as_skeletal": True,
        "auto_generate_collision": False,
        "combine_meshes": False,
        "import_uniform_scale": 1.0,
        "import_materials": True,
        "import_textures": False,
        "create_physics_asset": True,
        "import_animations": False,
        "bake_anim": False,
    },
    "chaos_source": {
        "import_mesh": True,
        "import_as_skeletal": False,
        "auto_generate_collision": False,
        "combine_meshes": False,
        "import_uniform_scale": 1.0,
        "import_materials": True,
        "import_textures": False,
        "create_physics_asset": False,
        "import_animations": False,
        "bake_anim": False,
        "mark_for_chaos_gc": True,
    },
    "animation": {
        "import_mesh": False,
        "import_as_skeletal": False,
        "import_animations": True,
        "skeleton_path": "",
        "import_uniform_scale": 1.0,
        "import_materials": False,
        "import_textures": False,
        "create_physics_asset": False,
        "bake_anim": True,
        "sample_rate": 30,
        "remove_redundant_keys": True,
        "import_custom_attribute": True,
    },
    "audio": {
        "import_as_audio": True,
        "import_mesh": False,
        "import_animations": False,
        "sound_class": "",
        "attenuation_settings": "",
        "looping": False,
        "volume": 1.0,
        "compression_quality": 40,
    },
}


def to_pascal_case(name: str) -> str:
    """Convert snake_case or kebab-case identifier to PascalCase."""
    parts = [p for p in re.split(r"[-_\s]+", name.strip()) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts)
