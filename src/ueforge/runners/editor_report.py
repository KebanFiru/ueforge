"""Report channel between a generated editor script and ueforge.

UnrealEditor-Cmd can exit 0 after a Python error, so each script writes what happened to
`<project>/Saved/ueforge/<kind>_report.json` and ueforge treats a missing report as a failure.
"""

from __future__ import annotations

import json
from pathlib import Path


def report_path(root: Path, uproject: str, kind: str) -> Path:
    return (root / uproject).resolve().parent / "Saved" / "ueforge" / f"{kind}_report.json"


def read_report(path: Path, strict: bool = False) -> dict:
    """Print the warnings, raise on errors (or on warnings when strict), return the report."""
    if not path.is_file():
        raise RuntimeError(
            f"The editor script did not report back ({path} is missing). "
            "It most likely stopped on an error: check the Unreal log."
        )
    report = json.loads(path.read_text(encoding="utf-8"))
    for warning in report.get("warnings", []):
        print(f"[ueforge] Warning: {warning}")
    errors = list(report.get("errors", []))
    if strict:
        errors += report.get("warnings", [])
    if errors:
        raise RuntimeError("The editor script reported problems:\n  " + "\n  ".join(errors))
    return report
