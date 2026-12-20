import tempfile
import unittest
from pathlib import Path

from ueforge.domain.profiles import to_pascal_case
from ueforge.manifest import load_manifest, resolve_targets, validate_manifest


class TestManifest(unittest.TestCase):
    def test_pascal_case(self):
        self.assertEqual(to_pascal_case("pirate_base_rig"), "PirateBaseRig")
        self.assertEqual(to_pascal_case("floating-destructible-island"), "FloatingDestructibleIsland")

    def test_dynamic_glob_and_priority_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game.uproject").write_text("{}", encoding="utf-8")
            (root / "shared.py").write_text("# utils", encoding="utf-8")

            ship_script = root / "assets/ships/sloop/generate_sloop.py"
            ship_script.parent.mkdir(parents=True)
            ship_script.write_text("# sloop", encoding="utf-8")

            island_script = root / "assets/world/floating_island/generate_floating_island.py"
            island_script.parent.mkdir(parents=True)
            island_script.write_text("# island", encoding="utf-8")

            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                '''
[project]
name = "TestGame"
uproject = "Game.uproject"
shared_deps = ["shared.py"]

[[rules]]
name = "ships"
script_glob = "assets/ships/*/generate_*.py"
ue5_dest = "/Game/Assets/Ships/{asset_name_pascal}"
profile = "static_mesh"
priority = 10

[[rules]]
name = "world"
script_glob = "assets/world/*/generate_*.py"
ue5_dest = "/Game/Assets/World/{asset_name_pascal}"
profile = "static_mesh"
priority = 10

[[rules]]
name = "floating_override"
script_glob = "assets/world/floating_island/generate_*.py"
ue5_dest = "/Game/Assets/World/FloatingChaos"
profile = "chaos_source"
priority = 50
''',
                encoding="utf-8",
            )

            m = load_manifest(manifest_file)
            self.assertEqual(validate_manifest(m), [])
            targets = resolve_targets(m)
            self.assertEqual(len(targets), 2)

            by_asset = {t.asset_name: t for t in targets}
            self.assertEqual(by_asset["sloop"].ue5_dest, "/Game/Assets/Ships/Sloop")
            self.assertEqual(by_asset["sloop"].profile_name, "static_mesh")
            self.assertEqual(by_asset["floating_island"].ue5_dest, "/Game/Assets/World/FloatingChaos")
            self.assertEqual(by_asset["floating_island"].profile_name, "chaos_source")


if __name__ == "__main__":
    unittest.main()
