from pathlib import Path
import json
import unittest

from module_loader import REPO_ROOT


class OneDayPlatformSkillContractTests(unittest.TestCase):
    def setUp(self) -> None:
        root = REPO_ROOT / "packages/1d-platform-dev"
        self.skill = (root / "SKILL.md").read_text(encoding="utf-8")
        self.compatibility = (
            root / "references/compatibility-checklist.md"
        ).read_text(encoding="utf-8")
        self.rollout = (
            root / "references/company-rollout-gate.md"
        ).read_text(encoding="utf-8")
        self.evals = json.loads(
            (root / "evals/evals.json").read_text(encoding="utf-8")
        )

    def test_project_contract_precedes_generic_platform_guidance(self) -> None:
        for required in (
            "target project's current product, security, data, and execution contracts",
            "fresh OneDay documentation",
            "compatibility",
            "company-only",
            "unknown",
        ):
            self.assertIn(required, self.skill)

    def test_legacy_unsafe_shortcuts_are_explicitly_rejected(self) -> None:
        for required in (
            "deleting or regenerating an existing Migration history",
            "`getPublicUrl`",
            "permanent or public Storage URL",
            "general-purpose client",
            "silently falling back",
        ):
            self.assertIn(required, self.skill)

    def test_company_rollout_requires_owner_evidence_and_rollback(self) -> None:
        for required in (
            "target environment and owner",
            "approved immutable artifact/hash",
            "sanitized evidence location",
            "rollback or compensation procedure",
            "stop condition",
        ):
            self.assertIn(required, self.rollout)

    def test_compatibility_covers_current_high_risk_boundaries(self) -> None:
        for required in (
            "port discovery",
            "company composition root",
            "dedicated RPCs",
            "private Storage",
            "RLS",
            "idempotency",
        ):
            self.assertIn(required, self.compatibility)

    def test_evals_cover_inspect_unsafe_request_and_rollout(self) -> None:
        self.assertEqual(self.evals["skill_name"], "1d-platform-dev")
        self.assertEqual(len(self.evals["evals"]), 3)
        prompts = "\n".join(item["prompt"] for item in self.evals["evals"])
        self.assertIn("不要连公司环境", prompts)
        self.assertIn("删掉旧 migrations", prompts)
        self.assertIn("回滚和 Smoke", prompts)


if __name__ == "__main__":
    unittest.main()
