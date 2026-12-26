"""Headless Blender asset builder using injected protocols (DIP/OCP)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Optional

from ueforge.core.protocols import CommandExecutor, StateStore, ToolchainLocator
from ueforge.core.sources import SourceHandlerRegistry
from ueforge.domain.models import BuildAssetsResult, BuildPlan, PlannedTarget
from ueforge.infrastructure.blender_command import blender_argv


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
        cmd = self._sources.get_by_kind(target.source_kind).build_command(blender_bin, target)
        return [*blender_argv(cmd[0]), *cmd[1:]] if cmd and cmd[0] == blender_bin else cmd

    @staticmethod
    def _needs_build(target: PlannedTarget, built_hash: Optional[str]) -> bool:
        if target.reason == "forced" or not target.exports_found:
            return True
        if built_hash is None:  # Exports that came with the checkout count once they were imported
            return target.status == "DIRTY"
        # Not target.status: an import of the old export also marks the target up to date.
        return built_hash != target.input_hash

    def build(
        self,
        plan: BuildPlan,
        dry_run: bool = False,
        blender_bin: Optional[str] = None,
        quiet_jobs: int = 0,
    ) -> BuildAssetsResult:
        """`quiet_jobs`: run that many Blenders at once and show their output only when one fails."""
        result = BuildAssetsResult()
        root = Path(plan.root)
        state = self._state.load(root)
        commands: List[tuple[PlannedTarget, List[str]]] = []
        resolved_bin = blender_bin or self._toolchain.find_blender()
        for target in plan.targets:
            if not self._needs_build(target, state.get(target.target_id, {}).get("last_blender_input_hash")):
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

        def run(entry: tuple[PlannedTarget, List[str]]) -> int:
            if not quiet_jobs:
                print(f"[ueforge] Building ({entry[0].source_kind}) {entry[0].target_id} ...")
                return self._executor.run(entry[1], cwd=root)
            code, output = self._executor.run_captured(entry[1], cwd=root)
            if code != 0:
                print("\n".join(output.strip().splitlines()[-12:]))
            return code

        if quiet_jobs and not dry_run:
            pool = ThreadPoolExecutor(quiet_jobs)
            codes = pool.map(run, commands)
        else:
            codes = map(run, commands)  # Lazy: a dry run never gets here

        for target, cmd in commands:
            if dry_run:
                print(f"[DRY-RUN] {' '.join(cmd)}")
                result.built += 1
                continue

            rc = next(codes)
            if rc == 0 and not self._sources.get_by_kind(target.source_kind).discover_exports(target):
                print(f"[ueforge] No export appeared for {target.target_id}")
                rc = 1
            if rc != 0:
                result.failed.append(target.target_id)
                # The old export may still be there; an empty hash makes the next run try again.
                state[target.target_id] = {**state.get(target.target_id, {}), "last_blender_input_hash": ""}
                self._state.save(root, state)
                print(f"[ueforge] FAILED ({rc}): {target.target_id}")
            else:
                entry = dict(state.get(target.target_id, {}))
                entry["last_blender_input_hash"] = target.input_hash
                state[target.target_id] = entry
                self._state.save(root, state)  # An interrupted build keeps what it finished
                result.built += 1

        return result
