from __future__ import annotations

import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class ProviderProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "provider_process_tests",
            "integrations/ralph-harness/scripts/provider_process.py",
        )

    def spec(self, root: Path, script: Path, *, timeout: int = 5) -> dict:
        executable = Path(sys.executable).resolve()
        return {
            "schemaVersion": 1,
            "adapterId": "fixture",
            "executable": str(executable),
            "executableHash": self.module.compute_executable_hash(executable),
            "arguments": [script.name],
            "cwd": ".",
            "timeoutSeconds": timeout,
            "environmentMode": "empty",
        }

    def approval(self, spec: dict, script: Path) -> dict:
        return {
            "schemaVersion": 1,
            "adapterId": spec["adapterId"],
            "executable": spec["executable"],
            "executableHash": spec["executableHash"],
            "entryPoint": script.name,
            "entryPointHash": hashlib.sha256(script.read_bytes()).hexdigest(),
            "argumentMode": "single-project-entry",
        }

    def test_shell_free_hashed_fixture_process_returns_hash_only_receipt(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "fixture.py"
            script.write_text("print('provider-ok')\n", encoding="utf-8")
            spec = self.spec(root, script)
            receipt = self.module.run_fixture_process(spec, root, self.approval(spec, script))
            self.assertEqual(receipt["exitCode"], 0)
            self.assertFalse(receipt["timedOut"])
            self.assertFalse(receipt["rawOutputRetained"])
            self.assertEqual(
                receipt["stdoutHash"], hashlib.sha256(b"provider-ok\n").hexdigest()
            )
            self.assertNotIn("provider-ok", str(receipt))

    def test_executable_drift_and_dangerous_arguments_are_rejected(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "fixture.py"
            script.write_text("raise SystemExit(0)\n", encoding="utf-8")
            for field, value in (
                ("executableHash", "0" * 64),
                ("arguments", ["--permission-mode=bypassPermissions"]),
                ("arguments", ["--permission-mode", "bypassPermissions"]),
                ("environmentMode", "inherit"),
                ("cwd", "../outside"),
            ):
                candidate = self.spec(root, script)
                candidate[field] = value
                with self.subTest(field=field), self.assertRaises(
                    self.module.ProcessAdapterError
                ):
                    self.module.validate_fixture_launch_spec(candidate, root, self.approval(self.spec(root, script), script))

    def test_nonzero_exit_is_preserved_not_guessed_from_logs(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "fixture.py"
            script.write_text(
                "import sys\nprint('looks successful')\nsys.exit(7)\n",
                encoding="utf-8",
            )
            spec = self.spec(root, script)
            receipt = self.module.run_fixture_process(spec, root, self.approval(spec, script))
            self.assertEqual(receipt["exitCode"], 7)
            self.assertFalse(receipt["timedOut"])

    def test_self_approved_shell_or_unapproved_entry_point_is_rejected(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "fixture.py"
            script.write_text("raise SystemExit(0)\n", encoding="utf-8")
            spec = self.spec(root, script)
            approval = self.approval(spec, script)
            approval["entryPointHash"] = "0" * 64
            with self.assertRaises(self.module.ProcessAdapterError):
                self.module.validate_fixture_launch_spec(spec, root, approval)

            shell = Path("/bin/sh").resolve()
            shell_spec = dict(spec)
            shell_spec["executable"] = str(shell)
            shell_spec["executableHash"] = self.module.compute_executable_hash(shell)
            shell_spec["arguments"] = ["fixture.py"]
            shell_approval = self.approval(shell_spec, script)
            with self.assertRaises(self.module.ProcessAdapterError):
                self.module.validate_fixture_launch_spec(shell_spec, root, shell_approval)

            with self.assertRaises(self.module.ProcessAdapterError):
                self.module.validate_launch_spec(spec, root)

    def test_timeout_is_terminal_and_not_reported_as_success(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "fixture.py"
            script.write_text("import time\ntime.sleep(2)\n", encoding="utf-8")
            spec = self.spec(root, script, timeout=1)
            receipt = self.module.run_fixture_process(spec, root, self.approval(spec, script))
            self.assertIsNone(receipt["exitCode"])
            self.assertTrue(receipt["timedOut"])


if __name__ == "__main__":
    unittest.main()
