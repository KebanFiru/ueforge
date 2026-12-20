"""Headless Blender asset builder for dirty Python scripts and `.blend` files."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from ueforge.doctor import _find_blender
from ueforge.planner import BuildPlan, PlannedTarget, load_state, save_state


HELPER_SCRIPT = Path(__file__).resolve().parent / "_blend_export_helper.py"


@dataclass
class BuildAssetsResult:
    built: int = 0
    skipped: int = 0
    failed: List[str] | None = None


def build_blender_command(blender_bin: str, target: PlannedTarget) -> Optional[List[str]]:
    """Return the Blender CLI command for a target, or None if Blender is not needed (raw_fbx)."""
    if target.source_kind == "raw_fbx":
        return None
    if target.source_kind == "blend_file":
        cmd = [
            blender_bin,
            "--background",
            target.script_abs,
            "--python",
            str(HELPER_SCRIPT),
            "--",
            "--out",
            target.expected_export_abs,
        ]
        if target.profile.get("bake_anim", False):
            cmd.append("--bake-anim")
        return cmd
    return [blender_bin, "--background", "--python", target.script_abs]


def run_blender_build(
    plan: BuildPlan,
    dry_run: bool = False,
    blender_bin: Optional[str] = None,
) -> BuildAssetsResult:
    result = BuildAssetsResult(failed=[])
    dirty: List[PlannedTarget] = [t for t in plan.targets if t.status == "DIRTY"]
    result.skipped = len(plan.targets) - len(dirty)

    # Filter out raw_fbx targets (no Blender step required)
    blender_dirty = [t for t in dirty if t.source_kind != "raw_fbx"]
    result.skipped += len(dirty) - len(blender_dirty)

    if not blender_dirty:
        return result

    resolved_blender = blender_bin or _find_blender()
    if not dry_run and not resolved_blender:
        raise RuntimeError(
            "Blender executable not found. Install Blender, pass --blender, "
            "set UEFORGE_BLENDER, or run with --dry-run."
        )

    root = Path(plan.root)
    state = load_state(root)

    for target in blender_dirty:
        cmd = build_blender_command(resolved_blender or "blender", target)
        if cmd is None:
            continue

        if dry_run:
            print(f"[DRY-RUN] {' '.join(cmd)}")
            result.built += 1
            continue

        print(f"[ueforge] Building ({target.source_kind}) {target.target_id} ...")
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
