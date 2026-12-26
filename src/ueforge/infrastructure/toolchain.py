"""Single source of truth for locating Blender, UnrealEditor-Cmd, UBT, CMake, CTest."""

from __future__ import annotations

import os
import platform
import re
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from ueforge.domain.models import ToolStatus


def _version_key(path: Path) -> tuple:
    """Sort `UE_5.10` above `UE_5.8` and `Blender 4.10` above `Blender 4.9`."""
    return tuple(int(n) for n in re.findall(r"\d+", path.as_posix()))


def _from_env(name: str) -> Optional[str]:
    value = os.environ.get(name)
    if not value:
        return None
    if Path(value).exists():
        return value
    print(f"[ueforge] Warning: {name} points to a missing file and is ignored: {value}", file=sys.stderr)
    return None


class SystemToolchainLocator:
    def find_blender(self) -> Optional[str]:
        env_override = _from_env("UEFORGE_BLENDER")
        if env_override:
            return env_override

        found = shutil.which("blender") or shutil.which("blender.exe")
        if found:
            return found

        if platform.system() == "Windows":
            base = Path("C:/Program Files/Blender Foundation")
            if base.exists():
                for cand in sorted(base.glob("Blender */blender.exe"), key=_version_key, reverse=True):
                    return str(cand)
        return None

    def find_unreal_editor_cmd(self) -> Optional[str]:
        env_override = _from_env("UEFORGE_UNREAL_EDITOR_CMD")
        if env_override:
            return env_override

        for exe in ("UnrealEditor-Cmd", "UnrealEditor-Cmd.exe"):
            found = shutil.which(exe)
            if found:
                return found

        ue_root = os.environ.get("UE_ROOT")
        if ue_root:
            for rel in (
                "Engine/Binaries/Win64/UnrealEditor-Cmd.exe",
                "Engine/Binaries/Linux/UnrealEditor-Cmd",
                "Engine/Binaries/Mac/UnrealEditor-Cmd",
            ):
                cand = Path(ue_root) / rel
                if cand.exists():
                    return str(cand)

        if platform.system() == "Windows":
            epic_dir = Path("C:/Program Files/Epic Games")
            if epic_dir.exists():
                for child in sorted(epic_dir.glob("UE_5*"), key=_version_key, reverse=True):
                    cand = child / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
                    if cand.exists():
                        return str(cand)
        return None

    def find_unreal_build_tool(self) -> Optional[str]:
        env_override = _from_env("UEFORGE_BUILD_TOOL")
        if env_override:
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
                for child in sorted(epic_dir.glob("UE_5*"), key=_version_key, reverse=True):
                    cand = child / "Engine/Build/BatchFiles/Build.bat"
                    if cand.exists():
                        return str(cand)

        return shutil.which("Build.bat") or shutil.which("Build.sh")

    def inspect_all(self) -> List[ToolStatus]:
        blender = self.find_blender()
        unreal_cmd = self.find_unreal_editor_cmd()
        ubt = self.find_unreal_build_tool()
        cmake = shutil.which("cmake")
        ctest = shutil.which("ctest")
        git = shutil.which("git")

        return [
            ToolStatus(
                name="python",
                found=True,
                path=sys.executable,
            ),
            ToolStatus(
                name="git",
                found=git is not None,
                path=git,
                hint="Install Git to sync split Linux/Windows workspaces.",
            ),
            ToolStatus(
                name="blender",
                found=blender is not None,
                path=blender,
                hint="Install Blender, or set UEFORGE_BLENDER to it or to a Python that has the bpy module.",
            ),
            ToolStatus(
                name="UnrealEditor-Cmd",
                found=unreal_cmd is not None,
                path=unreal_cmd,
                hint="Install UE5 or set UE_ROOT / UEFORGE_UNREAL_EDITOR_CMD to enable headless `sync-ue5` / `scaffold-ue5`.",
            ),
            ToolStatus(
                name="UnrealBuildTool",
                found=ubt is not None,
                path=ubt,
                hint="Install UE5 or set UE_ROOT / UEFORGE_BUILD_TOOL to enable `ueforge build-cpp`.",
            ),
            ToolStatus(
                name="cmake",
                found=cmake is not None,
                path=cmake,
                hint="Optional: required for C++ core unit test hooks.",
            ),
            ToolStatus(
                name="ctest",
                found=ctest is not None,
                path=ctest,
                hint="Optional: required for C++ core unit test hooks.",
            ),
        ]
