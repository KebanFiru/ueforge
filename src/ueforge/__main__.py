"""Allow running `python -m ueforge`."""

from __future__ import annotations

import sys

from ueforge.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
