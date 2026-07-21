import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class LocalSkillInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "install_local_studio",
            "tools/install_local_studio.py",
        )

    def source_fixture(self, root: Path) -> Path:
        source = root / "source"
        for name in (
            "1d-platform-dev",
            "autonomous-studio",
            "demand-discovery",
            "pm-spec",
            "spec-to-contract",
            "studio-self-improve",
            "studio-runner",
        ):
            skill = source / "packages" / name
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\nname: {}\ndescription: fixture\n---\n".format(name),
                encoding="utf-8",
            )
        integration = source / "integrations" / "provider.json"
        integration.parent.mkdir(parents=True)
        integration.write_text("{}\n", encoding="utf-8")
        (source / ".gitignore").write_text("dist/\n", encoding="utf-8")
        (source / ".DS_Store").write_text("ignore", encoding="utf-8")
        (source / "dist").mkdir()
        (source / "dist" / "old.zip").write_text("ignore", encoding="utf-8")
        (source / ".git").mkdir()
        (source / ".git" / "config").write_text("ignore", encoding="utf-8")
        (source / ".omc/state").mkdir(parents=True)
        (source / ".omc/state/session.json").write_text("{}\n", encoding="utf-8")
        (source / "worktrees/experiment").mkdir(parents=True)
        (source / "worktrees/experiment/SKILL.md").write_text(
            "experiment only\n", encoding="utf-8"
        )
        return source

    def legacy_fixture(self, hub: Path, codex: Path, claude: Path) -> Path:
        legacy = hub / "global" / "autonomous-studio"
        nested = legacy / "skills" / "studio"
        nested.mkdir(parents=True)
        (legacy / "SKILL.md").write_text("legacy root\n", encoding="utf-8")
        (nested / "SKILL.md").write_text("legacy nested\n", encoding="utf-8")
        codex.mkdir(parents=True)
        claude.mkdir(parents=True)
        os.symlink(legacy, codex / "autonomous-studio")
        os.symlink(legacy, claude / "autonomous-studio")
        return legacy

    def test_install_keeps_complete_bundle_and_exposes_governed_skills(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.source_fixture(root)
            hub, codex, claude = root / "hub", root / "codex", root / "claude"
            legacy = self.legacy_fixture(hub, codex, claude)

            plan = self.module.plan_install(
                source,
                hub,
                [codex, claude],
                explicit=True,
            )
            result = self.module.apply_install(plan)
            bundle = Path(result["bundleRoot"])

            self.assertTrue((bundle / "integrations/provider.json").is_file())
            self.assertFalse((bundle / ".git").exists())
            self.assertFalse((bundle / ".DS_Store").exists())
            self.assertFalse((bundle / "dist").exists())
            self.assertFalse((bundle / ".omc").exists())
            self.assertFalse((bundle / "worktrees").exists())
            self.assertTrue((hub / "global/autonomous-studio").is_symlink())
            self.assertTrue((hub / "global/1d-platform-dev").is_symlink())
            self.assertTrue((hub / "global/demand-discovery").is_symlink())
            self.assertTrue((hub / "global/pm-spec").is_symlink())
            self.assertTrue((hub / "global/spec-to-contract").is_symlink())
            self.assertTrue((hub / "global/studio-self-improve").is_symlink())
            self.assertTrue((hub / "global/studio-runner").is_symlink())
            self.assertEqual(
                (hub / "global/autonomous-studio").resolve(),
                (bundle / "packages/autonomous-studio").resolve(),
            )
            self.assertEqual(
                (hub / "global/1d-platform-dev").resolve(),
                (bundle / "packages/1d-platform-dev").resolve(),
            )
            self.assertEqual(
                (hub / "global/demand-discovery").resolve(),
                (bundle / "packages/demand-discovery").resolve(),
            )
            self.assertEqual(
                (hub / "global/pm-spec").resolve(),
                (bundle / "packages/pm-spec").resolve(),
            )
            self.assertEqual(
                (hub / "global/spec-to-contract").resolve(),
                (bundle / "packages/spec-to-contract").resolve(),
            )
            self.assertEqual(
                (hub / "global/studio-self-improve").resolve(),
                (bundle / "packages/studio-self-improve").resolve(),
            )
            self.assertEqual(
                (hub / "global/studio-runner").resolve(),
                (bundle / "packages/studio-runner").resolve(),
            )
            for client in (codex, claude):
                self.assertEqual(
                    (client / "1d-platform-dev").resolve(),
                    (bundle / "packages/1d-platform-dev").resolve(),
                )
                self.assertEqual(
                    (client / "autonomous-studio").resolve(),
                    (bundle / "packages/autonomous-studio").resolve(),
                )
                self.assertEqual(
                    (client / "demand-discovery").resolve(),
                    (bundle / "packages/demand-discovery").resolve(),
                )
                self.assertEqual(
                    (client / "pm-spec").resolve(),
                    (bundle / "packages/pm-spec").resolve(),
                )
                self.assertEqual(
                    (client / "spec-to-contract").resolve(),
                    (bundle / "packages/spec-to-contract").resolve(),
                )
                self.assertEqual(
                    (client / "studio-self-improve").resolve(),
                    (bundle / "packages/studio-self-improve").resolve(),
                )
                self.assertEqual(
                    (client / "studio-runner").resolve(),
                    (bundle / "packages/studio-runner").resolve(),
                )
                self.assertFalse((client / "studio").exists())

            archives = list((hub / "archive").iterdir())
            self.assertEqual(len(archives), 1)
            self.assertTrue((archives[0] / "skills/studio/SKILL.md").is_file())
            self.assertTrue(legacy.is_symlink())
            self.assertFalse((legacy / "skills/studio/SKILL.md").exists())

    def test_preview_is_required_and_has_no_side_effects(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.source_fixture(root)
            hub, client = root / "hub", root / "client"
            with self.assertRaises(self.module.LocalInstallError):
                self.module.plan_install(source, hub, [client], explicit=False)
            self.assertFalse(hub.exists())
            self.assertFalse(client.exists())

    def test_repeated_install_is_idempotent(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.source_fixture(root)
            hub, codex, claude = root / "hub", root / "codex", root / "claude"
            self.legacy_fixture(hub, codex, claude)
            first = self.module.apply_install(
                self.module.plan_install(source, hub, [codex, claude], explicit=True)
            )
            second = self.module.apply_install(
                self.module.plan_install(source, hub, [codex, claude], explicit=True)
            )
            self.assertEqual(first["bundleRoot"], second["bundleRoot"])
            self.assertEqual(second["changed"], 0)
            self.assertEqual(len(list((hub / "archive").iterdir())), 1)

    def test_standalone_spec_to_contract_is_archived_before_linking_bundle(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.source_fixture(root)
            hub, codex, claude = root / "hub", root / "codex", root / "claude"
            self.legacy_fixture(hub, codex, claude)
            standalone = hub / "global/spec-to-contract"
            standalone.mkdir(parents=True)
            (standalone / "SKILL.md").write_text("standalone\n", encoding="utf-8")

            plan = self.module.plan_install(
                source, hub, [codex, claude], explicit=True
            )
            archive = Path(plan["standaloneArchives"]["spec-to-contract"])
            result = self.module.apply_install(plan)

            self.assertTrue(archive.is_dir())
            self.assertEqual((archive / "SKILL.md").read_text(), "standalone\n")
            self.assertTrue((hub / "global/spec-to-contract").is_symlink())
            self.assertEqual(
                (hub / "global/spec-to-contract").resolve(),
                (Path(result["bundleRoot"]) / "packages/spec-to-contract").resolve(),
            )

    def test_unexpected_standalone_demand_discovery_blocks_switch(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.source_fixture(root)
            hub, codex, claude = root / "hub", root / "codex", root / "claude"
            self.legacy_fixture(hub, codex, claude)
            standalone = hub / "global/demand-discovery"
            standalone.mkdir(parents=True)
            (standalone / "SKILL.md").write_text("standalone\n", encoding="utf-8")

            with self.assertRaises(self.module.LocalInstallError):
                self.module.plan_install(
                    source, hub, [codex, claude], explicit=True
                )

    def test_new_content_hash_repoints_links_without_archiving_prior_local_bundle(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.source_fixture(root)
            hub, codex, claude = root / "hub", root / "codex", root / "claude"
            self.legacy_fixture(hub, codex, claude)
            first = self.module.apply_install(
                self.module.plan_install(source, hub, [codex, claude], explicit=True)
            )
            first_bundle = Path(first["bundleRoot"])
            (source / "integrations/provider.json").write_text(
                '{"version": 2}\n', encoding="utf-8"
            )

            second_plan = self.module.plan_install(
                source, hub, [codex, claude], explicit=True
            )
            self.assertEqual(second_plan["legacyKind"], "prior-local")
            second = self.module.apply_install(second_plan)
            second_bundle = Path(second["bundleRoot"])

            self.assertNotEqual(first_bundle, second_bundle)
            self.assertTrue(first_bundle.is_dir())
            self.assertTrue(second_bundle.is_dir())
            self.assertEqual(
                (hub / "global/autonomous-studio").resolve(),
                (second_bundle / "packages/autonomous-studio").resolve(),
            )
            self.assertEqual(len(list((hub / "archive").iterdir())), 1)

    def test_unexpected_legacy_studio_alias_blocks_switch(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self.source_fixture(root)
            hub, client = root / "hub", root / "client"
            client.mkdir(parents=True)
            (client / "studio").mkdir()
            with self.assertRaises(self.module.LocalInstallError):
                self.module.plan_install(source, hub, [client], explicit=True)


if __name__ == "__main__":
    unittest.main()
