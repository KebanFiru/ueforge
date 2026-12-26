import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from ueforge.cli import create_default_container
from ueforge.cli.app import main
from ueforge.infrastructure.blender_command import BPY_SHIM, blender_argv
from ueforge.infrastructure.process import SubprocessExecutor
from ueforge.preview.cpp_text import CppText, CppValueError
from ueforge.preview.mirror import MirrorFilter, fixed_prefix
from ueforge.preview.service import PreviewService
from ueforge.preview.verdicts import facing_verdict, floor_verdict, rotator_rows, top_verdict
from ueforge.runners.blender_builder import BlenderAssetBuilder

MANIFEST = """
[project]
name = "Game"
uproject = "game/Game.uproject"
shared_deps = ["art/_common.py"]

[[rules]]
name = "props"
script_glob = "art/props/*/make_*.py"
ue5_dest = "/Game/Props"
profile = "static_mesh"

[[preview]]
name = "room"
script = "scenes.py"
variants = ["Small", "Big"]
assets = ["props:*"]
"""


def make_project(root: Path) -> None:
    for path, text in {
        "ueforge.toml": MANIFEST, "scenes.py": "def room(scene, size): pass\n", "art/_common.py": "",
        "art/props/chest/make_chest.py": "1\n", "art/props/lamp/make_lamp.py": "2\n", "art/notes.txt": "",
        "art/props/chest/export/SM_Old.fbx": "old", "game/Source/Room.cpp": "FVector(1.f, 2.f, 3.f)", "game/Source/big.bin": "",
    }.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")


class FakeBlender(SubprocessExecutor):
    """Real git, pretended Blender."""

    def __init__(self) -> None:
        self.built, self.drawn, self.fail, self.lock = [], [], False, threading.Lock()

    def run_captured(self, cmd, cwd):
        if cmd[0] == "git":
            return super().run_captured(cmd, cwd)
        script = Path(cmd[cmd.index("--python") + 1])
        if script.name != "_draw_scene.py":
            with self.lock:
                self.built.append(script)
            (script.parent / "export").mkdir(exist_ok=True)
            (script.parent / "export" / f"SM_{script.parent.name}.fbx").write_bytes(script.read_bytes())
            return 0, ""
        if self.fail:
            return 1, "Fra:1 noise\nKeyError: no exported mesh"
        request = json.loads(Path(cmd[-2]).read_text(encoding="utf-8"))
        with self.lock:
            self.drawn.append(request["name"])
        image = Path(request["out"]) / f"{request['name']}_side.png"
        image.write_bytes(b"png")
        findings = [{"severity": "error", "check": "floor", "subject": "room_big: Chest", "message": "floats"}] * (request["variant"] == "Big")
        used = [request["script"], request["meshes"]["SM_chest"], str(Path(request["root"]) / "game/Source/Room.cpp")]
        Path(cmd[-1]).write_text(json.dumps({"images": [str(image)], "findings": findings, "used": used}), encoding="utf-8")
        return 0, ""


class PreviewServiceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        make_project(self.root)
        self.blender = FakeBlender()
        c = create_default_container()
        self.loader = c.loader
        builder = BlenderAssetBuilder(self.blender, c.toolchain, c.planner._state, c.sources)
        self.service = PreviewService(self.blender, c.toolchain, c.loader, c.resolver, c.planner, builder)

    def run_preview(self, **options):
        self.blender.built.clear()
        self.blender.drawn.clear()
        return self.service.run(self.loader.load(self.root / "ueforge.toml"), blender_bin="blender", **options)

    def test_draws_only_what_changed_and_keeps_reporting(self):
        first = self.run_preview()
        self.assertEqual((first.built, first.drawn, len(first.images), len(first.findings)), (2, 2, 2, 1))
        self.assertFalse((self.root / "art/props/lamp/export").exists())
        self.assertFalse((first.folder / "tree/art/props/chest/export/SM_Old.fbx").exists())
        second = self.run_preview()
        self.assertEqual((second.built, second.drawn, second.unchanged, len(second.findings)), (0, 0, 2, 1))

        (self.root / "art/props/lamp/make_lamp.py").write_text("3\n", encoding="utf-8")  # Not used by a scene
        third = self.run_preview()
        self.assertEqual((third.built, third.drawn), (1, 0))
        (self.root / "game/Source/Room.cpp").write_text("FVector(4.f, 2.f, 3.f)", encoding="utf-8")
        self.assertEqual(self.run_preview().drawn, 2)
        self.assertEqual(self.run_preview(force=True, only=["big"]).drawn, 1)
        self.assertEqual(self.run_preview().drawn, 0)

    def test_removed_generator_leaves_the_copy(self):
        folder = self.run_preview().folder
        shutil.rmtree(self.root / "art/props/lamp")
        self.run_preview()
        self.assertFalse((folder / "tree/art/props/lamp/make_lamp.py").exists())

    def test_failed_scene_is_an_error_and_tried_again(self):
        self.blender.fail = True
        result = self.run_preview(only=["small"])
        self.assertIn("no exported mesh", result.findings[0].message)
        self.assertNotIn("noise", result.findings[0].message)
        self.blender.fail = False
        self.assertEqual(self.run_preview(only=["small"]).drawn, 1)

    def test_unknown_name(self):
        with self.assertRaises(ValueError):
            self.run_preview(only=["ship"])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_ref_uses_the_commit(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false", *args],
                           cwd=self.root, check=True, capture_output=True)
        git("init", "-q")
        git("add", ".")
        git("commit", "-qm", "one")
        (self.root / "game/Source/Room.cpp").write_text("changed", encoding="utf-8")
        folder = self.run_preview(ref="HEAD").folder
        self.assertNotEqual(folder.name, "current")
        self.assertEqual((folder / "tree/game/Source/Room.cpp").read_text(encoding="utf-8"), "FVector(1.f, 2.f, 3.f)")
        self.assertFalse((folder / "tree/art/props/chest/export/SM_Old.fbx").exists())
        with self.assertRaises(RuntimeError):
            self.run_preview(ref="no-such-ref")

    def test_recursive_globs_skip_the_copy(self):
        path = self.root / "ueforge.toml"
        path.write_text(MANIFEST.replace("art/props/*/make_*.py", "**/make_*.py"), encoding="utf-8")
        self.assertEqual(self.run_preview().built, 2)
        container = create_default_container()
        self.assertEqual(len(container.resolver.resolve(container.loader.load(path))), 2)
        self.assertEqual(self.run_preview().built, 0)

    def test_mirror_filter(self):
        rules = MirrorFilter(self.loader.load(self.root / "ueforge.toml"))
        self.assertTrue(rules.wants("art/_common.py") and rules.wants("game/Source/Room.cpp"))
        self.assertFalse(rules.wants("art/notes.txt") or rules.wants("game/Source/big.bin"))
        self.assertEqual((fixed_prefix("art/props/*/make_*.py"), fixed_prefix("*.py")), ("art/props", "."))

    def test_manifest_errors(self):
        path = self.root / "ueforge.toml"
        path.write_text(MANIFEST.replace('script = "scenes.py"', 'script = "gone.py"'), encoding="utf-8")
        container = create_default_container()
        self.assertTrue(any("gone.py" in e for e in container.validator.validate(container.loader.load(path))))
        path.write_text(MANIFEST.replace('script = "scenes.py"\n', ""), encoding="utf-8")
        self.assertEqual(main(["-f", str(path), "preview"]), 2)


