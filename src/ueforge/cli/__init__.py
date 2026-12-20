"""Thin CLI layer and Composition Root."""

from ueforge.cli.app import build_parser, main
from ueforge.cli.container import ServiceContainer, create_default_container

__all__ = ["ServiceContainer", "build_parser", "create_default_container", "main"]
