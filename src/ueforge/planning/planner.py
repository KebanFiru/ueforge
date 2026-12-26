"""Incremental build planner depending only on StateStore and SourceHandlerRegistry (DIP)."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote

from ueforge.core.protocols import StateStore
from ueforge.core.sources import SourceHandlerRegistry, create_default_source_registry
from ueforge.domain.models import BuildPlan, Manifest, PlannedTarget, ResolvedTarget
from ueforge.planning.hasher import sha256_file, sha256_json
from ueforge.planning.state_store import PLAN_FILE_NAME, JsonFileStateStore, get_cache_dir


def save_plan(root: Path, plan: BuildPlan) -> Path:
    cache_dir = get_cache_dir(root)
    cache_dir.mkdir(parents=True, exist_ok=True)
    plan_path = cache_dir / PLAN_FILE_NAME
    plan_path.write_text(json.dumps(asdict(plan), indent=2) + "\n", encoding="utf-8")
    return plan_path


def _export_hash(path: Path) -> str:
    """Hash an export. A `.gltf` also covers the buffers and images it points to."""
    own = sha256_file(path)
    if path.suffix.lower() != ".gltf":
        return own
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return own
    if not isinstance(document, dict):
        return own
    uris = [str(entry.get("uri", "")) for key in ("buffers", "images") for entry in document.get(key, [])]
    files = {uri: path.parent / unquote(uri) for uri in uris if uri and not uri.startswith("data:")}
    linked = {uri: sha256_file(file) if file.is_file() else "MISSING" for uri, file in files.items()}
    return sha256_json({"gltf": own, "linked": linked}) if linked else own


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


class IncrementalPlanner:
    def __init__(
        self,
        state_store: Optional[StateStore] = None,
        source_registry: Optional[SourceHandlerRegistry] = None,
    ) -> None:
        self._state = state_store or JsonFileStateStore()
        self._sources = source_registry or create_default_source_registry()

    def compute_input_hash(self, manifest: Manifest, target: ResolvedTarget) -> str:
        dep_hashes: Dict[str, str] = {}
        for dep_rel in target.deps:
            dep_path = manifest.root / dep_rel
            dep_hashes[dep_rel] = sha256_file(dep_path) if dep_path.exists() else "MISSING"

        return sha256_json(
            {
                "source_kind": target.source_kind,
                "source": sha256_file(target.source_path),
                "deps": dep_hashes,
                "profile_name": target.profile_name,
                "profile": target.profile,
                "ue5_dest": target.ue5_dest,
                "export_glob": target.export_glob,
            }
        )

    def _compute_exports_hash(self, exports: List[Path]) -> str:
        if not exports:
            return "NO_EXPORTS"
        return sha256_json({p.name: _export_hash(p) for p in exports})

    def create_plan(
        self,
        manifest: Manifest,
        targets: List[ResolvedTarget],
        force: bool = False,
        name_filter: str = "",
    ) -> BuildPlan:
        root = manifest.root.resolve()
        prev_state = self._state.load(root)
        planned: List[PlannedTarget] = []
        dirty_count = 0

        for t in targets:
            if name_filter and name_filter.lower() not in t.target_id.lower() and name_filter.lower() not in t.asset_name.lower():
                continue

            handler = self._sources.get_by_kind(t.source_kind)
            input_hash = self.compute_input_hash(manifest, t)
            exports = handler.discover_exports(t)
            exports_hash = self._compute_exports_hash(exports)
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
                    source_rel=t.source_rel,
                    source_abs=str(t.source_path),
                    expected_export_abs=str(t.expected_export_path),
                    ue5_dest=t.ue5_dest,
                    profile_name=t.profile_name,
                    profile=t.profile,
                    input_hash=input_hash,
                    exports_found=[p.relative_to(root).as_posix() for p in exports],
                    exports_hash=exports_hash,
                    status=status,
                    reason=reason,
                    export_glob=t.export_glob,
                )
            )

        return BuildPlan(
            project_name=manifest.project_name,
            root=str(root),
            uproject=manifest.uproject,
            total_targets=len(planned),
            dirty_targets=dirty_count,
            up_to_date_targets=len(planned) - dirty_count,
            targets=planned,
        )
