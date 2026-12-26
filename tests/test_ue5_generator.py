import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path

from editor_basics import ImportedTask, add_editor_basics
from ueforge.cli import create_default_container
from ueforge.manifest import load_manifest, resolve_targets


class TestUE5Generator(unittest.TestCase):
    def test_emitted_script_executes_against_mock_unreal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sm_script = root / "assets/vehicles/truck/generate_truck.py"
            sm_script.parent.mkdir(parents=True)
            sm_script.write_text("# truck", encoding="utf-8")
            sm_fbx = sm_script.parent / "export/SM_Vehicle_Truck.fbx"
            sm_fbx.parent.mkdir(parents=True)
            sm_fbx.write_bytes(b"FBX")

            sk_script = root / "assets/chars/hero/generate_hero.py"
            sk_script.parent.mkdir(parents=True)
            sk_script.write_text("# hero", encoding="utf-8")
            sk_fbx = sk_script.parent / "export/SK_Hero.fbx"
            sk_fbx.parent.mkdir(parents=True)
            sk_fbx.write_bytes(b"FBX")

            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                '''
[project]
name = "MockUE"

[[rules]]
name = "vehicles"
script_glob = "assets/vehicles/*/generate_*.py"
ue5_dest = "/Game/Assets/Vehicles/{asset_name_pascal}"
profile = "static_mesh"

[[rules]]
name = "chars"
script_glob = "assets/chars/*/generate_*.py"
ue5_dest = "/Game/Assets/Characters/{asset_name_pascal}"
profile = "skeletal_mesh"
''',
                encoding="utf-8",
            )

            container = create_default_container()
            m = load_manifest(manifest_file)
            plan = container.planner.create_plan(m, resolve_targets(m))
            out_script = container.ue5_importer.emit_script(plan)
            self.assertTrue(out_script.exists())

            imported_tasks = []
            saved_dirs = []

            class FakeImportData:
                auto_generate_collision = True
                combine_meshes = True
                import_uniform_scale = 0.0

            class FakeFbxImportUI:
                def __init__(self):
                    self.static_mesh_import_data = FakeImportData()
                    self.skeletal_mesh_import_data = FakeImportData()

            class FakeTask(ImportedTask):
                pass

            unreal_mod = types.ModuleType("unreal")
            unreal_mod.FbxImportUI = FakeFbxImportUI
            unreal_mod.AssetImportTask = FakeTask
            unreal_mod.FBXImportType = types.SimpleNamespace(
                FBXIT_STATIC_MESH="STATIC",
                FBXIT_SKELETAL_MESH="SKELETAL",
            )
            unreal_mod.AssetToolsHelpers = types.SimpleNamespace(
                get_asset_tools=lambda: types.SimpleNamespace(
                    import_asset_tasks=lambda tasks: imported_tasks.extend(tasks)
                )
            )
            unreal_mod.EditorAssetLibrary = types.SimpleNamespace(
                save_directory=lambda d, **kw: saved_dirs.append(d)
            )
            unreal_mod.log = lambda msg: None
            unreal_mod.log_warning = lambda msg: None

            old = sys.modules.get("unreal")
            add_editor_basics(unreal_mod, root)
            sys.modules["unreal"] = unreal_mod
            try:
                runpy.run_path(str(out_script), run_name="__main__")
            finally:
                if old is not None:
                    sys.modules["unreal"] = old
                else:
                    sys.modules.pop("unreal", None)

            self.assertEqual(len(imported_tasks), 2)
            self.assertEqual(sorted(saved_dirs), ["/Game/Assets/Characters/Hero", "/Game/Assets/Vehicles/Truck"])
            by_dest = {t.destination_path: t for t in imported_tasks}
            self.assertFalse(by_dest["/Game/Assets/Vehicles/Truck"].options.static_mesh_import_data.auto_generate_collision)
            self.assertTrue(by_dest["/Game/Assets/Characters/Hero"].options.import_as_skeletal)
            self.assertTrue(by_dest["/Game/Assets/Characters/Hero"].options.create_physics_asset)


if __name__ == "__main__":
    unittest.main()
