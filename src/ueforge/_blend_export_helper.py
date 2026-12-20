"""Built-in headless Blender helper for exporting artist `.blend` files to UE5 FBX.

Invoked automatically by `ueforge build-assets`:
    blender --background <asset.blend> --python _blend_export_helper.py -- --out <out.fbx> [--bake-anim]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import bpy


def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []

    parser = argparse.ArgumentParser(description="ueforge headless .blend -> UE5 .fbx exporter")
    parser.add_argument("--out", required=True, help="Output FBX filepath")
    parser.add_argument("--bake-anim", action="store_true", help="Bake animation into FBX")
    parser.add_argument("--scale", type=float, default=1.0, help="Global export scale")
    return parser.parse_args(argv)


def export_blend_to_fbx(out_path: Path, bake_anim: bool = False, scale: float = 1.0) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.fbx(
        filepath=str(out_path),
        use_selection=False,
        global_scale=float(scale),
        apply_unit_scale=True,
        apply_scale_options="FBX_SCALE_ALL",
        axis_forward="X",
        axis_up="Z",
        mesh_smooth_type="FACE",
        add_leaf_bones=False,
        bake_anim=bool(bake_anim),
    )
    print(f"[ueforge] Exported .blend -> {out_path}")


def main() -> None:
    args = _parse_args()
    export_blend_to_fbx(Path(args.out).resolve(), bake_anim=args.bake_anim, scale=args.scale)


if __name__ == "__main__":
    main()
