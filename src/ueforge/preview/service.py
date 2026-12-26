"""Host side of `ueforge preview`: mirror, build, draw what changed, collect the findings."""

from __future__ import annotations

import fnmatch
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ueforge.core.protocols import CommandExecutor, ToolchainLocator
from ueforge.domain.models import Manifest, PreviewScene
from ueforge.infrastructure.blender_command import blender_argv
from ueforge.manifest.loader import ManifestLoader
from ueforge.manifest.resolver import TargetResolver
from ueforge.planning.hasher import sha256_file, sha256_json
from ueforge.planning.planner import IncrementalPlanner
from ueforge.planning.state_store import get_cache_dir
from ueforge.preflight.report import ERROR, Finding
from ueforge.preview.mirror import BUILT_KINDS, Mirror, resolve_commit
from ueforge.runners.blender_builder import BlenderAssetBuilder

DRAW_SCRIPT = Path(__file__).resolve().parent / "_draw_scene.py"
RESULTS_FILE = "results.json"
BLENDERS = 4  # At once; each needs a few hundred MB
_NOISE = re.compile(r"^(Fra:|Saved:|Time:|Freeing|Blender |\s*$)")


@dataclass
class PreviewResult:
    folder: Path
    images: List[str] = field(default_factory=list)
    findings: List[Finding] = field(default_factory=list)
    built: int = 0
    drawn: int = 0
    unchanged: int = 0


def scene_id(preview: PreviewScene, variant: str) -> str:
    return re.sub(r"[^\w-]+", "_", f"{preview.name}_{variant}" if variant else preview.name).lower()


def _digest(path: str) -> str:
    return sha256_file(Path(path)) if Path(path).is_file() else "MISSING"


class PreviewService:
    def __init__(
        self, executor: CommandExecutor, toolchain: ToolchainLocator, loader: ManifestLoader, resolver: TargetResolver,
        planner: IncrementalPlanner, builder: BlenderAssetBuilder,
    ) -> None:
        self._executor = executor
        self._toolchain = toolchain
        self._mirror = Mirror(loader, executor)
        self._resolver = resolver
        self._planner = planner
        self._builder = builder

    def run(self, manifest: Manifest, only: Optional[List[str]] = None, ref: str = "",
            blender_bin: Optional[str] = None, force: bool = False) -> PreviewResult:
        """Scenes always come from the current manifest, also for an older `ref` that did not have them yet."""
        jobs = [(p, v) for p in manifest.previews for v in (p.variants or ("",))
                if not only or any(o.lower() in scene_id(p, v) for o in only)]
        if not jobs:
            raise ValueError("no [[preview]] entry matches" if manifest.previews else "the manifest has no [[preview]] entries")
        blender = blender_bin or self._toolchain.find_blender()
        if not blender:
            raise RuntimeError("Blender not found. Set UEFORGE_BLENDER to it, or to a Python that has the bpy module.")

        commit = resolve_commit(self._executor, manifest.root, ref) if ref else None
        folder = get_cache_dir(manifest.root).resolve() / "preview" / (commit or "current")
        folder.mkdir(parents=True, exist_ok=True)
        mirrored = self._mirror.sync(manifest, folder, commit)
        result = PreviewResult(folder=folder)

        wanted = {a for preview, _ in jobs for a in preview.assets}
        resolved = self._resolver.resolve(mirrored)
        plan = self._planner.create_plan(mirrored, resolved)
        plan = replace(plan, targets=[t for t in plan.targets if any(fnmatch.fnmatchcase(t.target_id, a) for a in wanted)])
        built = self._builder.build(plan, blender_bin=blender, quiet_jobs=BLENDERS)
        result.built = built.built
        result.findings += [Finding(ERROR, "build", name, "the generator failed, see above") for name in built.failed]
        kept = {t.target_id for t in plan.targets} - set(built.failed)
        meshes: Dict[str, str] = {}
        for target in self._planner.create_plan(mirrored, resolved).targets if built.built else plan.targets:
            if target.target_id in kept and target.source_kind in (*BUILT_KINDS, "raw_fbx"):
                for export in target.exports_found:
                    if export.lower().endswith(".fbx"):
                        meshes.setdefault(Path(export).stem, str(Path(plan.root) / export))

        record = folder / RESULTS_FILE
        try:
            cache: Dict[str, Any] = json.loads(record.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
        engine = sha256_json([_digest(str(p)) for p in sorted(Path(__file__).parent.glob("*.py"))])

        def draw(job: Tuple[PreviewScene, str]) -> Dict[str, Any]:
            preview, variant = job
            name = scene_id(preview, variant)
            script = str((manifest.root / preview.script).resolve())
            key = sha256_json([engine, asdict(preview), variant])
            old = cache.get(name)
            if (old and not force and old["key"] == key and all(Path(i).is_file() for i in old["images"])
                    and all(_digest(p) == digest for p, digest in old["used"].items())):
                return {**old, "fresh": False}
            request, answer = folder / f"{name}.request.json", folder / f"{name}.answer.json"
            answer.unlink(missing_ok=True)
            request.write_text(json.dumps({
                "name": name, "script": script, "function": preview.function, "variant": variant, "meshes": meshes,
                "root": str(folder / "tree"), "out": str(folder), "threads": max(1, (os.cpu_count() or 4) // min(BLENDERS, len(jobs))),
            }), encoding="utf-8")
            rc, output = self._executor.run_captured(
                [*blender_argv(blender), "--background", "--python-exit-code", "1", "--python", str(DRAW_SCRIPT), "--",
                 str(request), str(answer)], cwd=manifest.root)
            if rc != 0 or not answer.is_file():
                lines = [line for line in output.splitlines() if not _NOISE.match(line)]
                message = f"could not be drawn (exit code {rc}):\n" + "\n".join(lines[-8:])
                return {"key": "", "images": [], "used": {}, "fresh": True,
                        "findings": [asdict(Finding(ERROR, "scene", name, message))]}
            data = json.loads(answer.read_text(encoding="utf-8"))
            return {"key": key, "images": data["images"], "findings": data["findings"], "fresh": True,
                    "used": {path: _digest(path) for path in data["used"]}}

        with ThreadPoolExecutor(BLENDERS) as pool:
            for (preview, variant), outcome in zip(jobs, pool.map(draw, jobs)):
                fresh = outcome.pop("fresh")
                result.drawn += fresh
                result.unchanged += not fresh
                result.images += outcome["images"]
                result.findings += [Finding(**f) for f in outcome["findings"]]
                cache[scene_id(preview, variant)] = outcome
        record.write_text(json.dumps(cache) + "\n", encoding="utf-8")
        return result
