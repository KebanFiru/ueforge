"""Runs inside Blender: calls the project's scene function, checks the placement and draws the views.

    blender -b --python-exit-code 1 --python _draw_scene.py -- request.json answer.json

Everything the scene function passes in or gets back is in Unreal axes, centimetres and degrees.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from ueforge.preview.cpp_text import CppText, add, scaled  # noqa: E402
from ueforge.preview.verdicts import facing_verdict, floor_verdict, rotator_rows, top_verdict  # noqa: E402

COLLISION = ("UCX_", "UBX_", "USP_", "UCP_")
FLIP = Matrix.Diagonal((1, -1, 1, 1))


def to_blender(m: Matrix) -> Matrix:
    """Unreal (left-handed, cm) to the Blender import (Y mirrored, m)."""
    out = FLIP @ m @ FLIP
    out.translation *= 0.01
    return out


def to_unreal(m: Matrix) -> Matrix:
    out = FLIP @ m @ FLIP
    out.translation *= 100.0
    return out


def transform(location=(0, 0, 0), rotation=(0, 0, 0), scale=1.0) -> Matrix:
    return Matrix.Translation(Vector(location)) @ Matrix(rotator_rows(*rotation)) @ Matrix.Scale(scale, 4)


def _import(path: str) -> list:
    before = set(bpy.data.objects)
    with contextlib.redirect_stdout(io.StringIO()):
        bpy.ops.import_scene.fbx(filepath=path, use_custom_normals=False)
    bpy.context.view_layer.update()
    return [o for o in bpy.data.objects if o not in before]


def _material(rgb) -> bpy.types.Material:
    name = "flat " + " ".join(f"{c:.3f}" for c in rgb)
    material = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    material.use_nodes = True
    material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*rgb, 1)
    return material


class Item:
    """Something placed: `matrix` is its Unreal transform within its cell (or the world)."""

    def __init__(self, name: str, matrix: Matrix, objects=(), cell=None) -> None:
        self.name, self.matrix, self.objects, self.cell = name, matrix, list(objects), cell

    @property
    def location(self):
        return tuple(self.matrix.translation)

    def heights(self) -> tuple:
        """Lowest and highest point in cm."""
        m = to_blender(self.matrix)
        z = [(m @ v.co).z * 100 for o in self.objects for v in o.data.vertices]
        return min(z), max(z)


class Rig:
    """A skeletal mesh; `pose` gives a character standing in the scene."""

    def __init__(self, scene: "Scene", mesh: str) -> None:
        self.scene = scene
        objects = _import(scene.mesh_path(mesh))
        self.arm = next(o for o in objects if o.type == "ARMATURE")
        self.skins = [o for o in objects if o.type == "MESH" and not o.name.startswith(COLLISION)]
        self.rest = {b.name: self.arm.matrix_world @ b.matrix_local for b in self.arm.data.bones}
        for o in objects:
            o.hide_render = True
        self._told: set = set()
        self._poses = {None: (self._snapshot(), {n: Matrix.Identity(4) for n in self.rest})}

    def bone(self, name: str) -> tuple:
        """Where a bone is in the reference pose, from the mesh's origin."""
        return tuple(to_unreal(self.rest[name]).translation)

    def beyond(self, start: str, end: str, distance: float) -> tuple:
        """The point `distance` past bone `end`, seen from bone `start` (a grip in front of the wrist)."""
        a, b = Vector(self.bone(start)), Vector(self.bone(end))
        return tuple(b + (b - a).normalized() * distance)

    def _snapshot(self) -> list:
        graph, out = bpy.context.evaluated_depsgraph_get(), []
        for skin in self.skins:
            seen = skin.evaluated_get(graph)
            mesh = bpy.data.meshes.new_from_object(seen, depsgraph=graph)
            mesh.transform(seen.matrix_world)
            out.append(mesh)
        return out

    def _posed(self, clip, frame):
        key = (clip, frame) if clip else None
        if key not in self._poses:
            objects = _import(self.scene.mesh_path(clip))
            other = next(o for o in objects if o.type == "ARMATURE")
            bpy.context.scene.frame_set(frame)
            bpy.context.view_layer.update()
            # The importer takes a clip's first frame for its rest pose, so copy where the bones are, not their channels.
            want = {n: other.matrix_world @ other.pose.bones[n].matrix for n in self.rest if n in other.pose.bones}
            for bone in sorted(self.arm.pose.bones, key=lambda b: len(b.parent_recursive)):
                if bone.name in want:
                    bone.matrix = self.arm.matrix_world.inverted() @ want[bone.name]
                    bpy.context.view_layer.update()
            moved = {n: self.arm.matrix_world @ self.arm.pose.bones[n].matrix @ self.rest[n].inverted() for n in self.rest}
            self._poses[key] = (self._snapshot(), {n: to_unreal(m) for n, m in moved.items()})
            for o in objects:
                bpy.data.objects.remove(o)
        return self._poses[key]

    def pose(self, clip=None, frame=5, location=(0, 0, 0), yaw=0.0, mesh_location=(0, 0, 0), mesh_rotation=(0, 0, 0),
             front=None, views=None) -> "Character":
        """`location`/`yaw`: the actor. `mesh_*`: its mesh component. `front=("foot_r", "ball_r")` checks where it faces."""
        meshes, moved = self._posed(clip, frame)
        actor = transform(location, (0, yaw, 0))
        body = actor @ transform(mesh_location, mesh_rotation)
        item = self.scene.add_meshes("character", meshes, body, views)
        character = Character(self, item, actor, moved)
        if front:
            toe = Vector(self.bone(front[1])) - Vector(self.bone(front[0]))
            character.front = transform(rotation=(0, math.degrees(math.atan2(toe.y, toe.x)), 0))
            seen = (actor.inverted() @ body).to_3x3() @ toe
            verdict = facing_verdict(seen.x, seen.y)
            if verdict not in self._told:  # The same turn on every pose is one mistake
                self._told.add(verdict)
                self.scene.report("facing", self.scene.where("character"), verdict)
        return character


