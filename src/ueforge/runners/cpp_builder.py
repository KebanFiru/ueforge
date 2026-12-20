"""UnrealBuildTool compilation service using injected protocols (DIP)."""

from __future__ import annotations

from typing import List, Optional

from ueforge.core.protocols import CommandExecutor, ToolchainLocator
from ueforge.domain.models import Manifest


class CppBuildService:
    def __init__(self, executor: CommandExecutor, toolchain: ToolchainLocator) -> None:
        self._executor = executor
        self._toolchain = toolchain

    def build_command(
        self,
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

    def build(
        self,
        manifest: Manifest,
        target_override: Optional[str] = None,
        platform_override: Optional[str] = None,
        config_override: Optional[str] = None,
        dry_run: bool = False,
        build_tool_override: Optional[str] = None,
    ) -> int:
        tool = build_tool_override or self._toolchain.find_unreal_build_tool()
        if not dry_run and not tool:
            raise RuntimeError(
                "UnrealBuildTool (Build.bat/Build.sh) not found. Install UE5, "
                "set UE_ROOT / UEFORGE_BUILD_TOOL, or run with --dry-run."
            )

        cmd = self.build_command(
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
        return self._executor.run(cmd, cwd=manifest.root)
