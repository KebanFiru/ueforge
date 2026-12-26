"""Copies what a preview needs into `.ueforge/`, so that building it leaves no exports in the project."""

from __future__ import annotations

import json
import re
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional

from ueforge.core.protocols import CommandExecutor
from ueforge.core.sources import SourceHandlerRegistry
from ueforge.domain.models import Manifest
from ueforge.manifest.loader import ManifestLoader

BUILT_KINDS = ("python_script", "blend_file")
_LIST_FILE = "mirrored.json"
_SOURCE_SUFFIXES = (".h", ".hpp", ".inl", ".cpp")


def fixed_prefix(pattern: str) -> str:
    """`art/props/*/make_*.py` -> `art/props`"""
    parts: List[str] = []
    for part in PurePosixPath(pattern).parts[:-1]:
        if re.search(r"[*?\[]", part):
            break
        parts.append(part)
    return "/".join(parts) or "."


def _inside(path: str, folder: str) -> bool:
    return folder == "." or path == folder or path.startswith(folder + "/")


def source_folders(manifest: Manifest) -> List[str]:
    configured = [PurePosixPath(str(d)).as_posix() for d in manifest.preflight.get("source_dirs", [])]
    if configured or not manifest.uproject:
        return configured
    return [(PurePosixPath(manifest.uproject.replace("\\", "/")).parent / "Source").as_posix()]


class MirrorFilter:
    def __init__(self, manifest: Manifest) -> None:
        built = [r for r in manifest.rules if r.source_kind in BUILT_KINDS]
        raw = [r for r in manifest.rules if r.source_kind in ("raw_fbx", "raw_gltf")]
        self.art = sorted({fixed_prefix(r.source_glob) for r in built + raw})
        self.sources = source_folders(manifest)
        self.files = {*manifest.shared_deps, *(d for r in built for d in r.extra_deps)}
        self._outputs = {PurePosixPath(r.export_glob).parts[0] for r in built if len(PurePosixPath(r.export_glob).parts) > 1}
        self._raw = [r.source_glob for r in raw]

    @property
    def roots(self) -> List[str]:
        return [*self.art, *self.sources, *sorted(self.files)]

    def wants(self, path: str) -> bool:
        parts = PurePosixPath(path).parts
        if {"__pycache__", ".ueforge", ".git"} & set(parts):
            return False
        if path in self.files or any(PurePosixPath(path).match(g) for g in self._raw):
            return True
        if any(_inside(path, folder) for folder in self.sources):
            return path.endswith(_SOURCE_SUFFIXES)
        return any(_inside(path, folder) for folder in self.art) and not (self._outputs & set(parts[:-1]))


def _put(target: Path, data: bytes) -> None:
    if target.is_file() and target.read_bytes() == data:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def _git(executor: CommandExecutor, root: Path, *args: str) -> str:
    rc, output = executor.run_captured(["git", "-c", "core.quotepath=off", *args], cwd=root)
    if rc != 0:
        raise RuntimeError(f"git {args[0]} failed: {output.strip()}")
    return output


def resolve_commit(executor: CommandExecutor, root: Path, ref: str) -> str:
    return _git(executor, root, "rev-parse", "--verify", "--short=12", "--end-of-options", f"{ref}^{{commit}}").strip()


class Mirror:
    def __init__(self, loader: ManifestLoader, executor: CommandExecutor) -> None:
        self._loader = loader
        self._executor = executor

    def sync(self, manifest: Manifest, folder: Path, commit: Optional[str] = None) -> Manifest:
        """Bring `folder/tree` up to date with the working tree, or with a commit, and load its manifest."""
        tree, root, name = folder / "tree", manifest.root, manifest.manifest_path.name
        text = (_git(self._executor, root, "show", f"{commit}:./{name}").encode("utf-8") if commit
                else manifest.manifest_path.read_bytes())
        _put(tree / name, text)
        mirrored = self._loader.load(tree / name)
        rules = MirrorFilter(mirrored)
        files = self._committed(root, commit, rules) if commit else self._working(root, rules)

        record = folder / _LIST_FILE
        try:
            before = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            before = []
        for path, data in files.items():
            _put(tree / path, data)
        for path in set(before) - set(files):
            (tree / path).unlink(missing_ok=True)
        record.write_text(json.dumps(sorted(files)), encoding="utf-8")
        return mirrored

    @staticmethod
    def _working(root: Path, rules: MirrorFilter) -> Dict[str, bytes]:
        files: Dict[str, bytes] = {}
        for entry in rules.roots:
            start = root / entry
            for path in [start] if start.is_file() else start.rglob("*"):
                rel = path.relative_to(root).as_posix()
                if rel not in files and rules.wants(rel) and path.is_file():
                    files[rel] = path.read_bytes()
        return files

    def _committed(self, root: Path, commit: str, rules: MirrorFilter) -> Dict[str, bytes]:
        listed = [p for p in _git(self._executor, root, "ls-tree", "-r", "--name-only", commit).splitlines() if rules.wants(p)]
        roots = [r for r in rules.roots if any(_inside(p, r) for p in listed)]
        if not roots:
            return {}
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "tree.tar"
            _git(self._executor, root, "archive", "--format=tar", "-o", str(archive), commit, "--", *roots)
            with tarfile.open(archive) as tar:
                return {m.name: tar.extractfile(m).read() for m in tar if m.isfile() and rules.wants(m.name)}
