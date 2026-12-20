"""Declarative [[tests]] hook runner service using injected CommandExecutor (DIP)."""

from __future__ import annotations

import time
from typing import List

from ueforge.core.protocols import CommandExecutor
from ueforge.domain.models import Manifest, TestHook, TestHookResult, TestRunSummary


class TestRunnerService:
    def __init__(self, executor: CommandExecutor) -> None:
        self._executor = executor

    def run(
        self,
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
            rc = self._executor.run_shell(hook.command, cwd=cwd)
            elapsed = time.monotonic() - t0
            ok = rc == 0

            if ok:
                summary.passed += 1
                print(f"  [PASS] {hook.name} ({elapsed:.2f}s)")
            else:
                summary.failed += 1
                print(f"  [FAIL] {hook.name} (exit {rc}, {elapsed:.2f}s)")

            summary.results.append(TestHookResult(hook.name, ok, rc, elapsed))

        print(f"[ueforge] Tests summary: {summary.passed} passed, {summary.failed} failed.")
        return summary
