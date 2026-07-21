from __future__ import annotations

import copy
import json
from pathlib import Path
import unittest

from module_loader import REPO_ROOT, load_module


class StudioSelfImproveContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "studio_self_improve_contract",
            "packages/studio-self-improve/scripts/improvement_contract.py",
        )
        cls.template = json.loads(
            (
                REPO_ROOT
                / "packages/studio-self-improve/assets/improvement-contract.template.json"
            ).read_text(encoding="utf-8")
        )

    def test_template_is_a_bounded_provider_owned_contract(self) -> None:
        result = self.module.validate_contract(copy.deepcopy(self.template))
        self.assertEqual(result["runId"], "improve-example-001")
        self.assertGreaterEqual(len(result["baselineSamples"]), 3)
        self.assertLessEqual(result["limits"]["maxCandidatesPerRound"], 3)
        self.assertTrue(all(value is False for value in result["externalSideEffects"].values()))

    def test_unconfirmed_or_shell_benchmark_is_rejected(self) -> None:
        for mutate in (
            lambda value: value.update(benchmarkConfirmed=False),
            lambda value: value.update(benchmarkArgv=["bash", "-lc", "pytest"]),
        ):
            with self.subTest(mutate=mutate):
                value = copy.deepcopy(self.template)
                mutate(value)
                with self.assertRaises(self.module.ImprovementContractError):
                    self.module.validate_contract(value)

    def test_sealed_files_cannot_overlap_mutable_scope(self) -> None:
        value = copy.deepcopy(self.template)
        value["sealedFiles"][0]["path"] = "src/benchmark.py"
        with self.assertRaisesRegex(
            self.module.ImprovementContractError,
            "cannot overlap",
        ):
            self.module.validate_contract(value)

    def test_unbounded_limits_and_side_effects_are_rejected(self) -> None:
        for field, invalid in (("maxIterations", 21), ("maxCandidatesPerRound", 4)):
            with self.subTest(field=field):
                value = copy.deepcopy(self.template)
                value["limits"][field] = invalid
                with self.assertRaises(self.module.ImprovementContractError):
                    self.module.validate_contract(value)
        value = copy.deepcopy(self.template)
        value["externalSideEffects"]["autoPush"] = True
        with self.assertRaisesRegex(self.module.ImprovementContractError, "side effects"):
            self.module.validate_contract(value)

    def test_skill_routes_runtime_to_studio_runner_and_preserves_provenance(self) -> None:
        skill = (
            REPO_ROOT / "packages/studio-self-improve/SKILL.md"
        ).read_text(encoding="utf-8")
        notice = (
            REPO_ROOT / "packages/studio-self-improve/THIRD-PARTY-NOTICE.md"
        ).read_text(encoding="utf-8")
        for required in (
            "studio-runner", "its configured", "Provider", "second runtime ledger",
            "fresh read-only Validator", "Integration Queue", "git reset --hard",
        ):
            self.assertIn(required, skill)
        for required in (
            "oh-my-claudecode", "oh-my-claude-sisyphus", "4.15.4",
            "Yeachan Heo", "MIT License",
        ):
            self.assertIn(required, notice)


if __name__ == "__main__":
    unittest.main()
