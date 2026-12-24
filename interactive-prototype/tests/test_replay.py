"""Synthetic observation records exercise the checker, not a real product UI."""
import base64
from copy import deepcopy
import hashlib
import json
import importlib.util
from pathlib import Path
from typing import Any
import tempfile
import subprocess
import sys
import unittest

path = Path(__file__).resolve().parents[1] / "scripts" / "check_replay.py"
spec = importlib.util.spec_from_file_location("check_replay", path)
assert spec and spec.loader
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        (self.root / "trace.json").write_text('{"case":"T01","action":"ACT-EDIT"}')
        row = {"id": "open", "selector": "#open", "role": "editor",
               "state": "pending", "event": "click", "expect": "drawer"}
        self.flow: dict[str, Any] = {"actions": [{"id": "ACT-EDIT", "status": "approved", "cases": ["T01", "T02"]}]}
        self.baseline: dict[str, Any] = {"controls": [row, dict(row, id="old", selector="#old")]}
        binding = {"action": "ACT-EDIT", "case": "T01"}
        self.changes: dict[str, Any] = {"remove": ["old"], "uiCases": ["T01"],
                        "add": [dict(row, id="edit", selector="#edit", expect={"writes": 1}, **binding)]}
        self.replay: dict[str, Any] = {"results": [
            {"id": "open", "actual": "drawer", "evidence": "trace.json"},
            {"id": "old", "actual": "removed", "evidence": "trace.json"},
            {"id": "edit", "actual": {"writes": 1}, "evidence": "trace.json", **binding}]}

    def verify(self):
        return checker.check(self.flow, self.baseline, self.changes, self.replay, self.root)

    def test_covered_but_visual_unverified(self):
        result = self.verify()
        self.assertEqual((result["matchedControls"], result["matchedCases"]), (3, 1))
        self.assertEqual(result["visualStatus"], "unverified")

    def test_missed_original_or_removed_control(self):
        for key in ("old", "open", "edit"):
            current = self.replay["results"]
            self.replay["results"] = [r for r in current if r["id"] != key]
            with self.assertRaisesRegex(ValueError, "control replay"):
                self.verify()
            self.replay["results"] = current

    def test_rejects_missing_case_wrong_action_or_no_decision(self):
        for key, value in (("case", "T02"), ("action", "ACT-OTHER")):
            row = self.replay["results"][-1]
            saved = row[key]
            row[key] = value
            with self.assertRaisesRegex(ValueError, "wrong action or case"):
                self.verify()
            row[key] = saved
        self.flow["actions"][0]["status"] = "blocked"
        with self.assertRaisesRegex(ValueError, "not approved"):
            self.verify()

    def test_requires_full_ui_subset(self):
        self.changes["uiCases"].append("T02")
        with self.assertRaisesRegex(ValueError, "UI case replay"):
            self.verify()

    def test_rejects_double_counting_and_wrong_value_type(self):
        self.replay["results"].append(deepcopy(self.replay["results"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.verify()
        self.replay["results"].pop()
        self.replay["results"][-1]["actual"] = {"writes": True}
        with self.assertRaisesRegex(ValueError, "outcome differs"):
            self.verify()

    def test_no_invented_or_escaped_evidence(self):
        (self.root / "empty").touch()
        (self.root / "escape").symlink_to(Path(__file__).resolve())
        for value in ("missing.json", "empty", "escape", "../outside", str(path)):
            self.replay["results"][0]["evidence"] = value
            with self.assertRaises(ValueError):
                self.verify()

    def strict_packet(self):
        self.flow["uiCases"] = ["T01"]
        rows = self.baseline["controls"] + self.changes["add"]
        for result, control in zip(self.replay["results"], rows):
            result.update({k:control[k] for k in ("selector", "role", "state", "event")})
            result["evidence"] = result["id"] + ".json"
            (self.root / result["evidence"]).write_text(json.dumps(result))
        self.replay["inputs"] = {}
        paths = []
        for label, value in zip(("flow", "baseline", "changes"),
                                (self.flow, self.baseline, self.changes)):
            file = self.root / (label + ".json")
            file.write_bytes((json.dumps(value) + "\r\n").encode())
            self.replay["inputs"][label] = hashlib.sha256(file.read_bytes()).hexdigest()
            paths.append(file)
        self.target = self.root / "dist"
        self.target.mkdir()
        (self.target / "index.html").write_text('<script src="ui/app.js"></script>')
        (self.target / "ui").mkdir()
        (self.target / "ui" / "app.js").write_text("start()")
        self.replay.update(checker.snapshot(*paths, targets=[self.target]))
        for item in self.replay["results"]:
            trace = self.root / item["evidence"]
            trace.write_text(json.dumps(dict(item, runSha256=self.replay["runSha256"])))
        return paths

    def strict_verify(self, paths):
        replay_path = self.root / "replay.json"
        replay_path.write_text(json.dumps(self.replay))
        return checker.verify_files(*paths, replay_path, strict=True, targets=[self.target])

    def test_strict_binds_original_bytes(self):
        paths = self.strict_packet()
        self.assertTrue(self.strict_verify(paths)["strict"])
        for path in paths:
            old = path.read_bytes()
            path.write_bytes(old.rstrip())
            with self.assertRaisesRegex(ValueError, "inputs"):
                self.strict_verify(paths)
            path.write_bytes(old)
        del self.replay["inputs"]["baseline"]
        with self.assertRaisesRegex(ValueError, "inputs"):
            self.strict_verify(paths)

    def test_strict_does_not_allow_reduced_cases(self):
        paths = self.strict_packet()
        self.flow["uiCases"].append("T02")
        paths[0].write_text(json.dumps(self.flow))
        self.replay.update(checker.snapshot(*paths, targets=[self.target]))
        with self.assertRaisesRegex(ValueError, "uiCases"):
            self.strict_verify(paths)

    def test_source_or_asset_changes_require_new_observations(self):
        paths = self.strict_packet()
        asset = self.target / "ui" / "app.js"
        original = asset.read_bytes()
        for mutation in ("change", "delete", "rename", "add"):
            with self.subTest(mutation=mutation):
                new = self.target / "ui" / "new.js"
                if mutation == "change":
                    asset.write_bytes(b"new()")
                elif mutation == "delete":
                    asset.unlink()
                elif mutation == "rename":
                    asset.rename(new)
                else:
                    new.write_bytes(b"new()")
                with self.assertRaisesRegex(ValueError, "inputs"):
                    self.strict_verify(paths)
                new.unlink(missing_ok=True)
                asset.write_bytes(original)
        self.assertTrue(self.strict_verify(paths)["strict"])
        source = self.root / "feature.ts"
        source.write_text("version1")
        frozen = checker.snapshot(*paths, targets=[self.target, source])
        source.write_text("version2")
        self.assertNotEqual(frozen, checker.snapshot(*paths, targets=[self.target, source]))

    def test_restamping_summary_alone_does_not_revalidate_old_evidence(self):
        paths = self.strict_packet()
        (self.target / "index.html").write_text("<main>updated</main>")
        self.replay.update(checker.snapshot(*paths, targets=[self.target]))
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.strict_verify(paths)

    def test_strict_rejects_legacy_receipt_and_missing_fingerprint(self):
        paths = self.strict_packet()
        receipt = self.root / self.replay["results"][0]["evidence"]
        trace = json.loads(receipt.read_bytes())
        trace.pop("runSha256")
        receipt.write_text(json.dumps(trace))
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.strict_verify(paths)
        self.replay.pop("runSha256")
        self.replay["inputs"].pop("target")
        with self.assertRaisesRegex(ValueError, "inputs"):
            self.strict_verify(paths)
        with self.assertRaisesRegex(ValueError, "target"):
            checker.verify_files(*paths, self.root / "replay.json", strict=True)

    def test_reject_empty_missing_and_linked_targets(self):
        paths = self.strict_packet()
        empty = self.root / "empty"
        empty.mkdir()
        linked = self.target / "cross"
        linked.symlink_to(self.root)
        for target in (empty, self.target, self.root / "missing", linked):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "target"):
                checker.snapshot(*paths, targets=[target])

    def test_snapshot_and_verify_cli(self):
        paths = self.strict_packet()
        cli = [sys.executable, "-B", str(path)]
        args = ["--target", str(self.target), *map(str, paths)]
        result = subprocess.run(cli + ["--snapshot"] + args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        snap = json.loads(result.stdout)
        self.assertEqual(snap, {k:self.replay[k] for k in ("inputs", "runSha256")})
        replay_path = self.root / "replay.json"
        replay_path.write_text(json.dumps(self.replay))
        verify = cli + ["--strict"] + args + [str(replay_path)]
        checked = subprocess.run(verify, capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(json.loads(checked.stdout)["runSha256"], snap["runSha256"])
        (self.target / "ui" / "app.js").write_text("stale")
        self.assertNotEqual(subprocess.run(verify, capture_output=True).returncode, 0)

    def test_receipt_text_and_data_are_checked_together(self):
        expected = {"button":"提交审核", "message":"已提交，等待审核", "pending":1, "active":0}
        self.changes["add"][0]["expect"] = expected
        row = self.replay["results"][-1]
        row["actual"] = expected.copy()
        paths = self.strict_packet()
        self.strict_verify(paths)
        for mismatch in ({"message":"已经生效"}, {"active":1}):
            row["actual"] = dict(expected, **mismatch)
            with self.assertRaisesRegex(ValueError, "outcome differs"):
                self.strict_verify(paths)

    def test_strict_rejects_wrong_context(self):
        paths = self.strict_packet()
        for row in self.replay["results"]:
            for field in ("selector", "role", "state", "event"):
                saved = row.pop(field)
                with self.assertRaisesRegex(ValueError, field):
                    self.strict_verify(paths)
                row[field] = saved

    def test_strict_requires_individual_matching_traces(self):
        paths = self.strict_packet()
        row = self.replay["results"][-1]
        evidence = self.root / row["evidence"]
        for trace in ({"id":"other","actual":row["actual"]},
                      {"id":"edit","actual":{"writes":True}}, {"id":"edit"}):
            evidence.write_text(json.dumps(trace))
            with self.assertRaisesRegex(ValueError, "evidence"):
                self.strict_verify(paths)
        row["evidence"] = "open.json"
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.strict_verify(paths)

    def test_typed_quantities_and_negative_results(self):
        row = self.baseline["controls"][0]
        result = self.replay["results"][0]
        for value in (10, 0, False, True, 0.5):
            row["expect"] = result["actual"] = value
            self.verify()
            result["actual"] = str(value)
            with self.assertRaises(ValueError):
                self.verify()
        invalid: tuple[Any, ...] = (None, "", {}, [], float("nan"))
        for bad in invalid:
            row["expect"] = result["actual"] = bad
            with self.assertRaises(ValueError):
                self.verify()

    def test_regions_are_accounted_for(self):
        self.baseline["regions"] = ["header", "actions"]
        with self.assertRaisesRegex(ValueError, "region inventory"):
            self.verify()
        self.changes.update(unchangedRegions=["header"], changedRegions={"actions": "ACT-EDIT"})
        with self.assertRaisesRegex(ValueError, "screenshots"):
            self.verify()
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aZkAAAAASUVORK5CYII=")
        for f in ("a.png", "b.png"):
            (self.root / f).write_bytes(png)
        self.replay["regions"] = [{"id": "header", "before": "a.png", "after": "a.png"}]
        with self.assertRaisesRegex(ValueError, "two screenshots"):
            self.verify()
        self.replay["regions"][0]["after"] = "b.png"
        self.assertEqual(self.verify()["visualStatus"], "needs-review")


if __name__ == "__main__":
    unittest.main()
