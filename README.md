# ueforge

**CMake-like declarative, incremental Blender → Unreal Engine 5 asset & build pipeline.**

Zero external dependencies — pure Python 3.11+ standard library. Designed for **split environments**: author code, scripts, `.blend` files, and specs on **Linux/macOS/CI** without UE5 or Blender installed, and build/import incrementally on **Windows (or a UE5 build node)** using a single portable manifest (`ueforge.toml`).

---

## Why ueforge?

- **Supports real artist & procedural workflows:**
  - `blend_glob` — Artist-authored `.blend` files exported headlessly using ueforge's built-in exporter (`_blend_export_helper.py`).
  - `script_glob` — Procedural Blender Python (`bpy`) generator scripts (`generate_*.py`).
  - `fbx_glob` — Raw `.fbx` files imported incrementally into UE5 without launching Blender.
- **Dynamic discovery (no hardcoded asset lists):** Drop a new asset folder or `.blend` file into your repo and `ueforge` discovers it automatically.
- **Incremental SHA-256 caching (`.ueforge/state.json`):** Tracks each target's source file, `shared_deps`, profile settings, and exported `.fbx` files. Only `DIRTY` targets are rebuilt or re-imported.
- **Built-in test runner (`ueforge test`):** Executes declarative `[[tests]]` hooks (e.g. CMake + CTest C++ core tests) with filtering and dry-run support.
- **Split-environment friendly:**
  - On **Linux / CI** (no UE5): `ueforge doctor`, `ueforge plan`, `ueforge verify`, `ueforge test`, `ueforge sync-ue5 --emit-only`.
  - On **Windows / UE5 Editor**: `ueforge build-assets`, `ueforge sync-ue5` (or run `.ueforge/generated_ue5_import.py` directly inside UE5 Editor).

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

# 5. Run declared [[tests]] hooks (e.g. CMake/CTest)
ueforge test

# 6. Build dirty Blender assets (.blend or .py scripts; raw .fbx skipped automatically)
ueforge build-assets --dry-run
ueforge build-assets

# 7. Emit portable UE5 Python import script (works without UE5 installed)
ueforge sync-ue5 --emit-only

# 8. Import targets into UE5 (headless UnrealEditor-Cmd)
ueforge sync-ue5
```

---

## Manifest Schema (`ueforge.toml` or `ueforge.json`)

Each `[[rules]]` entry specifies **exactly one** source glob: `script_glob`, `blend_glob`, or `fbx_glob`.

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

# 1. Artist-authored .blend files (uses built-in headless FBX exporter)
[[rules]]
name = "props_blend"
blend_glob = "art/props/*.blend"
ue5_dest = "/Game/Assets/Props/{asset_name_pascal}"
profile = "static_mesh"
priority = 10

# 2. Procedural Blender Python generator scripts
[[rules]]
name = "ships"
script_glob = "agents/assets/ships/*/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Assets/Ships/{asset_name_pascal}"
profile = "static_mesh"
priority = 10

# 3. Raw pre-exported FBX files (no Blender step)
[[rules]]
name = "vendor_fbx"
fbx_glob = "third_party/meshes/*.fbx"
ue5_dest = "/Game/Assets/Vendor/{asset_name_pascal}"
profile = "static_mesh"
priority = 10

# Higher `priority` rules override earlier matching rules for the same source file.
[[rules]]
name = "floating_island_chaos"
script_glob = "agents/assets/world/floating_destructible_island/generate_*.py"
export_glob = "export/*.fbx"
ue5_dest = "/Game/Assets/World/FloatingIsland"
profile = "chaos_source"
priority = 50

# Declarative test hooks run by `ueforge test`
[[tests]]
name = "core_cpp"
command = "cmake -S tests -B tests/build && cmake --build tests/build && ctest --test-dir tests/build --output-on-failure"
cwd = "."
```

### Supported Template Variables in `ue5_dest`
- `{asset_name}` — parent folder name for `script_glob`, file stem for `blend_glob` / `fbx_glob`
- `{asset_name_pascal}` — PascalCase version of `{asset_name}` (e.g. `CannonStandard`)
- `{category}` — rule name (e.g. `ships`)
- `{source_stem}` (alias: `{script_stem}`) — source file stem without extension

---

## Architecture

```text
ueforge.toml ──► manifest.py ──► Dynamic Glob Discovery (.py / .blend / .fbx)
                                        │
                        ┌───────────────┼───────────────┐
                        ▼               ▼               ▼
                  planner.py     test_runner.py     doctor.py
            (SHA-256 state.json) (`ueforge test`) (toolchain check)
                        │
          ┌─────────────┴─────────────┐
          ▼                           ▼
  blender_runner.py            ue5_generator.py
(.py or .blend -> .fbx)  (.ueforge/generated_ue5_import.py
                           + optional UnrealEditor-Cmd)
```

---

## Running Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

CI runs automatically across **Ubuntu & Windows × Python 3.11, 3.12, 3.13** via [.github/workflows/ci.yml](.github/workflows/ci.yml).

---

## License

MIT — see [LICENSE](LICENSE).
