from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.source_inventory import (
    build_release_source_evidence,
    compare_snapshot,
    snapshot_directory,
    validate_release_source_evidence,
)


class SourceInventoryTests(unittest.TestCase):
    def test_snapshot_is_deterministic_and_detects_mutation(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("alpha\n", encoding="utf-8")
            (root / "nested").mkdir()
            (root / "nested" / "b.txt").write_text("beta\n", encoding="utf-8")

            first = snapshot_directory(root, include_manifest=True)
            second = snapshot_directory(root, include_manifest=True)
            self.assertEqual(first, second)
            self.assertEqual(first["file_count"], 2)

            (root / "a.txt").write_text("changed\n", encoding="utf-8")
            changed = snapshot_directory(root, include_manifest=True)
            comparison = compare_snapshot(first, changed)

            self.assertFalse(comparison["matches"])
            self.assertEqual(comparison["changed_paths"], ["a.txt"])

    def test_release_evidence_accepts_three_strict_donors_and_runtime_only_drift(
        self,
    ) -> None:
        baseline, actual, observation, root = self._release_fixture()

        evidence = build_release_source_evidence(baseline, actual, observation)
        validated = validate_release_source_evidence(evidence)

        self.assertEqual(validated["status"], "PASS")
        self.assertEqual(validated["recruitingCase"]["driftRoots"], [".omx"])
        self.assertFalse(validated["recruitingCase"]["strictAggregateMatch"])
        serialized = json.dumps(validated, sort_keys=True)
        self.assertNotIn(str(root), serialized)

    def test_release_evidence_accepts_aggregate_only_baseline_with_git_proof(self) -> None:
        baseline, actual, observation, _ = self._release_fixture()
        baseline["sources"]["recruiting-case"].pop("manifest")
        actual["recruiting-case"].pop("manifest")

        evidence = build_release_source_evidence(baseline, actual, observation)

        self.assertEqual(evidence["status"], "PASS")
        recruiting = evidence["recruitingCase"]
        self.assertEqual(recruiting["productSourceMethod"], "stable-git-tracked-tree")
        self.assertEqual(recruiting["driftRoots"], [".omx"])

    def test_aggregate_only_git_proof_rejects_post_baseline_or_outside_drift(self) -> None:
        for mutation in ("latestReflogEpoch", "changedSinceBaselineRoots"):
            with self.subTest(mutation=mutation):
                baseline, actual, observation, _ = self._release_fixture()
                baseline["sources"]["recruiting-case"].pop("manifest")
                actual["recruiting-case"].pop("manifest")
                if mutation == "latestReflogEpoch":
                    observation[mutation] = observation["baselineCutoffEpoch"] + 1
                    with self.assertRaisesRegex(ValueError, "newer than"):
                        build_release_source_evidence(baseline, actual, observation)
                else:
                    observation[mutation] = [".omx", "src"]
                    evidence = build_release_source_evidence(
                        baseline, actual, observation
                    )
                    self.assertEqual(evidence["status"], "FAIL")

    def test_release_evidence_rejects_strict_donor_drift(self) -> None:
        baseline, actual, observation, _ = self._release_fixture()
        actual["new-snapshot"] = {
            **actual["new-snapshot"],
            "aggregate_sha256": "f" * 64,
        }

        evidence = build_release_source_evidence(baseline, actual, observation)

        self.assertEqual(evidence["status"], "FAIL")
        with self.assertRaisesRegex(ValueError, "status must be PASS"):
            validate_release_source_evidence(evidence)

    def test_release_evidence_rejects_product_or_out_of_scope_drift(self) -> None:
        baseline, actual, observation, root = self._release_fixture()
        product = root / "recruiting-case/src/product.txt"
        product.write_text("changed\n", encoding="utf-8")
        actual["recruiting-case"] = snapshot_directory(
            root / "recruiting-case", include_manifest=True
        )

        evidence = build_release_source_evidence(baseline, actual, observation)

        self.assertEqual(evidence["status"], "FAIL")
        self.assertEqual(evidence["recruitingCase"]["productSourceIntegrity"], "FAIL")
        self.assertIn("src", evidence["recruitingCase"]["driftRoots"])
        forged = deepcopy(evidence)
        forged["status"] = "PASS"
        forged["recruitingCase"]["productSourceIntegrity"] = "PASS"
        forged["recruitingCase"]["actualProductAggregateSha256"] = forged[
            "recruitingCase"
        ]["expectedProductAggregateSha256"]
        with self.assertRaisesRegex(ValueError, "driftRoots"):
            validate_release_source_evidence(forged)

    def test_release_evidence_rejects_dirty_or_unstable_recruiting_git(self) -> None:
        for mutation in (
            "trackedWorktreeClean",
            "indexClean",
            "headAfter",
            "reflogTipAfter",
        ):
            with self.subTest(mutation=mutation):
                baseline, actual, observation, _ = self._release_fixture()
                if mutation in {"trackedWorktreeClean", "indexClean"}:
                    observation[mutation] = False
                else:
                    observation[mutation] = "b" * 40
                evidence = build_release_source_evidence(baseline, actual, observation)
                self.assertEqual(evidence["status"], "FAIL")
                forged = deepcopy(evidence)
                forged["status"] = "PASS"
                with self.assertRaises(ValueError):
                    validate_release_source_evidence(forged)

    def test_machine_validator_rejects_fake_strict_pass_and_invalid_root(self) -> None:
        baseline, actual, observation, _ = self._release_fixture()
        evidence = build_release_source_evidence(baseline, actual, observation)

        fake_donor = deepcopy(evidence)
        fake_donor["strictDonors"]["ralph-provider"]["actualAggregateSha256"] = "e" * 64
        with self.assertRaisesRegex(ValueError, "aggregate digest"):
            validate_release_source_evidence(fake_donor)

        fake_root = deepcopy(evidence)
        fake_root["recruitingCase"]["driftRoots"] = [".omx", "src"]
        with self.assertRaisesRegex(ValueError, "driftRoots"):
            validate_release_source_evidence(fake_root)

    def _release_fixture(self) -> tuple[dict, dict, dict, Path]:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        labels = (
            "installed-version",
            "new-snapshot",
            "ralph-provider",
            "recruiting-case",
        )
        for label in labels:
            source = root / label
            source.mkdir()
            (source / "product.txt").write_text(f"{label}\n", encoding="utf-8")
        recruiting = root / "recruiting-case"
        (recruiting / "src").mkdir()
        (recruiting / "src/product.txt").write_text("stable\n", encoding="utf-8")

        baseline_sources = {
            label: snapshot_directory(
                root / label,
                include_manifest=label == "recruiting-case",
            )
            for label in labels
        }
        (recruiting / ".omx").mkdir()
        (recruiting / ".omx/run.json").write_text("{}\n", encoding="utf-8")
        actual = {
            label: snapshot_directory(
                root / label,
                include_manifest=label == "recruiting-case",
            )
            for label in labels
        }
        oid = "a" * 40
        observation = {
            "baselineCommit": "c" * 40,
            "baselineCutoffEpoch": 200,
            "headCommitEpoch": 100,
            "latestReflogEpoch": 100,
            "headBefore": oid,
            "headAfter": oid,
            "reflogTipBefore": oid,
            "reflogTipAfter": oid,
            "trackedWorktreeClean": True,
            "indexClean": True,
            "headProductHash": "d" * 64,
            "worktreeProductHash": "d" * 64,
            "changedSinceBaselineRoots": [".omx"],
        }
        return {"schema_version": 1, "sources": baseline_sources}, actual, observation, root


if __name__ == "__main__":
    unittest.main()
