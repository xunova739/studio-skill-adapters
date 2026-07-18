from pathlib import Path
import unittest

from module_loader import REPO_ROOT, load_module


class ProjectControlIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "render_project_control",
            "tools/render_project_control.py",
        )

    def test_indexes_are_generated_from_records(self) -> None:
        rendered = self.module.render_indexes(REPO_ROOT / ".project-control")
        for relative, content in rendered.items():
            self.assertEqual(
                (REPO_ROOT / ".project-control" / relative).read_text(
                    encoding="utf-8"
                ),
                content,
            )
            self.assertIn("generated projection; do not edit", content)
        self.assertIn("CHG-20260712-001", rendered["change-index.md"])


if __name__ == "__main__":
    unittest.main()
