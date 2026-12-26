"""Pure dataclass models shared across all ueforge layers (SRP)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class AssetRule:
    name: str
    ue5_dest: str
    source_kind: str  # python_script | blend_file | raw_fbx (or custom registered kind)
    source_glob: str
    export_glob: str = "export/*.fbx"
    profile: str = "static_mesh"
    priority: int = 0
    extra_deps: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestHook:
    name: str
    command: str
    cwd: str = "."


@dataclass(frozen=True)
class CppBuildConfig:
    target: str = ""
    platform: str = "Win64"
    configuration: str = "Development"


@dataclass(frozen=True)
class BlueprintSpec:
    name: str
    dest: str
    parent_class: str
    properties: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InputActionSpec:
    name: str
    value_type: str = "Boolean"
    keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class EnhancedInputSpec:
    context_name: str
    dest: str
    actions: tuple[InputActionSpec, ...] = ()


@dataclass(frozen=True)
class MaterialSpec:
    name: str
    dest: str
    kind: str  # mpc | material_instance | custom_hlsl
    parent: str = ""
    hlsl_code: str = ""
    hlsl_file: str = ""
    output_pin: str = "WorldPositionOffset"
    base_color: Optional[tuple[float, float, float, float]] = None
    roughness: Optional[float] = None
    mpc_path: str = ""
    mpc_time_param: str = ""
    scalar_params: Dict[str, float] = field(default_factory=dict)
    vector_params: Dict[str, tuple[float, float, float, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class AnimLayerSpec:
    name: str
    slot_name: str
    branch_bone: str = "spine_01"
    blend_depth: int = 0
    mesh_space_rotation_blend: bool = True


@dataclass(frozen=True)
class AnimMontageSpec:
    name: str
    dest: str
    skeleton: str
    sequence: str
    slot_name: str = "DefaultSlot"
    blend_in: float = 0.15
    blend_out: float = 0.2
    loop: bool = False


@dataclass(frozen=True)
class AnimBlueprintSpec:
    name: str
    dest: str
    parent_class: str
    skeleton: str
    default_slot: str = "DefaultSlot"
    layers: tuple[AnimLayerSpec, ...] = ()
    properties: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SoundAttenuationSpec:
    name: str
    dest: str
    inner_radius: float = 400.0
    falloff_distance: float = 4500.0
    spatialize: bool = True
    attenuation_shape: str = "Sphere"


@dataclass(frozen=True)
class DataAssetSpec:
    name: str
    dest: str
    asset_class: str
    properties: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ResolvedTarget:
    target_id: str
    asset_name: str
    rule_name: str
    source_kind: str
    source_path: Path
    source_rel: str
    expected_export_path: Path
    export_glob: str
    ue5_dest: str
    profile_name: str
    profile: Dict[str, Any]
    priority: int
    deps: tuple[str, ...] = ()


@dataclass(frozen=True)
class PreviewScene:
    """`[[preview]]`: a function of a project script that assembles one scene (per variant)."""

    name: str
    script: str
    function: str
    variants: tuple[str, ...] = ()
    assets: tuple[str, ...] = ("*",)


@dataclass
class Manifest:
    root: Path
    manifest_path: Path
    project_name: str
    uproject: str
    assets_root: str = "."
    shared_deps: List[str] = field(default_factory=list)
    profiles: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    rules: List[AssetRule] = field(default_factory=list)
    tests: List[TestHook] = field(default_factory=list)
    cpp_build: Optional[CppBuildConfig] = None
    blueprints: List[BlueprintSpec] = field(default_factory=list)
    enhanced_input: List[EnhancedInputSpec] = field(default_factory=list)
    materials: List[MaterialSpec] = field(default_factory=list)
    anim_montages: List[AnimMontageSpec] = field(default_factory=list)
    anim_blueprints: List[AnimBlueprintSpec] = field(default_factory=list)
    sound_attenuations: List[SoundAttenuationSpec] = field(default_factory=list)
    data_assets: List[DataAssetSpec] = field(default_factory=list)
    preflight: Dict[str, Any] = field(default_factory=dict)
    previews: List[PreviewScene] = field(default_factory=list)


@dataclass
class PlannedTarget:
    target_id: str
    asset_name: str
    rule_name: str
    source_kind: str
    source_rel: str
    source_abs: str
    expected_export_abs: str
    ue5_dest: str
    profile_name: str
    profile: Dict[str, Any]
    input_hash: str
    exports_found: List[str] = field(default_factory=list)
    exports_hash: str = "NO_EXPORTS"
    status: str = "DIRTY"  # DIRTY | UP_TO_DATE
    reason: str = "never_built"
    export_glob: str = "export/*.fbx"

    # SourceHandler.discover_exports accepts planned as well as resolved targets.
    @property
    def source_path(self) -> Path:
        return Path(self.source_abs)

    @property
    def expected_export_path(self) -> Path:
        return Path(self.expected_export_abs)


@dataclass
class BuildPlan:
    project_name: str
    root: str
    uproject: str
    total_targets: int
    dirty_targets: int
    up_to_date_targets: int
    targets: List[PlannedTarget]


@dataclass
class BuildAssetsResult:
    built: int = 0
    skipped: int = 0
    failed: List[str] = field(default_factory=list)


@dataclass
class WatchCycleResult:
    changed_files: List[str] = field(default_factory=list)
    built: int = 0
    skipped: int = 0
    failed: List[str] = field(default_factory=list)
    synced: bool = False
    error: Optional[str] = None


@dataclass
class ImportEntry:
    target_id: str
    fbx_path: str
    ue5_dest: str
    profile_name: str
    profile: Dict[str, Any]


@dataclass
class TestHookResult:
    name: str
    passed: bool
    returncode: int
    duration_sec: float


@dataclass
class TestRunSummary:
    passed: int = 0
    failed: int = 0
    results: List[TestHookResult] = field(default_factory=list)


@dataclass(frozen=True)
class ToolStatus:
    name: str
    found: bool
    path: Optional[str]
    hint: str = ""
