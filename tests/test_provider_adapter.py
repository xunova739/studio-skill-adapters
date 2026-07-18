from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class ProviderAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "provider_adapter",
            "integrations/ralph-harness/scripts/provider_adapter.py",
        )

    def test_control_is_missing_only_and_idempotent(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "provider-control"
            target = root / "target"
            source.mkdir()
            (source / "reality-ledger.md").write_text("provider\n", encoding="utf-8")
            (source / "change-index.md").write_text("index\n", encoding="utf-8")
            (target / ".project-control").mkdir(parents=True)
            existing = target / ".project-control" / "reality-ledger.md"
            existing.write_text("history\n", encoding="utf-8")

            first = self.module.plan_control(source, target)
            self.module.apply_control(source, target, first)
            second = self.module.plan_control(source, target)

            self.assertEqual(existing.read_text(encoding="utf-8"), "history\n")
            self.assertEqual(second["add"], [])

    def test_control_rejects_symlink_escape(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "provider-control"
            target = root / "target"
            outside = root / "outside"
            source.mkdir()
            target.mkdir()
            outside.mkdir()
            (source / "reality-ledger.md").write_text("provider\n", encoding="utf-8")
            (target / ".project-control").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(self.module.ProviderError):
                self.module.plan_control(source, target)

    def test_staging_denylist_and_absolute_path_block(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            target = root / "target"
            (staging / "scripts/ralph/prompts").mkdir(parents=True)
            (staging / "scripts/ralph/ralph.py").write_text(
                "print('safe')\n", encoding="utf-8"
            )
            (staging / "scripts/ralph/prompts/HARNESS_LIBRARY.md").write_text(
                "generated pointer\n", encoding="utf-8"
            )
            (staging / ".codex/git-sessions/current").mkdir(parents=True)
            (staging / ".codex/git-sessions/current/status.txt").write_text(
                "runtime\n", encoding="utf-8"
            )
            (staging / "scripts/ralph/dashboard.py").write_text(
                "ROOT = '/tmp/studio-fixture-private'\n", encoding="utf-8"
            )
            target.mkdir()

            report = self.module.inspect_staging(staging, target)
            self.assertIn(
                "scripts/ralph/prompts/HARNESS_LIBRARY.md", report["denied"]
            )
            self.assertIn(
                ".codex/git-sessions/current/status.txt", report["denied"]
            )
            self.assertIn("scripts/ralph/dashboard.py", report["blocked"])
            self.assertNotIn("/tmp/studio-fixture-private", str(report))

    def test_surface_conflict_blocks_apply_atomically(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            target = root / "target"
            (staging / ".agents").mkdir(parents=True)
            (target / ".agents").mkdir(parents=True)
            (staging / ".agents" / "rules.md").write_text("new\n", encoding="utf-8")
            sentinel = target / ".agents" / "rules.md"
            sentinel.write_text("user\n", encoding="utf-8")

            report = self.module.inspect_staging(staging, target)
            self.assertIn(".agents/rules.md", report["conflicts"])
            with self.assertRaises(self.module.ProviderError):
                self.module.apply_staging(staging, target, report)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "user\n")

    def test_unsafe_provider_is_not_runnable(self) -> None:
        contract = {
            "capabilities": {
                "runResume": "blocked",
                "unsafePermissionFlags": True,
                "autoGitSideEffects": True,
            }
        }
        with self.assertRaises(self.module.ProviderError):
            self.module.assert_run_allowed(contract, {"externalWrites": "deny"})


if __name__ == "__main__":
    unittest.main()
