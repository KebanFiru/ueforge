import os
import tempfile
import unittest
from pathlib import Path

from ueforge.cli import main


class TestCLI(unittest.TestCase):
    def test_init_verify_plan_and_emit(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = Path.cwd()
            os.chdir(tmp)
            try:
                self.assertEqual(main(["init", "--name", "Demo"]), 0)
                root = Path(tmp)
                (root / "ue5").mkdir()
                (root / "ue5/Demo.uproject").write_text("{}", encoding="utf-8")
                s = root / "agents/assets/props/barrel/generate_barrel.py"
                s.parent.mkdir(parents=True)
                s.write_text("# barrel", encoding="utf-8")

                self.assertEqual(main(["verify"]), 0)
                self.assertEqual(main(["plan"]), 0)
                self.assertTrue((root / ".ueforge/plan.json").exists())
                self.assertEqual(main(["build-assets", "--dry-run"]), 0)
                self.assertEqual(main(["sync-ue5", "--emit-only"]), 0)
                self.assertTrue((root / ".ueforge/generated_ue5_import.py").exists())
            finally:
                os.chdir(old_cwd)


if __name__ == "__main__":
    unittest.main()
