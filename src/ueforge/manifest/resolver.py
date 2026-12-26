"""Dynamic glob target resolver delegating source semantics to SourceHandlerRegistry (SRP/OCP)."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from ueforge.core.sources import SourceHandlerRegistry, create_default_source_registry
from ueforge.domain.models import AssetRule, Manifest, ResolvedTarget
from ueforge.domain.profiles import to_pascal_case
from ueforge.planning.state_store import CACHE_DIR_NAME


class TargetResolver:
    def __init__(self, source_registry: Optional[SourceHandlerRegistry] = None) -> None:
        self._sources = source_registry or create_default_source_registry()

    def resolve(self, manifest: Manifest) -> List[ResolvedTarget]:
        root = manifest.root.resolve()
        winners: Dict[Path, tuple[int, int, AssetRule]] = {}

        for rule_idx, rule in enumerate(manifest.rules):
            if rule.profile not in manifest.profiles:
                raise ValueError(f"Rule '{rule.name}' references unknown profile '{rule.profile}'")

            # Validate handler exists early
            self._sources.get_by_kind(rule.source_kind)

            # Relative to the root: the copy `ueforge preview` works in is itself a project inside a .ueforge folder.
            matches = sorted(p.resolve() for p in root.glob(rule.source_glob)
                             if p.is_file() and CACHE_DIR_NAME not in p.relative_to(root).parts)
            for source_path in matches:
                prev = winners.get(source_path)
                cand_key = (rule.priority, rule_idx)
                if prev is None or cand_key >= (prev[0], prev[1]):
                    winners[source_path] = (rule.priority, rule_idx, rule)

        targets: List[ResolvedTarget] = []
        for source_path in sorted(winners.keys()):
            priority, _, rule = winners[source_path]
            handler = self._sources.get_by_kind(rule.source_kind)
            rel = source_path.relative_to(root).as_posix()
            asset_name = handler.derive_asset_name(source_path)
            ue5_dest = rule.ue5_dest.format(
                asset_name=asset_name,
                asset_name_pascal=to_pascal_case(asset_name),
                category=rule.name,
                source_stem=source_path.stem,
                script_stem=source_path.stem,
            ).rstrip("/")

            expected_export = handler.expected_export_path(source_path, asset_name)
            if handler.uses_shared_deps:
                deps = tuple(dict.fromkeys([*manifest.shared_deps, *rule.extra_deps]))
            else:
                deps = tuple(dict.fromkeys(rule.extra_deps))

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
