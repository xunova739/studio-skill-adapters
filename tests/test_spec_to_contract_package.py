from pathlib import Path
import subprocess
import sys
import unittest

from module_loader import REPO_ROOT


class SpecToContractPackageTests(unittest.TestCase):
    def test_contract_tool_executes_declared_schema_gate(self) -> None:
        tool = (
            REPO_ROOT / "packages/spec-to-contract/scripts/contract_tool.py"
        ).read_text(encoding="utf-8")
        self.assertIn("implementation-contract.schema.json", tool)
        self.assertIn("_validate_declared_schema()", tool)

    def test_skill_separates_write_scope_from_required_read_context(self) -> None:
        skill = (REPO_ROOT / "packages/spec-to-contract/SKILL.md").read_text(
            encoding="utf-8"
        )
        mapping = (
            REPO_ROOT / "packages/spec-to-contract/references/mapping-rules.md"
        ).read_text(encoding="utf-8")
        for required in (
            "`scopeFiles` 只冻结写入边界",
            "完整读取直接依赖",
            "Task Context Compiler",
        ):
            self.assertIn(required, skill)
        self.assertIn("`scopeFiles` 是写入 allowlist，不是阅读清单", mapping)

    def test_draft_requirements_compile_to_cross_layer_evidence(self) -> None:
        mapping = (
            REPO_ROOT / "packages/spec-to-contract/references/mapping-rules.md"
        ).read_text(encoding="utf-8")
        for required in (
            "防刷新丢失",
            "跨设备恢复",
            "双层草稿",
            "浏览器恢复",
            "Query/RPC/RLS",
            "附件引用",
            "提交成功后清理",
            "跨层闭环 Task",
        ):
            self.assertIn(required, mapping)

    def test_contract_tool_fixtures_pass(self) -> None:
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                "packages/spec-to-contract/tests",
                "-v",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(
            completed.returncode,
            0,
            "\n".join(part for part in (completed.stdout, completed.stderr) if part),
        )

    def test_compiler_and_runner_expose_same_architecture_contract_terms(self) -> None:
        compiler_schema = (
            REPO_ROOT / "packages/spec-to-contract/schemas/implementation-contract.schema.json"
        ).read_text(encoding="utf-8")
        runner_schema = (
            REPO_ROOT / "packages/studio-runner/schemas/task.schema.json"
        ).read_text(encoding="utf-8")
        compiler = (
            REPO_ROOT / "packages/spec-to-contract/scripts/contract_tool.py"
        ).read_text(encoding="utf-8")
        runner = (
            REPO_ROOT / "packages/studio-runner/scripts/runner_contract.py"
        ).read_text(encoding="utf-8")
        for required in (
            "architectureContract",
            "pageOwnership",
            "ownerPageId",
            "technicalSearchAliases",
            "requiredCapabilities",
            "allowedAuxiliaryCapabilities",
            "forbiddenCapabilities",
            "positiveChecks",
            "negativeChecks",
            "PAGE-",
            "CAP-",
            "FLOW-",
            "INV-",
        ):
            self.assertIn(required, compiler_schema)
            self.assertIn(required, runner_schema)
            self.assertIn(required, compiler)
            self.assertIn(required, runner)


if __name__ == "__main__":
    unittest.main()
