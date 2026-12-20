# ueforge

**CMake-like declarative, incremental Blender → Unreal Engine 5 asset & build pipeline.**

Zero external dependencies — pure Python 3.11+ standard library. Designed for **split environments**: author code, scripts, and specs on **Linux/macOS/CI** without UE5 or Blender installed, and build/import incrementally on **Windows (or a UE5 build node)** using a single portable manifest (`ueforge.toml`).

---

## Why ueforge?

- **Dynamic discovery (no hardcoded asset lists):** Use glob rules in `ueforge.toml`. Drop a new `generate_*.py` folder into your repo and `ueforge` discovers it automatically.
- **Incremental SHA-256 caching (`.ueforge/state.json`):** Tracks each target's script, `shared_deps` (e.g. `_blender_utils.py`, `_STYLE_GUIDE.md`), profile settings, and exported `.fbx`/`.glb` files. Only `DIRTY` targets are rebuilt or re-imported.
- **Split-environment friendly:**
  - On **Linux / CI** (no UE5): `ueforge doctor`, `ueforge plan`, `ueforge verify`, `ueforge sync-ue5 --emit-only`.
  - On **Windows / UE5 Editor**: `ueforge build-assets`, `ueforge sync-ue5` (or run the generated standalone `.ueforge/generated_ue5_import.py` directly inside UE5 Editor!).
- **Strict collision & destination checks:** Catches duplicate UE5 destination paths, missing `uproject` files, invalid profiles, and broken glob rules before you ever launch Unreal.

---

## Quick Start

```bash
# Install editable (or run via PYTHONPATH=src python3 -m ueforge)
pip install -e .

# 1. Inspect available tools (blender, UnrealEditor-Cmd, cmake, ctest)
ueforge doctor

# 2. Scaffold a new ueforge.toml in any project
ueforge init

# 3. Dynamically discover targets and compute incremental plan (.ueforge/plan.json)
ueforge plan

# 4. Validate manifest rules, profiles, and target paths
ueforge verify

# 5. Build dirty Blender assets (headless)
ueforge build-assets --dry-run
ueforge build-assets

# 6. Emit portable UE5 Python import script (works without UE5 installed)
ueforge sync-ue5 --emit-only

# 7. Import dirty targets into UE5 (headless UnrealEditor-Cmd)
ueforge sync-ue5
```

---

## Manifest Schema (`ueforge.toml` or `ueforge.json`)

```toml
[project]
name = "MyPirateGame"
uproject = "ue5/MyPirateGame.uproject"
assets_root = "agents/assets"
shared_deps = [
    "agents/assets/_blender_utils.py",
    "agents/assets/_STYLE_GUIDE.md",
]

[profiles.static_mesh]
import_as_skeletal = false
auto_generate_collision = false
combine_meshes = false
import_uniform_scale = 1.0
import_materials = true
import_textures = false

[profiles.skeletal_mesh]
import_as_skeletal = true
create_physics_asset = true
import_animations = false
import_uniform_scale = 1.0
import_materials = true
import_textures = false

# Higher `priority` rules override earlier matching rules for the same script.
[[rules]]
name = "ships"
script_glob = "agents/assets/ships/*/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Assets/Ships/{asset_name_pascal}"
profile = "static_mesh"
priority = 10

[[rules]]
name = "characters"
script_glob = "agents/assets/characters/*/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Assets/Characters/{asset_name_pascal}"
profile = "skeletal_mesh"
priority = 10

[[rules]]
name = "floating_island_chaos"
script_glob = "agents/assets/world/floating_destructible_island/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Assets/World/FloatingIsland"
profile = "chaos_source"
priority = 50
```

### Supported Template Variables in `ue5_dest`
- `{asset_name}` — parent folder name (e.g. `brigantine`)
- `{asset_name_pascal}` — PascalCase folder name (e.g. `Brigantine`, `CannonStandard`)
- `{category}` — rule name (e.g. `ships`)
- `{script_stem}` — generator script stem (e.g. `generate_brigantine`)

---

## Architecture

```text
ueforge.toml ──► manifest.py ──► Dynamic Glob Discovery + Profile Resolution
                                        │
                                        ▼
                   planner.py ──► SHA-256 Incremental State (.ueforge/state.json)
                                        │
                        ┌───────────────┴───────────────┐
                        ▼                               ▼
               blender_runner.py                ue5_generator.py
             (dirty scripts only)        (.ueforge/generated_ue5_import.py
                                           + optional UnrealEditor-Cmd)
```

---

## Running Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

---

## License

MIT — see [LICENSE](LICENSE).
