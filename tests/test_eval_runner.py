from pathlib import Path
import os
import unittest
from unittest import mock

from module_loader import REPO_ROOT, load_module


class EvalRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module("run_evals", "evals/run_evals.py")

    def test_trigger_cases_match_expected_routes(self) -> None:
        cases = self.module.load_cases(REPO_ROOT / "evals/evals.json")
        trigger_cases = [case for case in cases if case["kind"] == "trigger"]
        self.assertGreaterEqual(len(trigger_cases), 6)
        for case in trigger_cases:
            self.assertEqual(
                self.module.route_prompt(case["prompt"]),
                case["expectedRoute"],
                case["id"],
            )

    def test_required_fixture_environment_cannot_silently_skip(self) -> None:
        case = {
            "id": "fixture",
            "kind": "command",
            "requiresEnv": ["STUDIO_REQUIRED_FIXTURE"],
            "command": [
                "python3",
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
            ],
        }
        environment = dict(os.environ)
        environment.pop("STUDIO_REQUIRED_FIXTURE", None)
        with mock.patch.dict(os.environ, environment, clear=True):
            result = self.module._run_case(case, REPO_ROOT)
        self.assertFalse(result["passed"])
        self.assertEqual(
            result["missingEnvironment"], ["STUDIO_REQUIRED_FIXTURE"]
        )


if __name__ == "__main__":
    unittest.main()
