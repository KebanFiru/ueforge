"""Manifest loading, dynamic target resolution, and validation (SRP)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from ueforge.core.sources import SourceHandlerRegistry, create_default_source_registry
from ueforge.domain.models import Manifest, ResolvedTarget
from ueforge.manifest.loader import (
    JsonManifestParser,
    ManifestLoader,
    TomlManifestParser,
    find_manifest,
)
from ueforge.manifest.resolver import TargetResolver
from ueforge.manifest.validator import ManifestValidator


def load_manifest(
    path: Path,
    registry: Optional[SourceHandlerRegistry] = None,
) -> Manifest:
    return ManifestLoader(source_registry=registry or create_default_source_registry()).load(path)


def resolve_targets(
    manifest: Manifest,
    registry: Optional[SourceHandlerRegistry] = None,
) -> List[ResolvedTarget]:
    return TargetResolver(source_registry=registry or create_default_source_registry()).resolve(manifest)


def validate_manifest(
    manifest: Manifest,
    registry: Optional[SourceHandlerRegistry] = None,
) -> List[str]:
    resolver = TargetResolver(source_registry=registry or create_default_source_registry())
    return ManifestValidator(resolver=resolver).validate(manifest)


__all__ = [
    "JsonManifestParser",
    "ManifestLoader",
    "ManifestValidator",
    "TargetResolver",
    "TomlManifestParser",
    "find_manifest",
    "load_manifest",
    "resolve_targets",
    "validate_manifest",
]
