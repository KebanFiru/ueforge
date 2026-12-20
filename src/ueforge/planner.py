"""Incremental SHA-256 planner and state cache (.ueforge/state.json & plan.json)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from ueforge.manifest import Manifest, ResolvedTarget


CACHE_DIR_NAME = ".ueforge"
STATE_FILE_NAME = "state.json"
PLAN_FILE_NAME = "plan.json"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_json(obj: Any) -> str:
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def get_cache_dir(root: Path) -> Path:
    return root / CACHE_DIR_NAME


def load_state(root: Path) -> Dict[str, Dict[str, Any]]:
    state_path = get_cache_dir(root) / STATE_FILE_NAME
    if not state_path.exists():
        return {}
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data.get("targets", {})
    return {}


def save_state(root: Path, targets_state: Dict[str, Dict[str, Any]]) -> Path:
    cache_dir = get_cache_dir(root)
    cache_dir.mkdir(parents=True, exist_ok=True)
    state_path = cache_dir / STATE_FILE_NAME
    payload = {"schema_version": 2, "targets": targets_state}
    state_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return state_path


def compute_target_input_hash(manifest: Manifest, target: ResolvedTarget) -> str:
    dep_hashes: Dict[str, str] = {}
    for dep_rel in target.deps:
        dep_path = manifest.root / dep_rel
        dep_hashes[dep_rel] = _sha256_file(dep_path) if dep_path.exists() else "MISSING"

    return _sha256_json(
        {
            "source_kind": target.source_kind,
            "source": _sha256_file(target.source_path),
            "deps": dep_hashes,
            "profile_name": target.profile_name,
            "profile": target.profile,
            "ue5_dest": target.ue5_dest,
            "export_glob": target.export_glob,
        }
    )


def discover_exports(target: ResolvedTarget) -> List[Path]:
    if target.source_kind == "raw_fbx":
        return [target.source_path] if target.source_path.is_file() else []
    if target.source_kind == "blend_file":
        return [target.expected_export_path] if target.expected_export_path.is_file() else []
    asset_dir = target.source_path.parent
    return sorted(p.resolve() for p in asset_dir.glob(target.export_glob) if p.is_file())


def compute_exports_hash(exports: List[Path]) -> str:
    if not exports:
        return "NO_EXPORTS"
    return _sha256_json({p.name: _sha256_file(p) for p in exports})


@dataclass
class PlannedTarget:
    target_id: str
    asset_name: str
    rule_name: str
    source_kind: str
    script_rel: str
    script_abs: str
    expected_export_abs: str
    ue5_dest: str
    profile_name: str
    profile: Dict[str, Any]
    input_hash: str
    exports_found: List[str] = field(default_factory=list)
    exports_hash: str = "NO_EXPORTS"
    status: str = "DIRTY"  # DIRTY | UP_TO_DATE
    reason: str = "never_built"


@dataclass
class BuildPlan:
    project_name: str
    root: str
    uproject: str
    total_targets: int
    dirty_targets: int
    up_to_date_targets: int
    targets: List[PlannedTarget]


def build_plan(
    manifest: Manifest,
    targets: List[ResolvedTarget],
    force: bool = False,
    name_filter: str = "",
) -> BuildPlan:
    prev_state = load_state(manifest.root)
    planned: List[PlannedTarget] = []
    dirty_count = 0

    for t in targets:
        if name_filter and name_filter.lower() not in t.target_id.lower() and name_filter.lower() not in t.asset_name.lower():
            continue

        input_hash = compute_target_input_hash(manifest, t)
        exports = discover_exports(t)
        exports_hash = compute_exports_hash(exports)
        prev = prev_state.get(t.target_id)

        if force:
            status, reason = "DIRTY", "forced"
        elif prev is None:
            status, reason = "DIRTY", "never_built"
        elif prev.get("input_hash") != input_hash:
            status, reason = "DIRTY", "inputs_changed"
        elif prev.get("exports_hash") != exports_hash:
            status, reason = "DIRTY", "exports_changed"
        else:
            status, reason = "UP_TO_DATE", "unchanged"

        if status == "DIRTY":
            dirty_count += 1

        planned.append(
            PlannedTarget(
                target_id=t.target_id,
                asset_name=t.asset_name,
                rule_name=t.rule_name,
                source_kind=t.source_kind,
                script_rel=t.source_rel,
                script_abs=str(t.source_path),
                expected_export_abs=str(t.expected_export_path),
                ue5_dest=t.ue5_dest,
                profile_name=t.profile_name,
                profile=t.profile,
                input_hash=input_hash,
                exports_found=[p.relative_to(manifest.root).as_posix() for p in exports],
                exports_hash=exports_hash,
                status=status,
                reason=reason,
            )
        )

    return BuildPlan(
        project_name=manifest.project_name,
        root=str(manifest.root),
        uproject=manifest.uproject,
        total_targets=len(planned),
        dirty_targets=dirty_count,
        up_to_date_targets=len(planned) - dirty_count,
        targets=planned,
    )


def save_plan(root: Path, plan: BuildPlan) -> Path:
    cache_dir = get_cache_dir(root)
    cache_dir.mkdir(parents=True, exist_ok=True)
    plan_path = cache_dir / PLAN_FILE_NAME
    plan_path.write_text(json.dumps(asdict(plan), indent=2) + "\n", encoding="utf-8")
    return plan_path


def mark_target_synced(
    state: Dict[str, Dict[str, Any]],
    planned_target: PlannedTarget,
    stage: str,
) -> None:
    entry = dict(state.get(planned_target.target_id, {}))
    entry["input_hash"] = planned_target.input_hash
    entry["exports_hash"] = planned_target.exports_hash
    entry[f"last_{stage}_ok"] = True
    state[planned_target.target_id] = entry
