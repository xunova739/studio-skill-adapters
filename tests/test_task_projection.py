from pathlib import Path
import unittest

from module_loader import REPO_ROOT, load_module


class TaskProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module("render_tasks", "tools/render_tasks.py")

    def test_dynamic_execution_fields_are_rejected(self) -> None:
        manifest = {
            "schemaVersion": 1,
            "sourceOfTruth": "machine",
            "generatedProjection": "docs/TASKS.md",
            "tasks": [
                {
                    "id": "task-a",
                    "dependsOn": [],
                    "scopeFiles": ["src/a.py"],
                    "acceptanceCriteria": ["works"],
                    "checks": ["python3 -m unittest"],
                    "externalOnly": False,
                    "status": "passed",
                }
            ],
        }
        with self.assertRaises(self.module.TaskProjectionError):
            self.module.stamp_manifest(manifest)

    def test_repository_projection_matches_canonical_manifest(self) -> None:
        manifest_path = REPO_ROOT / "contracts/tasks.json"
        projection_path = REPO_ROOT / "docs/TASKS.md"
        manifest = self.module.load_manifest(manifest_path)
        validated = self.module.validate_manifest(manifest)
        rendered = self.module.render_projection(validated)

        self.assertEqual(projection_path.read_text(encoding="utf-8"), rendered)
        self.assertIn("generated projection; do not edit", rendered)


if __name__ == "__main__":
    unittest.main()
