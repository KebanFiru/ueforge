"""Every stage handles changed files only, and never forgets unfinished work."""

import json
import runpy
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

from editor_basics import ImportedTask, add_editor_basics
from ueforge.infrastructure.toolchain import SystemToolchainLocator
from ueforge.manifest import load_manifest, resolve_targets
from ueforge.planning import IncrementalPlanner, JsonFileStateStore
from ueforge.preflight.service import PreflightService
from ueforge.runners.blender_builder import BlenderAssetBuilder
from ueforge.core.sources import create_default_source_registry
from ueforge.runners.ue5_importer import UE5ImportService
from ueforge.runners.ue5_scaffolder import UE5ScaffoldService

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "basic_game"

MANIFEST = """
[project]
name = "Game"
uproject = "Game.uproject"

[profiles.sfx]
import_as_audio = true
attenuation_settings = "/Game/Audio/SA_Main"

[[rules]]
name = "audio"
audio_glob = "audio/*.wav"
ue5_dest = "/Game/Audio"
profile = "sfx"

[[materials]]
name = "MPC_Sea"
dest = "/Game/Mat"
kind = "mpc"
scalar_params = { Time = 0.0 }

[[materials]]
name = "M_Sea"
dest = "/Game/Mat"
kind = "custom_hlsl"
mpc_path = "/Game/Mat/MPC_Sea"
mpc_time_param = "Time"
hlsl_code = "return 0;"

[[enhanced_input]]
context_name = "IMC_Main"
dest = "/Game/Input"
actions = [{ name = "IA_Jump", value_type = "Boolean", keys = ["SpaceBar"] }]
"""


class ScriptedEditor:
    """Runs the generated script's work list and reports back like the editor would."""

    def __init__(self, root: Path):
        self.root = root
        self.runs: list = []
        self.failed: list = []
        self.retry: list = []
        self.warned: list = []
        self.exit_code = 0

    def run(self, cmd, cwd):
        script = Path(cmd[2].split("=", 1)[1])
        fake = types.ModuleType("unreal")
        old = sys.modules.get("unreal")
        sys.modules["unreal"] = fake
        try:
            scope = runpy.run_path(str(script), run_name="inspect")
        finally:
            if old is None:
                del sys.modules["unreal"]
            else:
                sys.modules["unreal"] = old
        if "IMPORT_ITEMS" in scope:
            kind, done = "import", [i["target_id"] for i in scope["IMPORT_ITEMS"]]
            assets = [f"{i['ue5_dest']}/{Path(i['fbx_path']).stem}" for i in scope["IMPORT_ITEMS"]]
        else:
            specs = [s for v in scope["SPEC"].values() if isinstance(v, list) for s in v]
            kind, done = "scaffold", [s["key"] for s in specs]
            assets = [f"{s['dest']}/{n}" for s in specs
                      for n in [s.get("name") or s["context_name"], *(a["name"] for a in s.get("actions", []))]]
        for asset in assets:
            path = self.root / "Content" / (asset.removeprefix("/Game/") + ".uasset")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"")
        report = self.root / f"Saved/ueforge/{kind}_report.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps({
            "failed": self.failed, "retry": self.retry, "warned": self.warned,
            "warnings": [f"{w}: warning" for w in self.warned], "errors": [f"{f}: error" for f in self.failed],
        }), encoding="utf-8")
        self.runs.append([d.rsplit(":", 1)[-1].rsplit("/", 1)[-1] for d in done])
        return self.exit_code


class ProjectCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "audio").mkdir()
        for name in ("a", "b"):
            (self.root / f"audio/{name}.wav").write_bytes(name.encode())
        self.write_manifest(MANIFEST)
        self.editor = ScriptedEditor(self.root)

    def write_manifest(self, text: str) -> None:
        (self.root / "ueforge.toml").write_text(text, encoding="utf-8")

    def plan(self, **kwargs):
        manifest = load_manifest(self.root / "ueforge.toml")
        return manifest, IncrementalPlanner().create_plan(manifest, resolve_targets(manifest), **kwargs)


