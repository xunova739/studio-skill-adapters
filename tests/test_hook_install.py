import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from module_loader import REPO_ROOT, load_module


class HookInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "install_claude_hook",
            "adapters/claude-code/install_hook.py",
        )
        cls.source_hook = REPO_ROOT / "adapters/claude-code/hook_adapter.py"

    def test_preview_is_read_only_and_apply_preserves_existing_settings(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / ".claude" / "settings.json"
            settings.parent.mkdir()
            settings.write_text(
                json.dumps({"permissions": {"allow": ["Read"]}}) + "\n",
                encoding="utf-8",
            )
            before = settings.read_bytes()

            plan = self.module.plan_install(root, self.source_hook)
            self.assertEqual(settings.read_bytes(), before)
            self.assertFalse((root / ".studio/runtime/claude/hook_adapter.py").exists())

            result = self.module.apply_install(root, self.source_hook, plan)
            installed = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(installed["permissions"]["allow"], ["Read"])
            self.assertEqual(result["changed"], 2)

    def test_installed_registration_uses_stdin_and_blocks_state_write(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            root.mkdir(exist_ok=True)
            plan = self.module.plan_install(root, self.source_hook)
            self.module.apply_install(root, self.source_hook, plan)
            state = root / ".studio/project-state.json"
            state.write_text('{"schema_version": 1}\n', encoding="utf-8")

            settings = json.loads(
                (root / ".claude/settings.json").read_text(encoding="utf-8")
            )
            command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {"file_path": str(state), "content": "{}"},
            }
            environment = dict(os.environ)
            environment["CLAUDE_PROJECT_DIR"] = str(root)
            completed = subprocess.run(
                command,
                cwd=root,
                input=json.dumps(payload),
                text=True,
                shell=True,
                capture_output=True,
                env=environment,
                check=False,
            )
            self.assertEqual(completed.returncode, 0)
            output = json.loads(completed.stdout)
            self.assertEqual(
                output["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_installed_command_uses_claude_project_dir_from_subdirectory(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "nested"
            nested.mkdir()
            plan = self.module.plan_install(root, self.source_hook)
            self.module.apply_install(root, self.source_hook, plan)
            state = root / ".studio/project-state.json"
            state.write_text('{"schema_version": 1}\n', encoding="utf-8")

            settings = json.loads(
                (root / ".claude/settings.json").read_text(encoding="utf-8")
            )
            command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            completed = subprocess.run(
                command,
                cwd=nested,
                input=json.dumps(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Write",
                        "tool_input": {"file_path": str(state), "content": "{}"},
                    }
                ),
                text=True,
                shell=True,
                capture_output=True,
                env={**os.environ, "CLAUDE_PROJECT_DIR": str(root)},
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            output = json.loads(completed.stdout)
            self.assertEqual(
                output["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_install_registers_all_lifecycle_events_project_locally(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = self.module.plan_install(root, self.source_hook)
            self.module.apply_install(root, self.source_hook, plan)

            settings = json.loads(
                (root / ".claude/settings.json").read_text(encoding="utf-8")
            )
            self.assertEqual(set(settings["hooks"]), set(self.module.HOOK_EVENTS))
            for event, matcher in self.module.HOOK_EVENTS.items():
                groups = settings["hooks"][event]
                self.assertEqual(len(groups), 1)
                if matcher:
                    self.assertEqual(groups[0]["matcher"], matcher)
                else:
                    self.assertNotIn("matcher", groups[0])
                self.assertEqual(
                    groups[0]["hooks"][0]["command"],
                    self.module.HOOK_COMMAND,
                )

    def test_repeated_install_is_idempotent(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = self.module.plan_install(root, self.source_hook)
            self.module.apply_install(root, self.source_hook, first)
            second = self.module.plan_install(root, self.source_hook)
            result = self.module.apply_install(root, self.source_hook, second)
            settings = json.loads(
                (root / ".claude/settings.json").read_text(encoding="utf-8")
            )
            for event in self.module.HOOK_EVENTS:
                self.assertEqual(len(settings["hooks"][event]), 1)
            self.assertEqual(result["changed"], 0)

    def test_install_preserves_user_hooks_for_each_event(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / ".claude/settings.json"
            settings.parent.mkdir()
            settings.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "PreToolUse": [
                                {
                                    "matcher": "Read",
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "python3 user_pre.py",
                                        }
                                    ],
                                }
                            ],
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "python3 user_stop.py",
                                        }
                                    ]
                                }
                            ],
                        }
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            plan = self.module.plan_install(root, self.source_hook)
            self.module.apply_install(root, self.source_hook, plan)
            installed = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(
                installed["hooks"]["PreToolUse"][0]["hooks"][0]["command"],
                "python3 user_pre.py",
            )
            self.assertEqual(
                installed["hooks"]["Stop"][0]["hooks"][0]["command"],
                "python3 user_stop.py",
            )
            self.assertTrue(
                any(
                    group["hooks"][0]["command"] == self.module.HOOK_COMMAND
                    for group in installed["hooks"]["PreToolUse"]
                )
            )

    def test_uninstall_removes_only_receipted_unchanged_artifacts(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_plan = self.module.plan_install(root, self.source_hook)
            installed = self.module.apply_install(root, self.source_hook, install_plan)
            uninstall_plan = self.module.plan_uninstall(root, installed["receipt"])
            result = self.module.apply_uninstall(root, uninstall_plan)

            self.assertFalse(
                (root / ".studio/runtime/claude/hook_adapter.py").exists()
            )
            settings = json.loads(
                (root / ".claude/settings.json").read_text(encoding="utf-8")
            )
            for event in self.module.HOOK_EVENTS:
                self.assertFalse(settings.get("hooks", {}).get(event))
            self.assertEqual(result["removed"], 1)

    def test_apply_install_and_uninstall_are_hash_protected(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / ".claude/settings.json"
            settings.parent.mkdir()
            plan = self.module.plan_install(root, self.source_hook)
            settings.write_text("{}\n", encoding="utf-8")
            with self.assertRaises(self.module.HookInstallError):
                self.module.apply_install(root, self.source_hook, plan)

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_plan = self.module.plan_install(root, self.source_hook)
            installed = self.module.apply_install(root, self.source_hook, install_plan)
            settings = root / ".claude/settings.json"
            payload = json.loads(settings.read_text(encoding="utf-8"))
            payload["hooks"]["Stop"].append(
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": "python3 user_after_install.py",
                        }
                    ]
                }
            )
            settings.write_text(json.dumps(payload) + "\n", encoding="utf-8")
            with self.assertRaises(self.module.HookInstallError):
                self.module.plan_uninstall(root, installed["receipt"])

    def test_uninstall_preserves_user_hooks_after_receipted_install(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / ".claude/settings.json"
            settings.parent.mkdir()
            settings.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "python3 user_stop.py",
                                        }
                                    ]
                                }
                            ]
                        }
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            install_plan = self.module.plan_install(root, self.source_hook)
            installed = self.module.apply_install(root, self.source_hook, install_plan)
            uninstall_plan = self.module.plan_uninstall(root, installed["receipt"])
            self.module.apply_uninstall(root, uninstall_plan)

            remaining = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(
                remaining["hooks"]["Stop"][0]["hooks"][0]["command"],
                "python3 user_stop.py",
            )


if __name__ == "__main__":
    unittest.main()
