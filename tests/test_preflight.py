import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

from editor_basics import ImportedTask, add_editor_basics
from ueforge.cli import create_default_container
from ueforge.cli.app import main
from ueforge.infrastructure.toolchain import SystemToolchainLocator, _version_key
from ueforge.preflight import ERROR, WARNING
from ueforge.preflight.cpp_decls import read_decls
from ueforge.preflight.models import judge_models, judge_walk
from ueforge.preflight.references import code_references
from ueforge.planning.state_store import JsonFileStateStore
from ueforge.runners.ue5_importer import UE5ImportService

HEADER = """
UENUM(BlueprintType)
enum class EFx : uint8 { Boom UMETA(DisplayName = "Boom"), Splash };

USTRUCT(BlueprintType)
struct FCue
{
    GENERATED_BODY()
    UPROPERTY(EditAnywhere, meta = (ClampMin = "0")) float Volume = 1.0f;
    UPROPERTY(EditAnywhere) TSoftObjectPtr<USoundBase> Sound;
};

UCLASS()
class GAME_API UFxTable : public UDataAsset
{
    GENERATED_BODY()
public:
    UPROPERTY(EditAnywhere) TMap<EFx, FCue> Cues;
};
"""

MANIFEST = """
[project]
name = "Game"
uproject = "Game.uproject"

[[rules]]
name = "audio"
audio_glob = "audio/*.wav"
ue5_dest = "/Game/Audio"
profile = "audio"

[[anim_blueprints]]
name = "ABP_Hero"
dest = "/Game/Anim"
parent_class = "/Script/Engine.AnimInstance"
skeleton = "/Game/Hero/SK_Hero_Skeleton"

[[data_assets]]
name = "DA_Fx"
dest = "/Game/Data"
asset_class = "/Script/Game.FxTable"
[data_assets.properties.Cues]
Boom = { Sound = "/Game/Audio/boom", Volume = 0.5 }
Bang = { Volume = 1.0, Pitch = 2.0 }
"""

SOURCE = """
// "/Game/Commented/Out"
Load(TEXT("/Game/Audio/boom.boom"));
Load(TEXT("/Game/Audio/missing"));
Load(FString::Printf(TEXT("/Game/Audio/%s"), *Name));
Load(TEXT("/Script/Game.NoSuchClass"));
"""


def make_project(root: Path) -> None:
    (root / "Game.uproject").write_text("{}", encoding="utf-8")
    (root / "ueforge.toml").write_text(MANIFEST, encoding="utf-8")
    (root / "audio").mkdir()
    (root / "audio" / "boom.wav").write_bytes(b"RIFF")
    (root / "Source").mkdir()
    (root / "Source" / "Fx.h").write_text(HEADER, encoding="utf-8")
    (root / "Source" / "Load.cpp").write_text(SOURCE, encoding="utf-8")


def run_preflight(root: Path, checks):
    container = create_default_container()
    manifest = container.loader.load(root / "ueforge.toml")
    plan = container.planner.create_plan(manifest, container.resolver.resolve(manifest))
    return container.preflight.run(manifest, plan, checks=checks)


