"""Core abstractions (ISP protocols) and extensible source handler registry (OCP/LSP)."""

from ueforge.core.protocols import (
    CommandExecutor,
    ManifestParser,
    SourceHandler,
    StateStore,
    ToolchainLocator,
)
from ueforge.core.sources import (
    BlendFileSourceHandler,
    PythonScriptSourceHandler,
    RawFbxSourceHandler,
    RawGltfSourceHandler,
    SourceHandlerRegistry,
    create_default_source_registry,
)

__all__ = [
    "BlendFileSourceHandler",
    "CommandExecutor",
    "ManifestParser",
    "PythonScriptSourceHandler",
    "RawFbxSourceHandler",
    "RawGltfSourceHandler",
    "SourceHandler",
    "SourceHandlerRegistry",
    "StateStore",
    "ToolchainLocator",
    "create_default_source_registry",
]