class PureRulesTest(unittest.TestCase):
    def test_cpp_values(self):
        code = CppText('A->SetLoc(FVector(1.0f, -2.5f, 3)); { "Mast", Vec3(0.0f, 1.0f, 2.0f) }, k = 7.5f; // end', "A.cpp")
        self.assertEqual(code.find(r"SetLoc\(<vec>"), (1.0, -2.5, 3.0))
        self.assertEqual(code.all(r'\{ "(\w+)", <vec>'), [("Mast", 0.0, 1.0, 2.0)])
        self.assertEqual(code.between("k =", "end").number(r"k = <num>"), 7.5)
        with self.assertRaisesRegex(CppValueError, "A.cpp"):
            code.find(r"Missing\(<vec>")
        with self.assertRaises(CppValueError):
            code.between("k =", "nowhere")

    def test_rotator_matches_unreal(self):
        def forward(*rotator):
            return [round(row[0], 6) + 0.0 for row in rotator_rows(*rotator)[:3]]
        self.assertEqual(forward(0, 90, 0), [0, 1, 0])   # Yaw turns +X to +Y
        self.assertEqual(forward(90, 0, 0), [0, 0, 1])   # Pitch lifts the nose
        self.assertEqual([round(row[1], 6) + 0.0 for row in rotator_rows(0, 0, 90)[:3]], [0, 0, -1])  # Roll drops the right side

    def test_verdicts(self):
        self.assertIsNone(floor_verdict(3, 0, 5, 0))
        self.assertIn("16 cm above", floor_verdict(16, 0, 5, 0))
        self.assertIsNone(floor_verdict(16, 0, 5, 150))
        self.assertIn("21 cm inside", floor_verdict(-21, 0, 5, 150))
        self.assertIn("no floor", floor_verdict(0, None, 5, 0))
        self.assertIsNone(top_verdict(10, 195, 195))
        self.assertIn("216", top_verdict(51, 216, 195))
        self.assertIsNone(facing_verdict(1, 0.1))
        self.assertIn("-90", facing_verdict(0, -1))

    def test_python_with_bpy_stands_in_for_blender(self):
        self.assertEqual(blender_argv("/opt/blender-4.5/blender"), ["/opt/blender-4.5/blender"])
        for name in ("/v/bin/python", "C:\\v\\python.exe", "/usr/bin/python3.11"):
            self.assertEqual(blender_argv(name), [name, str(BPY_SHIM)])

    def test_shim_runs_scripts_like_blender(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "bpy.py").write_text("", encoding="utf-8")
            (root / "ok.py").write_text("import sys; print(sys.argv[sys.argv.index('--') + 1:])", encoding="utf-8")
            (root / "bad.py").write_text("raise ValueError('broken')", encoding="utf-8")

            def shim(script):
                return subprocess.run([sys.executable, "-c", "import sys, runpy; sys.path.insert(0, sys.argv.pop(1)); "
                                       "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')", temp, str(BPY_SHIM),
                                       "--background", "--python-exit-code", "1", "--python", str(root / script), "--", "a", "b"],
                                      capture_output=True, text=True)
            self.assertIn("['a', 'b']", shim("ok.py").stdout)
            failed = shim("bad.py")
            self.assertEqual(failed.returncode, 1)
            self.assertIn("broken", failed.stderr)


if __name__ == "__main__":
    unittest.main()
