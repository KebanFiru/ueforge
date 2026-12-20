"""Runs declarative `[[tests]]` hooks from ueforge.toml (`ueforge test`)."""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass, field
from typing import List

from ueforge.manifest import Manifest, TestHook


@dataclass
class TestHookResult:
    name: str
    passed: bool
    returncode: int
    duration_sec: float


@dataclass
class TestRunSummary:
    passed: int = 0
    failed: int = 0
    results: List[TestHookResult] = field(default_factory=list)


def run_test_hooks(
    manifest: Manifest,
    name_filter: str = "",
    dry_run: bool = False,
) -> TestRunSummary:
    summary = TestRunSummary()
    hooks: List[TestHook] = [
        h for h in manifest.tests
        if not name_filter or name_filter.lower() in h.name.lower()
    ]

    if not hooks:
        print("[ueforge] No matching [[tests]] hooks found in manifest.")
        return summary

    for hook in hooks:
        cwd = (manifest.root / hook.cwd).resolve()
        if dry_run:
            print(f"[DRY-RUN] ({cwd}) {hook.command}")
            summary.passed += 1
            summary.results.append(TestHookResult(hook.name, True, 0, 0.0))
            continue

        print(f"[ueforge] Running test hook '{hook.name}' in {cwd} ...")
        t0 = time.monotonic()
        proc = subprocess.run(hook.command, shell=True, cwd=str(cwd), check=False)
        elapsed = time.monotonic() - t0
        ok = proc.returncode == 0

        if ok:
            summary.passed += 1
            print(f"  [PASS] {hook.name} ({elapsed:.2f}s)")
        else:
            summary.failed += 1
            print(f"  [FAIL] {hook.name} (exit {proc.returncode}, {elapsed:.2f}s)")

        summary.results.append(TestHookResult(hook.name, ok, proc.returncode, elapsed))

    print(f"[ueforge] Tests summary: {summary.passed} passed, {summary.failed} failed.")
    return summary
