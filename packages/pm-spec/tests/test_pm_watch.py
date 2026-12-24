"""Use synthetic, isolated project files. Never register a user-level hook."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/pm_watch.py"


class WatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "project one's"
        self.ui = self.root / "ui"
        self.ui.mkdir(parents=True)
        self.code = self.ui / "page.ts"
        self.rules = self.root / "rules.json"
        self.prd = self.root / "spec.md"
        self.code.write_text("before")
        self.rules.write_text('{"version":"1"}')
        self.prd.write_text("Approved sample")
        self.config = self.root / ".codex"
        self.state = self.config / "pm-watch.json"

    def cli(self, *args, rc=0):
        run = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args, "--root", str(self.root)],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(run.returncode, rc, run.stderr + run.stdout)
        return run.stdout + run.stderr

    def track(self, module="MOD-X", rc=0):
        self.cli("track", "--module", module, "--watch", "rules.json", "--watch",
                 "ui/page.ts", "--review", "spec.md", rc=rc)

    def test_unregistered_fails(self):
        self.cli("check", rc=2)
        self.cli("init")
        self.cli("check", rc=2)
        self.track()
        self.cli("check", "--module", "MOD-NOT-REGISTERED", rc=2)

    def test_drift_cannot_be_cleared_by_reregister(self):
        self.cli("init")
        self.track()
        self.track()
        self.cli("check")
        before = self.state.read_bytes()
        self.rules.write_text('{"version":"2"}')
        self.track()
        self.assertEqual(self.state.read_bytes(), before)
        warning = self.cli("check", rc=1)
        self.assertIn("MOD-X", warning)
        self.assertIn("spec.md", warning)
        self.assertIn("rules.json", warning)
        self.prd.write_text("Reviewed change")
        self.cli("check", rc=1)
        self.cli("ack", "--module", "MOD-X", "--reason", " ", rc=2)
        self.cli("ack", "--module", "MOD-X", "--reason", "Reviewed boundary")
        self.cli("check")

    def test_same_file_impacts_two_modules(self):
        self.cli("init")
        self.track()
        self.track("MOD-Y")
        self.code.write_text("v2")
        self.cli("ack", "--module", "MOD-X", "--reason", "No product change")
        self.cli("check", "--module", "MOD-X")
        self.assertIn("MOD-Y", self.cli("check", rc=1))

    def test_deleted_or_escaped_files_cannot_be_acknowledged(self):
        self.cli("init")
        self.track()
        self.code.unlink()
        self.assertIn("ui/page.ts", self.cli("check", rc=1))
        self.cli("ack", "--module", "MOD-X", "--reason", "ok", rc=2)
        self.code.symlink_to(SCRIPT)
        self.cli("check", rc=2)
        self.cli("track", "--module", "MOD-Y", "--watch", "../other", "--review", "spec.md", rc=2)

    def test_existing_hooks_are_preserved_and_subdirectory_invocation_works(self):
        self.config.mkdir()
        config = self.config / "hooks.json"
        other = {"hooks": [{"type":"command","command":"echo other"}]}
        config.write_text(json.dumps({"description":"keep", "hooks":{"Stop":[other]}}))
        self.cli("init")
        before = config.read_bytes()
        self.cli("init")
        self.assertEqual(config.read_bytes(),before)
        doc = json.loads(before)
        self.assertEqual(doc["description"],"keep")
        self.assertEqual(doc["hooks"]["Stop"][0],other)
        self.assertEqual(len(doc["hooks"]["Stop"]),2)
        self.track()
        self.code.write_text("private source")
        for name in ("SessionStart", "UserPromptSubmit", "Stop"):
            command = doc["hooks"][name][-1]["hooks"][0]["command"]
            event = {"hook_event_name":name, "prompt":"private prompt", "cwd":str(self.ui)}
            result = subprocess.run(command, shell=True, cwd=self.ui, input=json.dumps(event),
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            msg=json.loads(result.stdout)
            self.assertIn("MOD-X",msg["systemMessage"])
            if name != "Stop":
                self.assertEqual(msg["hookSpecificOutput"]["hookEventName"],name)
                self.assertIn("MOD-X",msg["hookSpecificOutput"]["additionalContext"])
            self.assertNotIn("decision",msg)
            self.assertNotIn("private",result.stdout+self.state.read_text())
        self.cli("check",rc=1)

    def test_malformed_existing_config_is_not_overwritten(self):
        self.config.mkdir()
        config=self.config/"hooks.json"
        config.write_text('{"hooks":{"Stop":{}}}')
        self.cli("init",rc=2)
        self.assertEqual(config.read_text(),'{"hooks":{"Stop":{}}}')
        self.assertFalse(self.state.exists())

    def test_document_only_change_requires_review(self):
        self.cli("init")
        self.track()
        self.prd.write_text("New scope")
        self.assertIn("spec.md", self.cli("check",rc=1))


if __name__ == "__main__":
    unittest.main()
