# Changelog

## Unreleased

### Added
- `ueforge preview`: draws scenes assembled by a project script (`[[preview]]`) in Blender, with the values the C++
  code uses, and reports things that float, sink, reach too high or face the wrong way. `--ref` does the same for
  a git commit. Assets are built inside `.ueforge/`, never next to their sources.
- `UEFORGE_BLENDER` (and `--blender`) also accept a Python that has the `bpy` module.

## 0.6.0a0

### Added
- `scaffold-ue5 --force`.
- `examples/basic_game`: starter manifest, in-editor import script and Windows setup.

### Changed
- `sync-ue5` imports only changed targets and `scaffold-ue5` creates only changed entries. Unreal is not
  started when there is nothing to do. `--emit-only` scripts still contain everything.
- `preflight` measures only changed FBX files in Blender.
- Editor scripts save only the assets they touched instead of whole folders.
- Projects that were synced with 0.5.0a0 should run `sync-ue5 --force` once: sounds imported before their
  attenuation existed were recorded as finished.

### Fixed
- Importing an old export hid a changed source from the next `build-assets`.
- Changes in the buffers and images of a `.gltf` file were not noticed.
- Slots registered on a skeleton were not saved.
- Project links pointed to the old repository address.

## 0.5.0a0

### Added
- `ueforge preflight`: engine-free checks for asset references, scaffolding entries, exported models
  and walkability, with `--only`, `--strict`, `--json` and a `[preflight]` manifest section.
- `--strict` for `sync-ue5` and `scaffold-ue5`.
- Editor scripts write a report to `<project>/Saved/ueforge/`; a missing report fails the command.

### Fixed
- A Blender script that raised was recorded as a successful build (Blender exits 0 without
  `--python-exit-code`). A build that leaves no export now fails too.
- An interrupted `build-assets` lost the progress of finished targets.
- Data-asset tables (`TMap<Enum, Struct>`) were silently left empty.
- Scaffold property errors were swallowed (`except: pass`); they are now reported.
- One broken scaffold entry stopped all the following ones.
- Re-running `scaffold-ue5` stacked duplicate Enhanced Input key mappings.
- Montage blend times and `attenuation_shape` were not applied.
- `sync-ue5` counted queued files as imported and marked failed ones as synced.
- Generated import scripts contained absolute paths of the machine that wrote them.
- Generated scripts broke when a manifest value contained `"""`.
- A missing or malformed manifest printed a traceback.
- `UE_5.10` sorted below `UE_5.8` when locating the engine or Blender.
- `UEFORGE_*` variables pointing to a missing file were ignored without a word.
- `test --filter` matching nothing returned success.

### Changed
- State file schema 3: the first build after upgrading rebuilds every target once.

## 0.4.0a0
- Animation, audio, watch mode, glTF and UE5 scaffolding support.
