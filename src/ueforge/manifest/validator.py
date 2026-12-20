"""Manifest validator (SRP)."""

from __future__ import annotations

from typing import List, Optional

from ueforge.domain.models import Manifest
from ueforge.manifest.resolver import TargetResolver


class ManifestValidator:
    def __init__(self, resolver: Optional[TargetResolver] = None) -> None:
        self._resolver = resolver or TargetResolver()

    def validate(self, manifest: Manifest) -> List[str]:
        errors: List[str] = []

        if manifest.uproject and not (manifest.root / manifest.uproject).exists():
            errors.append(f"Configured uproject does not exist: {manifest.uproject}")

        for dep in manifest.shared_deps:
            if not (manifest.root / dep).exists():
                errors.append(f"Shared dependency does not exist: {dep}")

        try:
            targets = self._resolver.resolve(manifest)
        except ValueError as exc:
            errors.append(str(exc))
            return errors

        has_scaffolding = bool(manifest.blueprints or manifest.enhanced_input or manifest.materials)
        if not targets and not has_scaffolding:
            errors.append("No asset targets or UE5 scaffolding entries matched manifest.")

        for t in targets:
            if not t.ue5_dest.startswith("/Game/"):
                errors.append(f"Target '{t.target_id}' ue5_dest must start with '/Game/': {t.ue5_dest}")

        for bp in manifest.blueprints:
            if not bp.dest.startswith("/Game/"):
                errors.append(f"Blueprint '{bp.name}' dest must start with '/Game/': {bp.dest}")

        for ei in manifest.enhanced_input:
            if not ei.dest.startswith("/Game/"):
                errors.append(f"EnhancedInput '{ei.context_name}' dest must start with '/Game/': {ei.dest}")

        for mat in manifest.materials:
            if not mat.dest.startswith("/Game/"):
                errors.append(f"Material '{mat.name}' dest must start with '/Game/': {mat.dest}")
            if mat.kind == "material_instance" and not mat.parent:
                errors.append(f"MaterialInstance '{mat.name}' requires 'parent'.")
            if mat.hlsl_file and not (manifest.root / mat.hlsl_file).exists():
                errors.append(f"Material '{mat.name}' hlsl_file does not exist: {mat.hlsl_file}")
            if mat.kind == "custom_hlsl" and not mat.hlsl_code and not mat.hlsl_file:
                errors.append(f"Custom HLSL material '{mat.name}' requires 'hlsl_code' or 'hlsl_file'.")

        return errors
