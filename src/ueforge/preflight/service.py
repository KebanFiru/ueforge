"""Runs the selected checks over one manifest."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Sequence

from ueforge.core.protocols import CommandExecutor, ToolchainLocator
from ueforge.domain.models import BuildPlan, Manifest
from ueforge.preflight.cpp_decls import read_decls
from ueforge.preflight.models import check_models
from ueforge.preflight.references import check_references, code_socket_names
from ueforge.preflight.report import ERROR, INFO, WARNING, Finding
from ueforge.preflight.scaffold import check_scaffold

CHECK_NAMES = ("references", "scaffold", "models", "walk")
_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}


def source_dirs(manifest: Manifest) -> List[Path]:
    """[preflight].source_dirs, else the `Source` folder next to the .uproject."""
    configured = manifest.preflight.get("source_dirs")
    if configured:
        return [manifest.root / str(d) for d in configured]
    if manifest.uproject:
        default = (manifest.root / manifest.uproject).parent / "Source"
        if default.is_dir():
            return [default]
    return []


class PreflightService:
    def __init__(self, executor: CommandExecutor, toolchain: ToolchainLocator) -> None:
        self._executor = executor
        self._toolchain = toolchain

    def run(
        self, manifest: Manifest, plan: BuildPlan, checks: Sequence[str] = CHECK_NAMES, blender_bin: Optional[str] = None,
        blender_required: bool = False,
    ) -> List[Finding]:
        config = manifest.preflight
        dirs = source_dirs(manifest)
        decls = read_decls(dirs)
        findings: List[Finding] = []
        files = [p for d in dirs for p in sorted(d.rglob("*")) if p.suffix in (".h", ".cpp") and p.is_file()]
        for pattern in config.get("script_globs", []):
            files.extend(sorted(p for p in manifest.root.glob(str(pattern)) if p.is_file()))

        if "references" in checks:
            findings.extend(check_references(manifest, plan, files, config, decls))
        if "scaffold" in checks:
            findings.extend(check_scaffold(manifest, decls))
        if "models" in checks or "walk" in checks:
            findings.extend(check_models(
                manifest, plan, config, self._executor, blender_bin or self._toolchain.find_blender(),
                run_models="models" in checks, run_walk="walk" in checks,
                socket_names=code_socket_names(files, manifest.root),
                blender_required=blender_required,
            ))
        return sorted(findings, key=lambda f: (_ORDER[f.severity], f.check, f.subject))
