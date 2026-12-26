"""Argparse command router (thin presentation layer)."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional

from ueforge import __version__
from ueforge.cli.container import ServiceContainer, create_default_container
from ueforge.manifest.loader import find_manifest
from ueforge.planning.planner import save_plan
from ueforge.preflight import CHECK_NAMES, ERROR, INFO, WARNING


INIT_TEMPLATE = '''[project]
name = "{project_name}"
uproject = "ue5/{project_name}.uproject"
assets_root = "agents/assets"
shared_deps = []

[profiles.static_mesh]
import_as_skeletal = false
auto_generate_collision = false
combine_meshes = false
import_uniform_scale = 1.0
import_materials = true
import_textures = false

[profiles.skeletal_mesh]
import_as_skeletal = true
create_physics_asset = true
import_animations = false
import_uniform_scale = 1.0
import_materials = true
import_textures = false

[[rules]]
name = "static_assets"
script_glob = "agents/assets/*/*/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Assets/{asset_name_pascal}"
profile = "static_mesh"
priority = 10
'''


def _load_manifest_and_plan(container: ServiceContainer, args: argparse.Namespace, force: bool = False, name_filter: str = ""):
    explicit = Path(args.manifest) if getattr(args, "manifest", None) else None
    manifest_path = find_manifest(Path.cwd(), explicit)
    manifest = container.loader.load(manifest_path)
    targets = container.resolver.resolve(manifest)
    plan = container.planner.create_plan(manifest, targets, force=force, name_filter=name_filter)
    return manifest, plan


def _cmd_init(_container: ServiceContainer, args: argparse.Namespace) -> int:
    target = Path.cwd() / "ueforge.toml"
    if target.exists() and not args.force:
        print(f"[ueforge] {target} already exists (use --force to overwrite).", file=sys.stderr)
        return 1
    project_name = args.name or Path.cwd().name
    target.write_text(INIT_TEMPLATE.replace("{project_name}", project_name), encoding="utf-8")
    print(f"[ueforge] Created {target}")
    return 0


def _cmd_doctor(container: ServiceContainer, args: argparse.Namespace) -> int:
    statuses = container.toolchain.inspect_all()
    if args.json:
        payload = {s.name: {"found": s.found, "path": s.path, "hint": s.hint} for s in statuses}
        print(json.dumps(payload, indent=2))
        return 0
    print(f"ueforge {__version__} - Toolchain Doctor")
    for s in statuses:
        badge = "OK  " if s.found else "MISS"
        detail = s.path if s.found else s.hint
        print(f"  [{badge}] {s.name:<18} {detail}")
    return 0


def _cmd_plan(container: ServiceContainer, args: argparse.Namespace) -> int:
    _, plan = _load_manifest_and_plan(container, args, force=args.force, name_filter=args.filter or "")
    plan_path = save_plan(Path(plan.root), plan)
    if args.json:
        print(plan_path.read_text(encoding="utf-8"))
        return 0

    print(f"ueforge plan - {plan.project_name} ({plan.total_targets} targets: {plan.dirty_targets} dirty, {plan.up_to_date_targets} up-to-date)")
    for t in plan.targets:
        exp_info = f"{len(t.exports_found)} fbx" if t.exports_found else "no exports yet"
        print(f"  [{t.status:<10}] {t.target_id:<48} [{t.source_kind}] -> {t.ue5_dest} ({t.profile_name}, {exp_info})")
    print(f"Plan saved: {plan_path}")
    return 0


def _cmd_verify(container: ServiceContainer, args: argparse.Namespace) -> int:
    explicit = Path(args.manifest) if getattr(args, "manifest", None) else None
    manifest = container.loader.load(find_manifest(Path.cwd(), explicit))
    errors = container.validator.validate(manifest)
    if errors:
        print("[ueforge] Validation FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    targets = container.resolver.resolve(manifest)
    print(f"[ueforge] Validation PASSED ({len(targets)} target(s) resolved cleanly).")
    return 0


def _cmd_preflight(container: ServiceContainer, args: argparse.Namespace) -> int:
    manifest, plan = _load_manifest_and_plan(container, args)
    checks = args.only or list(CHECK_NAMES)
    findings = container.preflight.run(manifest, plan, checks=checks, blender_bin=args.blender,
                                       blender_required=bool(set(args.only or ()) & {"models", "walk"}))
    counts = {level: sum(1 for f in findings if f.severity == level) for level in (ERROR, WARNING, INFO)}
    if args.json:
        print(json.dumps({"counts": counts, "findings": [asdict(f) for f in findings]}, indent=2))
    else:
        for finding in findings:
            print(f"  [{finding.severity.upper():<7}] {finding.check:<10} {finding.subject}: {finding.message}")
        print(f"ueforge preflight - {counts[ERROR]} error(s), {counts[WARNING]} warning(s), {counts[INFO]} note(s)")
    return 1 if counts[ERROR] or (args.strict and counts[WARNING]) else 0


def _cmd_preview(container: ServiceContainer, args: argparse.Namespace) -> int:
    explicit = Path(args.manifest) if getattr(args, "manifest", None) else None
    manifest = container.loader.load(find_manifest(Path.cwd(), explicit))
    try:
        result = container.preview.run(manifest, only=args.only, ref=args.ref or "", blender_bin=args.blender, force=args.force)
    except RuntimeError as exc:
        print(f"[ueforge] Error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"images": result.images, "findings": [asdict(f) for f in result.findings]}, indent=2))
    else:
        for finding in result.findings:
            print(f"  [{finding.severity.upper():<7}] {finding.check:<8} {finding.subject}: {finding.message}")
        print(f"ueforge preview - {len(result.findings)} finding(s); scenes: {result.drawn} drawn, {result.unchanged} unchanged; "
              f"assets rebuilt: {result.built}")
        print(f"{result.folder}: {' '.join(Path(i).name for i in result.images)}")
    return 1 if any(f.severity == ERROR for f in result.findings) else 0


def _cmd_build_assets(container: ServiceContainer, args: argparse.Namespace) -> int:
    _, plan = _load_manifest_and_plan(container, args, force=args.force, name_filter=args.filter or "")
    save_plan(Path(plan.root), plan)
    try:
        res = container.blender_builder.build(plan, dry_run=args.dry_run, blender_bin=args.blender)
    except RuntimeError as exc:
        print(f"[ueforge] Error: {exc}", file=sys.stderr)
        return 2
    print(f"[ueforge] Built: {res.built}, Skipped (up-to-date): {res.skipped}, Failed: {len(res.failed)}")
    return 1 if res.failed else 0


def _cmd_sync_ue5(container: ServiceContainer, args: argparse.Namespace) -> int:
    _, plan = _load_manifest_and_plan(container, args, force=args.force, name_filter=args.filter or "")
    save_plan(Path(plan.root), plan)
    output = Path(args.output) if args.output else None
    try:
        container.ue5_importer.sync(
            plan,
            emit_only=args.emit_only,
            output_path=output,
            unreal_cmd=args.unreal_cmd,
            include_missing=args.include_missing or args.emit_only,
            strict=args.strict,
        )
    except RuntimeError as exc:
        print(f"[ueforge] Error: {exc}", file=sys.stderr)
        return 2
    return 0


def _cmd_test(container: ServiceContainer, args: argparse.Namespace) -> int:
    explicit = Path(args.manifest) if getattr(args, "manifest", None) else None
    manifest = container.loader.load(find_manifest(Path.cwd(), explicit))
    summary = container.test_runner.run(manifest, name_filter=args.filter or "", dry_run=args.dry_run)
    if args.filter and not summary.results:
        return 1  # A mistyped filter must not look like a passing run
    return 1 if summary.failed > 0 else 0


def _cmd_scaffold_ue5(container: ServiceContainer, args: argparse.Namespace) -> int:
    explicit = Path(args.manifest) if getattr(args, "manifest", None) else None
    manifest = container.loader.load(find_manifest(Path.cwd(), explicit))
    errors = container.validator.validate(manifest)
    if errors:
        print("[ueforge] Validation FAILED before scaffolding:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    output = Path(args.output) if args.output else None
    try:
        container.ue5_scaffolder.scaffold(
            manifest,
            emit_only=args.emit_only,
            output_path=output,
            unreal_cmd=args.unreal_cmd,
            strict=args.strict,
            force=args.force,
        )
    except RuntimeError as exc:
        print(f"[ueforge] Error: {exc}", file=sys.stderr)
        return 2
    return 0


def _cmd_build_cpp(container: ServiceContainer, args: argparse.Namespace) -> int:
    explicit = Path(args.manifest) if getattr(args, "manifest", None) else None
    manifest = container.loader.load(find_manifest(Path.cwd(), explicit))
    try:
        return container.cpp_builder.build(
            manifest,
            target_override=args.target,
            platform_override=args.platform,
            config_override=args.config,
            dry_run=args.dry_run,
            build_tool_override=args.build_tool,
        )
    except RuntimeError as exc:
        print(f"[ueforge] Error: {exc}", file=sys.stderr)
        return 2


def _cmd_watch(container: ServiceContainer, args: argparse.Namespace) -> int:
    explicit = Path(args.manifest) if getattr(args, "manifest", None) else None
    manifest_path = find_manifest(Path.cwd(), explicit)
    container.watcher.watch(
        manifest_path,
        poll_interval=args.interval,
        debounce_sec=args.debounce,
        name_filter=args.filter or "",
        dry_run=args.dry_run,
        blender_bin=args.blender,
        sync_ue5=args.sync_ue5,
        emit_only=args.emit_only,
        unreal_cmd=args.unreal_cmd,
        run_initial=args.run_initial,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ueforge",
        description="CMake-like declarative, incremental Blender-to-UE5 asset, scaffolding & build pipeline.",
    )
    parser.add_argument("--version", action="version", version=f"ueforge {__version__}")
    parser.add_argument("-f", "--manifest", help="Path to ueforge.toml or ueforge.json")

    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Scaffold a ueforge.toml in the current directory.")
    p_init.add_argument("--name", help="Project name")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing ueforge.toml")
    p_init.set_defaults(handler=_cmd_init)

    p_doc = sub.add_parser("doctor", help="Inspect available Blender, UE5, UBT, and CMake tools.")
    p_doc.add_argument("--json", action="store_true", help="Output JSON")
    p_doc.set_defaults(handler=_cmd_doctor)

    p_plan = sub.add_parser("plan", help="Discover dynamic targets and emit .ueforge/plan.json.")
    p_plan.add_argument("--force", action="store_true", help="Mark all targets dirty")
    p_plan.add_argument("--filter", help="Substring filter for target ID or asset name")
    p_plan.add_argument("--json", action="store_true", help="Print plan JSON")
    p_plan.set_defaults(handler=_cmd_plan)

    p_ver = sub.add_parser("verify", help="Validate manifest rules, profiles, scaffolding, and target paths.")
    p_ver.set_defaults(handler=_cmd_verify)

    p_pre = sub.add_parser("preflight", help="Check references, scaffolding, models and walkability without Unreal.")
    p_pre.add_argument("--only", action="append", choices=CHECK_NAMES, help="Run only this check (repeatable)")
    p_pre.add_argument("--blender", help="Explicit Blender executable path")
    p_pre.add_argument("--strict", action="store_true", help="Exit non-zero on warnings too")
    p_pre.add_argument("--json", action="store_true", help="Print findings as JSON")
    p_pre.set_defaults(handler=_cmd_preflight)

    p_view = sub.add_parser("preview", help="Draw [[preview]] scenes in Blender and check their placement without Unreal.")
    p_view.add_argument("--only", action="append", metavar="TEXT", help="Only scenes whose name contains this (repeatable)")
    p_view.add_argument("--ref", help="Use the art and C++ of a git commit instead of the working tree")
    p_view.add_argument("--blender", help="Explicit Blender path, or a Python that has the bpy module")
    p_view.add_argument("--force", action="store_true", help="Draw unchanged scenes too")
    p_view.add_argument("--json", action="store_true", help="Print images and findings as JSON")
    p_view.set_defaults(handler=_cmd_preview)

    p_bld = sub.add_parser("build-assets", help="Run Blender headless for dirty targets only.")
    p_bld.add_argument("--dry-run", action="store_true", help="Print Blender commands without executing")
    p_bld.add_argument("--force", action="store_true", help="Rebuild all targets")
    p_bld.add_argument("--filter", help="Substring filter")
    p_bld.add_argument("--blender", help="Explicit Blender executable path")
    p_bld.set_defaults(handler=_cmd_build_assets)

    p_sync = sub.add_parser("sync-ue5", help="Emit UE5 Python import script and optionally execute headless.")
    p_sync.add_argument("--emit-only", action="store_true", help="Only emit a script for all targets (no UE5 required)")
    p_sync.add_argument("--include-missing", action="store_true", help="Include expected FBX paths not yet built")
    p_sync.add_argument("--output", help="Custom output path for generated UE5 Python script")
    p_sync.add_argument("--force", action="store_true", help="Import all targets, changed or not")
    p_sync.add_argument("--filter", help="Substring filter")
    p_sync.add_argument("--unreal-cmd", help="Explicit UnrealEditor-Cmd path")
    p_sync.add_argument("--strict", action="store_true", help="Treat editor warnings as failures")
    p_sync.set_defaults(handler=_cmd_sync_ue5)

    p_tst = sub.add_parser("test", help="Run [[tests]] hooks declared in ueforge.toml.")
    p_tst.add_argument("--filter", help="Substring filter for test hook name")
    p_tst.add_argument("--dry-run", action="store_true", help="Print test commands without running")
    p_tst.set_defaults(handler=_cmd_test)

    p_scaf = sub.add_parser("scaffold-ue5", help="Generate/run Data-Only Blueprints, Enhanced Input, and Material/HLSL scaffolding.")
    p_scaf.add_argument("--emit-only", action="store_true", help="Only emit a script for all entries (no UE5 required)")
    p_scaf.add_argument("--output", help="Custom output path for generated UE5 scaffold script")
    p_scaf.add_argument("--force", action="store_true", help="Recreate every entry, changed or not")
    p_scaf.add_argument("--unreal-cmd", help="Explicit UnrealEditor-Cmd path")
    p_scaf.add_argument("--strict", action="store_true", help="Treat editor warnings as failures")
    p_scaf.set_defaults(handler=_cmd_scaffold_ue5)

    p_cpp = sub.add_parser("build-cpp", help="Compile UE5 C++ target via UnrealBuildTool (Build.bat/Build.sh).")
    p_cpp.add_argument("--target", help="Override target name (e.g. MyGameEditor)")
    p_cpp.add_argument("--platform", help="Override platform (e.g. Win64, Linux)")
    p_cpp.add_argument("--config", help="Override configuration (e.g. Development, Shipping)")
    p_cpp.add_argument("--build-tool", help="Explicit Build.bat/Build.sh path")
    p_cpp.add_argument("--dry-run", action="store_true", help="Print Build command without executing")
    p_cpp.set_defaults(handler=_cmd_build_cpp)

    p_watch = sub.add_parser("watch", help="Watch .blend/script/glTF/manifest files and rebuild changed targets.")
    p_watch.add_argument("--interval", type=float, default=0.5, help="Poll interval in seconds (default: 0.5)")
    p_watch.add_argument("--debounce", type=float, default=0.3, help="Debounce window in seconds (default: 0.3)")
    p_watch.add_argument("--filter", help="Substring filter for target ID or asset name")
    p_watch.add_argument("--dry-run", action="store_true", help="Print Blender commands without executing")
    p_watch.add_argument("--blender", help="Explicit Blender executable path")
    p_watch.add_argument("--sync-ue5", action="store_true", help="Run UE5 import after successful asset builds")
    p_watch.add_argument("--emit-only", action="store_true", help="Emit UE5 import script after successful builds")
    p_watch.add_argument("--unreal-cmd", help="Explicit UnrealEditor-Cmd path")
    p_watch.add_argument("--run-initial", action="store_true", help="Run one build cycle immediately on startup")
    p_watch.set_defaults(handler=_cmd_watch)

    return parser


def main(argv: Optional[List[str]] = None, container: Optional[ServiceContainer] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    services = container or create_default_container()
    try:
        return args.handler(services, args)
    except (FileNotFoundError, ValueError) as exc:  # Missing or malformed manifest (TOML errors are ValueError)
        print(f"[ueforge] Error: {exc}", file=sys.stderr)
        return 2