class TestSync(ProjectCase):
    def sync(self, force=False, **kwargs):
        self.editor.runs.clear()
        service = UE5ImportService(self.editor, SystemToolchainLocator(), JsonFileStateStore())
        path = service.sync(self.plan(force=force)[1], unreal_cmd="editor", **kwargs)
        return path, self.editor.runs

    def test_only_changed_files_are_imported(self):
        self.assertEqual(self.sync()[1], [["a", "b"]])
        self.assertEqual(self.sync(), (None, []))
        (self.root / "audio/b.wav").write_bytes(b"new")
        self.assertEqual(self.sync()[1], [["b"]])
        self.assertEqual(self.sync(force=True)[1], [["a", "b"]])

    def test_emitted_script_stays_complete(self):
        self.sync()
        path, runs = self.sync(emit_only=True)
        self.assertEqual(runs, [])
        text = path.read_text(encoding="utf-8")
        self.assertIn("audio/a.wav", text)
        self.assertIn("audio/b.wav", text)

    def test_unfinished_targets_are_tried_again(self):
        target_id = self.plan()[1].targets[0].target_id
        self.editor.retry = [target_id]
        self.sync()
        self.editor.retry = []
        self.assertEqual(self.sync()[1], [["a"]])
        self.assertEqual(self.sync()[1], [])

        self.editor.failed = [target_id]
        with self.assertRaises(RuntimeError):
            self.sync(force=True)
        self.editor.failed = []
        self.assertEqual(self.sync()[1], [["a"]])

    def test_strict_warnings_are_not_forgotten(self):
        self.editor.warned = [self.plan()[1].targets[0].target_id]
        for expected in (["a", "b"], ["a"]):
            with self.assertRaises(RuntimeError):
                self.sync(strict=True)
            self.assertEqual(self.editor.runs, [expected])

    def test_deleted_content_is_imported_again(self):
        self.sync()
        shutil.rmtree(self.root / "Content")
        self.assertEqual(self.sync()[1], [["a", "b"]])

    def test_one_deleted_sound_is_imported_again(self):
        self.sync()
        (self.root / "Content/Audio/a.uasset").unlink()
        self.assertEqual(self.sync()[1], [["a"]])

    def test_animations_follow_their_skeleton(self):
        for name in ("hero", "walk", "crate"):
            (self.root / name).mkdir()
            (self.root / name / f"{name}.fbx").write_bytes(name.encode())
        self.write_manifest('''
[project]
name = "Game"
uproject = "Game.uproject"
[profiles.walk]
import_mesh = false
import_animations = true
skeleton_path = "/Game/hero/hero_Skeleton"
''' + "".join(f'''
[[rules]]
name = "{name}"
fbx_glob = "{name}/*.fbx"
ue5_dest = "/Game/{name}"
profile = "{profile}"
''' for name, profile in (("hero", "skeletal_mesh"), ("walk", "walk"), ("crate", "static_mesh"))))
        self.sync()
        (self.root / "hero/hero.fbx").write_bytes(b"new")
        self.assertEqual(sorted(self.sync()[1][0]), ["hero", "walk"])
        self.assertEqual(self.sync()[1], [])

    def test_generated_script_asks_to_retry_a_missing_attenuation(self):
        service = UE5ImportService(self.editor, SystemToolchainLocator(), JsonFileStateStore())
        script = service.emit_script(self.plan()[1])
        sound = types.SimpleNamespace(set_editor_property=lambda name, value: None)
        fake = types.ModuleType("unreal")
        add_editor_basics(fake, self.root)
        fake.log = lambda message: None
        fake.AssetImportTask = type("Task", (ImportedTask,), {})
        fake.AssetToolsHelpers = types.SimpleNamespace(
            get_asset_tools=lambda: types.SimpleNamespace(import_asset_tasks=lambda tasks: None))
        fake.EditorAssetLibrary = types.SimpleNamespace(
            load_asset=lambda path: None if path.endswith("SA_Main") else sound, save_directory=lambda *a, **k: None)
        sys.modules["unreal"] = fake
        try:
            runpy.run_path(str(script), run_name="__main__")
        finally:
            del sys.modules["unreal"]
        report = json.loads((self.root / "Saved/ueforge/import_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["retry"], [t.target_id for t in self.plan()[1].targets])
        self.assertEqual(report["failed"], [])

    def test_gltf_buffers_count_as_part_of_the_file(self):
        (self.root / "ship.gltf").write_text(
            '{"buffers": [{"uri": "ship%20data.bin"}, {"uri": "data:;base64,AA=="}]}', encoding="utf-8")
        (self.root / "ship data.bin").write_bytes(b"1")
        self.write_manifest(MANIFEST + '\n[[rules]]\nname = "gltf"\ngltf_glob = "*.gltf"\n'
                                       'ue5_dest = "/Game/Ship"\nprofile = "static_mesh"\n')
        self.sync()
        self.assertEqual(self.sync()[1], [])
        (self.root / "ship data.bin").write_bytes(b"2")
        self.assertEqual(self.sync()[1], [["ship"]])


class TestScaffold(ProjectCase):
    def scaffold(self, **kwargs):
        self.editor.runs.clear()
        service = UE5ScaffoldService(self.editor, SystemToolchainLocator(), JsonFileStateStore())
        path = service.scaffold(self.plan()[0], unreal_cmd="editor", **kwargs)
        return path, self.editor.runs

    def test_only_changed_entries_are_created(self):
        everything = ["MPC_Sea", "M_Sea", "IMC_Main"]
        self.assertEqual(self.scaffold()[1], [everything])
        self.assertEqual(self.scaffold(), (None, []))
        self.write_manifest(MANIFEST.replace("return 0;", "return 1;"))
        self.assertEqual(self.scaffold()[1], [["M_Sea"]])
        self.assertEqual(self.scaffold(force=True)[1], [everything])
        text = self.scaffold(emit_only=True)[0].read_text(encoding="utf-8")
        for name in everything:
            self.assertIn(name, text)

    def test_materials_follow_their_parameter_collection(self):
        self.scaffold()
        self.write_manifest(MANIFEST.replace("Time = 0.0", "Time = 1.0"))
        self.assertEqual(self.scaffold()[1], [["MPC_Sea", "M_Sea"]])

    def test_deleted_and_failed_entries_are_created_again(self):
        self.scaffold()
        (self.root / "Content/Input/IA_Jump.uasset").unlink()
        self.editor.failed = ["scaffold:enhanced_input:/Game/Input/IMC_Main"]
        with self.assertRaises(RuntimeError):
            self.scaffold()
        self.assertEqual(self.editor.runs, [["IMC_Main"]])
        self.editor.failed = []
        self.assertEqual(self.scaffold()[1], [["IMC_Main"]])
        self.assertEqual(self.scaffold()[1], [])

    def test_montages_follow_a_reimported_skeleton(self):
        (self.root / "hero.fbx").write_bytes(b"1")
        self.write_manifest(MANIFEST + '''
[[rules]]
name = "hero"
fbx_glob = "hero.fbx"
ue5_dest = "/Game/Hero"
profile = "skeletal_mesh"
[[anim_montages]]
name = "AM_Kick"
dest = "/Game/Anim"
skeleton = "/Game/Hero/hero_Skeleton"
sequence = "/Game/Anim/Kick"
''')
        importer = UE5ImportService(self.editor, SystemToolchainLocator(), JsonFileStateStore())
        importer.sync(self.plan()[1], unreal_cmd="editor")
        self.scaffold()
        (self.root / "hero.fbx").write_bytes(b"2")
        importer.sync(self.plan()[1], unreal_cmd="editor")
        self.assertEqual(self.scaffold()[1], [["AM_Kick"]])
        self.assertEqual(self.scaffold()[1], [])

    def test_a_bad_exit_after_the_report_keeps_finished_work(self):
        importer = UE5ImportService(self.editor, SystemToolchainLocator(), JsonFileStateStore())
        self.editor.exit_code = 1
        with self.assertRaises(RuntimeError):
            importer.sync(self.plan()[1], unreal_cmd="editor")
        with self.assertRaises(RuntimeError):
            self.scaffold()
        self.assertIsNone(importer.sync(self.plan()[1], unreal_cmd="editor"))
        self.assertIsNone(self.scaffold()[0])

    def test_sync_and_scaffold_share_the_state_file(self):
        importer = UE5ImportService(self.editor, SystemToolchainLocator(), JsonFileStateStore())
        importer.sync(self.plan()[1], unreal_cmd="editor")
        self.scaffold()
        self.assertIsNone(importer.sync(self.plan()[1], unreal_cmd="editor"))
        self.assertIsNone(self.scaffold()[0])


class FakeBlender:
    """Answers preflight's inspection request."""

    def __init__(self):
        self.requests: list = []

    def run_captured(self, cmd, cwd):
        request = json.loads(Path(cmd[-2]).read_text(encoding="utf-8"))
        self.requests.append(([Path(p).stem for p in request["inspect"]], len(request["walks"])))
        info = {"meshes": ["X"], "collision": ["UCX_Wrong"], "empties": [], "bones": [], "moving_curves": 0}
        Path(cmd[-1]).write_text(json.dumps({
            "models": {path: info for path in request["inspect"]},
            "walks": [{"start_standable": True, "goals": [{"name": g["name"], "standable": True, "reached": False}
                                                           for g in w["goals"]]} for w in request["walks"]],
        }), encoding="utf-8")
        return 0, ""


class TestPreflightCache(ProjectCase):
    def test_blender_only_measures_changed_models(self):
        for name in ("ship", "crate"):
            (self.root / f"{name}.fbx").write_bytes(name.encode())
        self.write_manifest('''
[project]
name = "Game"
uproject = "Game.uproject"
[[rules]]
name = "props"
fbx_glob = "*.fbx"
ue5_dest = "/Game/Props"
profile = "static_mesh"
[[preflight.walk]]
mesh = "ship"
start = [0, 0, 0]
goals = [{ name = "hold", point = [1, 0, 0] }]
''')
        blender = FakeBlender()
        service = PreflightService(blender, SystemToolchainLocator())

        def check(only=("models", "walk"), blender_bin="blender"):
            blender.requests.clear()
            return service.run(*self.plan(), checks=only, blender_bin=blender_bin)

        first = check()
        self.assertEqual(blender.requests, [(["crate", "ship"], 1)])
        self.assertEqual(len([f for f in first if f.severity == "error"]), 3)
        self.assertEqual(check(), first)  # Known problems stay reported without measuring again
        self.assertEqual(blender.requests, [])

        (self.root / "crate.fbx").write_bytes(b"new")
        self.assertEqual(check(only=("models",)), [f for f in first if f.check == "models"])
        self.assertEqual(blender.requests, [(["crate"], 0)])
        self.assertEqual(check(), first)
        self.assertEqual(blender.requests, [])

        (self.root / "ship.fbx").write_bytes(b"newer")
        check()
        self.assertEqual(blender.requests, [(["ship"], 1)])

        (self.root / ".ueforge/preflight_cache.json").write_text("{", encoding="utf-8")
        self.assertEqual(check(), first)
        self.assertEqual(blender.requests, [(["crate", "ship"], 1)])


class TestBuildAfterImport(ProjectCase):
    def test_importing_an_old_export_does_not_hide_a_changed_source(self):
        blend = self.root / "crate.blend"
        blend.write_bytes(b"1")
        self.write_manifest('''
[project]
name = "Game"
uproject = "Game.uproject"
[[rules]]
name = "props"
blend_glob = "*.blend"
ue5_dest = "/Game/Props"
profile = "static_mesh"
''')
        export = self.root / "export/crate.fbx"

        class Blender:
            exit_code = 0

            def run(self, cmd, cwd):
                if self.exit_code:
                    return self.exit_code
                export.parent.mkdir(exist_ok=True)
                export.write_bytes(blend.read_bytes())
                return 0

        def build(force=False):
            return BlenderAssetBuilder(Blender(), SystemToolchainLocator(), JsonFileStateStore(),
                                       create_default_source_registry()).build(
                                           self.plan(force=force)[1], blender_bin="b").built

        importer = UE5ImportService(self.editor, SystemToolchainLocator(), JsonFileStateStore())
        self.assertEqual(build(), 1)
        importer.sync(self.plan()[1], unreal_cmd="editor")
        self.assertEqual(build(), 0)
        blend.write_bytes(b"2")
        importer.sync(self.plan()[1], unreal_cmd="editor")
        self.assertEqual(build(), 1)
        self.assertEqual(build(), 0)

        Blender.exit_code = 1
        self.assertEqual(build(force=True), 0)
        Blender.exit_code = 0
        self.assertEqual(build(), 1)  # A failed forced build is not forgotten


class TestBasicGameExample(unittest.TestCase):
    def test_manifest_is_valid_and_the_importer_is_incremental(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "basic_game"
            shutil.copytree(EXAMPLE, root)
            sound = root / "audio/SFX_Bell.wav"
            sound.parent.mkdir(parents=True)
            sound.write_bytes(b"1")
            (root / "ue5/MyGame.uproject").write_text("{}", encoding="utf-8")
            from ueforge.cli.app import main
            self.assertEqual(main(["-f", str(root / "ueforge.toml"), "verify"]), 0)

            imported = []

            def import_tasks(tasks):
                for task in tasks:
                    imported.append(Path(task.filename).stem)
                    asset = root / "ue5/Content" / task.destination_path.removeprefix("/Game/") / f"{imported[-1]}.uasset"
                    asset.parent.mkdir(parents=True, exist_ok=True)
                    asset.write_bytes(b"")

            fake = types.ModuleType("unreal")
            add_editor_basics(fake, root / "ue5")
            fake.log = lambda message: None
            fake.AssetImportTask = type("Task", (ImportedTask,), {})
            fake.AssetToolsHelpers = types.SimpleNamespace(
                get_asset_tools=lambda: types.SimpleNamespace(import_asset_tasks=import_tasks))
            asset = types.SimpleNamespace(set_editor_property=lambda name, value: None)
            fake.EditorAssetLibrary = types.SimpleNamespace(
                load_asset=lambda path: asset, save_directory=lambda *a, **k: None)
            script = str(root / "ue5/Scripts/import_assets_ue5.py")
            old_argv = sys.argv
            sys.argv, sys.modules["unreal"] = [script], fake
            try:
                for _ in range(2):
                    runpy.run_path(script, run_name="__main__")
                self.assertEqual(imported, ["SFX_Bell"])
                sys.argv = [script, "--emit-only"]
                runpy.run_path(script, run_name="__main__")
            finally:
                sys.argv = old_argv
                del sys.modules["unreal"]
            self.assertIn("SFX_Bell.wav", (root / ".ueforge/generated_ue5_import.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
