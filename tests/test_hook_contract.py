import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from module_loader import REPO_ROOT, load_module


class HookContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "claude_hook_adapter",
            "adapters/claude-code/hook_adapter.py",
        )
        cls.script = REPO_ROOT / "adapters/claude-code/hook_adapter.py"

    def test_official_stdin_envelope_blocks_direct_state_write(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio" / "project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "cwd": str(root),
                "tool_input": {
                    "file_path": str(root / ".studio" / "project-state.json"),
                    "content": "{}",
                },
            }
            decision = self.module.evaluate_event(payload, root)
            self.assertEqual(
                decision["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_legacy_environment_cannot_override_stdin(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            state = root / ".studio" / "project-state.json"
            state.write_text('{"schema_version": 1}\n', encoding="utf-8")
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "cwd": str(root),
                "tool_input": {"file_path": str(state), "content": "{}"},
            }
            environment = dict(os.environ)
            environment.update(
                {
                    "CLAUDE_HOOK_EVENT": "PostToolUse",
                    "CLAUDE_HOOK_TOOL_NAME": "Read",
                    "CLAUDE_TOOL_INPUT": "{}",
                }
            )
            completed = subprocess.run(
                [sys.executable, str(self.script), "--project-root", str(root)],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                env=environment,
                check=False,
            )
            self.assertEqual(completed.returncode, 0)
            output = json.loads(completed.stdout)
            self.assertEqual(
                output["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_malformed_input_fails_closed_for_active_project(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio" / "project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            completed = subprocess.run(
                [sys.executable, str(self.script), "--project-root", str(root)],
                input="{malformed",
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 2)
            self.assertNotIn("{malformed", completed.stderr)

    def test_inactive_project_is_noop(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {"file_path": str(root / "file.txt")},
            }
            self.assertIsNone(self.module.evaluate_event(payload, root))

    def test_bash_cannot_hide_relative_state_write_or_indirect_writer(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio/project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            commands = (
                "cd .studio && printf x > project-state.json",
                "TARGET=.studio/project-state.json; printf x > $TARGET",
                "python3 -c 'open(\".studio/project-state.json\",\"w\").write(\"x\")'",
                "perl -e 'open F,\">.studio/project-state.json\"'",
            )
            for command in commands:
                with self.subTest(command=command):
                    decision = self.module.evaluate_event(
                        {
                            "hook_event_name": "PreToolUse",
                            "tool_name": "Bash",
                            "cwd": str(root),
                            "tool_input": {"command": command},
                        },
                        root,
                    )
                    self.assertEqual(
                        decision["hookSpecificOutput"]["permissionDecision"], "deny"
                    )

    def test_bash_cwd_and_read_only_allowlist_fail_closed(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio/project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            allowed = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "cwd": str(root),
                    "tool_input": {"command": "git status --short"},
                },
                root,
            )
            self.assertIsNone(allowed)

            for cwd in (str(root / ".studio"), str(root.parent)):
                with self.subTest(cwd=cwd):
                    decision = self.module.evaluate_event(
                        {
                            "hook_event_name": "PreToolUse",
                            "tool_name": "Bash",
                            "cwd": cwd,
                            "tool_input": {"command": "git status"},
                        },
                        root,
                    )
                    self.assertEqual(
                        decision["hookSpecificOutput"]["permissionDecision"], "deny"
                    )

            with self.assertRaises(self.module.HookInputError):
                self.module.evaluate_event(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Bash",
                        "tool_input": {"command": "git status"},
                    },
                    root,
                )

    def test_relative_write_target_is_resolved_from_official_cwd(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio/project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            nested = root / "nested"
            nested.mkdir()
            decision = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "cwd": str(nested),
                    "tool_input": {
                        "file_path": "../.studio/project-state.json",
                        "content": "{}",
                    },
                },
                root,
            )
            self.assertEqual(
                decision["hookSpecificOutput"]["permissionDecision"], "deny"
            )
            outside = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "cwd": str(nested),
                    "tool_input": {
                        "file_path": "../../outside-project.txt",
                        "content": "forbidden",
                    },
                },
                root,
            )
            self.assertEqual(
                outside["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_allowed_read_paths_must_stay_inside_project_and_avoid_credentials(
        self,
    ) -> None:
        with TemporaryDirectory() as tmp, TemporaryDirectory() as external_tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio/project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            (root / "src").mkdir()
            (root / "src/readme.txt").write_text("safe\n", encoding="utf-8")
            (root / ".env").write_text("fixture-only\n", encoding="utf-8")
            external = Path(external_tmp) / "outside.txt"
            external.write_text("outside\n", encoding="utf-8")
            (root / "outside-link").symlink_to(external)

            allowed = (
                "git status --short",
                "git diff -- src/readme.txt",
                "cat src/readme.txt",
                "head -n 1 src/readme.txt",
                "ls -la src",
                "rg --no-config safe src",
            )
            for command in allowed:
                with self.subTest(allowed=command):
                    self.assertIsNone(
                        self.module.evaluate_event(
                            {
                                "hook_event_name": "PreToolUse",
                                "tool_name": "Bash",
                                "cwd": str(root),
                                "tool_input": {"command": command},
                            },
                            root,
                        )
                    )

            denied = (
                "cat ../outside.txt",
                "cat /etc/passwd",
                "cat ~/.ssh/id_rsa",
                "cat .env",
                "cat outside-link",
                "head -n 1 ../outside.txt",
                "ls ../",
                "git diff -- ../outside.txt",
                "git show HEAD:.env",
                "rg safe src",
                "rg --no-config safe ../",
                "rg --no-config --files-from paths.txt safe src",
                "rg --no-config --pre helper safe src",
                "rg --no-config --hostname-bin helper safe src",
                "rg --no-config --ignore-file .env safe src",
                "rg --no-config --hidden safe .",
                "rg --no-config --no-ignore safe .",
                "rg --no-config --unrestricted safe .",
                "rg --no-config -u safe .",
            )
            for command in denied:
                with self.subTest(denied=command):
                    decision = self.module.evaluate_event(
                        {
                            "hook_event_name": "PreToolUse",
                            "tool_name": "Bash",
                            "cwd": str(root),
                            "tool_input": {"command": command},
                        },
                        root,
                    )
                    self.assertEqual(
                        decision["hookSpecificOutput"]["permissionDecision"],
                        "deny",
                    )

            secret_cwd = root / ".ssh"
            secret_cwd.mkdir()
            cwd_decision = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "cwd": str(secret_cwd),
                    "tool_input": {"command": "rg --no-config safe"},
                },
                root,
            )
            self.assertEqual(
                cwd_decision["hookSpecificOutput"]["permissionDecision"], "deny"
            )


if __name__ == "__main__":
    unittest.main()
