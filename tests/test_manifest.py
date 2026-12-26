import tempfile
import unittest
from pathlib import Path

from ueforge.domain.profiles import to_pascal_case
from ueforge.manifest import load_manifest, resolve_targets, validate_manifest


class TestManifest(unittest.TestCase):
    def test_pascal_case(self):
        self.assertEqual(to_pascal_case("hero_base_rig"), "HeroBaseRig")
        self.assertEqual(to_pascal_case("breakable-stone-wall"), "BreakableStoneWall")

    def test_dynamic_glob_and_priority_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game.uproject").write_text("{}", encoding="utf-8")
            (root / "shared.py").write_text("# utils", encoding="utf-8")

            vehicle_script = root / "assets/vehicles/truck/generate_truck.py"
            vehicle_script.parent.mkdir(parents=True)
            vehicle_script.write_text("# truck", encoding="utf-8")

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
name = "vehicles"
script_glob = "assets/vehicles/*/generate_*.py"
ue5_dest = "/Game/Assets/Vehicles/{asset_name_pascal}"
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
            self.assertEqual(by_asset["truck"].ue5_dest, "/Game/Assets/Vehicles/Truck")
            self.assertEqual(by_asset["truck"].profile_name, "static_mesh")
            self.assertEqual(by_asset["floating_island"].ue5_dest, "/Game/Assets/World/FloatingChaos")
            self.assertEqual(by_asset["floating_island"].profile_name, "chaos_source")


if __name__ == "__main__":
    unittest.main()
