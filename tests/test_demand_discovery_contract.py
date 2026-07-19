import json
from pathlib import Path
import unittest

from module_loader import REPO_ROOT


class DemandDiscoveryContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = REPO_ROOT / "packages/demand-discovery"
        cls.skill = (root / "SKILL.md").read_text(encoding="utf-8")
        cls.reference = (
            root / "references/business-fact-table-convergence.md"
        ).read_text(encoding="utf-8")
        cls.evals = json.loads((root / "evals/evals.json").read_text(encoding="utf-8"))

    def test_discovery_owns_clarification_but_not_prd_or_physical_schema(self) -> None:
        for required in (
            "pm-spec",
            "需求发现摘要",
            "不编写 PRD",
            "不设计物理数据库",
            "每轮只问一个",
        ):
            self.assertIn(required, self.skill)

    def test_table_convergence_starts_from_business_facts(self) -> None:
        for required in (
            "业务目标",
            "粒度",
            "什么时候倾向合并",
            "什么时候必须拆分",
            "people",
            "application",
        ):
            self.assertIn(required, self.reference)

    def test_eval_fixture_covers_convergence_and_handoff(self) -> None:
        self.assertEqual(self.evals["skill_name"], "demand-discovery")
        self.assertGreaterEqual(len(self.evals["cases"]), 3)
        joined = json.dumps(self.evals, ensure_ascii=False)
        self.assertIn("40 多张表", joined)
        self.assertIn("未收敛前不写 PRD", joined)


if __name__ == "__main__":
    unittest.main()
