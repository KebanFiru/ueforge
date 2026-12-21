# ueforge

**CMake-like declarative, incremental Blender → Unreal Engine 5 asset, scaffolding & build pipeline.**

Zero external dependencies — pure Python 3.11+ standard library. Designed for **split environments**: author code, scripts, `.blend` files, and declarative `.uasset` specs on **Linux/macOS/CI** without UE5 or Blender installed, and build/import/scaffold on **Windows (or a UE5 build node)** using a single portable manifest (`ueforge.toml`).

> **Status & Honest Scope (`v0.4.0a0`):**
> - Asset discovery, SHA-256 incremental caching, `.blend` / `bpy` / `.fbx` / `.glb` / audio (`.wav`/`.ogg`/`.flac`/`.aiff`) workflows, and `ueforge test` are verified via cross-platform unit tests & CI.
> - **`scaffold-ue5`** (Data-Only Blueprints, Enhanced Input, MPC/MI/HLSL Materials, AnimMontages, Multi-Layer AnimBlueprints, SoundAttenuations, DataAssets) and **`build-cpp`** are **alpha / mock-verified** — live Windows `UnrealEditor-Cmd.exe` verification on UE 5.4/5.5 is in progress.
> - **Intentionally out of scope:** Blueprint **Event Graph node wiring** and **AnimBP state machines** (UE5 Python does not reliably support graph wiring; keep gameplay logic in C++ and Blueprints as data-only shells).

---

## Features

- **Five asset workflows (`[[rules]]`):**
  - `blend_glob` — Artist-authored `.blend` files exported headlessly via built-in `_blend_export_helper.py`.
  - `script_glob` — Procedural Blender Python (`bpy`) generator scripts (`generate_*.py`).
  - `fbx_glob` — Raw `.fbx` files imported incrementally without launching Blender.
  - `gltf_glob` — Raw `.gltf` / `.glb` files imported via UE5 Interchange (`InterchangeManager`) without launching Blender.
  - `audio_glob` — Pre-authored or procedural `.wav`/`.ogg`/`.flac`/`.aiff` audio imported with `[profiles.audio]` (`SoundWave` volume/looping/compression/attenuation/sound_class).
- **Two-pass animation import (`[profiles.animation]`):** Imports meshes/skeletal meshes first so `USkeleton` assets exist on disk, then imports animation-only FBX clips bound to `skeleton_path`.
- **Watch mode (`ueforge watch`):** Pure-stdlib polling watcher with debounce that rebuilds only changed `.blend`/script targets and optionally refreshes/runs UE5 import.
- **Declarative UE5 `.uasset` scaffolding (`ueforge scaffold-ue5`):**
  - `[[materials]]` — Material Parameter Collections (`mpc`), Custom HLSL Materials (`custom_hlsl`), and Material Instances (`material_instance`).
  - `[[enhanced_input]]` — `InputAction` (`Boolean`, `Axis1D`, `Axis2D`, `Axis3D`) + `InputMappingContext` key bindings.
  - `[[blueprints]]` — Data-Only Blueprints from C++ parent classes with CDO property defaults (automatically loads `/Game/...` asset references).
  - `[[anim_montages]]` — `UAnimMontage` assets bound to target skeleton, sequence, slot name, and blend in/out times.
  - `[[anim_blueprints]]` — Multi-layer `UAnimBlueprint` shells bound to a C++ `AnimInstance` parent class, target skeleton, registered slot names, and `AnimationLayerConfigs` metadata.
  - `[[sound_attenuations]]` — Spatial `USoundAttenuation` presets (`inner_radius`, `falloff_distance`, `spatialize`).
  - `[[data_assets]]` — Custom `UDataAsset` instances with recursive `/Game/...` asset reference resolution (e.g. `EventCues` maps).
- **C++ compilation wrapper (`ueforge build-cpp`):** Cross-platform `UnrealBuildTool` (`Build.bat` / `Build.sh`) launcher driven by `[cpp_build]`.
- **Incremental SHA-256 caching (`.ueforge/state.json`):** Rebuilds only `DIRTY` targets when source files, `shared_deps`, profiles, or exports change.
- **Declarative test runner (`ueforge test`):** Runs `[[tests]]` hooks (e.g. CMake + CTest C++ core tests) with `--filter` and `--dry-run`.

---

## Quick Start