class Character:
    def __init__(self, rig: Rig, item: Item, actor: Matrix, moved: dict) -> None:
        self.rig, self.item, self.moved = rig, item, moved
        self.actor = Item("actor", actor, cell=item.cell)
        self.front = Matrix.Identity(4)

    def attach(self, mesh, bone: str, offset=(0, 0, 0), origin=(0, 0, 0), upright=False, views=None) -> Item:
        """Hang a mesh (or, with None, only a frame for `parent=`) on a bone.

        It is put at `origin` + `offset` in the reference pose (offset along the character's front) and moves with the bone.
        `upright` keeps it level, turned only with the actor.
        """
        follow = self.item.matrix @ self.moved[bone]
        if upright:
            matrix = Matrix.Translation(follow @ Vector(origin)) @ self.actor.matrix.to_3x3().to_4x4() @ transform(offset)
        else:
            matrix = follow @ transform(origin) @ self.front @ transform(offset)
        if mesh is None:
            return Item(bone, matrix, cell=self.item.cell)
        return self.rig.scene.add_meshes(mesh, self.rig.scene.mesh(mesh), matrix, views)


class Scene:
    def __init__(self, request: dict) -> None:
        self.name, self.root = request["name"], Path(request["root"])
        self._meshes, self._out, self._threads = request["meshes"], Path(request["out"]), request["threads"]
        self.used, self.images, self.findings = set(), [], []
        self._loaded, self._floors, self._views, self._cells = {}, {}, [], []
        self._only: list = []  # (object, names of the views that show it)
        self._cell = None
        self._columns, self._cell_size = 6, (270.0, 290.0)
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)

    # --- values -------------------------------------------------------------------------------------------------
    add = staticmethod(add)
    scaled = staticmethod(scaled)

    def cpp(self, *paths: str) -> CppText:
        """The text of project files (joined), with `find`, `all`, `number`, `has` and `between`."""
        text = []
        for path in paths:
            file = self.root / path
            self.used.add(str(file))
            if not file.is_file():
                raise FileNotFoundError(f"{path} is not in the previewed sources")
            text.append(file.read_text(encoding="utf-8", errors="replace"))
        return CppText("\n".join(text), " + ".join(paths))

    def report(self, check: str, subject: str, message, severity: str = "error") -> None:
        if message:
            self.findings.append({"severity": severity, "check": check, "subject": f"{self.name}: {subject}", "message": message})

    def where(self, name: str) -> str:
        return f"{self._cell[1]} {name}" if self._cell else name

    # --- placing ------------------------------------------------------------------------------------------------
    def mesh_path(self, name: str) -> str:
        if name not in self._meshes:
            raise KeyError(f"no exported mesh called {name} (check `assets` of the [[preview]] entry)")
        self.used.add(self._meshes[name])
        return self._meshes[name]

    def mesh(self, name: str) -> list:
        if name not in self._loaded:
            objects, parts = _import(self.mesh_path(name)), []
            for o in objects:
                if o.type == "MESH" and not o.name.startswith(COLLISION):
                    part = o.data.copy()
                    part.transform(o.matrix_world)
                    parts.append(part)
            for o in objects:
                bpy.data.objects.remove(o)
            self._loaded[name] = parts
        return self._loaded[name]

    def _link(self, obj, matrix: Matrix, views):
        if self._cell:
            obj.parent = self._cell[0]
        obj.matrix_basis = matrix
        bpy.context.scene.collection.objects.link(obj)
        if views:
            self._only.append((obj, tuple(views)))
        return obj

    def add_meshes(self, name: str, meshes: list, matrix: Matrix, views=None) -> Item:
        objects = [self._link(bpy.data.objects.new(name, m), to_blender(matrix), views) for m in meshes]
        return Item(name, matrix, objects, self._cell)

    def rig(self, mesh: str) -> Rig:
        return Rig(self, mesh)

    def place(self, mesh: str, location=(0, 0, 0), rotation=(0, 0, 0), scale=1.0, parent=None, views=None) -> Item:
        """`rotation` is (pitch, yaw, roll). `parent`: an item (or character.actor) the values are relative to."""
        matrix = transform(location, rotation, scale)
        return self.add_meshes(mesh, self.mesh(mesh), parent.matrix @ matrix if parent else matrix, views)

    def box(self, location, size, color=(0.5, 0.5, 0.5), views=None) -> None:
        mesh, shape = bpy.data.meshes.new("box"), bmesh.new()
        bmesh.ops.create_cube(shape, size=0.01)
        shape.to_mesh(mesh)
        shape.free()
        mesh.materials.append(_material(color))
        self._link(bpy.data.objects.new("box", mesh), to_blender(Matrix.Translation(Vector(location)) @ Matrix.Diagonal((*size, 1))), views)

    def grid(self, columns: int, width: float = 270.0, height: float = 290.0) -> None:
        self._columns, self._cell_size = columns, (width, height)

    def cell(self, label: str) -> None:
        """Start the next field of a labelled sheet, with a floor and an arrow pointing forward (+X)."""
        empty = bpy.data.objects.new("cell", None)
        bpy.context.scene.collection.objects.link(empty)
        curve = bpy.data.curves.new("label", "FONT")
        curve.body, curve.size, curve.align_x = label, 0.22, "CENTER"
        curve.materials.append(_material((0.02, 0.02, 0.02)))
        text = bpy.data.objects.new("label", curve)
        text.parent = empty
        bpy.context.scene.collection.objects.link(text)
        self._cell = (empty, label, text)
        self._cells.append(self._cell)
        self.box((0, 0, -3), (160, 160, 5), (0.62, 0.45, 0.28))
        self.box((75, 0, 2), (70, 5, 3), (0.8, 0.02, 0.02))
        self.box((110, 0, 2), (12, 20, 3), (0.8, 0.02, 0.02))

    # --- checks -------------------------------------------------------------------------------------------------
    def check_floor(self, item: Item, floor: str, name: str = "", tolerance: float = 5.0, settles_from: float = 0.0) -> None:
        """Does the item stand on the mesh `floor` (placed at the origin)? See verdicts.floor_verdict."""
        if floor not in self._floors:
            vertices, faces = [], []
            for mesh in self.mesh(floor):
                base = len(vertices)
                vertices += [v.co for v in mesh.vertices]
                faces += [[base + i for i in f.vertices] for f in mesh.polygons]
            self._floors[floor] = BVHTree.FromPolygons(vertices, faces)
        hit = self._floors[floor].ray_cast(to_blender(item.matrix).translation + Vector((0, 0, 0.6)), Vector((0, 0, -1)))[0]
        verdict = floor_verdict(item.heights()[0], hit.z * 100 if hit else None, tolerance, settles_from)
        self.report("floor", name or item.name, verdict)

    def check_top(self, item: Item, limit: float) -> None:
        self.report("height", self.where(item.name), top_verdict(*item.heights(), limit))

    # --- drawing ------------------------------------------------------------------------------------------------
    def view(self, name: str, direction, target=(0, 0, 0), width: float = 1000.0, size=(1400, 1000), cut=None) -> None:
        """`direction`: from the target to the camera. `width`: cm across the picture; 0 fits the sheet of cells.
        `cut`: take away what is nearer to the camera than this many cm in front of the target."""
        self._views.append((name, Vector(direction).normalized(), Vector(target), width, size, cut))

    def draw(self) -> None:
        scene = bpy.context.scene
        scene.world = scene.world or bpy.data.worlds.new("sky")
        scene.world.use_nodes = True
        sky = scene.world.node_tree.nodes["Background"].inputs
        sky[0].default_value, sky[1].default_value = (0.75, 0.83, 0.9, 1), 0.7
        self._sun((50, 0, 100), 3.0)
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples, scene.cycles.use_denoising, scene.cycles.max_bounces = 12, False, 2
        scene.render.threads_mode, scene.render.threads = "FIXED", self._threads
        scene.view_settings.view_transform = "Standard"
        scene.render.image_settings.file_format = "PNG"
        camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
        scene.collection.objects.link(camera)
        scene.camera, camera.data.type, camera.data.clip_end = camera, "ORTHO", 2000
        for name, direction, target, width, size, cut in self._views:
            d = Vector((direction.x, -direction.y, direction.z))
            center = Vector((target.x, -target.y, target.z)) * 0.01
            if self._cells:
                center, width, size = self._arrange(d)
            for obj, views in self._only:
                obj.hide_render = name not in views
            camera.location = center + d * 200
            camera.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
            camera.data.ortho_scale = width * 0.01
            scene.render.resolution_x, scene.render.resolution_y = size
            path = self._out / f"{self.name}_{name}.png"
            scene.render.filepath = str(path)
            swapped = self._cut(center, d, cut * 0.01) if cut is not None else []
            fill = self._sun((65, 0, math.degrees(math.atan2(d.y, d.x)) + 90), 2.5) if cut is not None else None
            with contextlib.redirect_stdout(io.StringIO()):
                bpy.ops.render.render(write_still=True)
            for obj, mesh in swapped:
                obj.data = mesh
            if fill:
                bpy.data.objects.remove(fill)
            self.images.append(str(path))

    def _sun(self, degrees, energy: float):
        sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
        sun.data.energy, sun.rotation_euler = energy, [math.radians(a) for a in degrees]
        bpy.context.scene.collection.objects.link(sun)
        return sun

    def _arrange(self, d: Vector):
        """Lay the cells out side by side as seen from this camera."""
        azimuth, (dx, dz) = math.atan2(d.y, d.x), (v * 0.01 for v in self._cell_size)
        right, near = Vector((-math.sin(azimuth), math.cos(azimuth), 0)), Vector((math.cos(azimuth), math.sin(azimuth), 0))
        columns = min(self._columns, len(self._cells))
        rows = math.ceil(len(self._cells) / columns)
        for i, (empty, _, text) in enumerate(self._cells):
            empty.location = right * ((i % columns) - (columns - 1) / 2) * dx + Vector((0, 0, -(i // columns) * dz))
            text.location = near * 1.5 + Vector((0, 0, -0.42))
            text.rotation_euler = (math.radians(90), 0, azimuth + math.radians(90))
        height = rows * dz + 0.3
        return Vector((0, 0, 1.0 - (rows - 1) * dz / 2)), columns * dx * 100, (int(columns * dx * 100), int(height * 100))

    @staticmethod
    def _cut(center: Vector, d: Vector, distance: float) -> list:
        normal, swapped = Vector((d.x, d.y, 0)).normalized(), []
        bpy.context.view_layer.update()
        for obj in bpy.context.scene.objects:
            if obj.type != "MESH" or obj.hide_render:
                continue
            shape, inverse = bmesh.new(), obj.matrix_world.inverted()
            shape.from_mesh(obj.data)
            shape.transform(obj.matrix_world)
            bmesh.ops.bisect_plane(shape, geom=shape.verts[:] + shape.edges[:] + shape.faces[:],
                                   plane_co=center + normal * distance, plane_no=normal, clear_outer=True)
            shape.transform(inverse)
            mesh = obj.data.copy()
            shape.to_mesh(mesh)
            shape.free()
            swapped.append((obj, obj.data))
            obj.data = mesh
        return swapped


def main() -> None:
    request_path, answer_path = sys.argv[sys.argv.index("--") + 1:][:2]
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    script = Path(request["script"])
    sys.path.insert(0, str(script.parent))
    spec = importlib.util.spec_from_file_location("ueforge_preview_scenes", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    scene = Scene(request)
    getattr(module, request["function"])(scene, *([request["variant"]] if request["variant"] else []))
    scene.draw()
    helpers = [getattr(m, "__file__", None) for m in list(sys.modules.values())]
    scene.used |= {str(script), *(f for f in helpers if f and Path(f).parent == script.parent)}
    answer = {"images": scene.images, "findings": scene.findings, "used": sorted(scene.used)}
    Path(answer_path).write_text(json.dumps(answer), encoding="utf-8")


if __name__ == "__main__":
    main()
