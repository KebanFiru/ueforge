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

        has_scaffolding = bool(
            manifest.blueprints
            or manifest.enhanced_input
            or manifest.materials
            or manifest.anim_montages
            or manifest.anim_blueprints
            or manifest.sound_attenuations
            or manifest.data_assets
        )
        if not targets and not has_scaffolding:
            errors.append("No asset targets or UE5 scaffolding entries matched manifest.")

        for t in targets:
            if not t.ue5_dest.startswith("/Game/"):
                errors.append(f"Target '{t.target_id}' ue5_dest must start with '/Game/': {t.ue5_dest}")
            is_anim_only = (not bool(t.profile.get("import_mesh", True))) and bool(
                t.profile.get("import_animations", False)
            )
            if is_anim_only:
                skel = str(t.profile.get("skeleton_path", ""))
                if not skel.startswith("/Game/"):
                    errors.append(
                        f"Animation target '{t.target_id}' profile '{t.profile_name}' requires "
                        f"skeleton_path starting with '/Game/' (got: {skel!r})"
                    )

        for preview in manifest.previews:
            if not (manifest.root / preview.script).is_file():
                errors.append(f"Preview '{preview.name}' script does not exist: {preview.script}")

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

        for am in manifest.anim_montages:
            if not am.dest.startswith("/Game/"):
                errors.append(f"AnimMontage '{am.name}' dest must start with '/Game/': {am.dest}")
            if not am.skeleton.startswith("/Game/"):
                errors.append(f"AnimMontage '{am.name}' skeleton must start with '/Game/': {am.skeleton}")
            if not am.sequence.startswith("/Game/"):
                errors.append(f"AnimMontage '{am.name}' sequence must start with '/Game/': {am.sequence}")

        for abp in manifest.anim_blueprints:
            if not abp.dest.startswith("/Game/"):
                errors.append(f"AnimBlueprint '{abp.name}' dest must start with '/Game/': {abp.dest}")
            if not abp.skeleton.startswith("/Game/"):
                errors.append(f"AnimBlueprint '{abp.name}' skeleton must start with '/Game/': {abp.skeleton}")
            if not abp.parent_class.strip():
                errors.append(f"AnimBlueprint '{abp.name}' requires non-empty 'parent_class'.")

        for sa in manifest.sound_attenuations:
            if not sa.dest.startswith("/Game/"):
                errors.append(f"SoundAttenuation '{sa.name}' dest must start with '/Game/': {sa.dest}")
            if sa.inner_radius < 0.0:
                errors.append(f"SoundAttenuation '{sa.name}' inner_radius must be >= 0: {sa.inner_radius}")
            if sa.falloff_distance <= 0.0:
                errors.append(f"SoundAttenuation '{sa.name}' falloff_distance must be > 0: {sa.falloff_distance}")

        for da in manifest.data_assets:
            if not da.dest.startswith("/Game/"):
                errors.append(f"DataAsset '{da.name}' dest must start with '/Game/': {da.dest}")
            if not da.asset_class.strip():
                errors.append(f"DataAsset '{da.name}' requires non-empty 'asset_class'.")

        return errors
