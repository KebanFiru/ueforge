import tempfile
import unittest
from pathlib import Path

from ueforge.manifest import load_manifest, resolve_targets
from ueforge.planning import IncrementalPlanner, JsonFileStateStore, mark_target_synced


class TestPlanner(unittest.TestCase):
    def test_incremental_dirty_clean_redirty_and_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shared = root / "shared_utils.py"
            shared.write_text("v1", encoding="utf-8")

            script = root / "assets/weapons/cutlass/generate_cutlass.py"
            script.parent.mkdir(parents=True)
            script.write_text("print('v1')", encoding="utf-8")

            fbx = script.parent / "export/SM_Weapon_Cutlass.fbx"
            fbx.parent.mkdir(parents=True)
            fbx.write_bytes(b"FBX_V1")

            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                '''
[project]
name = "TestGame"
shared_deps = ["shared_utils.py"]

[[rules]]
name = "weapons"
script_glob = "assets/weapons/*/generate_*.py"
ue5_dest = "/Game/Assets/Weapons/{asset_name_pascal}"
profile = "static_mesh"
''',
                encoding="utf-8",
            )

            m = load_manifest(manifest_file)
            targets = resolve_targets(m)
            store = JsonFileStateStore()
            planner = IncrementalPlanner(state_store=store)

            p1 = planner.create_plan(m, targets)
            self.assertEqual(p1.dirty_targets, 1)
            self.assertEqual(p1.targets[0].reason, "never_built")

            state = store.load(root)
            mark_target_synced(state, p1.targets[0], "ue5_import")
            store.save(root, state)

            p2 = planner.create_plan(m, targets)
            self.assertEqual(p2.dirty_targets, 0)
            self.assertEqual(p2.up_to_date_targets, 1)

            shared.write_text("v2", encoding="utf-8")
            p3 = planner.create_plan(m, targets)
            self.assertEqual(p3.dirty_targets, 1)
            self.assertEqual(p3.targets[0].reason, "inputs_changed")

            p4 = planner.create_plan(m, targets, force=True)
            self.assertEqual(p4.targets[0].reason, "forced")


if __name__ == "__main__":
    unittest.main()
