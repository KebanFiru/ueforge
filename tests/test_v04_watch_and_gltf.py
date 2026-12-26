"""Tests for built-in glTF/GLB Interchange support, Blender skip logic, and WatchService."""

from __future__ import annotations

import contextlib
import io
import os
import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import List, Optional, Sequence

from editor_basics import ImportedTask, add_editor_basics
from ueforge.cli import build_parser, create_default_container
from ueforge.core import create_default_source_registry
from ueforge.domain.models import ToolStatus
from ueforge.manifest import ManifestLoader, TargetResolver, load_manifest, resolve_targets, validate_manifest
from ueforge.planning import IncrementalPlanner, JsonFileStateStore
from ueforge.runners import BlenderAssetBuilder, UE5ImportService, WatchService


class FakeExecutor:
    def __init__(self, touch_export: bool = False) -> None:
        self.commands: List[List[str]] = []
        self.touch_export = touch_export

    def run(self, cmd: Sequence[str], cwd: Path) -> int:
        cmd_list = list(cmd)
        self.commands.append(cmd_list)
        if self.touch_export and "--out" in cmd_list:
            out_path = Path(cmd_list[cmd_list.index("--out") + 1])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(b"FBX_EXPORT")
        return 0

    def run_shell(self, command: str, cwd: Path) -> int:
        return 0


class FakeToolchain:
    def find_blender(self) -> Optional[str]:
        return "/fake/blender"

    def find_unreal_editor_cmd(self) -> Optional[str]:
        return "/fake/UnrealEditor-Cmd"

    def find_unreal_build_tool(self) -> Optional[str]:
        return "/fake/Build.sh"

    def inspect_all(self) -> List[ToolStatus]:
        return []


def _make_base_mock_unreal(imported_tasks: list, saved_dirs: list, with_interchange: bool, interchange_calls: list):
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

    if with_interchange:
        class FakeImportParams:
            is_automated = False
            replace_existing = False

        class FakeManager:
            def import_asset(self, dest, source_data, params):
                interchange_calls.append((dest, source_data, params.is_automated, params.replace_existing))
                return True

        unreal_mod.ImportAssetParameters = FakeImportParams
        unreal_mod.InterchangeManager = types.SimpleNamespace(
            get_interchange_manager_scripted=lambda: FakeManager(),
            create_source_data=lambda path: path,
        )

    return unreal_mod


