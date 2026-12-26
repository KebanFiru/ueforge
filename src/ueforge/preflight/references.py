"""Every /Game/ and /Script/ path the project's code asks for must be produced by something."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Dict, List, Set

from ueforge.domain.models import BuildPlan, Manifest
from ueforge.preflight.cpp_decls import CppDecls
from ueforge.preflight.report import ERROR, INFO, Finding

_LITERAL = re.compile(r"""["'](/(?:Game|Script)/[^"'\s]+)["']""")
_FORMAT = re.compile(r"%[-+ #0-9.]*[a-zA-Z]|\{[^}]*\}")


def normalise(path: str) -> str:
    """`/Game/A/B.B_C` and `/Game/A/B.B` both name the package `/Game/A/B`."""
    head, _, tail = path.rpartition("/")
    return f"{head}/{tail.split('.', 1)[0]}"


def produced_assets(manifest: Manifest, plan: BuildPlan) -> tuple[Set[str], List[str]]:
    """Return (asset paths that will exist, destination folders whose contents are not known yet)."""
    assets: Set[str] = set()
    unknown: List[str] = []
    for target in plan.targets:
        if not target.exports_found:
            unknown.append(target.ue5_dest)
        for export in target.exports_found or [target.expected_export_abs]:
            stem = Path(export).stem
            assets.add(f"{target.ue5_dest}/{stem}")
            if target.profile.get("import_as_skeletal"):
                assets.update({f"{target.ue5_dest}/{stem}_Skeleton", f"{target.ue5_dest}/{stem}_PhysicsAsset"})
    for spec in (*manifest.blueprints, *manifest.materials, *manifest.anim_montages,
                 *manifest.anim_blueprints, *manifest.sound_attenuations, *manifest.data_assets):
        assets.add(f"{spec.dest}/{spec.name}")
    for context in manifest.enhanced_input:
        assets.add(f"{context.dest}/{context.context_name}")
        assets.update(f"{context.dest}/{action.name}" for action in context.actions)
    return assets, unknown


# Literals are matched too, so that "/*" inside a string does not open a comment.
_CPP_TOKEN = re.compile(r'''"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])+'|//[^\n]*|/\*.*?\*/''', re.S)


def strip_comments_keep_lines(file: Path) -> str:
    """Blank out C++ comments without moving any line."""
    text = file.read_text(encoding="utf-8", errors="replace")
    if file.suffix not in (".h", ".cpp"):
        return text
    return _CPP_TOKEN.sub(lambda m: "\n" * m[0].count("\n") if m[0].startswith(("//", "/*")) else m[0], text)


def code_references(files: List[Path], root: Path) -> Dict[str, str]:
    """Map each referenced path to the first `file:line` that mentions it."""
    references: Dict[str, str] = {}
    for file in files:
        for number, line in enumerate(strip_comments_keep_lines(file).splitlines(), 1):
            for path in _LITERAL.findall(line):
                references.setdefault(path, f"{file.relative_to(root).as_posix()}:{number}")
    return references


def check_references(
    manifest: Manifest, plan: BuildPlan, files: List[Path], config: dict, decls: CppDecls
) -> List[Finding]:
    assets, unknown = produced_assets(manifest, plan)
    external = [str(p) for p in config.get("external_assets", [])]
    ignore = [str(p) for p in config.get("ignore", [])]
    wanted = code_references(files, manifest.root)
    for extra in config.get("required_assets", []):
        wanted.setdefault(str(extra), "[preflight].required_assets")

    findings: List[Finding] = []
    for raw, where in sorted(wanted.items()):
        if any(fnmatch.fnmatch(raw, p) for p in ignore):
            continue
        if raw.startswith("/Script/"):
            name = raw.rsplit(".", 1)[-1]
            if raw.startswith(f"/Script/{manifest.project_name}") and decls.properties and not decls.find_type(name):
                findings.append(Finding(ERROR, "references", raw, f"no C++ class or struct named {name} ({where})"))
            continue
        path = normalise(raw)
        if path.endswith("/") or any(fnmatch.fnmatch(path, p) for p in external):
            continue
        pattern = _FORMAT.sub("*", path)
        if pattern in assets or ("*" in pattern and fnmatch.filter(assets, pattern)):
            continue
        if any(a.startswith(path + "/") for a in assets):
            continue  # A folder reference
        if any(path.startswith(folder + "/") for folder in unknown):
            findings.append(Finding(INFO, "references", path, f"cannot tell yet: run build-assets first ({where})"))
            continue
        findings.append(Finding(ERROR, "references", path, f"nothing in the manifest produces this asset ({where})"))
    return findings


_SOCKET = re.compile(r'''"(Socket_[^"\s]+)"''', re.I)


def code_socket_names(files: List[Path], root: Path) -> Dict[str, str]:
    """Map each `Socket_*` literal to the first `file:line` that uses it."""
    names: Dict[str, str] = {}
    for file in files:
        for number, line in enumerate(strip_comments_keep_lines(file).splitlines(), 1):
            for name in _SOCKET.findall(line):
                names.setdefault(name, f"{file.relative_to(root).as_posix()}:{number}")
    return names
