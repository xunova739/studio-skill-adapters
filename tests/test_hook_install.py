import json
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
            completed = subprocess.run(
                command,
                cwd=root,
                input=json.dumps(payload),
                text=True,
                shell=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0)
            output = json.loads(completed.stdout)
            self.assertEqual(
                output["hookSpecificOutput"]["permissionDecision"], "deny"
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
            self.assertEqual(len(settings["hooks"]["PreToolUse"]), 1)
            self.assertEqual(result["changed"], 0)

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
            self.assertFalse(settings.get("hooks", {}).get("PreToolUse"))
            self.assertEqual(result["removed"], 1)


if __name__ == "__main__":
    unittest.main()
