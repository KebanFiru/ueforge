"""Manifest loader and dynamic glob target resolver for ueforge.

Supports three asset source kinds per rule (specify exactly one):
- `script_glob` -> Blender Python generator scripts (`python_script`)
- `blend_glob`  -> Artist-authored `.blend` files exported via built-in helper (`blend_file`)
- `fbx_glob`    -> Raw `.fbx` files imported incrementally without Blender (`raw_fbx`)

Also supports declarative UE5 scaffolding sections (v0.3.0-alpha):
- `[cpp_build]`        -> UnrealBuildTool (`Build.bat` / `Build.sh`) target config
- `[[blueprints]]`     -> Data-Only Blueprints (C++ parent + CDO property defaults)
- `[[enhanced_input]]` -> InputActions + InputMappingContext key mappings
- `[[materials]]`      -> MPC, MaterialInstanceConstant, and Custom HLSL Materials
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


VALID_INPUT_VALUE_TYPES = ("Boolean", "Axis1D", "Axis2D", "Axis3D")
VALID_MATERIAL_KINDS = ("mpc", "material_instance", "custom_hlsl")

DEFAULT_PROFILES: Dict[str, Dict[str, Any]] = {
    "static_mesh": {
        "import_as_skeletal": False,
        "auto_generate_collision": False,
        "combine_meshes": False,
        "import_uniform_scale": 1.0,
        "import_materials": True,
        "import_textures": False,
        "create_physics_asset": False,
        "import_animations": False,
        "bake_anim": False,
    },
    "skeletal_mesh": {
        "import_as_skeletal": True,
        "auto_generate_collision": False,
        "combine_meshes": False,
        "import_uniform_scale": 1.0,
        "import_materials": True,
        "import_textures": False,
        "create_physics_asset": True,
        "import_animations": False,
        "bake_anim": False,
    },
    "chaos_source": {
        "import_as_skeletal": False,
        "auto_generate_collision": False,
        "combine_meshes": False,
        "import_uniform_scale": 1.0,
        "import_materials": True,
        "import_textures": False,
        "create_physics_asset": False,
        "import_animations": False,
        "bake_anim": False,
        "mark_for_chaos_gc": True,
    },
}


def to_pascal_case(name: str) -> str:
    """Convert snake_case or kebab-case identifier to PascalCase."""
    parts = [p for p in re.split(r"[-_\s]+", name.strip()) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts)


@dataclass(frozen=True)
class AssetRule:
    name: str
    ue5_dest: str
    script_glob: Optional[str] = None
    blend_glob: Optional[str] = None
    fbx_glob: Optional[str] = None
    export_glob: str = "export/*.fbx"
    profile: str = "static_mesh"
    priority: int = 0
    extra_deps: tuple[str, ...] = ()

    @property
    def source_kind(self) -> str:
        if self.script_glob is not None:
            return "python_script"
        if self.blend_glob is not None:
            return "blend_file"
        return "raw_fbx"

    @property
    def active_glob(self) -> str:
        if self.script_glob is not None:
            return self.script_glob
        if self.blend_glob is not None:
            return self.blend_glob
        return self.fbx_glob or ""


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
class ResolvedTarget:
    target_id: str
    asset_name: str
    rule_name: str
    source_kind: str  # python_script | blend_file | raw_fbx
    source_path: Path
    source_rel: str
    expected_export_path: Path
    export_glob: str
    ue5_dest: str
    profile_name: str
    profile: Dict[str, Any]
    priority: int
    deps: tuple[str, ...] = ()

    @property
    def script_path(self) -> Path:
        return self.source_path

    @property
    def script_rel(self) -> str:
        return self.source_rel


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


def find_manifest(start_dir: Path, explicit_path: Optional[Path] = None) -> Path:
    if explicit_path is not None:
        resolved = explicit_path.resolve()
        if not resolved.exists():
            raise FileNotFoundError(f"Manifest not found: {resolved}")
        return resolved

    for candidate_name in ("ueforge.toml", "ueforge.json"):
        candidate = (start_dir / candidate_name).resolve()
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        f"No ueforge.toml or ueforge.json found in {start_dir.resolve()}"
    )


def _to_rgba_tuple(val: Any) -> Optional[tuple[float, float, float, float]]:
    if val is None:
        return None
    if not isinstance(val, (list, tuple)) or len(val) not in (3, 4):
        raise ValueError(f"Expected RGB(A) array of 3 or 4 floats, got: {val!r}")
    nums = [float(x) for x in val]
    if len(nums) == 3:
        nums.append(1.0)
    return (nums[0], nums[1], nums[2], nums[3])


def load_manifest(path: Path) -> Manifest:
    resolved = path.resolve()
    raw_bytes = resolved.read_bytes()
    if resolved.suffix.lower() == ".json":
        data = json.loads(raw_bytes.decode("utf-8"))
    elif resolved.suffix.lower() == ".toml":
        data = tomllib.loads(raw_bytes.decode("utf-8"))
    else:
        raise ValueError(f"Unsupported manifest format: {resolved.suffix} (use .toml or .json)")

    project = data.get("project", {})
    if not isinstance(project, dict):
        raise ValueError("[project] section must be a table/object")

    merged_profiles: Dict[str, Dict[str, Any]] = {
        k: dict(v) for k, v in DEFAULT_PROFILES.items()
    }
    for prof_name, prof_cfg in data.get("profiles", {}).items():
        if not isinstance(prof_cfg, dict):
            raise ValueError(f"[profiles.{prof_name}] must be a table/object")
        base = dict(merged_profiles.get(prof_name, DEFAULT_PROFILES["static_mesh"]))
        base.update(prof_cfg)
        merged_profiles[prof_name] = base

    rules: List[AssetRule] = []
    for idx, entry in enumerate(data.get("rules", [])):
        if not isinstance(entry, dict):
            raise ValueError(f"rules[{idx}] must be a table/object")
        for req in ("name", "ue5_dest"):
            if req not in entry:
                raise ValueError(f"rules[{idx}] missing required key '{req}'")

        script_glob = entry.get("script_glob")
        blend_glob = entry.get("blend_glob")
        fbx_glob = entry.get("fbx_glob")
        provided = [
            k for k, v in (("script_glob", script_glob), ("blend_glob", blend_glob), ("fbx_glob", fbx_glob))
            if v is not None
        ]
        if len(provided) != 1:
            raise ValueError(
                f"rules[{idx}] ('{entry['name']}') must specify exactly one of "
                f"script_glob, blend_glob, or fbx_glob (got: {provided})."
            )

        rules.append(
            AssetRule(
                name=str(entry["name"]),
                ue5_dest=str(entry["ue5_dest"]),
                script_glob=str(script_glob) if script_glob is not None else None,
                blend_glob=str(blend_glob) if blend_glob is not None else None,
                fbx_glob=str(fbx_glob) if fbx_glob is not None else None,
                export_glob=str(entry.get("export_glob", "export/*.fbx")),
                profile=str(entry.get("profile", "static_mesh")),
                priority=int(entry.get("priority", 0)),
                extra_deps=tuple(str(d) for d in entry.get("extra_deps", [])),
            )
        )

    tests: List[TestHook] = []
    for idx, entry in enumerate(data.get("tests", [])):
        if not isinstance(entry, dict):
            raise ValueError(f"tests[{idx}] must be a table/object")
        for req in ("name", "command"):
            if req not in entry:
                raise ValueError(f"tests[{idx}] missing required key '{req}'")
        tests.append(
            TestHook(
                name=str(entry["name"]),
                command=str(entry["command"]),
                cwd=str(entry.get("cwd", ".")),
            )
        )

    cpp_build: Optional[CppBuildConfig] = None
    raw_cpp = data.get("cpp_build")
    if isinstance(raw_cpp, dict):
        cpp_build = CppBuildConfig(
            target=str(raw_cpp.get("target", "")),
            platform=str(raw_cpp.get("platform", "Win64")),
            configuration=str(raw_cpp.get("configuration", "Development")),
        )

    blueprints: List[BlueprintSpec] = []
    for idx, entry in enumerate(data.get("blueprints", [])):
        for req in ("name", "dest", "parent_class"):
            if req not in entry:
                raise ValueError(f"blueprints[{idx}] missing required key '{req}'")
        blueprints.append(
            BlueprintSpec(
                name=str(entry["name"]),
                dest=str(entry["dest"]).rstrip("/"),
                parent_class=str(entry["parent_class"]),
                properties=dict(entry.get("properties", {})),
            )
        )

    enhanced_input: List[EnhancedInputSpec] = []
    for idx, entry in enumerate(data.get("enhanced_input", [])):
        for req in ("context_name", "dest"):
            if req not in entry:
                raise ValueError(f"enhanced_input[{idx}] missing required key '{req}'")
        actions: List[InputActionSpec] = []
        for a_idx, a_entry in enumerate(entry.get("actions", [])):
            if "name" not in a_entry:
                raise ValueError(f"enhanced_input[{idx}].actions[{a_idx}] missing 'name'")
            vtype = str(a_entry.get("value_type", "Boolean"))
            if vtype not in VALID_INPUT_VALUE_TYPES:
                raise ValueError(
                    f"enhanced_input[{idx}].actions[{a_idx}] invalid value_type '{vtype}' "
                    f"(expected one of {VALID_INPUT_VALUE_TYPES})"
                )
            actions.append(
                InputActionSpec(
                    name=str(a_entry["name"]),
                    value_type=vtype,
                    keys=tuple(str(k) for k in a_entry.get("keys", [])),
                )
            )
        enhanced_input.append(
            EnhancedInputSpec(
                context_name=str(entry["context_name"]),
                dest=str(entry["dest"]).rstrip("/"),
                actions=tuple(actions),
            )
        )

    materials: List[MaterialSpec] = []
    for idx, entry in enumerate(data.get("materials", [])):
        for req in ("name", "dest", "kind"):
            if req not in entry:
                raise ValueError(f"materials[{idx}] missing required key '{req}'")
        kind = str(entry["kind"])
        if kind not in VALID_MATERIAL_KINDS:
            raise ValueError(
                f"materials[{idx}] invalid kind '{kind}' (expected one of {VALID_MATERIAL_KINDS})"
            )
        vec_params = {
            str(k): _to_rgba_tuple(v)
            for k, v in entry.get("vector_params", {}).items()
            if _to_rgba_tuple(v) is not None
        }
        materials.append(
            MaterialSpec(
                name=str(entry["name"]),
                dest=str(entry["dest"]).rstrip("/"),
                kind=kind,
                parent=str(entry.get("parent", "")),
                hlsl_code=str(entry.get("hlsl_code", "")),
                hlsl_file=str(entry.get("hlsl_file", "")),
                output_pin=str(entry.get("output_pin", "WorldPositionOffset")),
                base_color=_to_rgba_tuple(entry.get("base_color")),
                roughness=float(entry["roughness"]) if "roughness" in entry else None,
                mpc_path=str(entry.get("mpc_path", "")),
                mpc_time_param=str(entry.get("mpc_time_param", "")),
                scalar_params={str(k): float(v) for k, v in entry.get("scalar_params", {}).items()},
                vector_params={k: v for k, v in vec_params.items() if v is not None},
            )
        )

    return Manifest(
        root=resolved.parent,
        manifest_path=resolved,
        project_name=str(project.get("name", resolved.parent.name)),
        uproject=str(project.get("uproject", "")),
        assets_root=str(project.get("assets_root", ".")),
        shared_deps=[str(d) for d in project.get("shared_deps", [])],
        profiles=merged_profiles,
        rules=rules,
        tests=tests,
        cpp_build=cpp_build,
        blueprints=blueprints,
        enhanced_input=enhanced_input,
        materials=materials,
    )


def resolve_targets(manifest: Manifest) -> List[ResolvedTarget]:
    """Resolve all dynamic glob rules into deduplicated targets."""
    winners: Dict[Path, tuple[int, int, AssetRule]] = {}

    for rule_idx, rule in enumerate(manifest.rules):
        if rule.profile not in manifest.profiles:
            raise ValueError(f"Rule '{rule.name}' references unknown profile '{rule.profile}'")

        matches = sorted(p.resolve() for p in manifest.root.glob(rule.active_glob) if p.is_file())
        for source_path in matches:
            prev = winners.get(source_path)
            cand_key = (rule.priority, rule_idx)
            if prev is None or cand_key >= (prev[0], prev[1]):
                winners[source_path] = (rule.priority, rule_idx, rule)

    targets: List[ResolvedTarget] = []
    for source_path in sorted(winners.keys()):
        priority, _, rule = winners[source_path]
        rel = source_path.relative_to(manifest.root).as_posix()
        asset_name = source_path.parent.name if rule.source_kind == "python_script" else source_path.stem
        ue5_dest = rule.ue5_dest.format(
            asset_name=asset_name,
            asset_name_pascal=to_pascal_case(asset_name),
            category=rule.name,
            source_stem=source_path.stem,
            script_stem=source_path.stem,
        ).rstrip("/")

        if rule.source_kind == "raw_fbx":
            expected_export = source_path
            deps = tuple(dict.fromkeys(rule.extra_deps))
        elif rule.source_kind == "blend_file":
            expected_export = (source_path.parent / "export" / f"{source_path.stem}.fbx").resolve()
            deps = tuple(dict.fromkeys([*manifest.shared_deps, *rule.extra_deps]))
        else:
            expected_export = (source_path.parent / "export" / f"{asset_name}.fbx").resolve()
            deps = tuple(dict.fromkeys([*manifest.shared_deps, *rule.extra_deps]))

        targets.append(
            ResolvedTarget(
                target_id=f"{rule.name}:{asset_name}:{source_path.stem}",
                asset_name=asset_name,
                rule_name=rule.name,
                source_kind=rule.source_kind,
                source_path=source_path,
                source_rel=rel,
                expected_export_path=expected_export,
                export_glob=rule.export_glob,
                ue5_dest=ue5_dest,
                profile_name=rule.profile,
                profile=dict(manifest.profiles[rule.profile]),
                priority=priority,
                deps=deps,
            )
        )
    return targets


def validate_manifest(manifest: Manifest) -> List[str]:
    """Return a list of validation error strings (empty list means valid)."""
    errors: List[str] = []

    if manifest.uproject:
        uproj = manifest.root / manifest.uproject
        if not uproj.exists():
            errors.append(f"Configured uproject does not exist: {manifest.uproject}")

    for dep in manifest.shared_deps:
        if not (manifest.root / dep).exists():
            errors.append(f"Shared dependency does not exist: {dep}")

    try:
        targets = resolve_targets(manifest)
    except ValueError as exc:
        errors.append(str(exc))
        return errors

    has_scaffolding = bool(manifest.blueprints or manifest.enhanced_input or manifest.materials)
    if not targets and not has_scaffolding:
        errors.append("No asset targets or UE5 scaffolding entries matched manifest.")

    for t in targets:
        if not t.ue5_dest.startswith("/Game/"):
            errors.append(f"Target '{t.target_id}' ue5_dest must start with '/Game/': {t.ue5_dest}")

    for bp in manifest.blueprints:
        if not bp.dest.startswith("/Game/"):
            errors.append(f"Blueprint '{bp.name}' dest must start with '/Game/': {bp.dest}")

    for ei in manifest.enhanced_input:
        if not ei.dest.startswith("/Game/"):
            errors.append(f"EnhancedInput '{ei.context_name}' dest must start with '/Game/': {ei.dest}")

    for mat in manifest.materials:
        if not mat.dest.startswith("/Game/"):
            errors.append(f"Material '{mat.name}' dest must start with '/Game/': {mat.dest}")
        if mat.kind == "material_instance" and not mat.parent:
            errors.append(f"MaterialInstance '{mat.name}' requires 'parent'.")
        if mat.hlsl_file and not (manifest.root / mat.hlsl_file).exists():
            errors.append(f"Material '{mat.name}' hlsl_file does not exist: {mat.hlsl_file}")
        if mat.kind == "custom_hlsl" and not mat.hlsl_code and not mat.hlsl_file:
            errors.append(f"Custom HLSL material '{mat.name}' requires 'hlsl_code' or 'hlsl_file'.")

    return errors
