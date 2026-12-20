import json
import os
import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path

from ueforge.cli import create_default_container, main
from ueforge.manifest import load_manifest, resolve_targets, validate_manifest


class TestV02Features(unittest.TestCase):
    def test_blend_and_raw_fbx_discovery_and_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blend_file = root / "art/props/wooden_barrel.blend"
            blend_file.parent.mkdir(parents=True)
            blend_file.write_bytes(b"BLENDER")

            fbx_file = root / "vendor/anchor_prop.fbx"
            fbx_file.parent.mkdir(parents=True)
            fbx_file.write_bytes(b"FBX")

            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                '''
[project]
name = "MixedWorkflow"

[[rules]]
name = "props_blend"
blend_glob = "art/props/*.blend"
ue5_dest = "/Game/Assets/Props/{asset_name_pascal}"
profile = "static_mesh"

[[rules]]
name = "vendor_fbx"
fbx_glob = "vendor/*.fbx"
ue5_dest = "/Game/Assets/Vendor/{asset_name_pascal}"
profile = "static_mesh"
''',
                encoding="utf-8",
            )

            container = create_default_container()
            m = load_manifest(manifest_file)
            self.assertEqual(validate_manifest(m), [])
            targets = resolve_targets(m)
            self.assertEqual(len(targets), 2)

            plan = container.planner.create_plan(m, targets)
            by_name = {t.asset_name: t for t in plan.targets}

            self.assertEqual(by_name["wooden_barrel"].source_kind, "blend_file")
            self.assertEqual(by_name["wooden_barrel"].ue5_dest, "/Game/Assets/Props/WoodenBarrel")
            blend_cmd = container.blender_builder.build_command("blender", by_name["wooden_barrel"])
            self.assertIsNotNone(blend_cmd)
            self.assertIn("_blend_export_helper.py", " ".join(blend_cmd))
            self.assertIn("wooden_barrel.fbx", " ".join(blend_cmd))

            self.assertEqual(by_name["anchor_prop"].source_kind, "raw_fbx")
            self.assertEqual(len(by_name["anchor_prop"].exports_found), 1)
            self.assertIsNone(container.blender_builder.build_command("blender", by_name["anchor_prop"]))

            res = container.blender_builder.build(plan, dry_run=True)
            self.assertEqual(res.built, 1)
            self.assertEqual(res.skipped, 1)

    def test_rule_rejects_multiple_or_zero_source_globs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            m_both = root / "both.toml"
            m_both.write_text(
                '''
[project]
name = "Bad"
[[rules]]
name = "r"
script_glob = "a/*.py"
blend_glob = "a/*.blend"
ue5_dest = "/Game/A"
''',
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_manifest(m_both)

            m_none = root / "none.toml"
            m_none.write_text(
                '''
[project]
name = "Bad"
[[rules]]
name = "r"
ue5_dest = "/Game/A"
''',
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_manifest(m_none)

    def test_blend_export_helper_mock_bpy(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_fbx = Path(tmp) / "export/prop.fbx"
            calls = []

            bpy_mod = types.ModuleType("bpy")
            bpy_mod.ops = types.SimpleNamespace(
                export_scene=types.SimpleNamespace(
                    fbx=lambda **kw: calls.append(kw)
                )
            )
            helper_path = (
                Path(__file__).resolve().parents[1]
                / "src/ueforge/runners/_blend_export_helper.py"
            )

            old_bpy = sys.modules.get("bpy")
            old_argv = sys.argv
            sys.modules["bpy"] = bpy_mod
            sys.argv = [str(helper_path), "--", "--out", str(out_fbx), "--bake-anim"]
            try:
                runpy.run_path(str(helper_path), run_name="__main__")
            finally:
                sys.argv = old_argv
                if old_bpy is not None:
                    sys.modules["bpy"] = old_bpy
                else:
                    sys.modules.pop("bpy", None)

            self.assertEqual(len(calls), 1)
            self.assertTrue(out_fbx.parent.exists())
            self.assertTrue(calls[0]["bake_anim"])
            self.assertEqual(calls[0]["axis_forward"], "X")
            self.assertEqual(calls[0]["axis_up"], "Z")

    def test_ueforge_test_command_pass_filter_and_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pass_script = root / "pass_hook.py"
            pass_script.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
            fail_script = root / "fail_hook.py"
            fail_script.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")

            pass_cmd = json.dumps(f'"{sys.executable}" pass_hook.py')
            fail_cmd = json.dumps(f'"{sys.executable}" fail_hook.py')
            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                f'''
[project]
name = "TestsDemo"

[[tests]]
name = "pass_hook"
command = {pass_cmd}

[[tests]]
name = "fail_hook"
command = {fail_cmd}
''',
                encoding="utf-8",
            )

            container = create_default_container()
            m = load_manifest(manifest_file)
            all_sum = container.test_runner.run(m)
            self.assertEqual(all_sum.passed, 1)
            self.assertEqual(all_sum.failed, 1)

            dry_sum = container.test_runner.run(m, dry_run=True)
            self.assertEqual(dry_sum.passed, 2)
            self.assertEqual(dry_sum.failed, 0)

            old_cwd = Path.cwd()
            os.chdir(root)
            try:
                self.assertEqual(main(["test", "--filter", "pass_hook"]), 0)
                self.assertEqual(main(["test", "--filter", "fail_hook"]), 1)
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
