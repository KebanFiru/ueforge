# ueforge

**A declarative, incremental Blender → Unreal Engine 5 content pipeline, with checks that run before Unreal does.**

[![CI](https://github.com/KebanFiru/ueforge/actions/workflows/ci.yml/badge.svg)](https://github.com/KebanFiru/ueforge/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/ueforge?include_prereleases)](https://pypi.org/project/ueforge/)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/KebanFiru/ueforge/blob/main/LICENSE)

One manifest (`ueforge.toml`) describes your source art, how it is imported, and which editor assets
must exist. ueforge builds only what changed, generates the Unreal editor scripts, and tells you what
is broken while you are still on a machine without the engine.

- **No runtime dependencies.** Python 3.11+ standard library only.
- **Split workflow.** Author on Linux, macOS or CI; import and compile on a UE5 machine.
- **Incremental.** Building, importing, scaffolding and model checks only handle what changed (SHA-256).

## Install

```bash
pip install --pre ueforge        # alpha releases
ueforge doctor                   # shows which tools were found
```

| Tool | Needed for |
| --- | --- |
| Python 3.11+ | everything |
| Blender, or a Python 3.11 with `pip install bpy` | `build-assets`, `preview`, the model and walk checks |
| Unreal Engine 5 | `sync-ue5`, `scaffold-ue5`, `build-cpp` |

Tools are found on `PATH` and in default install folders, or set `UEFORGE_BLENDER`,
`UEFORGE_UNREAL_EDITOR_CMD`, `UEFORGE_BUILD_TOOL` or `UE_ROOT`.

## Quick start

```bash
ueforge init            # starter ueforge.toml
ueforge verify          # validate the manifest
ueforge build-assets    # .blend / bpy scripts -> FBX (changed targets only)
ueforge preflight       # find broken content without Unreal
ueforge preview         # pictures and placement checks without Unreal
ueforge sync-ue5        # import changed files into the project
ueforge scaffold-ue5    # create changed editor assets
```

The [examples](https://github.com/KebanFiru/ueforge/tree/main/examples) folder has a starter
manifest, an in-editor import script and a Windows setup script.

## Only what changed

| Stage | Runs again for |
| --- | --- |
| `build-assets` | Targets whose source, shared dependencies, profile or destination changed, or without an export |
| `sync-ue5` | Targets whose source or exports changed, or whose assets are gone from `Content/`. Animations follow their skeletal mesh |
| `scaffold-ue5` | Manifest entries that changed (including their HLSL file and C++ table types), or whose asset is gone. Materials follow their parameter collection, montages and AnimBlueprints their skeleton |
| `preview` | Scenes whose script, C++ files or meshes changed; assets as in `build-assets`, in a separate copy |
| `preflight` | Blender only measures changed FBX files; the results are judged on every run, so known problems stay reported |

When nothing changed, neither Blender nor Unreal is started. Anything that failed, or that refers to an
asset that does not exist yet, is tried again on the next run. Results are kept in `.ueforge/`, which
should not be committed. `--force` on the first three commands ignores them: use it after editing
imported assets by hand, or after a C++ change that makes a previously rejected property valid.

`build-cpp` leaves this to UnrealBuildTool, and `test` always runs every hook. The `references` and
`scaffold` checks of `preflight` read all text files each time, because they compare files with each other.

## Preflight

`preflight` catches mistakes that otherwise show up only after an import, when you press Play.

| Check | What it reports | Needs |
| --- | --- | --- |
| `references` | `/Game/...` and `/Script/...` paths your C++ asks for that nothing produces | Python |
| `scaffold` | Unknown data-asset keys and fields, AnimBlueprints that will be empty shells | Python |
| `models` | Collision meshes Unreal would ignore, static animations, unknown bones, socket names the code uses that the import may not create | Blender |
| `walk` | Places a character capsule cannot reach on foot: steep ramps, low openings, gaps | Blender |

```bash
ueforge preflight                       # all checks; exit 1 on errors
ueforge preflight --only references     # one check (repeatable)
ueforge preflight --strict --json       # for CI
```

Example output:

```text
  [ERROR  ] references /Game/Audio/SFX/SFX_Bell: nothing in the manifest produces this asset (Source/Game/Bell.cpp:41)
  [ERROR  ] walk       SM_House:attic: cannot be reached on foot (step 45 cm, slope 44.8 deg)
  [WARNING] models     Socket_Weapon_R: only an empty on skeletal mesh SK_Hero: it may not become a socket, ...
  [WARNING] scaffold   ABP_Hero: AnimBlueprint is created as an empty shell: ...
ueforge preflight - 2 error(s), 2 warning(s), 0 note(s)
```

Configure it in the manifest (every key is optional):

```toml
[preflight]
source_dirs = ["Source"]                     # default: Source/ next to the .uproject
script_globs = ["Scripts/*.py"]              # other files that mention /Game/ paths
external_assets = ["/Game/Maps/*"]           # made by hand or by your own scripts
required_assets = ["/Game/UI/WBP_Hud"]       # must exist although no literal mentions them
ignore = ["/Game/Developers/*"]
require_collision = ["SM_House*"]            # meshes that must carry UCX_ collision

[[preflight.walk]]
mesh = "SM_House"                            # an exported FBX, by name
start = [200, 0, 95]                         # Unreal centimetres, mesh space
goals = [{ name = "attic", point = [0, 100, 320] }]
radius = 34                                  # capsule; defaults follow CharacterMovement
height = 176
step_height = 45
max_slope_deg = 44.76
```

A path built at run time (`/Game/Anim/Anim_%s`) is only matched as a pattern: one matching asset
satisfies it. List every asset such code can load in `required_assets` to catch a missing one.
Without Blender, `models` and `walk` are skipped with a warning (an error if requested with `--only`).

**What it cannot tell you:** wrong Unreal API use, import behaviour, shaders, physics or looks.
The walk check is a grid approximation over one mesh's collision: it ignores other actors, jumping,
falling, crouching and swimming. Passing preflight does not replace a run in the editor.

## Preview

`preview` shows how things sit together in the game: what a character holds, what stands on a floor. A script in
your project assembles the scene from the numbers in your C++; ueforge builds the meshes, poses the skeletons,
draws the pictures and checks the placement.

```toml
[[preview]]
name = "house"
script = "scripts/preview_scenes.py"
function = "house"                   # default: the name
variants = ["Small", "Large"]        # optional: one scene each, passed as second argument
assets = ["props:*", "characters:*"] # target ids to build (see `ueforge plan`); default: all
```

```python
def house(scene, name):              # Unreal axes, centimetres, degrees
    house = f"SM_House_{name}"
    scene.place(house)
    code = scene.cpp("Source/Game/House.cpp")
    chest = scene.place("SM_Chest", code.find(r"ChestMesh->SetRelativeLocation\(<vec>"))
    scene.check_floor(chest, house)  # reports floating or sunk

    hero = scene.rig("SK_Hero").pose("Anim_Idle", location=(200, 0, 95), front=("foot_r", "ball_r"))
    sword = hero.attach("SM_Sword", "hand_r", offset=(0, 0, -10), origin=hero.rig.bone("hand_r"))
    scene.check_top(sword, 300)      # reports what reaches higher
    scene.view("side", direction=(0, 1, 0.1), width=1500)
    scene.view("inside", direction=(0, 1, 0), width=1500, cut=0)
```

```bash
ueforge preview                      # exit 1 when a check fails; pictures in .ueforge/preview/current/
ueforge preview --only large
ueforge preview --ref v1.0           # art and C++ of a commit, scenes of today
```

- `scene.cpp(...)` offers `find`, `all`, `number`, `has` and `between`. `<num>`, `<vec>` and `<rot>` stand for
  C++ literals. A value that is not found stops the scene instead of being guessed.
- `scene.cell(label)` starts a field of a labelled sheet, `views=[...]` limits an object to some pictures,
  `parent=` places relative to another item, `attach(..., upright=True)` keeps an item level.
- `check_floor(..., settles_from=150)` accepts things your game lowers onto the floor by itself.
- The scene script is run by Blender: preview only projects you trust.

It draws what your script says the code does. Physics, shaders, UI and the running game are not covered.

## Commands

| Command | Purpose |
| --- | --- |
| `init` | Write a starter manifest |
| `doctor` | Report detected tools |
| `verify` | Validate the manifest |
| `plan` | Compute the incremental plan (`.ueforge/plan.json`) |
| `build-assets` | Export changed Blender targets (`--dry-run`, `--force`, `--filter`) |
| `preflight` | Engine-free content checks |
| `preview` | Draw and check scenes (`--only`, `--ref`, `--force`, `--json`) |
| `watch` | Rebuild on save, optionally `--sync-ue5` |
| `sync-ue5` | Import changed targets (`--force`, `--filter`, `--emit-only`, `--strict`) |
| `scaffold-ue5` | Create changed editor assets (`--force`, `--emit-only`, `--strict`) |
| `build-cpp` | Call UnrealBuildTool |
| `test` | Run `[[tests]]` hooks |

`-f path/to/ueforge.toml` selects a manifest.

## Manifest

```toml
[project]
name = "MyGame"
uproject = "MyGame.uproject"
shared_deps = ["art/_common.py"]     # changing these rebuilds Blender targets

[[rules]]
name = "props"
blend_glob = "art/props/*.blend"     # or script_glob / fbx_glob / gltf_glob / audio_glob
ue5_dest = "/Game/Props/{asset_name_pascal}"
profile = "static_mesh"              # static_mesh, skeletal_mesh, animation, audio, chaos_source

[[materials]]
name = "MPC_World"
dest = "/Game/Materials"
kind = "mpc"                         # mpc, material_instance, custom_hlsl
scalar_params = { WindStrength = 1.0 }

[[enhanced_input]]
context_name = "IMC_Default"
dest = "/Game/Input"
actions = [{ name = "IA_Jump", value_type = "Boolean", keys = ["SpaceBar"] }]

[[blueprints]]
name = "BP_Door"
dest = "/Game/Blueprints"
parent_class = "/Script/MyGame.DoorActor"
properties = { OpenAngle = 90.0 }

[[data_assets]]
name = "DA_Audio"
dest = "/Game/Audio"
asset_class = "/Script/MyGame.AudioTable"
[data_assets.properties.Cues]        # TMap<EMyEvent, FMyCue>, types read from your headers
Splash = { Sound = "/Game/Audio/SFX_Splash", Volume = 0.9 }

[[tests]]
name = "core"
command = "cmake -S tests -B build && cmake --build build && ctest --test-dir build"
```

Also available: `[[anim_montages]]`, `[[anim_blueprints]]`, `[[sound_attenuations]]`, `[cpp_build]`
and `[profiles.<name>]` overrides.

## Running in the editor

Generated scripts are written to `.ueforge/` and use paths relative to the `.uproject`.
`sync-ue5` and `scaffold-ue5` run them through `UnrealEditor-Cmd` and read back
`Saved/ueforge/*_report.json`: a failed import, a missing asset or a script that never finished makes
the command fail. Properties that editor Python refuses to set are printed as warnings
(`--strict` turns them into failures). `--emit-only` always writes a script for everything, because it may
run on another machine.

Run `sync-ue5` first (skeletons), then `scaffold-ue5`, then `sync-ue5` again if your audio profile
references a sound attenuation or class that scaffolding creates. The second run only imports those sounds.

## Status and limitations

**Alpha.** Manifest handling, caching, building and preflight are covered by tests on Linux and
Windows. The generated editor scripts are tested against simulated `unreal` modules, **not yet
verified against a live engine**.

- Editor Python cannot wire Blueprint Event Graphs, AnimGraphs or state machines; keep that logic in
  C++ or wire it by hand.
- Montage looping, and in some engine versions slot assignment, must be set in the editor.
- Custom HLSL receives `WorldPos` as a large-world-coordinate value; convert it with `LWCToFloat()`.

## Development

```bash
pip install -e .
python -m unittest discover -s tests -v
```

Layout: `domain/` models, `core/` protocols and source handlers, `manifest/`, `planning/`,
`preflight/`, `preview/`, `runners/`, `infrastructure/` (processes and tool lookup) and `cli/` (composition
root). Releases are published to PyPI when a `v*` tag is pushed.

See the [changelog](https://github.com/KebanFiru/ueforge/blob/main/CHANGELOG.md).

## License

MIT, see [LICENSE](https://github.com/KebanFiru/ueforge/blob/main/LICENSE).
