"""The parts of the `unreal` module every generated script uses."""

import os
import types


def add_editor_basics(mod: types.ModuleType, project_dir) -> None:
    mod.log_warning = mod.log_error = lambda message: None
    mod.Paths = types.SimpleNamespace(
        project_dir=lambda: str(project_dir),
        project_saved_dir=lambda: os.path.join(str(project_dir), "Saved"),
        convert_relative_path_to_full=os.path.abspath,
    )


class ImportedTask:
    """An AssetImportTask that reports success."""

    def get_editor_property(self, name):
        return ["/Game/Imported"]
