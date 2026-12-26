"""Spot scaffolding entries that would come out empty or unusable inside the editor."""

from __future__ import annotations

from typing import Any, List

from ueforge.domain.models import Manifest
from ueforge.preflight.cpp_decls import CppDecls
from ueforge.preflight.report import ERROR, INFO, WARNING, Finding


def check_scaffold(manifest: Manifest, decls: CppDecls) -> List[Finding]:
    findings: List[Finding] = []

    def add(severity: str, subject: str, message: str) -> None:
        findings.append(Finding(severity, "scaffold", subject, message))

    for blueprint in manifest.anim_blueprints:
        add(WARNING, blueprint.name,
            "AnimBlueprint is created as an empty shell: its AnimGraph has no state or slot nodes, "
            "so nothing animates until someone wires it or C++ plays the clips")
    for montage in manifest.anim_montages:
        if montage.loop:
            add(WARNING, montage.name, "`loop` cannot be set through editor Python and is not applied")
    for context in manifest.enhanced_input:
        for action in context.actions:
            if action.value_type != "Boolean" and len(action.keys) > 1:
                add(INFO, f"{context.context_name}.{action.name}",
                    f"{action.value_type} action maps several keys without modifiers (negate/swizzle), "
                    "so they all push the same way unless code remaps them")

    for asset in manifest.data_assets:
        if not decls.properties:
            add(INFO, asset.name, "no C++ headers found: table fields were not validated")
            continue
        type_name = decls.find_type(asset.asset_class.rsplit(".", 1)[-1])
        if type_name is None:
            add(ERROR, asset.name, f"asset_class {asset.asset_class} is not declared in the project headers")
            continue
        for prop, value in asset.properties.items():
            _check_property(add, decls, asset.name, type_name, prop, value)
    return findings


def _check_property(add, decls: CppDecls, asset: str, type_name: str, prop: str, value: Any) -> None:
    if prop not in decls.properties[type_name]:
        add(ERROR, f"{asset}.{prop}", f"{type_name} has no UPROPERTY named {prop}")
        return
    if not isinstance(value, dict):
        return
    types = decls.map_types(type_name, prop)
    if types is None:
        add(WARNING, f"{asset}.{prop}", "nested tables can only be applied to TMap<Enum, Struct> properties")
        return
    key_type, value_type = types
    keys = decls.enums.get(key_type)
    fields = decls.properties.get(value_type)
    for key, entry in value.items():
        if keys is not None and key not in keys:
            add(ERROR, f"{asset}.{prop}.{key}", f"not a value of {key_type}")
        if fields is not None and isinstance(entry, dict):
            for name in entry:
                if name not in fields:
                    add(ERROR, f"{asset}.{prop}.{key}", f"{value_type} has no field {name}")
    if keys is not None:
        missing = [k for k in keys if k not in value]
        if missing:
            shown = ", ".join(missing[:5]) + (" ..." if len(missing) > 5 else "")
            add(INFO, f"{asset}.{prop}", f"{len(missing)} of {len(keys)} {key_type} values have no entry: {shown}")
