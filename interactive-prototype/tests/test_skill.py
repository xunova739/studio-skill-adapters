"""Existing concept-mode promises must survive adding the fidelity workflow."""
from pathlib import Path
import unittest


class ConceptTests(unittest.TestCase):
    def test_concept_baseline(self):
        guide = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text()
        for invariant in (
            "name: interactive-prototype", "./opendesign/mockups/<task-slug>/",
            "React", "localStorage", "44px", "No dead controls|每个控件都有响应",
            "Form validation|表单校验", "Loading and empty states|加载与空状态",
            "focus management|焦点管理",
        ):
            with self.subTest(invariant=invariant):
                self.assertTrue(any(term in guide for term in invariant.split("|")))


if __name__ == "__main__":
    unittest.main()
