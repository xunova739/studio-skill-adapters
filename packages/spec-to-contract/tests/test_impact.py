"""Only temporary projects are inspected. The fixture is independent of Studio sources."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_impact.py"


class ImpactTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rows = []
        self.checks: list[dict] = []
        self.file("src/math.ts", "export const value = 2")
        self.file("src/index.ts", "export {value} from './math'")
        self.file("src/ui.js", "import {value} from '@/index';")
        self.file("ui.html", '<script src="src/ui.js?v=1"></script>')
        self.file("docs/usage.md", "[guide](../ui.html)")
        self.file("tests/shared.js", "const m=require('../src/math');")
        self.file("tests/ui.js", "import('../src/ui.js');")
        self.module("MOD-CORE", ["src/*.ts"], ["tests/shared.js"])
        self.module("MOD-UI", ["src/ui.js", "ui.html"], ["tests/ui.js"], ["docs/usage.md"])
        self.action = dict(id="ACT-COUNT", moduleId="MOD-CORE", status="approved", impact=self.checks)
        self.freeze()

    def file(self, name, text=""):
        dest = self.root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)

    def module(self, key, files, tests, docs=None):
        self.rows.append(dict(id=key, name=key, owner="team", responsibility="demo",
                              aliases=[], status="active", files=files, tests=tests, docs=docs or []))
        self.checks.append(dict(moduleId=key, assertion="Two records produce the same total",
                                tests=list(tests), docs=list(docs or [])))

    def freeze(self):
        self.file("modules.json", json.dumps({"modules": self.rows}))
        self.file("flow.json", json.dumps({"moduleSource": "modules.json", "actions": [self.action]}))

    def cli(self, *args, code=0, discovery=False):
        mode = ["--modules", "modules.json"] if discovery else ["--flow", "flow.json"]
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(self.root),
                               *mode, *args], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout[:1000])
        return json.loads(proc.stdout)

    def test_transitive_html_js_tests_and_docs(self):
        report = self.cli("--changed", "src/math.ts")
        self.assertEqual(report["affectedModules"], ["MOD-CORE", "MOD-UI"])
        self.assertTrue({"ui.html", "docs/usage.md", "tests/ui.js"} <= set(report["consumers"]))
        self.assertIn("src/ui.js", report["sourceHashes"])
        self.assertEqual(report["unmapped"], [])
        self.assertEqual(self.cli("--changed", "src/math.ts", discovery=True)["mode"], "discovery")

    def test_omitted_module_and_incomplete_evidence(self):
        row = self.checks.pop()
        self.freeze()
        self.assertIn("MOD-UI", str(self.cli("--changed", "src/math.ts", code=1)["issues"]))
        for key, bad in [("tests", []), ("docs", []), ("assertion", " ")]:
            with self.subTest(key=key):
                self.checks.append({**row, key: bad})
                self.freeze()
                self.cli("--changed", "src/math.ts", code=1)
                self.checks.pop()

    def test_new_consumer_not_in_catalog(self):
        self.file("hidden/summary.ts", "import {value} from '../src/math';")
        r = self.cli("--changed", "src/math.ts", code=1)
        self.assertIn("hidden/summary.ts", r["unmapped"])

    def test_multiple_owners_and_retirement(self):
        self.module("MOD-OTHER", ["src/math.ts"], ["tests/shared.js"])
        self.freeze()
        self.assertIn("MOD-OTHER", self.cli("--changed", "src/math.ts")["affectedModules"])
        self.rows[-1]["status"] = "retired"
        self.freeze()
        self.cli("--changed", "src/math.ts", code=1)

    def test_stale_evidence_and_missing_test(self):
        self.cli("--changed", "src/math.ts", "--output", str(self.root / "report.json"))
        self.file("ui.html", '<script src="src/ui.js"></script>New')
        self.cli("--changed", "src/math.ts", "--verify", "report.json", code=1)
        (self.root / "tests/ui.js").unlink()
        self.cli("--changed", "src/math.ts", code=1)

    def test_python_imports_and_cycles(self):
        self.file("pkg/a.py", "from .b import value")
        self.file("pkg/b.py", "from . import a")
        self.file("runner.py", "import pkg.a")
        self.rows[0]["files"] += ["pkg/*.py", "runner.py"]
        self.freeze()
        r = self.cli("--changed", "pkg/b.py")
        self.assertEqual(set(r["consumers"]), {"pkg/a.py", "runner.py"})

    def test_git_delete_and_untracked(self):
        def git(*params):
            subprocess.run(["git", *params], cwd=self.root, check=True, capture_output=True)
        git("init", "-q")
        git("add", "--", "src", "ui.html", "tests", "docs", "flow.json", "modules.json")
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
        (self.root / "src/math.ts").unlink()
        self.file("outside.js", "export const n=0")
        r = self.cli("--base", "HEAD", code=1)
        self.assertIn("src/math.ts", r["changedFiles"])
        self.assertIn("ui.html", r["consumers"])
        self.assertIn("outside.js", r["unmapped"])

    def test_second_page_and_tests_loading_source_by_name(self):
        self.file("second.html", '<script src="/src/ui.js?x=1"></script>')
        self.file("tests/a.test.mjs", "readFileSync('src/math.ts','utf-8')")
        r = self.cli("--changed", "src/math.ts", code=1)
        self.assertEqual(r["unmapped"], ["second.html", "tests/a.test.mjs"])

    def test_new_consumer_invalidates_retained_report(self):
        self.cli("--changed", "src/math.ts", "--output", str(self.root / "report.json"))
        self.file("src/b.ts", "import {value} from './math'")
        self.cli("--changed", "src/math.ts", "--verify", "report.json", code=1)

    def test_discovery_lists_target_evidence(self):
        result = self.cli("--changed", "src/math.ts", discovery=True)
        self.assertEqual(result["required"]["MOD-UI"]["docs"], ["docs/usage.md"])

    def test_impact_cannot_be_self_certified_by_listing_product_as_test(self):
        self.rows[0]["tests"] = self.checks[0]["tests"] = ["src/math.ts"]
        self.rows[0]["files"].append("tests/shared.js")
        self.freeze()
        self.cli("--changed", "src/math.ts", code=1)

    def test_actions_do_not_lend_coverage_to_each_other(self):
        second = dict(self.action, id="ACT-EDIT", impact=[])
        self.file("flow.json", json.dumps({"moduleSource":"modules.json", "actions":[self.action,second]}))
        self.cli("--changed", "src/math.ts", "--action", "ACT-EDIT", code=1)
        self.cli("--changed", "src/math.ts", "--action", "ACT-COUNT")

    def test_directory_and_nonexistent_file(self):
        self.cli("--changed", "src", code=2)
        self.cli("--changed", "src/never.ts", code=1)

    def test_escape_and_unbound_action(self):
        self.cli("--changed", "../bad.ts", code=2)
        self.action["status"] = "blocked"
        self.freeze()
        self.cli("--changed", "src/math.ts", code=1)


if __name__ == "__main__":
    unittest.main()
