"""Runs inside headless Blender: inspect exported FBX files and walk collision geometry.

    blender -b --python-exit-code 1 --python _inspect_models.py -- request.json result.json
"""

from __future__ import annotations

import json
import math
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _load(path: str) -> list:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=path)
    bpy.context.view_layer.update()
    return list(bpy.data.objects)


def _inspect(path: str) -> dict:
    objects = _load(path)
    meshes = [o for o in objects if o.type == "MESH" and not o.name.startswith(("UCX_", "UBX_", "USP_", "UCP_"))]
    moving = 0
    for action in bpy.data.actions:
        curves = [c for layer in getattr(action, "layers", []) for strip in layer.strips
                  for bag in strip.channelbags for c in bag.fcurves] or list(getattr(action, "fcurves", []))
        moving += sum(1 for c in curves if len({round(k.co.y, 4) for k in c.keyframe_points}) > 1)
    armatures = [o for o in objects if o.type == "ARMATURE"]
    return {
        "meshes": [o.name for o in meshes],
        "collision": [o.name for o in objects if o.name.startswith(("UCX_", "UBX_", "USP_", "UCP_"))],
        "empties": [o.name for o in objects if o.type == "EMPTY"],
        "bones": sorted(b.name for a in armatures for b in a.data.bones),
        "moving_curves": moving,
    }


def _walk(spec: dict) -> dict:
    """Flood fill the places a capsule can stand, from the start point, and report which goals it reaches."""
    objects = _load(spec["fbx"])
    solids = [o for o in objects if o.type == "MESH" and o.name.startswith(("UCX_", "UBX_", "USP_", "UCP_"))]
    solids = solids or [o for o in objects if o.type == "MESH"]
    verts, faces = [], []
    for obj in solids:
        base = len(verts)
        # Blender holds the import in metres with Y mirrored; convert back to Unreal centimetres.
        for v in obj.data.vertices:
            w = obj.matrix_world @ v.co
            verts.append(Vector((w.x * 100.0, -w.y * 100.0, w.z * 100.0)))
        faces.extend([base + i for i in p.vertices] for p in obj.data.polygons)
    tree = BVHTree.FromPolygons(verts, faces)

    cell, radius, height = spec["cell"], spec["radius"], spec["height"]
    step, min_up = spec["step_height"], math.cos(math.radians(spec["max_slope_deg"]))
    top = max(v.z for v in verts) + 10.0
    up, down = Vector((0, 0, 1)), Vector((0, 0, -1))
    columns: dict = {}

    def floors(ix: int, iy: int) -> list:
        key = (ix, iy)
        if key not in columns:
            found, z = [], top
            while True:
                hit, normal, _, _ = tree.ray_cast(Vector((ix * cell, iy * cell, z)), down)
                if hit is None:
                    break
                if abs(normal.z) >= min_up and normal.z != 0 and _clear(hit):
                    found.append(hit.z)
                z = hit.z - 0.5
            columns[key] = found
        return columns[key]

    # Lowest sphere centre of the capsule that does not touch a floor of the steepest walkable slope.
    low = min(radius / min_up + 2.0, height - radius)
    samples = max(1, math.ceil((height - radius - low) / (radius / 4.0)))
    axis = [low + (height - radius - low) * i / samples for i in range(samples + 1)]

    def _clear(floor: Vector) -> bool:
        if tree.ray_cast(floor + Vector((0, 0, 1.0)), up, height)[0] is not None:
            return False
        return all(tree.find_nearest(floor + Vector((0, 0, z)), radius - 1.0)[0] is None for z in axis)

    def node_at(point: list):
        x, y, z = point
        best = None
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                ix, iy = round(x / cell) + dx, round(y / cell) + dy
                for floor in floors(ix, iy):
                    gap = abs(floor - z)
                    if gap <= step and (best is None or gap + abs(dx) + abs(dy) < best[0]):
                        best = (gap + abs(dx) + abs(dy), (ix, iy, round(floor, 1)))
        return best[1] if best else None

    start = node_at(spec["start"])
    seen = set()
    stack = [start] if start else []
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        ix, iy, z = node
        for nx, ny in ((ix + 1, iy), (ix - 1, iy), (ix, iy + 1), (ix, iy - 1)):
            for floor in floors(nx, ny):
                if abs(floor - z) <= step:
                    stack.append((nx, ny, round(floor, 1)))
    goals = []
    for goal in spec["goals"]:
        node = node_at(goal["point"])
        goals.append({"name": goal["name"], "standable": node is not None, "reached": node in seen})
    return {"start_standable": start is not None, "reached_cells": len(seen), "goals": goals}


def main() -> None:
    request_path, result_path = sys.argv[sys.argv.index("--") + 1 :][:2]
    with open(request_path, encoding="utf-8") as handle:
        request = json.load(handle)
    result = {
        "models": {path: _inspect(path) for path in request.get("inspect", [])},
        "walks": [_walk(spec) for spec in request.get("walks", [])],
    }
    with open(result_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle)


if __name__ == "__main__":
    main()