class TestGltfAndWatch(unittest.TestCase):
    def test_builtin_gltf_and_glb_interchange_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gltf = root / "art/gltf/chest.gltf"
            gltf.parent.mkdir(parents=True)
            gltf.write_text("{}", encoding="utf-8")

            glb = root / "art/gltf/barrel.glb"
            glb.write_bytes(b"GLB")

            fbx = root / "art/fbx/anchor.fbx"
            fbx.parent.mkdir(parents=True)
            fbx.write_bytes(b"FBX")

            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                '''
[project]
name = "GltfDemo"

[[rules]]
name = "gltf_assets"
gltf_glob = "art/gltf/*"
ue5_dest = "/Game/Assets/Gltf/{asset_name_pascal}"
profile = "static_mesh"

[[rules]]
name = "fbx_assets"
fbx_glob = "art/fbx/*.fbx"
ue5_dest = "/Game/Assets/Fbx/{asset_name_pascal}"
profile = "static_mesh"
''',
                encoding="utf-8",
            )

            container = create_default_container()
            m = load_manifest(manifest_file)
            self.assertEqual(validate_manifest(m), [])
            targets = resolve_targets(m)
            self.assertEqual(len(targets), 3)

            plan = container.planner.create_plan(m, targets)
            by_name = {t.asset_name: t for t in plan.targets}
            self.assertEqual(by_name["chest"].source_kind, "raw_gltf")
            self.assertEqual(by_name["barrel"].source_kind, "raw_gltf")
            self.assertIsNone(container.blender_builder.build_command("blender", by_name["chest"]))
            self.assertIsNone(container.blender_builder.build_command("blender", by_name["barrel"]))

            build_res = container.blender_builder.build(plan, dry_run=True)
            self.assertEqual(build_res.built, 0)
            self.assertEqual(build_res.skipped, 3)

            out_script = container.ue5_importer.emit_script(plan)
            self.assertTrue(out_script.exists())

            # 1) With UE5 InterchangeManager available
            imported_tasks, saved_dirs, ic_calls = [], [], []
            unreal_ic = _make_base_mock_unreal(imported_tasks, saved_dirs, True, ic_calls)
            old = sys.modules.get("unreal")
            add_editor_basics(unreal_ic, root)
            sys.modules["unreal"] = unreal_ic
            try:
                runpy.run_path(str(out_script), run_name="__main__")
            finally:
                if old is not None:
                    sys.modules["unreal"] = old
                else:
                    sys.modules.pop("unreal", None)

            self.assertEqual(len(ic_calls), 2)
            self.assertEqual(len(imported_tasks), 1)
            self.assertIsNotNone(imported_tasks[0].options)
            self.assertEqual(
                sorted(saved_dirs),
                ["/Game/Assets/Fbx/Anchor", "/Game/Assets/Gltf/Barrel", "/Game/Assets/Gltf/Chest"],
            )
            for dest, src, is_auto, replace in ic_calls:
                self.assertTrue(is_auto)
                self.assertTrue(replace)
                self.assertIn(dest, ["/Game/Assets/Gltf/Barrel", "/Game/Assets/Gltf/Chest"])

            # 2) Fallback without InterchangeManager: glTF tasks must have options=None, FBX keeps FbxImportUI
            imported_tasks2, saved_dirs2, ic_calls2 = [], [], []
            unreal_fb = _make_base_mock_unreal(imported_tasks2, saved_dirs2, False, ic_calls2)
            old = sys.modules.get("unreal")
            add_editor_basics(unreal_fb, root)
            sys.modules["unreal"] = unreal_fb
            try:
                runpy.run_path(str(out_script), run_name="__main__")
            finally:
                if old is not None:
                    sys.modules["unreal"] = old
                else:
                    sys.modules.pop("unreal", None)

            self.assertEqual(len(ic_calls2), 0)
            self.assertEqual(len(imported_tasks2), 3)
            by_dest = {t.destination_path: t for t in imported_tasks2}
            self.assertIsNone(by_dest["/Game/Assets/Gltf/Chest"].options)
            self.assertIsNone(by_dest["/Game/Assets/Gltf/Barrel"].options)
            self.assertIsNotNone(by_dest["/Game/Assets/Fbx/Anchor"].options)

    def test_blender_builder_skips_unchanged_hash_when_export_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blend = root / "art/props/crate.blend"
            blend.parent.mkdir(parents=True)
            blend.write_bytes(b"BLEND_V1")

            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                '''
[project]
name = "SkipDemo"

[[rules]]
name = "props"
blend_glob = "art/props/*.blend"
ue5_dest = "/Game/Assets/Props/{asset_name_pascal}"
profile = "static_mesh"
''',
                encoding="utf-8",
            )

            sources = create_default_source_registry()
            state_store = JsonFileStateStore()
            executor = FakeExecutor(touch_export=True)
            toolchain = FakeToolchain()
            planner = IncrementalPlanner(state_store=state_store, source_registry=sources)
            builder = BlenderAssetBuilder(executor, toolchain, state_store, sources)

            m = load_manifest(manifest_file)
            targets = resolve_targets(m)

            # First build runs Blender and creates export
            r1 = builder.build(planner.create_plan(m, targets))
            self.assertEqual(r1.built, 1)
            self.assertEqual(len(executor.commands), 1)

            # Second build skips because last_blender_input_hash matches and export exists
            r2 = builder.build(planner.create_plan(m, targets))
            self.assertEqual(r2.built, 0)
            self.assertEqual(r2.skipped, 1)
            self.assertEqual(len(executor.commands), 1)

            # Forced rebuild runs Blender again
            r3 = builder.build(planner.create_plan(m, targets, force=True))
            self.assertEqual(r3.built, 1)
            self.assertEqual(len(executor.commands), 2)

            # Changing the .blend triggers a rebuild
            blend.write_bytes(b"BLEND_V2_MODIFIED")
            r4 = builder.build(planner.create_plan(m, targets))
            self.assertEqual(r4.built, 1)
            self.assertEqual(len(executor.commands), 3)

    def test_watch_service_rebuilds_only_changed_blend_new_file_and_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blend_a = root / "art/props/barrel.blend"
            blend_b = root / "art/props/crate.blend"
            blend_a.parent.mkdir(parents=True)
            blend_a.write_bytes(b"A_V1")
            blend_b.write_bytes(b"B_V1")

            manifest_file = root / "ueforge.toml"
            valid_toml = '''
[project]
name = "WatchDemo"

[[rules]]
name = "props"
blend_glob = "art/props/*.blend"
ue5_dest = "/Game/Assets/Props/{asset_name_pascal}"
profile = "static_mesh"
'''
            manifest_file.write_text(valid_toml, encoding="utf-8")

            sources = create_default_source_registry()
            state_store = JsonFileStateStore()
            executor = FakeExecutor(touch_export=True)
            toolchain = FakeToolchain()
            loader = ManifestLoader(source_registry=sources)
            resolver = TargetResolver(source_registry=sources)
            planner = IncrementalPlanner(state_store=state_store, source_registry=sources)
            builder = BlenderAssetBuilder(executor, toolchain, state_store, sources)
            importer = UE5ImportService(executor, toolchain, state_store)

            clock = [0.0]
            poll_count = [0]

            def fake_sleep(dt: float) -> None:
                clock[0] += dt
                poll_count[0] += 1
                if poll_count[0] == 1:
                    # Modify only barrel.blend (bump mtime and size)
                    blend_a.write_bytes(b"A_V2_UPDATED_CONTENT")
                    st = blend_a.stat()
                    os.utime(blend_a, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
                elif poll_count[0] == 3:
                    # Add a new .blend file matching blend_glob
                    blend_c = root / "art/props/lantern.blend"
                    blend_c.write_bytes(b"C_V1")

            watcher = WatchService(
                loader=loader,
                resolver=resolver,
                planner=planner,
                blender_builder=builder,
                ue5_importer=importer,
                sleep_fn=fake_sleep,
                monotonic_fn=lambda: clock[0],
            )

            buf = io.BytesIO()
            stream = io.TextIOWrapper(buf, encoding="ascii", errors="strict")
            with contextlib.redirect_stdout(stream):
                results = watcher.watch(
                    manifest_file,
                    poll_interval=0.5,
                    debounce_sec=0.3,
                    emit_only=True,
                    run_initial=True,
                    max_polls=5,
                )
            stream.flush()
            output = buf.getvalue().decode("ascii")
            self.assertIn("Watching", output)

            # Cycle 0: initial built both A and B (2 commands)
            self.assertEqual(results[0].built, 2)
            self.assertTrue(results[0].synced)
            self.assertTrue((root / ".ueforge/generated_ue5_import.py").exists())

            # Cycle 1: only barrel.blend changed -> only 1 rebuild
            self.assertEqual(results[1].built, 1)
            self.assertEqual(results[1].skipped, 1)
            self.assertIn("barrel.blend", " ".join(executor.commands[2]))

            # Cycle 2: lantern.blend added -> only 1 build
            self.assertEqual(results[2].built, 1)
            self.assertEqual(results[2].skipped, 2)
            self.assertIn("lantern.blend", " ".join(executor.commands[3]))

            # Verify graceful recovery from temporarily broken ueforge.toml
            manifest_file.write_text("[project\nbroken", encoding="utf-8")
            bad_cycle = watcher.run_cycle(manifest_file, [str(manifest_file)])
            self.assertIsNotNone(bad_cycle.error)
            self.assertEqual(len(watcher.snapshot(manifest_file)), 1)

            manifest_file.write_text(valid_toml, encoding="utf-8")
            good_cycle = watcher.run_cycle(manifest_file, [str(manifest_file)])
            self.assertIsNone(good_cycle.error)
            self.assertEqual(good_cycle.built, 0)
            self.assertEqual(good_cycle.skipped, 3)

    def test_watch_cli_parser_flags(self):
        parser = build_parser()
        args = parser.parse_args(
            [
                "watch",
                "--interval",
                "0.25",
                "--debounce",
                "0.1",
                "--dry-run",
                "--emit-only",
                "--run-initial",
                "--filter",
                "barrel",
            ]
        )
        self.assertEqual(args.command, "watch")
        self.assertEqual(args.interval, 0.25)
        self.assertEqual(args.debounce, 0.1)
        self.assertTrue(args.dry_run)
        self.assertTrue(args.emit_only)
        self.assertTrue(args.run_initial)
        self.assertEqual(args.filter, "barrel")


if __name__ == "__main__":
    unittest.main()
