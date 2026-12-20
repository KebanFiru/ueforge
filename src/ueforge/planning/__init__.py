"""Incremental SHA-256 hashing, state persistence, and planning (SRP/DIP)."""

from ueforge.planning.hasher import sha256_file, sha256_json
from ueforge.planning.planner import IncrementalPlanner, mark_target_synced, save_plan
from ueforge.planning.state_store import (
    CACHE_DIR_NAME,
    PLAN_FILE_NAME,
    STATE_FILE_NAME,
    JsonFileStateStore,
    get_cache_dir,
)

__all__ = [
    "CACHE_DIR_NAME",
    "IncrementalPlanner",
    "JsonFileStateStore",
    "PLAN_FILE_NAME",
    "STATE_FILE_NAME",
    "get_cache_dir",
    "mark_target_synced",
    "save_plan",
    "sha256_file",
    "sha256_json",
]
