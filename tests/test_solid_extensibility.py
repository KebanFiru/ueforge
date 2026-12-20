"""Tests proving SOLID principles: OCP/LSP (custom SourceHandler) and DIP (mocked protocols)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ueforge.core import create_default_source_registry
from ueforge.domain.models import PlannedTarget, ResolvedTarget, ToolStatus
from ueforge.manifest import ManifestLoader, TargetResolver
from ueforge.planning import IncrementalPlanner, mark_target_synced
from ueforge.runners import BlenderAssetBuilder, CppBuildService, TestRunnerService


class InMemoryStateStore:
    def __init__(self) -> None:
        self.data: Dict[str, Dict[str, Any]] = {}
        self.saves = 0

    def load(self, root: Path) -> Dict[str, Dict[str, Any]]:
        return dict(self.data)

    def save(self, root: Path, targets_state: Dict[str, Dict[str, Any]]) -> Path:
        self.data = dict(targets_state)
        self.saves += 1
        return root / "memory_state.json"


class FakeCommandExecutor:
    def __init__(self, rc: int = 0) -> None:
        self.rc = rc
        self.commands: List[List[str]] = []
        self.shell_commands: List[str] = []

    def run(self, cmd: Sequence[str], cwd: Path) -> int:
        self.commands.append(list(cmd))
        return self.rc

    def run_shell(self, command: str, cwd: Path) -> int:
        self.shell_commands.append(command)
        return self.rc


class FakeToolchain:
    def find_blender(self) -> Optional[str]:
        return "/fake/blender"

    def find_unreal_editor_cmd(self) -> Optional[str]:
        return "/fake/UnrealEditor-Cmd"

    def find_unreal_build_tool(self) -> Optional[str]:
        return "/fake/Build.sh"

    def inspect_all(self) -> List[ToolStatus]:
        return [ToolStatus("blender", True, "/fake/blender")]


class GltfSourceHandler:
    """Custom extension proving Open/Closed Principle without editing any core file."""

    kind = "raw_gltf"
    manifest_key = "gltf_glob"
    uses_shared_deps = False

    def derive_asset_name(self, source_path: Path) -> str:
        return source_path.stem

    def expected_export_path(self, source_path: Path, asset_name: str) -> Path:
        return source_path.resolve()

    def discover_exports(self, target: ResolvedTarget) -> List[Path]:
        return [target.source_path] if target.source_path.is_file() else []

    def build_command(self, tool_bin: str, target: PlannedTarget) -> Optional[List[str]]:
        return [tool_bin, "--convert-gltf", target.source_abs]


class TestSolidExtensibility(unittest.TestCase):
    def test_custom_source_handler_and_injected_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gltf = root / "models/chest.gltf"
            gltf.parent.mkdir(parents=True)
            gltf.write_text("{}", encoding="utf-8")

            manifest_file = root / "ueforge.toml"
            manifest_file.write_text(
                '''
[project]
name = "SolidDemo"

[cpp_build]
target = "SolidEditor"

[[rules]]
name = "gltf_models"
gltf_glob = "models/*.gltf"
ue5_dest = "/Game/Assets/Gltf/{asset_name_pascal}"
profile = "static_mesh"

[[tests]]
name = "unit"
command = "echo ok"
''',
                encoding="utf-8",
            )

            # Register custom SourceHandler (OCP / LSP)
            registry = create_default_source_registry()
            registry.register(GltfSourceHandler())

            # Inject pure in-memory fakes (DIP / ISP) — zero disk cache or subprocesses!
            state = InMemoryStateStore()
            executor = FakeCommandExecutor(rc=0)
            toolchain = FakeToolchain()

            manifest = ManifestLoader(source_registry=registry).load(manifest_file)
            targets = TargetResolver(source_registry=registry).resolve(manifest)
            self.assertEqual(len(targets), 1)
            self.assertEqual(targets[0].source_kind, "raw_gltf")
            self.assertEqual(targets[0].ue5_dest, "/Game/Assets/Gltf/Chest")

            planner = IncrementalPlanner(state_store=state, source_registry=registry)
            plan = planner.create_plan(manifest, targets)
            self.assertEqual(plan.dirty_targets, 1)

            builder = BlenderAssetBuilder(executor, toolchain, state, registry)
            build_res = builder.build(plan)
            self.assertEqual(build_res.built, 1)
            self.assertEqual(state.saves, 1)
            self.assertEqual(executor.commands[0][0], "/fake/blender")
            self.assertEqual(executor.commands[0][1], "--convert-gltf")

            # After marking synced in memory, target becomes UP_TO_DATE
            mark_target_synced(state.data, plan.targets[0], "ue5_import")
            plan2 = planner.create_plan(manifest, targets)
            self.assertEqual(plan2.dirty_targets, 0)

            # CppBuildService & TestRunnerService also run purely against fakes
            cpp = CppBuildService(executor, toolchain)
            self.assertEqual(cpp.build(manifest), 0)
            self.assertEqual(executor.commands[-1][0], "/fake/Build.sh")

            runner = TestRunnerService(executor)
            summary = runner.run(manifest)
            self.assertEqual(summary.passed, 1)
            self.assertEqual(executor.shell_commands, ["echo ok"])


if __name__ == "__main__":
    unittest.main()
