"""Default subprocess-backed CommandExecutor implementation."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Sequence


class SubprocessExecutor:
    def run(self, cmd: Sequence[str], cwd: Path) -> int:
        proc = subprocess.run(list(cmd), cwd=str(cwd), check=False)
        return proc.returncode

    def run_captured(self, cmd: Sequence[str], cwd: Path) -> tuple[int, str]:
        proc = subprocess.run(list(cmd), cwd=str(cwd), check=False, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        return proc.returncode, proc.stdout + proc.stderr

    def run_shell(self, command: str, cwd: Path) -> int:
        proc = subprocess.run(command, shell=True, cwd=str(cwd), check=False)
        return proc.returncode
