"""JSON file-backed StateStore implementation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict


CACHE_DIR_NAME = ".ueforge"
STATE_FILE_NAME = "state.json"
PLAN_FILE_NAME = "plan.json"
SCHEMA_VERSION = 3


def get_cache_dir(root: Path) -> Path:
    return root / CACHE_DIR_NAME


class JsonFileStateStore:
    def load(self, root: Path) -> Dict[str, Dict[str, Any]]:
        state_path = get_cache_dir(root) / STATE_FILE_NAME
        if not state_path.exists():
            return {}
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema_version") == SCHEMA_VERSION:
            return data.get("targets", {})
        return {}

    def save(self, root: Path, targets_state: Dict[str, Dict[str, Any]]) -> Path:
        cache_dir = get_cache_dir(root)
        cache_dir.mkdir(parents=True, exist_ok=True)
        state_path = cache_dir / STATE_FILE_NAME
        payload = {"schema_version": SCHEMA_VERSION, "targets": targets_state}
        state_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return state_path
