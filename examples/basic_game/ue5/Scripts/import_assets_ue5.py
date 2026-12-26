"""Imports the assets that changed since the last import, from inside the Unreal editor.

    UnrealEditor-Cmd MyGame.uproject -ExecutePythonScript=<path to this file> -unattended -nosplash -nullrhi

The editor's Python needs ueforge: install it there, or add its folder to `sys.path`.
Outside the editor, `--emit-only` writes an import script for every asset instead.
"""

import runpy
import sys
from pathlib import Path

from ueforge.cli import create_default_container
from ueforge.planning import save_plan
from ueforge.runners.editor_report import report_path


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    container = create_default_container()
    importer = container.ue5_importer
    manifest = container.loader.load(root / "ueforge.toml")
    plan = container.planner.create_plan(manifest, container.resolver.resolve(manifest))
    save_plan(root, plan)

    if "--emit-only" in sys.argv:
        print(f"[ueforge] Wrote {importer.emit_script(plan, include_missing=True)}")
        return

    pending = importer.pending(plan)
    print(f"[ueforge] {pending.total_targets} of {plan.total_targets} targets changed")
    if pending.targets:
        script = importer.emit_script(pending)
        report_path(root, plan.uproject, "import").unlink(missing_ok=True)
        runpy.run_path(str(script), run_name="__main__")
        importer.record_import(pending)  # So that the next run skips what was imported now


if __name__ == "__main__":
    main()
