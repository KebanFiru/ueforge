"""Tests for single-layer and multi-layer animation support in ueforge."""

from __future__ import annotations

import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path

from editor_basics import ImportedTask, add_editor_basics
from ueforge.manifest.loader import ManifestLoader
from ueforge.manifest.resolver import TargetResolver
from ueforge.manifest.validator import ManifestValidator
from ueforge.planning.planner import IncrementalPlanner
from ueforge.runners.ue5_importer import collect_import_entries, render_ue5_import_script
from ueforge.runners.ue5_scaffolder import render_ue5_scaffold_script


class TestAnimationWorkflows(unittest.TestCase):
    def test_animation_profile_requires_skeleton_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game.uproject").write_text("{}", encoding="utf-8")
            anim_dir = root / "anims" / "locomotion"
            anim_dir.mkdir(parents=True)
            (anim_dir / "generate_loco.py").write_text("pass\n", encoding="utf-8")

            manifest_path = root / "ueforge.toml"
            manifest_path.write_text(
                """
[project]
name = "AnimProj"
uproject = "Game.uproject"
assets_root = "."

[[rules]]
name = "anims"
script_glob = "anims/*/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Animations/{asset_name_pascal}"
profile = "animation"
""",
                encoding="utf-8",
            )

            manifest = ManifestLoader().load(manifest_path)
            errors = ManifestValidator().validate(manifest)
            self.assertTrue(any("skeleton_path" in e for e in errors), errors)

    def test_two_pass_import_orders_skeleton_before_animations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game.uproject").write_text("{}", encoding="utf-8")
            char_exp = root / "chars" / "hero" / "export"
            anim_exp = root / "anims" / "idle" / "export"
            char_exp.mkdir(parents=True)
            anim_exp.mkdir(parents=True)
            (root / "chars" / "hero" / "generate_hero.py").write_text("pass\n", encoding="utf-8")
            (root / "anims" / "idle" / "generate_idle.py").write_text("pass\n", encoding="utf-8")
            (char_exp / "SK_Hero.fbx").write_text("fbx", encoding="utf-8")
            (anim_exp / "Anim_Idle.fbx").write_text("fbx", encoding="utf-8")

            manifest_path = root / "ueforge.toml"
            manifest_path.write_text(
                """
[project]
name = "AnimProj"
uproject = "Game.uproject"
assets_root = "."

[profiles.animation]
skeleton_path = "/Game/Chars/Hero/SK_Hero_Skeleton"
sample_rate = 30

[[rules]]
name = "anims"
script_glob = "anims/*/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Anims/{asset_name_pascal}"
profile = "animation"
priority = 10

[[rules]]
name = "chars"
script_glob = "chars/*/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Chars/{asset_name_pascal}"
profile = "skeletal_mesh"
priority = 20
""",
                encoding="utf-8",
            )

            manifest = ManifestLoader().load(manifest_path)
            self.assertEqual(ManifestValidator().validate(manifest), [])
            targets = TargetResolver().resolve(manifest)
            plan = IncrementalPlanner().create_plan(manifest, targets)
            entries = collect_import_entries(plan)
            script_text = render_ue5_import_script(plan, entries)

            script_file = root / "import_test.py"
            script_file.write_text(script_text, encoding="utf-8")

            events = []
            saved_assets = {}

            class FakeFbxImportUI:
                def __init__(self):
                    self.import_mesh = False
                    self.import_as_skeletal = False
                    self.import_materials = False
                    self.import_textures = False
                    self.import_animations = False
                    self.create_physics_asset = False
                    self.mesh_type_to_import = None
                    self.skeleton = None
                    self.skeletal_mesh_import_data = types.SimpleNamespace(import_uniform_scale=1.0)
                    self.static_mesh_import_data = types.SimpleNamespace(
                        auto_generate_collision=False, combine_meshes=False, import_uniform_scale=1.0
                    )
                    self.anim_sequence_import_data = types.SimpleNamespace(
                        import_uniform_scale=1.0,
                        custom_sample_rate=0,
                        remove_redundant_keys=False,
                        import_custom_attribute=False,
                        animation_length=0,
                    )

            class FakeTask(ImportedTask):
                pass

            def import_tasks(tasks):
                for t in tasks:
                    events.append((t.options.mesh_type_to_import, Path(t.filename).name, t.options.skeleton))
                    if t.options.mesh_type_to_import == "SKELETAL":
                        saved_assets["/Game/Chars/Hero/SK_Hero_Skeleton"] = object()

            fake_unreal = types.ModuleType("unreal")
            fake_unreal.FbxImportUI = FakeFbxImportUI
            fake_unreal.FBXImportType = types.SimpleNamespace(
                FBXIT_STATIC_MESH="STATIC",
                FBXIT_SKELETAL_MESH="SKELETAL",
                FBXIT_ANIMATION="ANIMATION",
            )
            fake_unreal.FBXAnimationLengthImportType = types.SimpleNamespace(FBXALIT_EXPORTED_TIME=0)
            fake_unreal.AssetImportTask = FakeTask
            fake_unreal.AssetToolsHelpers = types.SimpleNamespace(
                get_asset_tools=lambda: types.SimpleNamespace(import_asset_tasks=import_tasks)
            )
            fake_unreal.EditorAssetLibrary = types.SimpleNamespace(
                load_asset=lambda path: saved_assets.get(path),
                save_directory=lambda *a, **kw: None,
            )
            fake_unreal.log = lambda msg: None
            fake_unreal.log_warning = lambda msg: None

            old_unreal = sys.modules.get("unreal")
            add_editor_basics(fake_unreal, root)
            sys.modules["unreal"] = fake_unreal
            try:
                ns = runpy.run_path(str(script_file), run_name="test_import")
                count = ns["import_all_assets"]()
            finally:
                if old_unreal is None:
                    sys.modules.pop("unreal", None)
                else:
                    sys.modules["unreal"] = old_unreal

            self.assertEqual(count, 2)
            self.assertEqual(events[0][0], "SKELETAL")
            self.assertEqual(events[0][1], "SK_Hero.fbx")
            self.assertEqual(events[1][0], "ANIMATION")
            self.assertEqual(events[1][1], "Anim_Idle.fbx")
            self.assertIsNotNone(events[1][2])

    def test_anim_montages_and_multilayer_anim_blueprints_scaffold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game.uproject").write_text("{}", encoding="utf-8")
            manifest_path = root / "ueforge.toml"
            manifest_path.write_text(
                """
[project]
name = "AnimProj"
uproject = "Game.uproject"
assets_root = "."

[[anim_montages]]
name = "AM_Slash"
dest = "/Game/Animations/Montages"
skeleton = "/Game/Chars/Hero/SK_Hero_Skeleton"
sequence = "/Game/Animations/Combat/Anim_Slash"
slot_name = "UpperBody"
blend_in = 0.1
blend_out = 0.15

[[anim_blueprints]]
name = "ABP_Hero"
dest = "/Game/Animations/Blueprints"
parent_class = "/Script/Game.HeroAnimInstance"
skeleton = "/Game/Chars/Hero/SK_Hero_Skeleton"
default_slot = "DefaultSlot"
layers = [
    { name = "UpperBody", slot_name = "UpperBody", branch_bone = "spine_01", blend_depth = 0 },
    { name = "Head", slot_name = "HeadSlot", branch_bone = "neck_01", blend_depth = 1 },
]
""",
                encoding="utf-8",
            )

            manifest = ManifestLoader().load(manifest_path)
            self.assertEqual(ManifestValidator().validate(manifest), [])
            script_text = render_ue5_scaffold_script(manifest)
            script_file = root / "scaffold_test.py"
            script_file.write_text(script_text, encoding="utf-8")

            slots_added = []
            created_assets = []

            class FakeAsset:
                def __init__(self, name):
                    self.name = name
                    self.props = {}
                def set_editor_property(self, k, v):
                    self.props[k] = v
                def generated_class(self):
                    return self

            class FakeFactory:
                def set_editor_property(self, k, v):
                    pass

            fake_unreal = types.ModuleType("unreal")
            fake_unreal.AnimMontage = object
            fake_unreal.AnimMontageFactory = FakeFactory
            fake_unreal.AnimBlueprint = object
            fake_unreal.AnimBlueprintFactory = FakeFactory
            fake_unreal.AnimationLibrary = types.SimpleNamespace(
                add_slot_to_skeleton=lambda skel, name: slots_added.append(name)
            )
            fake_unreal.EditorAssetLibrary = types.SimpleNamespace(
                does_asset_exist=lambda p: False,
                load_asset=lambda p: FakeAsset(p),
                save_directory=lambda *a, **kw: None,
            )
            fake_unreal.AssetToolsHelpers = types.SimpleNamespace(
                get_asset_tools=lambda: types.SimpleNamespace(
                    create_asset=lambda name, dest, cls, fac: (created_assets.append(f"{dest}/{name}"), FakeAsset(name))[1]
                )
            )
            fake_unreal.load_class = lambda outer, name: object
            fake_unreal.get_default_object = lambda cls: FakeAsset("CDO")
            fake_unreal.KismetEditorUtilities = types.SimpleNamespace(compile_blueprint=lambda bp: None)
            fake_unreal.log = lambda msg: None

            old_unreal = sys.modules.get("unreal")
            add_editor_basics(fake_unreal, root)
            sys.modules["unreal"] = fake_unreal
            try:
                ns = runpy.run_path(str(script_file), run_name="test_scaffold")
                counts = ns["scaffold_all"]()
            finally:
                if old_unreal is None:
                    sys.modules.pop("unreal", None)
                else:
                    sys.modules["unreal"] = old_unreal

            self.assertEqual(counts["anim_montages"], 1)
            self.assertEqual(counts["anim_blueprints"], 1)
            self.assertIn("UpperBody", slots_added)
            self.assertIn("HeadSlot", slots_added)
            self.assertIn("/Game/Animations/Montages/AM_Slash", created_assets)
            self.assertIn("/Game/Animations/Blueprints/ABP_Hero", created_assets)


if __name__ == "__main__":
    unittest.main()