class TestPreflight(unittest.TestCase):
    def test_reads_unreal_declarations(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_project(Path(tmp))
            decls = read_decls([Path(tmp) / "Source"])
            self.assertEqual(decls.enums["EFx"], ["Boom", "Splash"])
            self.assertEqual(sorted(decls.properties["FCue"]), ["Sound", "Volume"])
            self.assertEqual(decls.map_types("UFxTable", "Cues"), ("EFx", "FCue"))

    def test_references_and_scaffold(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_project(Path(tmp))
            findings = run_preflight(Path(tmp), ["references", "scaffold"])
            errors = {f.subject for f in findings if f.severity == ERROR}
            self.assertEqual(
                errors,
                {"/Game/Audio/missing", "/Script/Game.NoSuchClass", "DA_Fx.Cues.Bang"},
            )
            self.assertEqual(len([f for f in findings if f.subject == "DA_Fx.Cues.Bang"]), 2)
            self.assertTrue(any(f.subject == "ABP_Hero" and f.severity == WARNING for f in findings))
            self.assertEqual(main(["-f", str(Path(tmp) / "ueforge.toml"), "preflight", "--only", "scaffold"]), 1)

    def test_comments_are_ignored_without_shifting_line_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "A.cpp"
            file.write_text(
                'int a;\n\n// "/Game/No"\n/* "/Game/No2"\n*/\n*Ptr = Load("/Game/Yes");\nF("x/*");\nG("/Game/Too");\n',
                encoding="utf-8",
            )
            self.assertEqual(code_references([file], Path(tmp)), {"/Game/Yes": "A.cpp:6", "/Game/Too": "A.cpp:8"})

    def test_bad_manifest_is_reported_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ueforge.toml"
            path.write_text("[project", encoding="utf-8")
            self.assertEqual(main(["-f", str(path), "plan"]), 2)
            self.assertEqual(main(["-f", str(Path(tmp) / "nope.toml"), "plan"]), 2)

    def test_model_and_walk_judgement(self):
        target = types.SimpleNamespace(ue5_dest="/Game/A", profile={"import_mesh": True})
        info = {"meshes": ["SM_Crate"], "collision": ["UCX_Wrong_01"], "empties": ["Socket_Lid"],
                "bones": [], "moving_curves": 0}
        wanted = {"Socket_Lid": "a.cpp:1", "Socket_Gone": "a.cpp:2"}
        findings = judge_models({"/x/SM_Crate.fbx": info}, {"/x/SM_Crate.fbx": target}, {}, wanted)
        messages = [f.message for f in findings]
        self.assertTrue(any("matches no render mesh" in m for m in messages))
        self.assertTrue(any("'Lid'" in m for m in messages))
        self.assertTrue(any("no exported model" in m for m in messages))
        spec = {"mesh": "Ship", "start": [0, 0, 0], "step_height": 45.0, "max_slope_deg": 44.8}
        outcome = {"start_standable": True, "goals": [{"name": "hold", "standable": True, "reached": False}]}
        self.assertIn("cannot be reached", judge_walk(spec, outcome)[0].message)

    def test_version_folders_sort_numerically(self):
        folders = [Path("UE_5.8"), Path("UE_5.10"), Path("UE_5.4")]
        self.assertEqual(sorted(folders, key=_version_key)[-1], Path("UE_5.10"))


class TestScriptedEditor(unittest.TestCase):
    """Run the generated scripts against a fake editor that rejects what Unreal would reject."""

    def _run(self, script: Path, fake: types.ModuleType) -> None:
        old = sys.modules.get("unreal")
        sys.modules["unreal"] = fake
        try:
            exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), {"__name__": "__main__"})
        finally:
            if old is None:
                sys.modules.pop("unreal", None)
            else:
                sys.modules["unreal"] = old

    def test_data_asset_table_is_built_from_enum_and_struct(self):
        class Obj:
            fields: dict = {}

            def __init__(self):
                self.values = {}

            def set_editor_property(self, name, value):
                if name not in self.fields or not isinstance(value, self.fields[name]):
                    raise TypeError(f"{name}={value!r}")
                self.values[name] = value

        class Sound(Obj):
            pass

        class Cue(Obj):
            fields = {"Volume": float, "Sound": Sound}

        class Table(Obj):
            fields = {"Cues": dict}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_project(root)
            container = create_default_container()
            script = container.ue5_scaffolder.emit_script(container.loader.load(root / "ueforge.toml"))
            created, boom = {}, Sound()
            fake = types.ModuleType("unreal")
            fake.log = lambda message: None
            add_editor_basics(fake, root)
            fake.Fx = types.SimpleNamespace(BOOM="boom", SPLASH="splash")
            fake.Cue, fake.DataAssetFactory = Cue, None
            del fake.DataAssetFactory
            fake.AnimBlueprint = object
            fake.load_class = lambda _outer, path: Table if path.endswith("FxTable") else None
            fake.EditorAssetLibrary = types.SimpleNamespace(
                does_asset_exist=lambda path: False,
                load_asset=lambda path: boom if path == "/Game/Audio/boom" else None,
                save_directory=lambda *a, **k: None,
            )
            fake.AssetToolsHelpers = types.SimpleNamespace(get_asset_tools=lambda: types.SimpleNamespace(
                create_asset=lambda name, dest, cls, factory: created.setdefault(name, cls())))
            self._run(script, fake)

            cues = created["DA_Fx"].values["Cues"]
            self.assertEqual(cues["boom"].values, {"Sound": boom, "Volume": 0.5})
            report = json.loads((root / "Saved/ueforge/scaffold_report.json").read_text(encoding="utf-8"))
            self.assertTrue(any("Bang" in w for w in report["warnings"]))
            self.assertTrue(any("ABP_Hero" in e for e in report["errors"]))  # no parent class in the fake

    def test_import_reports_failed_files_and_survives_a_moved_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "first"
            root.mkdir()
            make_project(root)
            (root / "audio" / "broken.wav").write_bytes(b"x")
            container = create_default_container()
            manifest = container.loader.load(root / "ueforge.toml")
            plan = container.planner.create_plan(manifest, container.resolver.resolve(manifest))
            container.ue5_importer.emit_script(plan)
            moved = Path(tmp) / "second"
            shutil.move(root, moved)

            class Task(ImportedTask):
                def get_editor_property(self, name):
                    path = Path(self.filename)
                    return ["ok"] if path.is_file() and path.stem != "broken" else []

            fake = types.ModuleType("unreal")
            fake.log = lambda message: None
            add_editor_basics(fake, moved)
            fake.AssetImportTask = Task
            fake.AssetToolsHelpers = types.SimpleNamespace(
                get_asset_tools=lambda: types.SimpleNamespace(import_asset_tasks=lambda tasks: None))
            fake.EditorAssetLibrary = types.SimpleNamespace(
                load_asset=lambda path: None, save_directory=lambda *a, **k: None)
            self._run(moved / ".ueforge/generated_ue5_import.py", fake)

            report = json.loads((moved / "Saved/ueforge/import_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["imported"], 1)
            self.assertEqual(report["failed"], ["audio:broken:broken"])

    def test_missing_report_is_a_failure(self):
        class Silent:
            def run(self, cmd, cwd):
                return 0

            def run_shell(self, command, cwd):
                return 0

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_project(root)
            container = create_default_container()
            importer = UE5ImportService(Silent(), SystemToolchainLocator(), JsonFileStateStore())
            manifest = container.loader.load(root / "ueforge.toml")
            plan = container.planner.create_plan(manifest, container.resolver.resolve(manifest))
            with self.assertRaisesRegex(RuntimeError, "did not report back"):
                importer.sync(plan, unreal_cmd="UnrealEditor-Cmd")


if __name__ == "__main__":
    unittest.main()
