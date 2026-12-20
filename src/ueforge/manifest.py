"""Manifest loader and dynamic glob target resolver for ueforge."""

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
    script_glob: str
    ue5_dest: str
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
class ResolvedTarget:
    target_id: str
    asset_name: str
    rule_name: str
    script_path: Path
    script_rel: str
    export_glob: str
    ue5_dest: str
    profile_name: str
    profile: Dict[str, Any]
    priority: int
    deps: tuple[str, ...] = ()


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
        for req in ("name", "script_glob", "ue5_dest"):
            if req not in entry:
                raise ValueError(f"rules[{idx}] missing required key '{req}'")
        rules.append(
            AssetRule(
                name=str(entry["name"]),
                script_glob=str(entry["script_glob"]),
                export_glob=str(entry.get("export_glob", "export/*.fbx")),
                ue5_dest=str(entry["ue5_dest"]),
                profile=str(entry.get("profile", "static_mesh")),
                priority=int(entry.get("priority", 0)),
                extra_deps=tuple(str(d) for d in entry.get("extra_deps", [])),
            )
        )

    tests: List[TestHook] = []
    for idx, entry in enumerate(data.get("tests", [])):
        if not isinstance(entry, dict):
            raise ValueError(f"tests[{idx}] must be a table/object")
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

    If multiple rules match the same script path, the rule with highest `priority`
    wins (tie-breaker: later rule index).
    """
    winners: Dict[Path, tuple[int, int, AssetRule]] = {}

    for rule_idx, rule in enumerate(manifest.rules):
        if rule.profile not in manifest.profiles:
            raise ValueError(f"Rule '{rule.name}' references unknown profile '{rule.profile}'")

        matches = sorted(p.resolve() for p in manifest.root.glob(rule.script_glob) if p.is_file())
        for script_path in matches:
            prev = winners.get(script_path)
            cand_key = (rule.priority, rule_idx)
            if prev is None or cand_key >= (prev[0], prev[1]):
                winners[script_path] = (rule.priority, rule_idx, rule)

    targets: List[ResolvedTarget] = []
    for script_path in sorted(winners.keys()):
        priority, _, rule = winners[script_path]
        rel = script_path.relative_to(manifest.root).as_posix()
        asset_name = script_path.parent.name
        ue5_dest = rule.ue5_dest.format(
            asset_name=asset_name,
            asset_name_pascal=to_pascal_case(asset_name),
            category=rule.name,
            script_stem=script_path.stem,
        ).rstrip("/")
        deps = tuple(dict.fromkeys([*manifest.shared_deps, *rule.extra_deps]))
        targets.append(
            ResolvedTarget(
                target_id=f"{rule.name}:{asset_name}:{script_path.stem}",
                asset_name=asset_name,
                rule_name=rule.name,
                script_path=script_path,
                script_rel=rel,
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

    # Ensure every target destination is a valid UE5 /Game/... path
    for t in targets:
        if not t.ue5_dest.startswith("/Game/"):
            errors.append(f"Target '{t.target_id}' ue5_dest must start with '/Game/': {t.ue5_dest}")

    # Detect duplicate script->export collisions for identical UE5 destinations
    seen_dest_by_script: Dict[str, str] = {}
    for t in targets:
        if t.script_rel in seen_dest_by_script:
            errors.append(f"Duplicate resolved script: {t.script_rel}")
        seen_dest_by_script[t.script_rel] = t.ue5_dest

    return errors
