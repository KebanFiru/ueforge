"""UE5 scaffolding emitter and execution service (Data-Only BP / Input / Materials / Anim / Audio).

Blueprint Event Graphs, AnimGraph nodes and AnimBP state machines are out of scope: editor
Python cannot wire them. The generated script has not been verified against a live engine.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ueforge import __version__
from ueforge.core.protocols import CommandExecutor, StateStore, ToolchainLocator
from ueforge.domain.models import Manifest
from ueforge.planning.hasher import sha256_json
from ueforge.planning.state_store import JsonFileStateStore, get_cache_dir
from ueforge.preflight.cpp_decls import CppDecls, read_decls
from ueforge.preflight.service import source_dirs
from ueforge.runners.editor_report import read_report, report_path


GENERATED_SCAFFOLD_SCRIPT_NAME = "generated_ue5_scaffold.py"
SECTIONS = ("materials", "enhanced_input", "blueprints", "anim_montages", "anim_blueprints",
            "sound_attenuations", "data_assets")
# Raise this when the generated script starts producing different assets from the same manifest.
SCAFFOLD_REVISION = 1


def _serialize_scaffolding(manifest: Manifest) -> Dict[str, Any]:
    materials_payload: List[Dict[str, Any]] = []
    for m in manifest.materials:
        hlsl = m.hlsl_code
        if m.hlsl_file:
            hlsl = (manifest.root / m.hlsl_file).read_text(encoding="utf-8")
        materials_payload.append(
            {
                "name": m.name,
                "dest": m.dest,
                "kind": m.kind,
                "parent": m.parent,
                "hlsl_code": hlsl,
                "output_pin": m.output_pin,
                "base_color": list(m.base_color) if m.base_color is not None else None,
                "roughness": m.roughness,
                "mpc_path": m.mpc_path,
                "mpc_time_param": m.mpc_time_param,
                "scalar_params": m.scalar_params,
                "vector_params": {k: list(v) for k, v in m.vector_params.items()},
            }
        )

    blueprints_payload = [
        {
            "name": bp.name,
            "dest": bp.dest,
            "parent_class": bp.parent_class,
            "properties": bp.properties,
        }
        for bp in manifest.blueprints
    ]

    input_payload = [
        {
            "context_name": ei.context_name,
            "dest": ei.dest,
            "actions": [
                {"name": a.name, "value_type": a.value_type, "keys": list(a.keys)}
                for a in ei.actions
            ],
        }
        for ei in manifest.enhanced_input
    ]

    anim_montages_payload = [
        {
            "name": am.name,
            "dest": am.dest,
            "skeleton": am.skeleton,
            "sequence": am.sequence,
            "slot_name": am.slot_name,
            "blend_in": am.blend_in,
            "blend_out": am.blend_out,
            "loop": am.loop,
        }
        for am in manifest.anim_montages
    ]

    anim_bps_payload = [
        {
            "name": abp.name,
            "dest": abp.dest,
            "parent_class": abp.parent_class,
            "skeleton": abp.skeleton,
            "default_slot": abp.default_slot,
            "layers": [
                {
                    "name": layer.name,
                    "slot_name": layer.slot_name,
                    "branch_bone": layer.branch_bone,
                    "blend_depth": layer.blend_depth,
                    "mesh_space_rotation_blend": layer.mesh_space_rotation_blend,
                }
                for layer in abp.layers
            ],
            "properties": abp.properties,
        }
        for abp in manifest.anim_blueprints
    ]

    sound_attenuations_payload = [
        {
            "name": sa.name,
            "dest": sa.dest,
            "inner_radius": sa.inner_radius,
            "falloff_distance": sa.falloff_distance,
            "spatialize": sa.spatialize,
            "attenuation_shape": sa.attenuation_shape,
        }
        for sa in manifest.sound_attenuations
    ]

    decls = read_decls(source_dirs(manifest)) if manifest.data_assets else CppDecls()
    data_assets_payload = [
        {
            "name": da.name,
            "dest": da.dest,
            "asset_class": da.asset_class,
            "properties": da.properties,
            "map_types": _map_types(decls, da),
        }
        for da in manifest.data_assets
    ]

    payload = {
        "project_name": manifest.project_name,
        "materials": materials_payload,
        "enhanced_input": input_payload,
        "blueprints": blueprints_payload,
        "anim_montages": anim_montages_payload,
        "anim_blueprints": anim_bps_payload,
        "sound_attenuations": sound_attenuations_payload,
        "data_assets": data_assets_payload,
    }
    for section in SECTIONS:
        for spec in payload[section]:
            spec["key"] = f"scaffold:{section}:{_asset_paths(spec)[0]}"
    return payload


def _asset_paths(spec: Dict[str, Any]) -> List[str]:
    """Every asset one entry creates, the main one first."""
    names = [spec.get("name") or spec["context_name"], *(a["name"] for a in spec.get("actions", []))]
    return [f"{spec['dest']}/{name}" for name in names]


def _entry_hash(spec: Dict[str, Any]) -> str:
    return sha256_json({"revision": SCAFFOLD_REVISION, "spec": spec})


def _missing_on_disk(content: Path, spec: Dict[str, Any]) -> bool:
    return any(
        path.startswith("/Game/") and not (content / f"{path.removeprefix('/Game/')}.uasset").is_file()
        for path in _asset_paths(spec)
    )


def _map_types(decls: CppDecls, spec) -> Dict[str, List[str]]:
    """{property: [enum, struct]} by their editor Python names, read from the project headers."""
    type_name = decls.find_type(spec.asset_class.rsplit(".", 1)[-1])
    found = {}
    for prop in spec.properties if type_name else ():
        types = decls.map_types(type_name, prop)
        if types and types[0] in decls.enums:
            found[prop] = [types[0][1:], types[1][1:]]
    return found


def render_ue5_scaffold_script(manifest: Manifest, payload: Optional[Dict[str, Any]] = None) -> str:
    """Render the script for `payload`, or for every entry of the manifest."""
    payload_json = json.dumps(payload or _serialize_scaffolding(manifest), indent=2)

    return f'''"""Auto-generated by ueforge {__version__} for project '{manifest.project_name}'.

