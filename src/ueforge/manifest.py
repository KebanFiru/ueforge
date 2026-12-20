"""Manifest loader and dynamic glob target resolver for ueforge.

Supports three source kinds per rule (specify exactly one):
- `script_glob` -> Blender Python generator scripts (`python_script`)
- `blend_glob`  -> Artist-authored `.blend` files exported via built-in helper (`blend_file`)
- `fbx_glob`    -> Raw `.fbx` files imported incrementally without Blender (`raw_fbx`)
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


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
        """Backward-compatible alias for source_path."""
        return self.source_path

    @property
    def script_rel(self) -> str:
        """Backward-compatible alias for source_rel."""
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
        provided = [k for k, v in (("script_glob", script_glob), ("blend_glob", blend_glob), ("fbx_glob", fbx_glob)) if v is not None]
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
    )


def resolve_targets(manifest: Manifest) -> List[ResolvedTarget]:
    """Resolve all dynamic glob rules into deduplicated targets.

    If multiple rules match the same source path, the rule with highest `priority`
    wins (tie-breaker: later rule index).
    """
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

    if not targets:
        errors.append("No targets matched any rule in manifest.")

    for t in targets:
        if not t.ue5_dest.startswith("/Game/"):
            errors.append(f"Target '{t.target_id}' ue5_dest must start with '/Game/': {t.ue5_dest}")

    seen_sources: Dict[str, str] = {}
    for t in targets:
        if t.source_rel in seen_sources:
            errors.append(f"Duplicate resolved source: {t.source_rel}")
        seen_sources[t.source_rel] = t.ue5_dest

    return errors
