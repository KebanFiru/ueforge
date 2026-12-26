"""Host side of the Blender checks: collision, sockets, bones, animation content and walkability."""

from __future__ import annotations

import fnmatch
import json
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from ueforge.core.protocols import CommandExecutor
from ueforge.domain.models import BuildPlan, Manifest, PlannedTarget
from ueforge.infrastructure.blender_command import blender_argv
from ueforge.planning.hasher import sha256_file, sha256_json
from ueforge.planning.state_store import get_cache_dir
from ueforge.preflight.references import _FORMAT
from ueforge.preflight.report import ERROR, WARNING, Finding

INSPECT_SCRIPT = Path(__file__).resolve().parent / "_inspect_models.py"

# Unreal's CharacterMovement defaults.
WALK_DEFAULTS = {"radius": 34.0, "height": 176.0, "step_height": 45.0, "max_slope_deg": 44.76, "cell": 20.0}


CACHE_FILE_NAME = "preflight_cache.json"


def _load_cache(path: Path) -> Dict[str, Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"models": dict(data["models"]), "walks": dict(data["walks"])}
    except (OSError, ValueError, KeyError, TypeError):  # Absent or damaged: measure again
        return {"models": {}, "walks": {}}


def check_models(
    manifest: Manifest, plan: BuildPlan, config: dict, executor: CommandExecutor, blender_bin: Optional[str],
    run_models: bool = True, run_walk: bool = True, socket_names: Optional[Dict[str, str]] = None,
    blender_required: bool = False,
) -> List[Finding]:
    findings: List[Finding] = []
    exports: Dict[str, PlannedTarget] = {}
    for target in plan.targets:
        for export in target.exports_found:
            if export.lower().endswith(".fbx"):
                exports[str(Path(plan.root) / export)] = target
        if target.source_kind in ("python_script", "blend_file") and not target.exports_found and run_models:
            findings.append(Finding(ERROR, "models", target.target_id, "no FBX export: run build-assets"))

    walks = []
    for entry in config.get("walk", []) if run_walk else []:
        name = str(entry.get("mesh", ""))
        fbx = next((path for path in exports if Path(path).stem == name), None)
        if fbx is None:
            findings.append(Finding(ERROR, "walk", name, "no exported FBX with this name"))
            continue
        spec = {**WALK_DEFAULTS, **{k: float(entry[k]) for k in WALK_DEFAULTS if k in entry}}
        spec.update(fbx=fbx, mesh=name, start=entry["start"], goals=list(entry.get("goals", [])))
        walks.append(spec)

    inspect = sorted(exports) if run_models else []
    if not inspect and not walks:
        return findings

    # Blender only measures files that changed. The verdicts are worked out again on every run,
    # because they compare files with each other and a broken file has to stay reported.
    cache_path = get_cache_dir(Path(plan.root)) / CACHE_FILE_NAME
    cache = _load_cache(cache_path)
    inspector = sha256_file(INSPECT_SCRIPT)
    file_hashes = {path: sha256_file(Path(path)) for path in {*inspect, *(w["fbx"] for w in walks)}}
    model_keys = {path: sha256_json([inspector, file_hashes[path]]) for path in inspect}
    walk_keys = [
        sha256_json([inspector, file_hashes[w["fbx"]], {k: v for k, v in w.items() if k != "fbx"}]) for w in walks
    ]
    new_models = [path for path in inspect if model_keys[path] not in cache["models"]]
    new_walks = [i for i, key in enumerate(walk_keys) if key not in cache["walks"]]

    if new_models or new_walks:
        if not blender_bin:
            severity = ERROR if blender_required else WARNING
            message = "Blender not found: model and walk checks were skipped"
            findings.append(Finding(severity, "models", "blender", message))
            return findings
        with tempfile.TemporaryDirectory() as folder:
            request, result = Path(folder) / "request.json", Path(folder) / "result.json"
            request.write_text(
                json.dumps({"inspect": new_models, "walks": [walks[i] for i in new_walks]}), encoding="utf-8")
            rc, output = executor.run_captured(  # Blender is chatty; keep stdout for the findings
                [*blender_argv(blender_bin), "--background", "--python-exit-code", "1", "--python", str(INSPECT_SCRIPT), "--",
                 str(request), str(result)],
                cwd=Path(plan.root),
            )
            if rc != 0 or not result.is_file():
                tail = " | ".join(output.strip().splitlines()[-6:])
                findings.append(Finding(ERROR, "models", "blender", f"inspection failed with exit code {rc}: {tail}"))
                return findings
            data = json.loads(result.read_text(encoding="utf-8"))
        cache["models"].update({model_keys[path]: data["models"][path] for path in new_models})
        cache["walks"].update({walk_keys[i]: outcome for i, outcome in zip(new_walks, data["walks"])})
        kept = {  # Drop results of older file versions; a check that did not run keeps its own
            "models": {k: v for k, v in cache["models"].items() if not run_models or k in model_keys.values()},
            "walks": {k: v for k, v in cache["walks"].items() if not run_walk or k in walk_keys},
        }
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(kept) + "\n", encoding="utf-8")

    models = {path: cache["models"][key] for path, key in model_keys.items()}
    findings.extend(judge_models(models, exports, config, socket_names or {}))
    for spec, key in zip(walks, walk_keys):
        findings.extend(judge_walk(spec, cache["walks"][key]))
    return findings