```bash
# Install from PyPI (use --pre while in alpha)
pip install --pre ueforge
# Or install from source:
pip install -e .

ueforge doctor                     # Inspect python, git, blender, UnrealEditor-Cmd, UBT, cmake, ctest
ueforge init                       # Scaffold a starter ueforge.toml
ueforge verify                     # Validate rules, profiles, materials, inputs, and blueprints
ueforge plan                       # Compute incremental SHA-256 plan (.ueforge/plan.json)
ueforge test                       # Run [[tests]] hooks (e.g. CMake/CTest)

ueforge build-assets --dry-run     # Preview dirty Blender builds
ueforge build-assets               # Export dirty .blend / bpy assets to FBX
ueforge watch                      # Watch .blend/script/glTF files and rebuild on save
ueforge watch --sync-ue5           # Watch, export via Blender, and import into UE5
ueforge build-cpp --dry-run        # Preview UnrealBuildTool command
ueforge build-cpp                  # Compile UE5 C++ target

ueforge sync-ue5 --emit-only       # Emit portable FBX import script (no UE5 required)
ueforge sync-ue5                   # Import assets headlessly via UnrealEditor-Cmd

ueforge scaffold-ue5 --emit-only   # Emit portable Data-Only BP / Input / Material script
ueforge scaffold-ue5               # Create/update .uasset scaffolds headlessly via UnrealEditor-Cmd
```

---

## Manifest Example (`ueforge.toml`)

```toml
[project]
name = "PirateGame"
uproject = "ue5/PirateGame.uproject"
shared_deps = ["agents/assets/_blender_utils.py"]

[cpp_build]
target = "PirateGameEditor"
platform = "Win64"
configuration = "Development"

[[rules]]
name = "props_blend"
blend_glob = "art/props/*.blend"
ue5_dest = "/Game/Assets/Props/{asset_name_pascal}"
profile = "static_mesh"

[[rules]]
name = "vendor_gltf"
gltf_glob = "art/gltf/*.glb"
ue5_dest = "/Game/Assets/Gltf/{asset_name_pascal}"
profile = "static_mesh"

[[materials]]
name = "MPC_Ocean"
dest = "/Game/Materials"
kind = "mpc"
scalar_params = { ServerOceanTime = 0.0 }

[[materials]]
name = "MI_Team_Red"
dest = "/Game/Materials"
kind = "material_instance"
parent = "/Game/Materials/M_TeamBase"
vector_params = { TintColor = [0.78, 0.20, 0.16, 1.0] }

[[enhanced_input]]
context_name = "IMC_Default"
dest = "/Game/Input"
actions = [
    { name = "IA_Move", value_type = "Axis2D", keys = ["W", "S", "A", "D"] },
    { name = "IA_Jump", value_type = "Boolean", keys = ["SpaceBar"] },
]

[[blueprints]]
name = "BP_Brigantine"
dest = "/Game/Blueprints"
parent_class = "/Script/PirateGame.ShipPawn"
properties = { TeamId = 0 }

[[tests]]
name = "core_cpp"
command = "cmake -S tests -B tests/build && cmake --build tests/build && ctest --test-dir tests/build --output-on-failure"
```

---

## Architecture (SOLID Layered Design)

```text
src/ueforge/
├── domain/          # Pure models & profiles (no IO / subprocess)
├── core/            # ISP Protocols & OCP/LSP SourceHandlerRegistry
├── manifest/        # Loader (Toml/Json parsers), TargetResolver, ManifestValidator
├── planning/        # SHA-256 hasher, JsonFileStateStore, IncrementalPlanner
├── infrastructure/  # SubprocessExecutor & SystemToolchainLocator (single source of truth)
├── runners/         # BlenderAssetBuilder, CppBuildService, TestRunnerService,
│                    # UE5ImportService, UE5ScaffoldService, WatchService
└── cli/             # ServiceContainer (Composition Root) & thin argparse router
```

## Running Tests & CI

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

CI runs across **Ubuntu & Windows × Python 3.11, 3.12, 3.13** via [.github/workflows/ci.yml](.github/workflows/ci.yml).
Releases publish automatically to **PyPI** (and manually to **TestPyPI** via `workflow_dispatch`) using OIDC Trusted Publishing in [.github/workflows/publish.yml](.github/workflows/publish.yml) when a `v*` tag is pushed.

## License

MIT — see [LICENSE](LICENSE).