DO NOT EDIT BY HAND -- regenerate with `ueforge scaffold-ue5 --emit-only`.
"""

from __future__ import annotations

import json
import os
import re

import unreal


SPEC = json.loads({payload_json!r})
WARNINGS = []
ERRORS = []
FAILED = set()
WARNED = set()
RETRY = set()  # Created, but something they refer to does not exist yet
TOUCHED = []  # Assets changed by the current entry
CURRENT = {{"key": ""}}


def _warn(subject: str, message: str, retry: bool = False) -> None:
    WARNED.add(CURRENT["key"])
    if retry:
        RETRY.add(CURRENT["key"])
    WARNINGS.append(f"{{subject}}: {{message}}")
    unreal.log_warning(f"[ueforge] {{subject}}: {{message}}")


def _try_set(obj, name: str, value, subject: str) -> bool:
    try:
        obj.set_editor_property(name, value)
        return True
    except Exception as exc:
        _warn(subject, f"could not set '{{name}}': {{exc}}")
        return False


def _get_or_create_asset(name: str, dest: str, asset_class, factory):
    full_path = f"{{dest}}/{{name}}"
    if unreal.EditorAssetLibrary.does_asset_exist(full_path):
        asset = unreal.EditorAssetLibrary.load_asset(full_path)
    else:
        asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, dest, asset_class, factory)
    if asset is None:
        raise RuntimeError(f"could not create {{full_path}}")
    TOUCHED.append(full_path)
    return asset


def _create_mpc(spec: dict) -> None:
    factory = unreal.MaterialParameterCollectionFactoryNew()
    mpc = _get_or_create_asset(spec["name"], spec["dest"], unreal.MaterialParameterCollection, factory)

    scalars = []
    for p_name, p_val in spec.get("scalar_params", {{}}).items():
        param = unreal.CollectionScalarParameter()
        param.set_editor_property("parameter_name", p_name)
        param.set_editor_property("default_value", float(p_val))
        scalars.append(param)
    if scalars:
        mpc.set_editor_property("scalar_parameters", scalars)

    vectors = []
    for p_name, rgba in spec.get("vector_params", {{}}).items():
        param = unreal.CollectionVectorParameter()
        param.set_editor_property("parameter_name", p_name)
        param.set_editor_property("default_value", unreal.LinearColor(*rgba))
        vectors.append(param)
    if vectors:
        mpc.set_editor_property("vector_parameters", vectors)


def _create_custom_hlsl_material(spec: dict) -> None:
    factory = unreal.MaterialFactoryNew()
    mat = _get_or_create_asset(spec["name"], spec["dest"], unreal.Material, factory)
    mel = unreal.MaterialEditingLibrary

    mel.delete_all_material_expressions(mat)

    if spec.get("base_color") is not None:
        c = mel.create_material_expression(mat, unreal.MaterialExpressionConstant3Vector, -400, -180)
        rgba = spec["base_color"]
        c.set_editor_property("constant", unreal.LinearColor(rgba[0], rgba[1], rgba[2], rgba[3]))
        mel.connect_material_property(c, "", unreal.MaterialProperty.MP_BASE_COLOR)

    if spec.get("roughness") is not None:
        r = mel.create_material_expression(mat, unreal.MaterialExpressionConstant, -400, -20)
        r.set_editor_property("r", float(spec["roughness"]))
        mel.connect_material_property(r, "", unreal.MaterialProperty.MP_ROUGHNESS)

    custom = mel.create_material_expression(mat, unreal.MaterialExpressionCustom, -180, 180)
    custom.set_editor_property("code", spec["hlsl_code"])
    custom.set_editor_property("output_type", unreal.CustomMaterialOutputType.CMOT_FLOAT3)

    inputs = []
    wp_node = mel.create_material_expression(mat, unreal.MaterialExpressionWorldPosition, -520, 140)
    inp_wp = unreal.CustomInput()
    inp_wp.set_editor_property("input_name", "WorldPos")
    inputs.append(inp_wp)

    time_node = None
    if spec.get("mpc_path") and spec.get("mpc_time_param"):
        mpc = unreal.EditorAssetLibrary.load_asset(spec["mpc_path"])
        if mpc is None:
            _warn(spec["name"], f"parameter collection not found: {{spec['mpc_path']}}", retry=True)
        else:
            time_node = mel.create_material_expression(mat, unreal.MaterialExpressionCollectionParameter, -520, 280)
            time_node.set_editor_property("collection", mpc)
            time_node.set_editor_property("parameter_name", spec["mpc_time_param"])
            inp_t = unreal.CustomInput()
            inp_t.set_editor_property("input_name", "TimeSec")
            inputs.append(inp_t)

    custom.set_editor_property("inputs", inputs)
    mel.connect_material_expressions(wp_node, "", custom, "WorldPos")
    if time_node is not None:
        mel.connect_material_expressions(time_node, "", custom, "TimeSec")

    pin_name = spec.get("output_pin", "WorldPositionOffset")
    mp_enum = getattr(unreal.MaterialProperty, f"MP_{{pin_name.upper()}}", None)
    if mp_enum is None:
        snake = re.sub(r"(?<!^)(?=[A-Z])", "_", pin_name).upper()
        mp_enum = getattr(unreal.MaterialProperty, f"MP_{{snake}}", unreal.MaterialProperty.MP_WORLD_POSITION_OFFSET)

    mel.connect_material_property(custom, "", mp_enum)
    mel.recompile_material(mat)


def _create_material_instance(spec: dict) -> None:
    factory = unreal.MaterialInstanceConstantFactoryNew()
    mi = _get_or_create_asset(spec["name"], spec["dest"], unreal.MaterialInstanceConstant, factory)
    mel = unreal.MaterialEditingLibrary

    parent = unreal.EditorAssetLibrary.load_asset(spec["parent"])
    if parent is None:
        _warn(spec["name"], f"parent material not found: {{spec['parent']}}", retry=True)
    else:
        mel.set_material_instance_parent(mi, parent)

    for p_name, val in spec.get("scalar_params", {{}}).items():
        mel.set_material_instance_scalar_parameter_value(mi, p_name, float(val))
    for p_name, rgba in spec.get("vector_params", {{}}).items():
        mel.set_material_instance_vector_parameter_value(mi, p_name, unreal.LinearColor(*rgba))


def _create_enhanced_input(spec: dict) -> None:
    dest = spec["dest"]
    imc_factory = unreal.InputMappingContext_Factory() if hasattr(unreal, "InputMappingContext_Factory") else None
    imc = _get_or_create_asset(spec["context_name"], dest, unreal.InputMappingContext, imc_factory)

    value_type_map = {{
        "Boolean": getattr(unreal.InputActionValueType, "BOOLEAN", None),
        "Axis1D": getattr(unreal.InputActionValueType, "AXIS1D", None),
        "Axis2D": getattr(unreal.InputActionValueType, "AXIS2D", None),
        "Axis3D": getattr(unreal.InputActionValueType, "AXIS3D", None),
    }}

    for act_spec in spec.get("actions", []):
        ia_factory = unreal.InputAction_Factory() if hasattr(unreal, "InputAction_Factory") else None
        ia = _get_or_create_asset(act_spec["name"], dest, unreal.InputAction, ia_factory)
        vtype_enum = value_type_map.get(act_spec["value_type"])
        if vtype_enum is not None:
            ia.set_editor_property("value_type", vtype_enum)

        if hasattr(imc, "unmap_all_keys_from_action"):
            imc.unmap_all_keys_from_action(ia)
        for key_name in act_spec.get("keys", []):
            key_obj = unreal.Key()
            key_obj.set_editor_property("key_name", key_name)
            imc.map_key(ia, key_obj)


def _create_data_only_blueprint(spec: dict) -> None:
    parent_cls = unreal.load_class(None, spec["parent_class"])
    if parent_cls is None:
        raise RuntimeError(f"[ueforge] Could not load parent_class: {{spec['parent_class']}}")

    factory = unreal.BlueprintFactory()
    factory.set_editor_property("parent_class", parent_cls)
    bp = _get_or_create_asset(spec["name"], spec["dest"], unreal.Blueprint, factory)

    generated_cls = bp.generated_class() if hasattr(bp, "generated_class") else None
    cdo = unreal.get_default_object(generated_cls) if generated_cls is not None else None
    if cdo is not None:
        for prop_name, prop_val in spec.get("properties", {{}}).items():
            if isinstance(prop_val, str) and prop_val.startswith("/Game/"):
                loaded = unreal.EditorAssetLibrary.load_asset(prop_val)
                if loaded is not None:
                    prop_val = loaded
            cdo.set_editor_property(prop_name, prop_val)

    if hasattr(unreal, "KismetEditorUtilities") and hasattr(unreal.KismetEditorUtilities, "compile_blueprint"):
        unreal.KismetEditorUtilities.compile_blueprint(bp)
    elif hasattr(unreal, "BlueprintEditorLibrary") and hasattr(unreal.BlueprintEditorLibrary, "compile_blueprint"):
        unreal.BlueprintEditorLibrary.compile_blueprint(bp)


def _register_skeleton_slot(skeleton, skeleton_path: str, slot_name: str) -> None:
    if not slot_name or slot_name == "DefaultSlot" or skeleton is None:
        return
    try:
        if hasattr(unreal, "AnimationLibrary") and hasattr(unreal.AnimationLibrary, "add_slot_to_skeleton"):
            unreal.AnimationLibrary.add_slot_to_skeleton(skeleton, slot_name)
        else:
            skeleton.add_slot_group_name(slot_name)
        TOUCHED.append(skeleton_path)
    except Exception as exc:
        _warn(slot_name, f"add this slot to the skeleton by hand: {{exc}}")


def _create_anim_montage(spec: dict) -> None:
    skel = unreal.EditorAssetLibrary.load_asset(spec["skeleton"])
    if skel is None:
        raise RuntimeError(f"AnimMontage skeleton not found: {{spec['skeleton']}}")
    seq = unreal.EditorAssetLibrary.load_asset(spec["sequence"])
    if seq is None:
        raise RuntimeError(f"AnimMontage sequence not found: {{spec['sequence']}}")

    name = spec["name"]
    slot_name = spec.get("slot_name", "DefaultSlot")
    _register_skeleton_slot(skel, spec["skeleton"], slot_name)

    factory = unreal.AnimMontageFactory()
    _try_set(factory, "target_skeleton", skel, name)
    _try_set(factory, "source_animation", seq, name)
    montage = _get_or_create_asset(name, spec["dest"], unreal.AnimMontage, factory)

    for prop_name in ("blend_in", "blend_out"):
        try:
            blend = montage.get_editor_property(prop_name)  # FAlphaBlend
            blend.set_editor_property("blend_time", float(spec[prop_name]))
            montage.set_editor_property(prop_name, blend)
        except Exception as exc:
            _warn(name, f"could not set {{prop_name}}: {{exc}}")
    if slot_name != "DefaultSlot":
        try:
            tracks = montage.get_editor_property("slot_anim_tracks")
            track = tracks[0]
            track.set_editor_property("slot_name", slot_name)
            tracks[0] = track
            montage.set_editor_property("slot_anim_tracks", tracks)
        except Exception as exc:
            _warn(name, f"assign slot '{{slot_name}}' by hand: {{exc}}")
    if spec.get("loop"):
        _warn(name, "looping is not applied; set it on the montage sections by hand")


def _create_anim_blueprint(spec: dict) -> None:
    parent_cls = unreal.load_class(None, spec["parent_class"])
    if parent_cls is None:
        raise RuntimeError(f"[ueforge] Could not load AnimBlueprint parent_class: {{spec['parent_class']}}")
    skel = unreal.EditorAssetLibrary.load_asset(spec["skeleton"])
    if skel is None:
        raise RuntimeError(f"[ueforge] AnimBlueprint skeleton not found: {{spec['skeleton']}}")

    _register_skeleton_slot(skel, spec["skeleton"], spec.get("default_slot", "DefaultSlot"))
    for layer in spec.get("layers", []):
        _register_skeleton_slot(skel, spec["skeleton"], layer.get("slot_name", ""))

    factory = unreal.AnimBlueprintFactory()
    if hasattr(factory, "set_editor_property"):
        factory.set_editor_property("parent_class", parent_cls)
        factory.set_editor_property("target_skeleton", skel)

    abp = _get_or_create_asset(spec["name"], spec["dest"], unreal.AnimBlueprint, factory)
    generated_cls = abp.generated_class() if hasattr(abp, "generated_class") else None
    cdo = unreal.get_default_object(generated_cls) if generated_cls is not None else None
    if cdo is not None:
        for prop_name, prop_val in spec.get("properties", {{}}).items():
            if isinstance(prop_val, str) and prop_val.startswith("/Game/"):
                loaded = unreal.EditorAssetLibrary.load_asset(prop_val)
                if loaded is None:
                    _warn(spec["name"], f"asset not found: {{prop_val}}", retry=True)
                    continue
                prop_val = loaded
            _try_set(cdo, prop_name, prop_val, spec["name"])
        if spec.get("layers"):
            _try_set(cdo, "AnimationLayerConfigs", spec["layers"], spec["name"])

    if hasattr(unreal, "KismetEditorUtilities") and hasattr(unreal.KismetEditorUtilities, "compile_blueprint"):
        unreal.KismetEditorUtilities.compile_blueprint(abp)
    elif hasattr(unreal, "BlueprintEditorLibrary") and hasattr(unreal.BlueprintEditorLibrary, "compile_blueprint"):
        unreal.BlueprintEditorLibrary.compile_blueprint(abp)


def _resolve_ue_value(val, subject: str):
    if isinstance(val, str) and val.startswith("/Game/"):
        loaded = unreal.EditorAssetLibrary.load_asset(val)
        if loaded is None:
            _warn(subject, f"asset not found: {{val}}", retry=True)
        return loaded
    if isinstance(val, list):
        return [_resolve_ue_value(v, subject) for v in val]
    if isinstance(val, dict):
        return {{k: _resolve_ue_value(v, subject) for k, v in val.items()}}
    return val


def _create_sound_attenuation(spec: dict) -> None:
    factory = unreal.SoundAttenuationFactory() if hasattr(unreal, "SoundAttenuationFactory") else None
    name = spec["name"]
    sa = _get_or_create_asset(name, spec["dest"], unreal.SoundAttenuation, factory)
    try:
        settings = sa.get_editor_property("attenuation")
    except Exception as exc:
        _warn(name, f"attenuation settings are not accessible: {{exc}}")
        return
    _try_set(settings, "spatialize", bool(spec.get("spatialize", True)), name)
    _try_set(settings, "falloff_distance", float(spec.get("falloff_distance", 4500.0)), name)
    shape = str(spec.get("attenuation_shape", "Sphere"))
    shape_enum = getattr(getattr(unreal, "AttenuationShape", None), shape.upper(), None)
    if shape_enum is None:
        _warn(name, f"unknown attenuation_shape '{{shape}}'")
    else:
        _try_set(settings, "attenuation_shape", shape_enum, name)
    radius = float(spec.get("inner_radius", 400.0))
    _try_set(settings, "attenuation_shape_extents", unreal.Vector(radius, 0.0, 0.0), name)
    _try_set(sa, "attenuation", settings, name)


def _enum_value(enum_cls, name: str):
    """Editor Python renames `CannonImpactWood` to `CANNON_IMPACT_WOOD`; match either form."""
    wanted = name.replace("_", "").lower()
    for attr in dir(enum_cls):
        if attr.isupper() and attr.replace("_", "").lower() == wanted:
            return getattr(enum_cls, attr)
    return None


def _build_map(entries: dict, types: list, subject: str) -> dict:
    """Turn a manifest table into {{EnumValue: Struct}} for a TMap property."""
    enum_cls = getattr(unreal, types[0], None)
    struct_cls = getattr(unreal, types[1], None)
    if enum_cls is None or struct_cls is None:
        _warn(subject, f"{{types[0]}} / {{types[1]}} are not exposed to editor Python (BlueprintType)",
              retry=True)
        return {{}}
    table = {{}}
    for key, fields in entries.items():
        value = _enum_value(enum_cls, key)
        if value is None:
            _warn(subject, f"'{{key}}' is not a value of {{types[0]}}", retry=True)
            continue
        struct = struct_cls()
        for field_name, field_value in fields.items():
            _try_set(struct, field_name, _resolve_ue_value(field_value, subject), f"{{subject}}.{{key}}")
        table[value] = struct
    return table


def _create_data_asset(spec: dict) -> None:
    asset_cls = unreal.load_class(None, spec["asset_class"])
    if asset_cls is None:
        raise RuntimeError(f"Could not load DataAsset class: {{spec['asset_class']}}")

    factory = unreal.DataAssetFactory() if hasattr(unreal, "DataAssetFactory") else None
    if factory is not None:
        _try_set(factory, "data_asset_class", asset_cls, spec["name"])

    da = _get_or_create_asset(spec["name"], spec["dest"], asset_cls, factory)
    for prop_name, prop_val in spec.get("properties", {{}}).items():
        subject = f"{{spec['name']}}.{{prop_name}}"
        types = spec.get("map_types", {{}}).get(prop_name)
        if types and isinstance(prop_val, dict):
            resolved = _build_map(prop_val, types, subject)
            if not resolved:
                continue
        else:
            resolved = _resolve_ue_value(prop_val, subject)
        _try_set(da, prop_name, resolved, spec["name"])


def scaffold_all() -> dict:
    to_save = set()
    counts = {{
        "materials": 0,
        "enhanced_input": 0,
        "blueprints": 0,
        "anim_montages": 0,
        "anim_blueprints": 0,
        "sound_attenuations": 0,
        "data_assets": 0,
    }}

    makers = {{"mpc": _create_mpc, "custom_hlsl": _create_custom_hlsl_material,
              "material_instance": _create_material_instance}}
    steps = [("materials", "name", lambda s: makers[s["kind"]](s)),
             ("enhanced_input", "context_name", _create_enhanced_input),
             ("blueprints", "name", _create_data_only_blueprint),
             ("anim_montages", "name", _create_anim_montage),
             ("anim_blueprints", "name", _create_anim_blueprint),
             ("sound_attenuations", "name", _create_sound_attenuation),
             ("data_assets", "name", _create_data_asset)]
    for section, name_key, make in steps:
        for spec in SPEC.get(section, []):
            CURRENT["key"] = spec["key"]
            TOUCHED.clear()
            try:
                make(spec)
                counts[section] += 1
                to_save.update(TOUCHED)
            except Exception as exc:  # One broken entry must not stop the rest
                FAILED.add(spec["key"])
                ERRORS.append(f"{{spec[name_key]}}: {{exc}}")
                unreal.log_error(f"[ueforge] {{spec[name_key]}}: {{exc}}")

    for path in sorted(to_save):  # Only the assets of this run, not everything next to them
        unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False)

    _write_report({{"counts": counts, "failed": sorted(FAILED), "retry": sorted(RETRY),
                   "warned": sorted(WARNED), "warnings": WARNINGS, "errors": ERRORS}})
    unreal.log(f"[ueforge] Scaffold complete: {{counts}}, {{len(WARNINGS)}} warning(s), {{len(ERRORS)}} error(s).")
    return counts


def _write_report(report: dict) -> None:
    folder = os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_saved_dir()), "ueforge")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "scaffold_report.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)


if __name__ == "__main__":
    scaffold_all()
'''


class UE5ScaffoldService:
    def __init__(
        self, executor: CommandExecutor, toolchain: ToolchainLocator, state_store: Optional[StateStore] = None
    ) -> None:
        self._executor = executor
        self._toolchain = toolchain
        self._state = state_store or JsonFileStateStore()

    def pending(self, manifest: Manifest, force: bool = False) -> Dict[str, Any]:
        """The scaffold payload reduced to entries that changed, never succeeded, or are gone from Content."""
        payload = _serialize_scaffolding(manifest)
        if force:
            return payload
        state = self._state.load(manifest.root)
        content = (manifest.root / manifest.uproject).resolve().parent / "Content"
        dirty: Set[str] = set()
        rebuilt_collections: Set[str] = set()
        # Collections first: rewriting one gives its parameters new ids, so its materials must follow.
        for section in SECTIONS:
            for spec in sorted(payload[section], key=lambda s: s.get("kind") != "mpc"):
                changed = state.get(spec["key"], {}).get("scaffold_hash") != _entry_hash(spec)
                if changed or _missing_on_disk(content, spec) or spec.get("mpc_path") in rebuilt_collections:
                    dirty.add(spec["key"])
                    if spec.get("kind") == "mpc":
                        rebuilt_collections.add(_asset_paths(spec)[0])
        return {k: [s for s in v if s["key"] in dirty] if k in SECTIONS else v for k, v in payload.items()}

    def _record(self, manifest: Manifest, payload: Dict[str, Any], report: Path, strict: bool) -> None:
        if not report.is_file():
            return
        data = json.loads(report.read_text(encoding="utf-8"))
        unfinished = {*data.get("failed", []), *data.get("retry", [])}
        if strict:
            unfinished.update(data.get("warned", []))
        state = self._state.load(manifest.root)
        for section in SECTIONS:
            for spec in payload[section]:
                if spec["key"] in unfinished:
                    state.pop(spec["key"], None)
                else:
                    state[spec["key"]] = {"scaffold_hash": _entry_hash(spec), "skeleton": spec.get("skeleton", "")}
        self._state.save(manifest.root, state)

    def emit_script(
        self, manifest: Manifest, output_path: Optional[Path] = None, payload: Optional[Dict[str, Any]] = None
    ) -> Path:
        script_text = render_ue5_scaffold_script(manifest, payload)
        if output_path is None:
            cache_dir = get_cache_dir(manifest.root)
            cache_dir.mkdir(parents=True, exist_ok=True)
            target_path = cache_dir / GENERATED_SCAFFOLD_SCRIPT_NAME
        else:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            target_path = output_path

        target_path.write_text(script_text, encoding="utf-8")
        return target_path

    def scaffold(
        self,
        manifest: Manifest,
        emit_only: bool = False,
        output_path: Optional[Path] = None,
        unreal_cmd: Optional[str] = None,
        strict: bool = False,
        force: bool = False,
    ) -> Optional[Path]:
        """Create the changed entries. `emit_only` writes a script for every entry instead, because it
        may run on a machine whose state is unknown here. Returns None when there was nothing to do."""
        if emit_only:
            script_path = self.emit_script(manifest, output_path=output_path)
            print(f"[ueforge] Emitted UE5 scaffold script -> {script_path}")
            return script_path

        if not manifest.uproject:
            raise RuntimeError("Manifest [project].uproject is empty; cannot launch UnrealEditor-Cmd.")

        payload = self.pending(manifest, force=force)
        changed = sum(len(payload[section]) for section in SECTIONS)
        total = sum(len(getattr(manifest, section)) for section in SECTIONS)
        print(f"[ueforge] UE5 scaffold: {changed} changed, {total - changed} up to date")
        if not changed:
            return None

        editor_bin = unreal_cmd or self._toolchain.find_unreal_editor_cmd()
        if not editor_bin:
            raise RuntimeError(
                "UnrealEditor-Cmd not found. Install UE5, set UE_ROOT / UEFORGE_UNREAL_EDITOR_CMD, "
                "or run with --emit-only to generate the portable scaffolding script."
            )

        script_path = self.emit_script(manifest, output_path=output_path, payload=payload)
        print(f"[ueforge] Emitted UE5 scaffold script -> {script_path}")
        uproject_abs = (manifest.root / manifest.uproject).resolve()
        cmd = [
            editor_bin,
            str(uproject_abs),
            f"-ExecutePythonScript={script_path.resolve()}",
            "-unattended",
            "-nop4",
            "-nosplash",
            "-nullrhi",
        ]
        report = report_path(manifest.root, manifest.uproject, "scaffold")
        report.unlink(missing_ok=True)
        print(f"[ueforge] Running UE5 scaffold: {' '.join(cmd)}")
        rc = self._executor.run(cmd, cwd=manifest.root)
        self._record(manifest, payload, report, strict)  # Also after a bad exit: a report means it finished
        if rc != 0:
            raise RuntimeError(f"UnrealEditor-Cmd scaffold failed with exit code {rc}")
        read_report(report, strict=strict)
        return script_path
