"""Small, forgiving reader for the Unreal C++ declarations that manifests refer to.

It is not a C++ parser: it finds UENUM values, USTRUCT / UCLASS properties and class names well
enough to validate data-asset tables and /Script/ paths without the engine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_ENUM = re.compile(r"\benum\s+class\s+(E\w+)\s*(?::\s*\w+)?\s*\{(.*?)\}", re.S)
_TYPE = re.compile(r"\b(class|struct)\s+(?:\w+_API\s+)?([AUF]\w+)\s*(?:final\s*)?(?::[^{;]*)?\{")
_PROPERTY = re.compile(r"UPROPERTY\s*\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)\s*([^;=({]+?)\s+(\w+)\s*(?:=[^;]*|\{[^}]*\})?;")
_MAP = re.compile(r"^TMap\s*<\s*(\w+)\s*,\s*(\w+)\s*>$")


def strip_comments(text: str) -> str:
    return _COMMENTS.sub(" ", text)


@dataclass
class CppDecls:
    enums: Dict[str, List[str]] = field(default_factory=dict)
    properties: Dict[str, Dict[str, str]] = field(default_factory=dict)  # type name -> {property: C++ type}

    def find_type(self, script_name: str) -> Optional[str]:
        """Map an Unreal script name (without the A/U/F prefix) to the declared C++ type."""
        for prefix in ("A", "U", "F"):
            if prefix + script_name in self.properties:
                return prefix + script_name
        return None

    def map_types(self, type_name: str, prop: str) -> Optional[Tuple[str, str]]:
        cpp_type = self.properties.get(type_name, {}).get(prop, "")
        match = _MAP.match(cpp_type.strip())
        return (match[1], match[2]) if match else None


def _body_after(text: str, open_end: int) -> str:
    depth, i = 1, open_end
    while depth and i < len(text):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    return text[open_end : i - 1]


def read_decls(source_dirs: Iterable[Path]) -> CppDecls:
    decls = CppDecls()
    for source_dir in source_dirs:
        for header in sorted(source_dir.rglob("*.h")):
            text = strip_comments(header.read_text(encoding="utf-8", errors="replace"))
            for name, body in _ENUM.findall(text):
                body = re.sub(r"UMETA\s*\([^)]*\)", "", body)
                decls.enums[name] = [v.split("=")[0].strip() for v in body.split(",") if v.strip()]
            for match in _TYPE.finditer(text):
                body = _body_after(text, match.end())
                decls.properties[match[2]] = {prop: cpp.strip() for cpp, prop in _PROPERTY.findall(body)}
    return decls
