"""Composition Root wiring concrete infrastructure into high-level services (DIP)."""

from __future__ import annotations

from dataclasses import dataclass

from ueforge.core.sources import SourceHandlerRegistry, create_default_source_registry
from ueforge.infrastructure.process import SubprocessExecutor
from ueforge.infrastructure.toolchain import SystemToolchainLocator
from ueforge.manifest.loader import ManifestLoader
from ueforge.manifest.resolver import TargetResolver
from ueforge.manifest.validator import ManifestValidator
from ueforge.planning.planner import IncrementalPlanner
from ueforge.planning.state_store import JsonFileStateStore
from ueforge.preflight.service import PreflightService
from ueforge.preview.service import PreviewService
from ueforge.runners.blender_builder import BlenderAssetBuilder
from ueforge.runners.cpp_builder import CppBuildService
from ueforge.runners.test_runner import TestRunnerService
from ueforge.runners.ue5_importer import UE5ImportService
from ueforge.runners.ue5_scaffolder import UE5ScaffoldService
from ueforge.runners.watcher import WatchService


@dataclass(frozen=True)
class ServiceContainer:
    sources: SourceHandlerRegistry
    toolchain: SystemToolchainLocator
    loader: ManifestLoader
    resolver: TargetResolver
    validator: ManifestValidator
    planner: IncrementalPlanner
    blender_builder: BlenderAssetBuilder
    cpp_builder: CppBuildService
    test_runner: TestRunnerService
    ue5_importer: UE5ImportService
    ue5_scaffolder: UE5ScaffoldService
    watcher: WatchService
    preflight: PreflightService
    preview: PreviewService


def create_default_container() -> ServiceContainer:
    sources = create_default_source_registry()
    executor = SubprocessExecutor()
    toolchain = SystemToolchainLocator()
    state_store = JsonFileStateStore()

    loader = ManifestLoader(source_registry=sources)
    resolver = TargetResolver(source_registry=sources)
    validator = ManifestValidator(resolver=resolver)
    planner = IncrementalPlanner(state_store=state_store, source_registry=sources)

    blender_builder = BlenderAssetBuilder(executor, toolchain, state_store, sources)
    ue5_importer = UE5ImportService(executor, toolchain, state_store)

    return ServiceContainer(
        sources=sources,
        toolchain=toolchain,
        loader=loader,
        resolver=resolver,
        validator=validator,
        planner=planner,
        blender_builder=blender_builder,
        cpp_builder=CppBuildService(executor, toolchain),
        test_runner=TestRunnerService(executor),
        ue5_importer=ue5_importer,
        ue5_scaffolder=UE5ScaffoldService(executor, toolchain, state_store),
        watcher=WatchService(loader, resolver, planner, blender_builder, ue5_importer),
        preflight=PreflightService(executor, toolchain),
        preview=PreviewService(executor, toolchain, loader, resolver, planner, blender_builder),
    )