def judge_models(
    models: Dict[str, dict], exports: Dict[str, PlannedTarget], config: dict,
    socket_names: Optional[Dict[str, str]] = None,
) -> List[Finding]:
    findings: List[Finding] = []
    skeleton_bones: Dict[str, set] = {}
    for path, info in models.items():
        target = exports[path]
        if target.profile.get("import_as_skeletal"):
            key = f"{target.ue5_dest}/{Path(path).stem}_Skeleton"
            skeleton_bones[key] = set(info["bones"])

    need_collision = [str(p) for p in config.get("require_collision", [])]
    static_empties: Dict[str, str] = {}  # empty name -> a mesh that has it
    skeletal_empties: Dict[str, str] = {}
    bones: set = set()
    for path, info in sorted(models.items()):
        name, target = Path(path).stem, exports[path]

        def add(severity: str, message: str) -> None:
            findings.append(Finding(severity, "models", name, message))

        is_animation = not target.profile.get("import_mesh", True) and target.profile.get("import_animations")
        if is_animation:
            if not info["moving_curves"]:
                add(ERROR, "animation has no moving curve")
            skeleton = str(target.profile.get("skeleton_path", ""))
            unknown = set(info["bones"]) - skeleton_bones.get(skeleton, set(info["bones"]))
            if unknown:
                add(ERROR, f"animates bones its skeleton does not have: {', '.join(sorted(unknown)[:5])}")
            continue
        if not info["meshes"]:
            add(ERROR, "no render mesh in the FBX")
        for collision in info["collision"]:
            owner = collision[4:]
            if not any(owner == m or owner.startswith(m + "_") for m in info["meshes"]):
                add(ERROR, f"{collision} matches no render mesh, so Unreal ignores it")
        if not info["collision"] and any(fnmatch.fnmatch(name, p) for p in need_collision):
            add(ERROR, "has no UCX collision")
        bones.update(info["bones"])
        holder = skeletal_empties if target.profile.get("import_as_skeletal") else static_empties
        for empty in info["empties"]:
            holder.setdefault(empty, name)

    if models:
        findings.extend(judge_sockets(socket_names or {}, static_empties, skeletal_empties, bones))
    return findings


def judge_sockets(
    wanted: Dict[str, str], static_empties: Dict[str, str], skeletal_empties: Dict[str, str], bones: set
) -> List[Finding]:
    """Check the `Socket_*` names the code uses against what Unreal's FBX importer will create.

    On static meshes an empty called `SOCKET_Name` (any case) becomes a socket called `Name`.
    On skeletal meshes empties are not reliably turned into sockets: depending on the engine version they
    are dropped or imported as bones.
    """
    findings: List[Finding] = []
    for name, where in sorted(wanted.items()):
        pattern = _FORMAT.sub("*", name)
        skeletal = fnmatch.filter(skeletal_empties, pattern)
        static = fnmatch.filter(static_empties, pattern)
        if fnmatch.filter(bones, pattern):
            continue
        if skeletal:
            message = (f"only an empty on skeletal mesh {skeletal_empties[skeletal[0]]}: it may not become a socket, "
                       "so check the name in the Skeleton editor after importing")
        elif static:
            message = f"Unreal imports this socket as '{static[0][7:]}' (the 'Socket_' prefix is removed)"
        else:
            message = "no exported model has a socket or bone for this name"
        findings.append(Finding(WARNING, "models", name, f"{message} ({where})"))
    return findings


def judge_walk(spec: dict, outcome: dict) -> List[Finding]:
    mesh = spec["mesh"]
    if not outcome["start_standable"]:
        return [Finding(ERROR, "walk", mesh, f"the capsule cannot stand at the start point {spec['start']}")]
    findings = []
    for goal in outcome["goals"]:
        if not goal["standable"]:
            findings.append(Finding(ERROR, "walk", f"{mesh}:{goal['name']}", "no room to stand at this point"))
        elif not goal["reached"]:
            findings.append(Finding(
                ERROR, "walk", f"{mesh}:{goal['name']}",
                f"cannot be reached on foot (step {spec['step_height']:.0f} cm, slope {spec['max_slope_deg']:.1f} deg)",
            ))
    return findings
