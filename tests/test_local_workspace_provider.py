import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class LocalWorkspaceProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "local_workspace_provider",
            "integrations/local-workspace/scripts/local_workspace_provider.py",
        )

    def profile(self, **overrides):
        values = {
            "github_repository": "xunova739/studio-skill-adapters",
            "lark_user_auth_verified": True,
            "bot_message_evidence": "unverified",
        }
        values.update(overrides)
        return self.module.build_profile(**values)

    def test_feishu_user_routes_and_bot_message_route_are_separate(self) -> None:
        profile = self.profile()
        routes = profile["communication"]["routes"]
        self.assertEqual(profile["communication"]["provider"], "lark-cli")
        self.assertEqual(routes["documents"]["skill"], "lark-doc")
        self.assertEqual(routes["base"]["skill"], "lark-base")
        self.assertEqual(routes["sheets"]["skill"], "lark-sheets")
        self.assertEqual(routes["drive"]["skill"], "lark-drive")
        self.assertEqual(routes["messages"]["skill"], "lark-im")
        self.assertEqual(routes["documents"]["identity"], "user")
        self.assertEqual(routes["messages"]["identity"], "bot")
        self.assertEqual(
            self.module.assert_capability_allowed(profile, "documents")["status"],
            "available",
        )
        with self.assertRaises(self.module.LocalWorkspaceProviderError):
            self.module.assert_capability_allowed(profile, "messages")

    def test_unverified_user_auth_does_not_erase_verified_bot_send_capability(self) -> None:
        profile = self.profile(
            lark_user_auth_verified=False,
            bot_message_evidence="operator-confirmed-prior-success",
        )
        for capability in ("documents", "base", "sheets", "drive"):
            with self.assertRaises(self.module.LocalWorkspaceProviderError):
                self.module.assert_capability_allowed(profile, capability)
        route = self.module.assert_capability_allowed(profile, "messages")
        self.assertEqual(route["identity"], "bot")

    def test_unverified_user_and_bot_evidence_blocks_every_feishu_capability(self) -> None:
        profile = self.profile(lark_user_auth_verified=False)
        for capability in ("documents", "base", "sheets", "drive", "messages"):
            with self.assertRaises(self.module.LocalWorkspaceProviderError):
                self.module.assert_capability_allowed(profile, capability)

    def test_message_route_uses_bot_capability_evidence_not_user_scope(self) -> None:
        profile = self.profile(
            bot_message_evidence="operator-confirmed-prior-success"
        )
        route = self.module.assert_capability_allowed(profile, "messages")
        self.assertEqual(route["status"], "available")
        self.assertEqual(route["identity"], "bot")
        bot = profile["communication"]["botMessages"]
        self.assertTrue(bot["capabilityVerified"])
        self.assertEqual(bot["command"], "lark-cli im +messages-send")
        self.assertEqual(bot["requiredScope"], "im:message:send_as_bot")
        self.assertEqual(profile["externalWrites"], "explicit-only")

    def test_unknown_bot_message_evidence_fails_closed(self) -> None:
        with self.assertRaises(self.module.LocalWorkspaceProviderError):
            self.profile(bot_message_evidence="user-oauth-scope")

    def test_github_is_exact_and_never_automatic(self) -> None:
        profile = self.profile()
        source = profile["sourceControl"]
        self.assertEqual(source["provider"], "github")
        self.assertEqual(
            source["remoteUrl"],
            "https://github.com/xunova739/studio-skill-adapters.git",
        )
        self.assertEqual(source["publishPolicy"], "explicit-demand-branch-draft-pr")
        self.assertFalse(source["autoPush"])
        with self.assertRaises(self.module.LocalWorkspaceProviderError):
            self.module.build_profile(
                github_repository="gitlab.example.com/team/studio",
                lark_user_auth_verified=True,
                bot_message_evidence="unverified",
            )

    def test_configuration_is_explicit_atomic_path_neutral_and_idempotent(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(self.module.LocalWorkspaceProviderError):
                self.module.plan_configuration(root, self.profile(), explicit=False)

            plan = self.module.plan_configuration(root, self.profile(), explicit=True)
            self.assertFalse((root / ".studio/providers/local-workspace.json").exists())
            first = self.module.apply_configuration(root, plan)
            self.assertEqual(first["changed"], 1)
            config_path = root / ".studio/providers/local-workspace.json"
            config = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(config, self.profile())
            self.assertNotIn(str(root), config_path.read_text(encoding="utf-8"))
            self.assertNotRegex(
                config_path.read_text(encoding="utf-8").lower(),
                r"(token|secret|password)\s*[:=]",
            )

            second_plan = self.module.plan_configuration(
                root, self.profile(), explicit=True
            )
            self.assertEqual(
                self.module.apply_configuration(root, second_plan)["changed"], 0
            )

    def test_legacy_internal_providers_are_explicitly_denied(self) -> None:
        profile = self.profile()
        denied = set(profile["deniedLegacyProviders"])
        self.assertIn("dingtalk-mcp", denied)
        self.assertIn("gitlab", denied)
        self.assertIn("internal-cloud-schedulers", denied)


if __name__ == "__main__":
    unittest.main()
