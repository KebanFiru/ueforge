"""Small, focused Protocol interfaces (ISP & DIP)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Sequence

from ueforge.domain.models import PlannedTarget, ResolvedTarget, ToolStatus


class CommandExecutor(Protocol):
    """Abstraction over subprocess execution for testability without OS side effects."""

    def run(self, cmd: Sequence[str], cwd: Path) -> int:
        ...

    def run_captured(self, cmd: Sequence[str], cwd: Path) -> tuple[int, str]: ...

    def run_shell(self, command: str, cwd: Path) -> int:
        ...


class StateStore(Protocol):
    """Abstraction over incremental build-state persistence."""

    def load(self, root: Path) -> Dict[str, Dict[str, Any]]:
        ...

    def save(self, root: Path, targets_state: Dict[str, Dict[str, Any]]) -> Path:
        ...


class ToolchainLocator(Protocol):
    """Abstraction for locating external CLI tools (single source of truth)."""

    def find_blender(self) -> Optional[str]:
        ...

    def find_unreal_editor_cmd(self) -> Optional[str]:
        ...

    def find_unreal_build_tool(self) -> Optional[str]:
        ...

    def inspect_all(self) -> List[ToolStatus]:
        ...


class ManifestParser(Protocol):
    """Open/Closed extension point for manifest file formats (.toml, .json, .yaml...)."""

    def supports(self, path: Path) -> bool:
        ...

    def parse(self, path: Path) -> Dict[str, Any]:
        ...


class SourceHandler(Protocol):
    """Open/Closed strategy for asset source types (.py, .blend, .fbx, custom...)."""

    @property
    def kind(self) -> str:
        ...

    @property
    def manifest_key(self) -> str:
        ...

    @property
    def uses_shared_deps(self) -> bool:
        ...

    def derive_asset_name(self, source_path: Path) -> str:
        ...

    def expected_export_path(self, source_path: Path, asset_name: str) -> Path:
        ...

    def discover_exports(self, target: ResolvedTarget) -> List[Path]:
        ...

    def build_command(self, tool_bin: str, target: PlannedTarget) -> Optional[List[str]]:
        ...
