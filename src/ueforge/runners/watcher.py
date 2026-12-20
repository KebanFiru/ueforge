"""Pure-stdlib file watcher service for incremental Blender/UE5 rebuilds (SRP/DIP)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from ueforge.domain.models import WatchCycleResult
from ueforge.manifest.loader import ManifestLoader
from ueforge.manifest.resolver import TargetResolver
from ueforge.planning.planner import IncrementalPlanner, save_plan
from ueforge.runners.blender_builder import BlenderAssetBuilder
from ueforge.runners.ue5_importer import UE5ImportService


FileSnapshot = Dict[str, tuple[int, int]]


def _stat_file(path: Path) -> Optional[tuple[int, int]]:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


class WatchService:
    """Polls manifest, matched sources, and dependencies with debounce and triggers rebuilds."""

    def __init__(
        self,
        loader: ManifestLoader,
        resolver: TargetResolver,
        planner: IncrementalPlanner,
        blender_builder: BlenderAssetBuilder,
        ue5_importer: UE5ImportService,
        sleep_fn: Callable[[float], None] = time.sleep,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._loader = loader
        self._resolver = resolver
        self._planner = planner
        self._blender_builder = blender_builder
        self._ue5_importer = ue5_importer
        self._sleep = sleep_fn
        self._monotonic = monotonic_fn

    def snapshot(self, manifest_path: Path, name_filter: str = "") -> FileSnapshot:
        resolved_manifest = manifest_path.resolve()
        snap: FileSnapshot = {}
        manifest_stat = _stat_file(resolved_manifest)
        if manifest_stat is not None:
            snap[str(resolved_manifest)] = manifest_stat

        try:
            manifest = self._loader.load(resolved_manifest)
            targets = self._resolver.resolve(manifest)
        except (ValueError, FileNotFoundError, OSError):
            return snap

        needle = name_filter.lower()
        root = manifest.root.resolve()
        for t in targets:
            if needle and needle not in t.target_id.lower() and needle not in t.asset_name.lower():
                continue
            src_stat = _stat_file(t.source_path)
            if src_stat is not None:
                snap[str(t.source_path)] = src_stat
            for dep_rel in t.deps:
                dep_path = (root / dep_rel).resolve()
                dep_stat = _stat_file(dep_path)
                if dep_stat is not None:
                    snap[str(dep_path)] = dep_stat
        return snap

    @staticmethod
    def diff_snapshots(prev: FileSnapshot, curr: FileSnapshot) -> List[str]:
        all_keys = sorted(set(prev.keys()) | set(curr.keys()))
        return [k for k in all_keys if prev.get(k) != curr.get(k)]

    def run_cycle(
        self,
        manifest_path: Path,
        changed_files: List[str],
        *,
        name_filter: str = "",
        dry_run: bool = False,
        blender_bin: Optional[str] = None,
        sync_ue5: bool = False,
        emit_only: bool = False,
        unreal_cmd: Optional[str] = None,
    ) -> WatchCycleResult:
        try:
            manifest = self._loader.load(manifest_path.resolve())
            targets = self._resolver.resolve(manifest)
            plan = self._planner.create_plan(manifest, targets, name_filter=name_filter)
            save_plan(Path(plan.root), plan)
        except (ValueError, FileNotFoundError, OSError) as exc:
            print(f"[ueforge] Watch error: {exc}")
            return WatchCycleResult(changed_files=list(changed_files), error=str(exc))

        try:
            build_res = self._blender_builder.build(plan, dry_run=dry_run, blender_bin=blender_bin)
        except RuntimeError as exc:
            print(f"[ueforge] Watch build error: {exc}")
            return WatchCycleResult(changed_files=list(changed_files), error=str(exc))

        synced = False
        if (sync_ue5 or emit_only) and not build_res.failed:
            try:
                updated_plan = self._planner.create_plan(manifest, targets, name_filter=name_filter)
                save_plan(Path(updated_plan.root), updated_plan)
                self._ue5_importer.sync(
                    updated_plan,
                    emit_only=emit_only,
                    unreal_cmd=unreal_cmd,
                    include_missing=emit_only,
                )
                synced = True
            except RuntimeError as exc:
                print(f"[ueforge] Watch sync error: {exc}")
                return WatchCycleResult(
                    changed_files=list(changed_files),
                    built=build_res.built,
                    skipped=build_res.skipped,
                    failed=list(build_res.failed),
                    synced=False,
                    error=str(exc),
                )

        print(
            f"[ueforge] Watch cycle complete - changed: {len(changed_files)}, "
            f"built: {build_res.built}, skipped: {build_res.skipped}, "
            f"failed: {len(build_res.failed)}, synced: {synced}"
        )
        return WatchCycleResult(
            changed_files=list(changed_files),
            built=build_res.built,
            skipped=build_res.skipped,
            failed=list(build_res.failed),
            synced=synced,
        )

    def watch(
        self,
        manifest_path: Path,
        *,
        poll_interval: float = 0.5,
        debounce_sec: float = 0.3,
        name_filter: str = "",
        dry_run: bool = False,
        blender_bin: Optional[str] = None,
        sync_ue5: bool = False,
        emit_only: bool = False,
        unreal_cmd: Optional[str] = None,
        run_initial: bool = False,
        max_cycles: Optional[int] = None,
        max_polls: Optional[int] = None,
    ) -> List[WatchCycleResult]:
        resolved_manifest = manifest_path.resolve()
        stable_snap = self.snapshot(resolved_manifest, name_filter=name_filter)
        last_seen_snap = dict(stable_snap)
        pending = False
        last_change_at = 0.0
        polls = 0
        results: List[WatchCycleResult] = []

        print(
            f"[ueforge] Watching {resolved_manifest} "
            f"(poll={poll_interval}s, debounce={debounce_sec}s). Press Ctrl+C to stop."
        )

        if run_initial:
            results.append(
                self.run_cycle(
                    resolved_manifest,
                    ["<initial>"],
                    name_filter=name_filter,
                    dry_run=dry_run,
                    blender_bin=blender_bin,
                    sync_ue5=sync_ue5,
                    emit_only=emit_only,
                    unreal_cmd=unreal_cmd,
                )
            )

        try:
            while True:
                if max_cycles is not None and len(results) >= max_cycles:
                    break
                if max_polls is not None and polls >= max_polls:
                    break

                self._sleep(poll_interval)
                polls += 1
                curr_snap = self.snapshot(resolved_manifest, name_filter=name_filter)

                if curr_snap != last_seen_snap:
                    last_change_at = self._monotonic()
                    last_seen_snap = curr_snap
                    pending = True

                if pending and (self._monotonic() - last_change_at >= debounce_sec):
                    changed = self.diff_snapshots(stable_snap, last_seen_snap)
                    stable_snap = dict(last_seen_snap)
                    pending = False
                    if changed:
                        results.append(
                            self.run_cycle(
                                resolved_manifest,
                                changed,
                                name_filter=name_filter,
                                dry_run=dry_run,
                                blender_bin=blender_bin,
                                sync_ue5=sync_ue5,
                                emit_only=emit_only,
                                unreal_cmd=unreal_cmd,
                            )
                        )
        except KeyboardInterrupt:
            print("[ueforge] Watch stopped.")

        return results
