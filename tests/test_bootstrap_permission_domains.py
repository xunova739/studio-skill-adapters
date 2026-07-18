import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class BootstrapPermissionDomainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.provider_root = os.environ.get("RALPH_PROVIDER_ROOT")
        cls.provider = load_module(
            "provider_adapter_permission_domains",
            "integrations/ralph-harness/scripts/provider_adapter.py",
        )
        cls.stager = load_module(
            "stage_provider_permission_domains",
            "integrations/ralph-harness/scripts/stage_provider.py",
        )
        cls.context = load_module(
            "context_permission_domains",
            "project-context/scripts/bootstrap_context.py",
        )
        cls.agent_center = load_module(
            "agent_center_permission_domains",
            "integrations/ralph-harness/scripts/configure_agent_center.py",
        )

    def test_control_context_full_and_agent_center_stay_separate_in_git_fixture(
        self,
    ) -> None:
        if not self.provider_root:
            self.skipTest("RALPH_PROVIDER_ROOT is not configured")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            control_source = root / "control-source"
            sandbox = root / "sandbox"
            target.mkdir()
            control_source.mkdir()
            subprocess.run(
                ["git", "init", "-q", str(target)],
                check=True,
                capture_output=True,
            )
            agents = target / "AGENTS.md"
            claude = target / "CLAUDE.md"
            wip = target / "user-wip.txt"
            agents.write_text("# User AGENTS\n\nKeep this rule.\n", encoding="utf-8")
            claude.write_text("# User CLAUDE\n\nKeep this delta.\n", encoding="utf-8")
            wip.write_text("unstaged user work\n", encoding="utf-8")
            (control_source / "reality-ledger.md").write_text(
                "provider default\n", encoding="utf-8"
            )
            (control_source / "change-index.md").write_text(
                "provider index\n", encoding="utf-8"
            )
            existing_control = target / ".project-control/reality-ledger.md"
            existing_control.parent.mkdir()
            existing_control.write_text("user history\n", encoding="utf-8")

            control_plan = self.provider.plan_control(control_source, target)
            control_result = self.provider.apply_control(
                control_source, target, control_plan
            )
            self.assertIn(
                ".project-control/reality-ledger.md",
                control_result["preserved"],
            )
            self.assertEqual(existing_control.read_text(), "user history\n")

            context_plan = self.context.plan_context(
                target, platform="claude", include_claude_delta=True
            )
            self.context.apply_context(target, context_plan)
            self.assertIn("Keep this rule.", agents.read_text())
            self.assertIn("Keep this delta.", claude.read_text())
            self.assertEqual(claude.read_text().count("@AGENTS.md"), 1)

            self.assertFalse((target / ".studio/providers/ralph.json").exists())
            staged = self.stager.stage_full(
                Path(self.provider_root), sandbox, target
            )
            report = staged["report"]
            self.assertEqual(report["blocked"], [])
            self.assertEqual(report["conflicts"], [])
            self.assertIn(
                ".project-control/reality-ledger.md", report["preserved"]
            )
            self.provider.apply_staging(staged["stagingRoot"], target, report)
            self.assertEqual(existing_control.read_text(), "user history\n")
            self.assertEqual(wip.read_text(), "unstaged user work\n")
            self.assertIn("Keep this rule.", agents.read_text())
            self.assertIn("Keep this delta.", claude.read_text())
            self.assertFalse((target / ".codex/git-sessions").exists())
            self.assertFalse(
                (target / "scripts/ralph/prompts/HARNESS_LIBRARY.md").exists()
            )
            self.assertFalse((target / ".studio/providers/ralph.json").exists())

            config_plan = self.agent_center.plan_configuration(
                target, explicit=True
            )
            self.agent_center.apply_configuration(target, config_plan)
            self.assertTrue((target / ".studio/providers/ralph.json").is_file())

            head = subprocess.run(
                ["git", "-C", str(target), "rev-parse", "--verify", "HEAD"],
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(head.returncode, 0)
            for path in target.rglob("*"):
                if path.is_file() and ".git" not in path.parts:
                    payload = path.read_bytes()
                    self.assertNotIn(str(sandbox).encode(), payload)
                    self.assertNotIn(str(root).encode(), payload)


if __name__ == "__main__":
    unittest.main()
