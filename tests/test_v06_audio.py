"""Tests for audio import profile, sound attenuations, and DataAssets in ueforge."""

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


class TestAudioWorkflows(unittest.TestCase):
    def test_audio_glob_import_and_sound_wave_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game.uproject").write_text("{}", encoding="utf-8")
            sfx_dir = root / "audio" / "pack" / "export"
            sfx_dir.mkdir(parents=True)
            (sfx_dir / "SFX_Cannon.wav").write_bytes(b"RIFF")
            (sfx_dir / "SFX_Bell.ogg").write_bytes(b"OggS")

            manifest_path = root / "ueforge.toml"
            manifest_path.write_text(
                """
[project]
name = "AudioProj"
uproject = "Game.uproject"
assets_root = "."

[profiles.audio]
attenuation_settings = "/Game/Audio/SA_SFX"
volume = 0.85
compression_quality = 55

[[rules]]
name = "sfx"
audio_glob = "audio/*/export/*.wav"
ue5_dest = "/Game/Audio/SFX"
profile = "audio"

[[rules]]
name = "sfx_ogg"
audio_glob = "audio/*/export/*.ogg"
ue5_dest = "/Game/Audio/SFX"
profile = "audio"
""",
                encoding="utf-8",
            )

            manifest = ManifestLoader().load(manifest_path)
            self.assertEqual(ManifestValidator().validate(manifest), [])
            targets = TargetResolver().resolve(manifest)
            self.assertEqual(len(targets), 2)
            plan = IncrementalPlanner().create_plan(manifest, targets)
            entries = collect_import_entries(plan)
            script_text = render_ue5_import_script(plan, entries)

            script_file = root / "import_audio.py"
            script_file.write_text(script_text, encoding="utf-8")

            configured = {}
            assets = {"/Game/Audio/SA_SFX": object()}

            class FakeSound:
                def __init__(self, name):
                    self.name = name
                    self.props = {}
                def set_editor_property(self, k, v):
                    self.props[k] = v

            class FakeTask(ImportedTask):
                pass

            def import_tasks(tasks):
                for t in tasks:
                    stem = Path(t.filename).stem
                    s = FakeSound(stem)
                    assets[f"{t.destination_path}/{stem}"] = s
                    configured[stem] = s

            fake_unreal = types.ModuleType("unreal")
            fake_unreal.AssetImportTask = FakeTask
            fake_unreal.AssetToolsHelpers = types.SimpleNamespace(
                get_asset_tools=lambda: types.SimpleNamespace(import_asset_tasks=import_tasks)
            )
            fake_unreal.EditorAssetLibrary = types.SimpleNamespace(
                load_asset=lambda path: assets.get(path),
                save_directory=lambda *a, **kw: None,
            )
            fake_unreal.log = lambda msg: None
            fake_unreal.log_warning = lambda msg: None

            old_unreal = sys.modules.get("unreal")
            add_editor_basics(fake_unreal, root)
            sys.modules["unreal"] = fake_unreal
            try:
                ns = runpy.run_path(str(script_file), run_name="test_audio_import")
                count = ns["import_all_assets"]()
            finally:
                if old_unreal is None:
                    sys.modules.pop("unreal", None)
                else:
                    sys.modules["unreal"] = old_unreal

            self.assertEqual(count, 2)
            self.assertAlmostEqual(configured["SFX_Cannon"].props["volume"], 0.85)
            self.assertEqual(configured["SFX_Cannon"].props["compression_quality"], 55)
            self.assertIs(configured["SFX_Cannon"].props["attenuation_settings"], assets["/Game/Audio/SA_SFX"])

    def test_sound_attenuation_and_data_asset_scaffolding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game.uproject").write_text("{}", encoding="utf-8")
            manifest_path = root / "ueforge.toml"
            manifest_path.write_text(
                """
[project]
name = "AudioProj"
uproject = "Game.uproject"
assets_root = "."

[[sound_attenuations]]
name = "SA_PirateSFX"
dest = "/Game/Audio"
inner_radius = 450.0
falloff_distance = 5500.0
spatialize = true

[[data_assets]]
name = "DA_PirateAudioVFX"
dest = "/Game/Audio"
asset_class = "/Script/PirateGame.PirateAudioVFXDataAsset"
properties = { EventCues = { CannonFire = { SoundAsset = "/Game/Audio/SFX/SFX_CannonFire", BaseVolume = 1.0 } } }
""",
                encoding="utf-8",
            )

            manifest = ManifestLoader().load(manifest_path)
            self.assertEqual(ManifestValidator().validate(manifest), [])
            script_text = render_ue5_scaffold_script(manifest)
            script_file = root / "scaffold_audio.py"
            script_file.write_text(script_text, encoding="utf-8")

            created = {}
            fake_sound = object()

            class FakeStruct:
                def __init__(self):
                    self.props = {}
                def set_editor_property(self, k, v):
                    self.props[k] = v

            class FakeAsset:
                def __init__(self, name):
                    self.name = name
                    self.props = {"attenuation": FakeStruct()}
                def get_editor_property(self, k):
                    return self.props.get(k)
                def set_editor_property(self, k, v):
                    self.props[k] = v

            class FakeFactory:
                def set_editor_property(self, k, v):
                    pass

            class FakeVec:
                def __init__(self, x, y, z):
                    self.coords = (x, y, z)

            fake_unreal = types.ModuleType("unreal")
            fake_unreal.SoundAttenuation = object
            fake_unreal.SoundAttenuationFactory = FakeFactory
            fake_unreal.DataAssetFactory = FakeFactory
            fake_unreal.Vector = FakeVec
            fake_unreal.load_class = lambda outer, name: object
            fake_unreal.EditorAssetLibrary = types.SimpleNamespace(
                does_asset_exist=lambda p: False,
                load_asset=lambda p: fake_sound if p == "/Game/Audio/SFX/SFX_CannonFire" else None,
                save_directory=lambda *a, **kw: None,
            )
            fake_unreal.AssetToolsHelpers = types.SimpleNamespace(
                get_asset_tools=lambda: types.SimpleNamespace(
                    create_asset=lambda name, dest, cls, fac: created.setdefault(f"{dest}/{name}", FakeAsset(name))
                )
            )
            fake_unreal.log = lambda msg: None

            old_unreal = sys.modules.get("unreal")
            add_editor_basics(fake_unreal, root)
            sys.modules["unreal"] = fake_unreal
            try:
                ns = runpy.run_path(str(script_file), run_name="test_audio_scaffold")
                counts = ns["scaffold_all"]()
            finally:
                if old_unreal is None:
                    sys.modules.pop("unreal", None)
                else:
                    sys.modules["unreal"] = old_unreal

            self.assertEqual(counts["sound_attenuations"], 1)
            self.assertEqual(counts["data_assets"], 1)
            sa = created["/Game/Audio/SA_PirateSFX"]
            self.assertAlmostEqual(sa.props["attenuation"].props["falloff_distance"], 5500.0)
            da = created["/Game/Audio/DA_PirateAudioVFX"]
            self.assertIs(da.props["EventCues"]["CannonFire"]["SoundAsset"], fake_sound)


if __name__ == "__main__":
    unittest.main()
