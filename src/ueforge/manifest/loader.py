"""Extensible manifest parsers and loader (SRP & OCP)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ueforge.core.protocols import ManifestParser
from ueforge.core.sources import SourceHandlerRegistry, create_default_source_registry
from ueforge.domain.models import (
    AnimBlueprintSpec,
    AnimLayerSpec,
    AnimMontageSpec,
    AssetRule,
    BlueprintSpec,
    CppBuildConfig,
    DataAssetSpec,
    EnhancedInputSpec,
    InputActionSpec,
    Manifest,
    MaterialSpec,
    PreviewScene,
    SoundAttenuationSpec,
    TestHook,
)
from ueforge.domain.profiles import (
    DEFAULT_PROFILES,
    VALID_INPUT_VALUE_TYPES,
    VALID_MATERIAL_KINDS,
)


class TomlManifestParser:
    def supports(self, path: Path) -> bool:
        return path.suffix.lower() == ".toml"

    def parse(self, path: Path) -> Dict[str, Any]:
        return tomllib.loads(path.read_bytes().decode("utf-8"))


class JsonManifestParser:
    def supports(self, path: Path) -> bool:
        return path.suffix.lower() == ".json"

    def parse(self, path: Path) -> Dict[str, Any]:
        return json.loads(path.read_bytes().decode("utf-8"))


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
    raise FileNotFoundError(f"No ueforge.toml or ueforge.json found in {start_dir.resolve()}")


def _to_rgba_tuple(val: Any) -> Optional[tuple[float, float, float, float]]:
    if val is None:
        return None
    if not isinstance(val, (list, tuple)) or len(val) not in (3, 4):
        raise ValueError(f"Expected RGB(A) array of 3 or 4 floats, got: {val!r}")
    nums = [float(x) for x in val]
    if len(nums) == 3:
        nums.append(1.0)
    return (nums[0], nums[1], nums[2], nums[3])


class ManifestLoader:
    """Parses TOML/JSON (or custom ManifestParser formats) into a domain Manifest."""

    def __init__(
        self,
        parsers: Optional[Sequence[ManifestParser]] = None,
        source_registry: Optional[SourceHandlerRegistry] = None,
    ) -> None:
        self._parsers: List[ManifestParser] = list(
            parsers if parsers is not None else [TomlManifestParser(), JsonManifestParser()]
        )
        self._sources = source_registry or create_default_source_registry()

    def load(self, path: Path) -> Manifest:
        resolved = path.resolve()
        parser = next((p for p in self._parsers if p.supports(resolved)), None)
        if parser is None:
            raise ValueError(f"Unsupported manifest format: {resolved.suffix} (use .toml or .json)")

        data = parser.parse(resolved)
        project = data.get("project", {})
        if not isinstance(project, dict):
            raise ValueError("[project] section must be a table/object")

        merged_profiles = self._parse_profiles(data.get("profiles", {}))
        rules = self._parse_rules(data.get("rules", []))
        tests = self._parse_tests(data.get("tests", []))
        cpp_build = self._parse_cpp_build(data.get("cpp_build"))
        blueprints = self._parse_blueprints(data.get("blueprints", []))
        enhanced_input = self._parse_enhanced_input(data.get("enhanced_input", []))
        materials = self._parse_materials(data.get("materials", []))
        anim_montages = self._parse_anim_montages(data.get("anim_montages", []))
        anim_blueprints = self._parse_anim_blueprints(data.get("anim_blueprints", []))
        sound_attenuations = self._parse_sound_attenuations(data.get("sound_attenuations", []))
        data_assets = self._parse_data_assets(data.get("data_assets", []))

        preflight = data.get("preflight", {})
        if not isinstance(preflight, dict):
            raise ValueError("[preflight] section must be a table/object")
        for idx, entry in enumerate(preflight.get("walk", [])):
            for req in ("mesh", "start"):
                if req not in entry:
                    raise ValueError(f"preflight.walk[{idx}] missing required key '{req}'")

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
            anim_montages=anim_montages,
            anim_blueprints=anim_blueprints,
            sound_attenuations=sound_attenuations,
            data_assets=data_assets,
            preflight=preflight,
            previews=self._parse_previews(data.get("preview", [])),
        )

    def _parse_profiles(self, raw: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in DEFAULT_PROFILES.items()}
        for prof_name, prof_cfg in raw.items():
            if not isinstance(prof_cfg, dict):
                raise ValueError(f"[profiles.{prof_name}] must be a table/object")
            base = dict(merged.get(prof_name, DEFAULT_PROFILES["static_mesh"]))
            base.update(prof_cfg)
            merged[prof_name] = base
        return merged

    def _parse_previews(self, raw: Any) -> List[PreviewScene]:
        if not isinstance(raw, list):
            raise ValueError("[[preview]] must be an array of tables")
        previews: List[PreviewScene] = []
        for idx, entry in enumerate(raw):
            for req in ("name", "script"):
                if req not in entry:
                    raise ValueError(f"preview[{idx}] missing required key '{req}'")
            for key in ("variants", "assets"):
                if not isinstance(entry.get(key, []), list):
                    raise ValueError(f"preview[{idx}] '{key}' must be a list")
            name = str(entry["name"])
            if any(p.name == name for p in previews):
                raise ValueError(f"preview[{idx}] name '{name}' is used twice")
            previews.append(PreviewScene(
                name=name, script=str(entry["script"]), function=str(entry.get("function", name)),
                variants=tuple(str(v) for v in entry.get("variants", [])),
                assets=tuple(str(a) for a in entry.get("assets", ["*"])),
            ))
        return previews

    def _parse_rules(self, raw: Sequence[Any]) -> List[AssetRule]:
        rules: List[AssetRule] = []
        valid_keys = self._sources.manifest_keys()

        for idx, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise ValueError(f"rules[{idx}] must be a table/object")
            for req in ("name", "ue5_dest"):
                if req not in entry:
                    raise ValueError(f"rules[{idx}] missing required key '{req}'")

            matched_keys = [k for k in valid_keys if k in entry and entry[k] is not None]
            if len(matched_keys) != 1:
                raise ValueError(
                    f"rules[{idx}] ('{entry['name']}') must specify exactly one of "
                    f"{valid_keys} (got: {matched_keys})."
                )
            key = matched_keys[0]
            handler = self._sources.get_by_manifest_key(key)
            assert handler is not None

            rules.append(
                AssetRule(
                    name=str(entry["name"]),
                    ue5_dest=str(entry["ue5_dest"]),
                    source_kind=handler.kind,
                    source_glob=str(entry[key]),
                    export_glob=str(entry.get("export_glob", "export/*.fbx")),
                    profile=str(entry.get("profile", "static_mesh")),
                    priority=int(entry.get("priority", 0)),
                    extra_deps=tuple(str(d) for d in entry.get("extra_deps", [])),
                )
            )
        return rules

    def _parse_tests(self, raw: Sequence[Any]) -> List[TestHook]:
        tests: List[TestHook] = []
        for idx, entry in enumerate(raw):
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
        return tests

    def _parse_cpp_build(self, raw: Any) -> Optional[CppBuildConfig]:
        if not isinstance(raw, dict):
            return None
        return CppBuildConfig(
            target=str(raw.get("target", "")),
            platform=str(raw.get("platform", "Win64")),
            configuration=str(raw.get("configuration", "Development")),
        )

    def _parse_blueprints(self, raw: Sequence[Any]) -> List[BlueprintSpec]:
        blueprints: List[BlueprintSpec] = []
        for idx, entry in enumerate(raw):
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
        return blueprints

    def _parse_enhanced_input(self, raw: Sequence[Any]) -> List[EnhancedInputSpec]:
        result: List[EnhancedInputSpec] = []
        for idx, entry in enumerate(raw):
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
            result.append(
                EnhancedInputSpec(
                    context_name=str(entry["context_name"]),
                    dest=str(entry["dest"]).rstrip("/"),
                    actions=tuple(actions),
                )
            )
        return result

    def _parse_materials(self, raw: Sequence[Any]) -> List[MaterialSpec]:
        materials: List[MaterialSpec] = []
        for idx, entry in enumerate(raw):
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
        return materials

    def _parse_anim_montages(self, raw: Sequence[Any]) -> List[AnimMontageSpec]:
        montages: List[AnimMontageSpec] = []
        for idx, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise ValueError(f"anim_montages[{idx}] must be a table/object")
            for req in ("name", "dest", "skeleton", "sequence"):
                if req not in entry:
                    raise ValueError(f"anim_montages[{idx}] missing required key '{req}'")
            montages.append(
                AnimMontageSpec(
                    name=str(entry["name"]),
                    dest=str(entry["dest"]).rstrip("/"),
                    skeleton=str(entry["skeleton"]),
                    sequence=str(entry["sequence"]),
                    slot_name=str(entry.get("slot_name", "DefaultSlot")),
                    blend_in=float(entry.get("blend_in", 0.15)),
                    blend_out=float(entry.get("blend_out", 0.2)),
                    loop=bool(entry.get("loop", False)),
                )
            )
        return montages

    def _parse_anim_blueprints(self, raw: Sequence[Any]) -> List[AnimBlueprintSpec]:
        anim_bps: List[AnimBlueprintSpec] = []
        for idx, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise ValueError(f"anim_blueprints[{idx}] must be a table/object")
            for req in ("name", "dest", "parent_class", "skeleton"):
                if req not in entry:
                    raise ValueError(f"anim_blueprints[{idx}] missing required key '{req}'")
            layers: List[AnimLayerSpec] = []
            for l_idx, l_entry in enumerate(entry.get("layers", [])):
                if not isinstance(l_entry, dict):
                    raise ValueError(f"anim_blueprints[{idx}].layers[{l_idx}] must be a table/object")
                for req in ("name", "slot_name"):
                    if req not in l_entry:
                        raise ValueError(f"anim_blueprints[{idx}].layers[{l_idx}] missing required key '{req}'")
                layers.append(
                    AnimLayerSpec(
                        name=str(l_entry["name"]),
                        slot_name=str(l_entry["slot_name"]),
                        branch_bone=str(l_entry.get("branch_bone", "spine_01")),
                        blend_depth=int(l_entry.get("blend_depth", 0)),
                        mesh_space_rotation_blend=bool(l_entry.get("mesh_space_rotation_blend", True)),
                    )
                )
            anim_bps.append(
                AnimBlueprintSpec(
                    name=str(entry["name"]),
                    dest=str(entry["dest"]).rstrip("/"),
                    parent_class=str(entry["parent_class"]),
                    skeleton=str(entry["skeleton"]),
                    default_slot=str(entry.get("default_slot", "DefaultSlot")),
                    layers=tuple(layers),
                    properties=dict(entry.get("properties", {})),
                )
            )
        return anim_bps

    def _parse_sound_attenuations(self, raw: Sequence[Any]) -> List[SoundAttenuationSpec]:
        result: List[SoundAttenuationSpec] = []
        for idx, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise ValueError(f"sound_attenuations[{idx}] must be a table/object")
            for req in ("name", "dest"):
                if req not in entry:
                    raise ValueError(f"sound_attenuations[{idx}] missing required key '{req}'")
            result.append(
                SoundAttenuationSpec(
                    name=str(entry["name"]),
                    dest=str(entry["dest"]).rstrip("/"),
                    inner_radius=float(entry.get("inner_radius", 400.0)),
                    falloff_distance=float(entry.get("falloff_distance", 4500.0)),
                    spatialize=bool(entry.get("spatialize", True)),
                    attenuation_shape=str(entry.get("attenuation_shape", "Sphere")),
                )
            )
        return result

    def _parse_data_assets(self, raw: Sequence[Any]) -> List[DataAssetSpec]:
        result: List[DataAssetSpec] = []
        for idx, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise ValueError(f"data_assets[{idx}] must be a table/object")
            for req in ("name", "dest", "asset_class"):
                if req not in entry:
                    raise ValueError(f"data_assets[{idx}] missing required key '{req}'")
            result.append(
                DataAssetSpec(
                    name=str(entry["name"]),
                    dest=str(entry["dest"]).rstrip("/"),
                    asset_class=str(entry["asset_class"]),
                    properties=dict(entry.get("properties", {})),
                )
            )
        return result
