import os
import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path

from editor_basics import ImportedTask, add_editor_basics
from ueforge.cli import create_default_container, main
from ueforge.manifest import load_manifest, validate_manifest


class TestV03Scaffolding(unittest.TestCase):
    def test_scaffold_manifest_validation_and_mock_unreal_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game.uproject").write_text("{}", encoding="utf-8")

            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                '''
[project]
name = "Demo"
uproject = "Game.uproject"

[cpp_build]
target = "DemoEditor"
platform = "Win64"
configuration = "Development"

[[materials]]
name = "MPC_Ocean"
dest = "/Game/Materials"
kind = "mpc"
scalar_params = { ServerOceanTime = 0.0 }

[[materials]]
name = "M_Ocean_Gerstner"
dest = "/Game/Materials"
kind = "custom_hlsl"
output_pin = "WorldPositionOffset"
base_color = [0.05, 0.30, 0.45, 1.0]
roughness = 0.12
mpc_path = "/Game/Materials/MPC_Ocean"
mpc_time_param = "ServerOceanTime"
hlsl_code = "return float3(0.0, 0.0, sin(TimeSec) * 40.0);"

[[materials]]
name = "MI_Team_Red"
dest = "/Game/Materials"
kind = "material_instance"
parent = "/Game/Materials/M_Ocean_Gerstner"
vector_params = { Tint = [0.8, 0.2, 0.1, 1.0] }

[[enhanced_input]]
context_name = "IMC_Default"
dest = "/Game/Input"
actions = [
    { name = "IA_Move", value_type = "Axis2D", keys = ["W", "S", "A", "D"] },
    { name = "IA_Jump", value_type = "Boolean", keys = ["SpaceBar"] },
]

[[blueprints]]
name = "BP_Ship"
dest = "/Game/Blueprints"
parent_class = "/Script/Demo.ShipPawn"
properties = { TeamId = 1, HullRef = "/Game/Materials/MI_Team_Red" }
''',
                encoding="utf-8",
            )

            container = create_default_container()
            m = load_manifest(manifest_file)
            self.assertEqual(validate_manifest(m), [])

            cpp_cmd = container.cpp_builder.build_command(m, "Build.bat")
            self.assertEqual(cpp_cmd[0], "Build.bat")
            self.assertEqual(cpp_cmd[1], "DemoEditor")
            self.assertEqual(cpp_cmd[2], "Win64")
            self.assertEqual(cpp_cmd[3], "Development")

            out_script = container.ue5_scaffolder.emit_script(m)
            self.assertTrue(out_script.exists())

            created_assets = {}
            saved_dirs = []
            compiled_bps = []
            mapped_keys = []
            recompiled_mats = []

            class FakeAsset:
                def __init__(self, name):
                    self.name = name
                    self.props = {}

                def set_editor_property(self, k, v):
                    self.props[k] = v

                def map_key(self, action, key):
                    mapped_keys.append((action.name, key.props["key_name"]))

                def generated_class(self):
                    return self

            class FakeFactory:
                def __init__(self):
                    self.props = {}

                def set_editor_property(self, k, v):
                    self.props[k] = v

            unreal_mod = types.ModuleType("unreal")
            unreal_mod.MaterialParameterCollectionFactoryNew = FakeFactory
            unreal_mod.MaterialParameterCollection = object
            unreal_mod.CollectionScalarParameter = lambda: FakeAsset("scalar")
            unreal_mod.CollectionVectorParameter = lambda: FakeAsset("vector")
            unreal_mod.LinearColor = lambda *args: args
            unreal_mod.MaterialFactoryNew = FakeFactory
            unreal_mod.Material = object
            unreal_mod.MaterialExpressionConstant3Vector = object
            unreal_mod.MaterialExpressionConstant = object
            unreal_mod.MaterialExpressionCustom = object
            unreal_mod.MaterialExpressionWorldPosition = object
            unreal_mod.MaterialExpressionCollectionParameter = object
            unreal_mod.CustomMaterialOutputType = types.SimpleNamespace(CMOT_FLOAT3="FLOAT3")
            unreal_mod.CustomInput = lambda: FakeAsset("input")
            unreal_mod.MaterialProperty = types.SimpleNamespace(
                MP_BASE_COLOR="BASE",
                MP_ROUGHNESS="ROUGH",
                MP_WORLD_POSITION_OFFSET="WPO",
            )
            unreal_mod.MaterialInstanceConstantFactoryNew = FakeFactory
            unreal_mod.MaterialInstanceConstant = object
            unreal_mod.InputMappingContext_Factory = FakeFactory
            unreal_mod.InputMappingContext = object
            unreal_mod.InputAction_Factory = FakeFactory
            unreal_mod.InputAction = object
            unreal_mod.InputActionValueType = types.SimpleNamespace(
                BOOLEAN="BOOL", AXIS1D="1D", AXIS2D="2D", AXIS3D="3D"
            )
            unreal_mod.Key = lambda: FakeAsset("key")
            unreal_mod.BlueprintFactory = FakeFactory
            unreal_mod.Blueprint = object
            unreal_mod.load_class = lambda pkg, path: path
            unreal_mod.get_default_object = lambda cls: cls
            unreal_mod.KismetEditorUtilities = types.SimpleNamespace(
                compile_blueprint=lambda bp: compiled_bps.append(bp.name)
            )
            unreal_mod.MaterialEditingLibrary = types.SimpleNamespace(
                delete_all_material_expressions=lambda mat: None,
                create_material_expression=lambda mat, cls, x, y: FakeAsset("expr"),
                connect_material_property=lambda expr, pin, prop: None,
                connect_material_expressions=lambda a, pa, b, pb: None,
                recompile_material=lambda mat: recompiled_mats.append(mat.name),
                set_material_instance_parent=lambda mi, p: None,
                set_material_instance_scalar_parameter_value=lambda mi, k, v: None,
                set_material_instance_vector_parameter_value=lambda mi, k, v: None,
            )
            unreal_mod.EditorAssetLibrary = types.SimpleNamespace(
                does_asset_exist=lambda p: p in created_assets,
                load_asset=lambda p: created_assets.get(p),
                save_directory=lambda d, **kw: saved_dirs.append(d),
            )
            def _create_asset(name, dest, cls, factory):
                a = FakeAsset(name)
                created_assets[f"{dest}/{name}"] = a
                return a
            unreal_mod.AssetToolsHelpers = types.SimpleNamespace(
                get_asset_tools=lambda: types.SimpleNamespace(create_asset=_create_asset)
            )
            unreal_mod.log = lambda msg: None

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

            self.assertIn("/Game/Materials/MPC_Ocean", created_assets)
            self.assertIn("/Game/Materials/M_Ocean_Gerstner", created_assets)
            self.assertIn("/Game/Materials/MI_Team_Red", created_assets)
            self.assertIn("/Game/Input/IMC_Default", created_assets)
            self.assertIn("/Game/Input/IA_Move", created_assets)
            self.assertIn("/Game/Blueprints/BP_Ship", created_assets)
            self.assertEqual(compiled_bps, ["BP_Ship"])
            self.assertEqual(recompiled_mats, ["M_Ocean_Gerstner"])
            self.assertEqual(len(mapped_keys), 5)
            self.assertEqual(sorted(saved_dirs), ["/Game/Blueprints", "/Game/Input", "/Game/Materials"])

            old_cwd = Path.cwd()
            os.chdir(root)
            try:
                self.assertEqual(main(["verify"]), 0)
                self.assertEqual(main(["build-cpp", "--dry-run"]), 0)
                self.assertEqual(main(["scaffold-ue5", "--emit-only"]), 0)
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
