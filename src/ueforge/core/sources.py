"""Built-in SourceHandler implementations and extensible registry (OCP/LSP)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterable, List, Optional

from ueforge.core.protocols import SourceHandler
from ueforge.domain.models import PlannedTarget, ResolvedTarget


BLEND_EXPORT_HELPER = Path(__file__).resolve().parents[1] / "runners" / "_blend_export_helper.py"


class PythonScriptSourceHandler:
    """Procedural Blender Python (`bpy`) generator script handler."""

    kind = "python_script"
    manifest_key = "script_glob"
    uses_shared_deps = True

    def derive_asset_name(self, source_path: Path) -> str:
        return source_path.parent.name

    def expected_export_path(self, source_path: Path, asset_name: str) -> Path:
        return (source_path.parent / "export" / f"{asset_name}.fbx").resolve()

    def discover_exports(self, target: ResolvedTarget) -> List[Path]:
        asset_dir = target.source_path.parent
        return sorted(p.resolve() for p in asset_dir.glob(target.export_glob) if p.is_file())

    def build_command(self, tool_bin: str, target: PlannedTarget) -> Optional[List[str]]:
        return [tool_bin, "--background", "--python-exit-code", "1", "--python", target.source_abs]


class BlendFileSourceHandler:
    """Artist-authored `.blend` file handler using built-in headless FBX exporter."""

    kind = "blend_file"
    manifest_key = "blend_glob"
    uses_shared_deps = True

    def derive_asset_name(self, source_path: Path) -> str:
        return source_path.stem

    def expected_export_path(self, source_path: Path, asset_name: str) -> Path:
        return (source_path.parent / "export" / f"{asset_name}.fbx").resolve()

    def discover_exports(self, target: ResolvedTarget) -> List[Path]:
        return [target.expected_export_path] if target.expected_export_path.is_file() else []

    def build_command(self, tool_bin: str, target: PlannedTarget) -> Optional[List[str]]:
        cmd = [
            tool_bin,
            "--background",
            target.source_abs,
            "--python-exit-code",
            "1",
            "--python",
            str(BLEND_EXPORT_HELPER),
            "--",
            "--out",
            target.expected_export_abs,
        ]
        if target.profile.get("bake_anim", False):
            cmd.append("--bake-anim")
        return cmd


class RawFbxSourceHandler:
    """Pre-exported `.fbx` handler that skips Blender completely."""

    kind = "raw_fbx"
    manifest_key = "fbx_glob"
    uses_shared_deps = False

    def derive_asset_name(self, source_path: Path) -> str:
        return source_path.stem

    def expected_export_path(self, source_path: Path, asset_name: str) -> Path:
        return source_path.resolve()

    def discover_exports(self, target: ResolvedTarget) -> List[Path]:
        return [target.source_path] if target.source_path.is_file() else []

    def build_command(self, tool_bin: str, target: PlannedTarget) -> Optional[List[str]]:
        return None


class RawGltfSourceHandler:
    """Pre-exported `.gltf`/`.glb` handler imported via UE5 Interchange."""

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
        return None


class RawAudioSourceHandler:
    """Pre-authored or procedural `.wav`/`.ogg`/`.flac`/`.aiff` audio handler."""

    kind = "raw_audio"
    manifest_key = "audio_glob"
    uses_shared_deps = False

    def derive_asset_name(self, source_path: Path) -> str:
        return source_path.stem

    def expected_export_path(self, source_path: Path, asset_name: str) -> Path:
        return source_path.resolve()

    def discover_exports(self, target: ResolvedTarget) -> List[Path]:
        return [target.source_path] if target.source_path.is_file() else []

    def build_command(self, tool_bin: str, target: PlannedTarget) -> Optional[List[str]]:
        return None


class SourceHandlerRegistry:
    """Registry mapping source kinds and manifest glob keys to SourceHandler strategies."""

    def __init__(self, handlers: Iterable[SourceHandler] = ()) -> None:
        self._by_kind: Dict[str, SourceHandler] = {}
        self._by_manifest_key: Dict[str, SourceHandler] = {}
        for h in handlers:
            self.register(h)

    def register(self, handler: SourceHandler) -> None:
        self._by_kind[handler.kind] = handler
        self._by_manifest_key[handler.manifest_key] = handler

    def get_by_kind(self, kind: str) -> SourceHandler:
        if kind not in self._by_kind:
            raise ValueError(f"Unknown source kind '{kind}' (registered: {sorted(self._by_kind)})")
        return self._by_kind[kind]

    def get_by_manifest_key(self, key: str) -> Optional[SourceHandler]:
        return self._by_manifest_key.get(key)

    def manifest_keys(self) -> List[str]:
        return sorted(self._by_manifest_key.keys())


def create_default_source_registry() -> SourceHandlerRegistry:
    return SourceHandlerRegistry(
        [
            PythonScriptSourceHandler(),
            BlendFileSourceHandler(),
            RawFbxSourceHandler(),
            RawGltfSourceHandler(),
            RawAudioSourceHandler(),
        ]
    )
