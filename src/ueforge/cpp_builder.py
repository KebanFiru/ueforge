"""UnrealBuildTool wrapper (`ueforge build-cpp`)."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

from ueforge.manifest import Manifest


def find_unreal_build_tool() -> Optional[str]:
    env_override = os.environ.get("UEFORGE_BUILD_TOOL")
    if env_override and Path(env_override).exists():
        return env_override

    ue_root = os.environ.get("UE_ROOT")
    if ue_root:
        for rel in (
            "Engine/Build/BatchFiles/Build.bat",
            "Engine/Build/BatchFiles/Linux/Build.sh",
            "Engine/Build/BatchFiles/Mac/Build.sh",
        ):
            cand = Path(ue_root) / rel
            if cand.exists():
                return str(cand)

    if platform.system() == "Windows":
        epic_dir = Path("C:/Program Files/Epic Games")
        if epic_dir.exists():
            for child in sorted(epic_dir.glob("UE_5*"), reverse=True):
                cand = child / "Engine/Build/BatchFiles/Build.bat"
                if cand.exists():
                    return str(cand)

    return shutil.which("Build.bat") or shutil.which("Build.sh")


def build_cpp_command(
    manifest: Manifest,
    build_tool: str,
    target_override: Optional[str] = None,
    platform_override: Optional[str] = None,
    config_override: Optional[str] = None,
) -> List[str]:
    cfg = manifest.cpp_build
    target = target_override or (cfg.target if cfg and cfg.target else f"{manifest.project_name}Editor")
    plat = platform_override or (cfg.platform if cfg else "Win64")
    conf = config_override or (cfg.configuration if cfg else "Development")

    uproject_abs = (manifest.root / manifest.uproject).resolve() if manifest.uproject else None
    cmd = [build_tool, target, plat, conf]
    if uproject_abs is not None:
        cmd.append(f"-Project={uproject_abs}")
    cmd.extend(["-WaitMutex", "-FromMsBuild"])
    return cmd


def run_cpp_build(
    manifest: Manifest,
    target_override: Optional[str] = None,
    platform_override: Optional[str] = None,
    config_override: Optional[str] = None,
    dry_run: bool = False,
    build_tool_override: Optional[str] = None,
) -> int:
    tool = build_tool_override or find_unreal_build_tool()
    if not dry_run and not tool:
        raise RuntimeError(
            "UnrealBuildTool (Build.bat/Build.sh) not found. Install UE5, "
            "set UE_ROOT / UEFORGE_BUILD_TOOL, or run with --dry-run."
        )

    cmd = build_cpp_command(
        manifest,
        tool or "Build.bat",
        target_override=target_override,
        platform_override=platform_override,
        config_override=config_override,
    )
    if dry_run:
        print(f"[DRY-RUN] {' '.join(cmd)}")
        return 0

    print(f"[ueforge] Building C++ target: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(manifest.root), check=False)
    return proc.returncode
