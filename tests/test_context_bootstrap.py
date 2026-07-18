from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class ContextBootstrapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "bootstrap_context",
            "project-context/scripts/bootstrap_context.py",
        )

    def test_missing_agents_is_created_only_on_explicit_apply(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = self.module.plan_context(root, platform="codex")
            self.assertFalse((root / "AGENTS.md").exists())
            self.module.apply_context(root, plan)
            content = (root / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("STUDIO-CONTEXT:BEGIN", content)

    def test_existing_agents_is_preserved_and_marker_is_idempotent(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents = root / "AGENTS.md"
            agents.write_text("# Existing rules\n\nKeep me.\n", encoding="utf-8")

            first = self.module.plan_context(root, platform="codex")
            self.assertEqual(
                agents.read_text(encoding="utf-8"), "# Existing rules\n\nKeep me.\n"
            )
            self.module.apply_context(root, first)
            second = self.module.plan_context(root, platform="codex")
            result = self.module.apply_context(root, second)

            content = agents.read_text(encoding="utf-8")
            self.assertIn("Keep me.", content)
            self.assertEqual(content.count("STUDIO-CONTEXT:BEGIN"), 1)
            self.assertEqual(result["changed"], [])

    def test_claude_file_requires_real_platform_difference(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = self.module.plan_context(root, platform="claude")
            self.module.apply_context(root, plan)
            self.assertFalse((root / "CLAUDE.md").exists())

            plan = self.module.plan_context(
                root, platform="claude", include_claude_delta=True
            )
            self.module.apply_context(root, plan)
            content = (root / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertEqual(content.count("@AGENTS.md"), 1)
            self.assertIn("GLM-5.2", content)

            second = self.module.plan_context(
                root, platform="claude", include_claude_delta=True
            )
            self.module.apply_context(root, second)
            self.assertEqual(
                (root / "CLAUDE.md")
                .read_text(encoding="utf-8")
                .count("@AGENTS.md"),
                1,
            )

    def test_changed_target_after_preview_is_rejected(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents = root / "AGENTS.md"
            agents.write_text("# Initial\n", encoding="utf-8")
            plan = self.module.plan_context(root, platform="codex")
            agents.write_text("# User changed this\n", encoding="utf-8")
            with self.assertRaises(self.module.ContextError):
                self.module.apply_context(root, plan)

    def test_claude_code_startup_import_expands_agents_for_every_model(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents = root / "AGENTS.md"
            agents.write_text(
                "# General project rules\n\nRULE_FROM_AGENTS_ONLY\n",
                encoding="utf-8",
            )
            plan = self.module.plan_context(
                root, platform="claude", include_claude_delta=True
            )
            self.module.apply_context(root, plan)

            startup = self.module.resolve_claude_startup_context(root)
            self.assertEqual(startup["imports"], ["AGENTS.md"])
            self.assertIn("RULE_FROM_AGENTS_ONLY", startup["expandedText"])
            self.assertNotIn("@AGENTS.md", startup["expandedText"])
            self.assertEqual(len(startup["expandedContextHash"]), 64)

            for underlying_model in ("Claude", "GLM-5.2"):
                with self.subTest(underlying_model=underlying_model):
                    reloaded = self.module.resolve_claude_startup_context(root)
                    self.assertEqual(
                        reloaded["expandedContextHash"],
                        startup["expandedContextHash"],
                    )

    def test_claude_startup_rejects_natural_language_or_duplicate_imports(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AGENTS.md").write_text("rules\n", encoding="utf-8")
            claude = root / "CLAUDE.md"
            claude.write_text("Please read AGENTS.md.\n", encoding="utf-8")
            with self.assertRaises(self.module.ContextError):
                self.module.resolve_claude_startup_context(root)

            claude.write_text("@AGENTS.md\n@AGENTS.md\n", encoding="utf-8")
            with self.assertRaises(self.module.ContextError):
                self.module.resolve_claude_startup_context(root)


if __name__ == "__main__":
    unittest.main()
