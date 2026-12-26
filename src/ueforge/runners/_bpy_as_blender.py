"""Stands in for the Blender executable when only the `bpy` Python module is installed.

    python _bpy_as_blender.py --background [file.blend] --python-exit-code 1 --python script.py -- args

Understands the arguments ueforge passes; `sys.argv` looks to the script as it does inside Blender.
"""

from __future__ import annotations

import runpy
import sys
import traceback

import bpy  # noqa: F401  Has to come first: it makes bmesh, mathutils and the rest importable


def main() -> int:
    own = sys.argv[1 : sys.argv.index("--")] if "--" in sys.argv else sys.argv[1:]
    exit_code, script, blend = 0, None, None
    args = iter(own)
    for arg in args:
        if arg == "--python-exit-code":
            exit_code = int(next(args))
        elif arg == "--python":
            script = next(args)
        elif not arg.startswith("-"):
            blend = arg
    if blend:
        bpy.ops.wm.open_mainfile(filepath=blend)
    if script:
        try:
            runpy.run_path(script, run_name="__main__")
        except Exception:  # As in Blender, SystemExit from the script keeps its own code
            traceback.print_exc()
            return exit_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
