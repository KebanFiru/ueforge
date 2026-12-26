"""Headless Blender asset builder using injected protocols (DIP/OCP)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from ueforge.core.protocols import CommandExecutor, StateStore, ToolchainLocator
from ueforge.core.sources import SourceHandlerRegistry
from ueforge.domain.models import BuildAssetsResult, BuildPlan, PlannedTarget


class BlenderAssetBuilder:
    def __init__(
        self,
        executor: CommandExecutor,
        toolchain: ToolchainLocator,
        state_store: StateStore,
        source_registry: SourceHandlerRegistry,
    ) -> None:
        self._executor = executor
        self._toolchain = toolchain
        self._state = state_store
        self._sources = source_registry

    def build_command(self, blender_bin: str, target: PlannedTarget) -> Optional[List[str]]:
        handler = self._sources.get_by_kind(target.source_kind)
        return handler.build_command(blender_bin, target)

    def build(
        self,
        plan: BuildPlan,
        dry_run: bool = False,
        blender_bin: Optional[str] = None,
    ) -> BuildAssetsResult:
        result = BuildAssetsResult()
        dirty = [t for t in plan.targets if t.status == "DIRTY"]
        result.skipped = len(plan.targets) - len(dirty)

        root = Path(plan.root)
        state = self._state.load(root)
        commands: List[tuple[PlannedTarget, List[str]]] = []
        resolved_bin = blender_bin or self._toolchain.find_blender()
        for target in dirty:
            prev_blender_hash = state.get(target.target_id, {}).get("last_blender_input_hash")
            if target.reason != "forced" and prev_blender_hash == target.input_hash and bool(target.exports_found):
                result.skipped += 1
                continue
            cmd = self.build_command(resolved_bin or "blender", target)
            if cmd is None:
                result.skipped += 1
            else:
                commands.append((target, cmd))

        if not commands:
            return result

        if not dry_run and not resolved_bin:
            raise RuntimeError(
                "Blender executable not found. Install Blender, pass --blender, "
                "set UEFORGE_BLENDER, or run with --dry-run."
            )

        for target, cmd in commands:
            if dry_run:
                print(f"[DRY-RUN] {' '.join(cmd)}")
                result.built += 1
                continue

            print(f"[ueforge] Building ({target.source_kind}) {target.target_id} ...")
            rc = self._executor.run(cmd, cwd=root)
            if rc == 0 and not self._sources.get_by_kind(target.source_kind).discover_exports(target):
                print(f"[ueforge] No export appeared for {target.target_id}")
                rc = 1
            if rc != 0:
                result.failed.append(target.target_id)
                print(f"[ueforge] FAILED ({rc}): {target.target_id}")
            else:
                entry = dict(state.get(target.target_id, {}))
                entry["last_blender_input_hash"] = target.input_hash
                state[target.target_id] = entry
                self._state.save(root, state)  # An interrupted build keeps what it finished
                result.built += 1

        return result
