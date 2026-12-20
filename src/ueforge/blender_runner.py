"""Headless Blender asset builder for dirty targets."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from ueforge.doctor import _find_blender
from ueforge.planner import BuildPlan, PlannedTarget, load_state, save_state


@dataclass
class BuildAssetsResult:
    built: int = 0
    skipped: int = 0
    failed: List[str] | None = None


def run_blender_build(
    plan: BuildPlan,
    dry_run: bool = False,
    blender_bin: Optional[str] = None,
) -> BuildAssetsResult:
    result = BuildAssetsResult(failed=[])
    dirty: List[PlannedTarget] = [t for t in plan.targets if t.status == "DIRTY"]
    result.skipped = len(plan.targets) - len(dirty)

    if not dirty:
        return result

    resolved_blender = blender_bin or _find_blender()
    if not dry_run and not resolved_blender:
        raise RuntimeError(
            "Blender executable not found. Install Blender, pass --blender, "
            "set UEFORGE_BLENDER, or run with --dry-run."
        )

    root = Path(plan.root)
    state = load_state(root)

    for target in dirty:
        cmd = [resolved_blender or "blender", "--background", "--python", target.script_abs]
        if dry_run:
            print(f"[DRY-RUN] {' '.join(cmd)}")
            result.built += 1
            continue

        print(f"[ueforge] Building {target.target_id} ...")
        proc = subprocess.run(cmd, cwd=str(root), check=False)
        if proc.returncode != 0:
            result.failed.append(target.target_id)
            print(f"[ueforge] FAILED ({proc.returncode}): {target.target_id}")
        else:
            entry = dict(state.get(target.target_id, {}))
            entry["last_blender_input_hash"] = target.input_hash
            state[target.target_id] = entry
            result.built += 1

    if not dry_run:
        save_state(root, state)

    return result
