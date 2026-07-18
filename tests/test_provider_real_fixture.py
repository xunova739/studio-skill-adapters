import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class RealProviderFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.provider_root = os.environ.get("RALPH_PROVIDER_ROOT")
        cls.adapter = load_module(
            "provider_adapter_real_fixture",
            "integrations/ralph-harness/scripts/provider_adapter.py",
        )
        cls.stager = load_module(
            "stage_provider_real_fixture",
            "integrations/ralph-harness/scripts/stage_provider.py",
        )

    def test_pinned_full_installer_stages_filters_and_applies_to_fixture(self) -> None:
        if not self.provider_root:
            self.skipTest("RALPH_PROVIDER_ROOT is not configured")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sandbox = root / "sandbox"
            target = root / "target"
            target.mkdir()
            agents = target / "AGENTS.md"
            claude = target / "CLAUDE.md"
            agents.write_text("# Existing AGENTS\n", encoding="utf-8")
            claude.write_text("# Existing CLAUDE\n", encoding="utf-8")
            agents_before = agents.read_bytes()
            claude_before = claude.read_bytes()

            staged = self.stager.stage_full(
                Path(self.provider_root), sandbox, target
            )
            report = staged["report"]
            self.assertEqual(len(report["allowed"]), 59)
            self.assertEqual(report["blocked"], [])
            self.assertEqual(report["conflicts"], [])
            self.assertEqual(report["unknown"], [])
            self.assertEqual(len(staged["rewriteReceipt"]), 3)

            applied = self.adapter.apply_staging(
                staged["stagingRoot"], target, report
            )
            self.assertEqual(len(applied["created"]), 59)
            self.assertFalse((target / ".codex/git-sessions").exists())
            self.assertFalse(
                (target / "scripts/ralph/prompts/HARNESS_LIBRARY.md").exists()
            )
            self.assertEqual(agents.read_bytes(), agents_before)
            self.assertEqual(claude.read_bytes(), claude_before)

            for path in target.rglob("*"):
                if path.is_file():
                    payload = path.read_bytes()
                    self.assertNotIn(b"/Users/", payload)
                    self.assertNotIn(str(sandbox).encode("utf-8"), payload)


if __name__ == "__main__":
    unittest.main()
