# Changelog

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
