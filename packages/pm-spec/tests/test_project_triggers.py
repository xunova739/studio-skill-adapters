"""Use real Git events in temporary repositories, never trust a Codex hook."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PM = Path(__file__).resolve().parents[1]
SCRIPT = PM / "scripts" / "pm_watch.py"


class TriggerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "team's work"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Local Test")
        self.git("config", "user.email", "test@example.invalid")
        self.hook = self.root / ".git/hooks/post-commit"
        self.hook.parent.mkdir(exist_ok=True)
        self.cli("init")
        (self.root / "widget.js").write_text("v1")
        (self.root / "copy.md").write_text("Label")
        for name in ("MOD-FIRST", "MOD-SECOND"):
            self.cli("track", "--module", name, "--watch", "widget.js", "--review", "copy.md")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True,
                              check=True, timeout=10)

    def cli(self, *args, rc=0):
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), *args, "--root", str(self.root)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, rc, result.stdout+result.stderr)
        return result.stdout+result.stderr

    def test_real_commit_reminds_both_without_ack(self):
        self.cli("enable-git")
        self.cli("enable-git")
        self.git("add", "widget.js")
        self.assertNotIn("MOD-FIRST", self.git("commit", "-qm", "base").stderr)
        (self.root / "widget.js").write_text("v2")
        self.git("add", "widget.js")
        msg = self.git("commit", "-qm", "change").stderr
        for name in ("MOD-FIRST","MOD-SECOND"):
            self.assertIn(name, msg)
        self.cli("check", rc=1)
        self.cli("disable-git")
        self.assertFalse(self.hook.exists())

    def test_does_not_clobber_foreign_hook_or_redirected_directory(self):
        self.hook.write_text("custom")
        self.cli("enable-git", rc=2)
        self.cli("disable-git", rc=2)
        self.assertEqual(self.hook.read_text(),"custom")
        self.git("config","core.hooksPath","../private")
        self.cli("enable-git", rc=2)
        self.assertFalse((self.root.parent/"private").exists())

    def test_prompt_and_copy_reference(self):
        self.assertIn("references/ui-copy.md", (PM/"SKILL.md").read_text())
        self.assertIn("COPY-", (PM/"references/ui-copy.md").read_text())
        groups=json.loads((self.root/".codex/hooks.json").read_text())["hooks"]
        self.assertIn("PostToolUse",groups)
        (self.root/"widget.js").write_text("v2")
        cmd=groups["PostToolUse"][0]["hooks"][0]["command"]
        p=subprocess.run(cmd,shell=True,cwd=self.root,input=json.dumps(
            {"hook_event_name":"PostToolUse","tool_name":"apply_patch","cwd":str(self.root)}),
            capture_output=True,text=True,check=True,timeout=10)
        self.assertIn("MOD-SECOND", json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"])
