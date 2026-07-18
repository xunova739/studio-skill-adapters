from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class ReleaseVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.release = load_module(
            "release_receipt_verifier",
            "tools/verify_release.py",
        )

    def test_schema_keeps_receipt_closed_and_release_blocked(self) -> None:
        schema_path = Path(__file__).resolve().parents[1] / "contracts/refactor-receipt.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))

        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["releaseBlocked"]["const"], True)
        self.assertEqual(schema["properties"]["installationAllowed"]["const"], False)
        self.assertEqual(schema["properties"]["publicationAllowed"]["const"], False)
        self.assertEqual(
            schema["properties"]["postCommitBPolicy"]["properties"][
                "directChildOfCommitA"
            ]["const"],
            True,
        )
        self.assertEqual(
            set(schema["properties"]["evidence"]["required"]),
            {"checks", "eval", "forward", "sourceBaseline"},
        )

    def test_real_git_fixture_accepts_bound_commit_and_blocked_release(self) -> None:
        root, receipt_path, receipt = self._fixture()

        result = self.release.verify_release(root, receipt_path)

        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["commitASha"], receipt["commitASha"])
        self.assertEqual(
            result["evidenceCounts"],
            {"checks": 1, "eval": 1, "forward": 1, "sourceBaseline": 1},
        )
        self.assertTrue(result["releaseBlocked"])
        self.assertFalse(result["installationAllowed"])
        self.assertFalse(result["publicationAllowed"])

    def test_post_commit_b_gate_accepts_exact_metadata_child(self) -> None:
        root, receipt_path, receipt = self._fixture()
        commit_b = self._commit_b(root, receipt)

        result = self.release.verify_post_commit_b(root, receipt_path)

        self.assertEqual(result["gate"], "post-commit-b")
        self.assertEqual(result["commitBSha"], commit_b)
        self.assertEqual(result["commitASha"], receipt["commitASha"])
        self.assertTrue(result["releaseBlocked"])

    def test_post_commit_b_requires_direct_child(self) -> None:
        root, receipt_path, receipt = self._fixture()
        self._commit_b(root, receipt)
        self._git(
            root,
            "commit",
            "--allow-empty",
            "-q",
            "-m",
            self._commit_b_message(receipt),
        )

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "direct child",
        ):
            self.release.verify_post_commit_b(root, receipt_path)

    def test_post_commit_b_rejects_wrong_message_binding(self) -> None:
        for key, wrong in (
            ("Commit-A", "0" * 40),
            ("Task-ID", "TASK-WRONG"),
            ("Change-ID", "CHG-WRONG"),
            ("Receipt-ID", "RCP-WRONG"),
            ("Verdict-Hash", "f" * 64),
        ):
            with self.subTest(key=key):
                root, receipt_path, receipt = self._fixture()
                self._commit_b(root, receipt, trailer_overrides={key: wrong})
                with self.assertRaisesRegex(
                    self.release.ReleaseVerificationError,
                    f"Commit B.*{key}",
                ):
                    self.release.verify_post_commit_b(root, receipt_path)

    def test_post_commit_b_rejects_extra_metadata_path(self) -> None:
        root, receipt_path, receipt = self._fixture()
        extra = root / ".project-control/extra.json"
        extra.write_text("{}\n", encoding="utf-8")
        self._commit_b(root, receipt, extra_paths=[".project-control/extra.json"])

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "exactly match metadataPaths",
        ):
            self.release.verify_post_commit_b(root, receipt_path)

    def test_post_commit_b_rejects_product_hash_change(self) -> None:
        root, receipt_path, receipt = self._fixture()
        (root / "src/product.py").write_text("VALUE = 99\n", encoding="utf-8")
        self._commit_b(root, receipt, extra_paths=["src/product.py"])

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "product",
        ):
            self.release.verify_post_commit_b(root, receipt_path)

    def test_tampered_commit_a_sha_is_rejected(self) -> None:
        root, receipt_path, receipt = self._fixture()
        receipt["commitASha"] = receipt["baseSha"]
        self._write_json(receipt_path, receipt)

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "Commit A|HEAD|parent",
        ):
            self.release.verify_release(root, receipt_path)

    def test_tampered_commit_a_lore_message_is_rejected(self) -> None:
        root, receipt_path, _ = self._fixture(change_trailer="CHG-WRONG")

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "Change-ID",
        ):
            self.release.verify_release(root, receipt_path)

    def test_tampered_validator_cannot_pass_even_when_receipt_hash_is_updated(self) -> None:
        root, receipt_path, receipt = self._fixture()
        verdict_path = root / receipt["validator"]["path"]
        verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
        verdict["verdict"] = "RETRY"
        self._write_json(verdict_path, verdict)
        receipt["validator"]["sha256"] = self.release.hash_file(verdict_path)
        self._write_json(receipt_path, receipt)

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "Validator package/verdict",
        ):
            self.release.verify_release(root, receipt_path)

    def test_product_drift_after_commit_a_is_rejected(self) -> None:
        root, receipt_path, _ = self._fixture()
        (root / "src/product.py").write_text("VALUE = 3\n", encoding="utf-8")

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "product files have drifted",
        ):
            self.release.verify_release(root, receipt_path)

    def test_out_of_scope_metadata_is_rejected(self) -> None:
        root, receipt_path, _ = self._fixture()
        rogue = root / ".project-control/rogue.json"
        rogue.write_text("{}\n", encoding="utf-8")

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "out-of-scope metadata",
        ):
            self.release.verify_release(root, receipt_path)

    def test_evidence_symlink_escape_is_rejected(self) -> None:
        root, receipt_path, receipt = self._fixture()
        verdict_path = root / receipt["validator"]["path"]
        external = TemporaryDirectory()
        self.addCleanup(external.cleanup)
        external_verdict = Path(external.name) / "verdict.json"
        external_verdict.write_bytes(verdict_path.read_bytes())
        verdict_path.unlink()
        verdict_path.symlink_to(external_verdict)

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "cannot traverse a symlink",
        ):
            self.release.verify_release(root, receipt_path)

    def test_commit_a_extra_product_path_is_rejected(self) -> None:
        root, receipt_path, receipt = self._fixture()
        extra = root / "src/undeclared.py"
        extra.write_text("UNDECLARED = True\n", encoding="utf-8")
        self._git(root, "add", "src/undeclared.py")
        self._git(root, "commit", "--amend", "--no-edit", "-q")
        amended_sha = self._git(root, "rev-parse", "HEAD")
        receipt["commitASha"] = amended_sha
        for group in receipt["evidence"].values():
            for reference in group:
                reference["commitASha"] = amended_sha
        self._write_json(receipt_path, receipt)

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "exactly match productPaths",
        ):
            self.release.verify_release(root, receipt_path)

    def test_evidence_file_hash_drift_is_rejected(self) -> None:
        root, receipt_path, receipt = self._fixture()
        evidence_path = root / receipt["evidence"]["checks"][0]["path"]
        evidence_path.write_text('{"status":"tampered"}\n', encoding="utf-8")

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "hash does not match",
        ):
            self.release.verify_release(root, receipt_path)

    def test_source_baseline_outer_pass_cannot_hide_inner_fake_pass(self) -> None:
        root, receipt_path, receipt = self._fixture()
        reference = receipt["evidence"]["sourceBaseline"][0]
        evidence_path = root / reference["path"]
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        evidence["strictDonors"]["new-snapshot"]["actualAggregateSha256"] = "f" * 64
        self._write_json(evidence_path, evidence)
        reference["sha256"] = self.release.hash_file(evidence_path)
        self._write_json(receipt_path, receipt)

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "inner machine evidence",
        ):
            self.release.verify_release(root, receipt_path)

    def test_outer_pass_cannot_hide_failed_or_incomplete_machine_evidence(self) -> None:
        mutations = {
            "checks": lambda value: value["checks"].pop(),
            "eval": lambda value: value.update(passedCount=value["passedCount"] - 1),
            "forward": lambda value: value["receipts"].pop(),
        }
        for kind, mutate in mutations.items():
            with self.subTest(kind=kind):
                root, receipt_path, receipt = self._fixture()
                reference = receipt["evidence"][kind][0]
                path = root / reference["path"]
                payload = json.loads(path.read_text(encoding="utf-8"))
                mutate(payload)
                self._write_json(path, payload)
                reference["sha256"] = self.release.hash_file(path)
                self._write_json(receipt_path, receipt)
                with self.assertRaisesRegex(
                    self.release.ReleaseVerificationError,
                    "machine evidence|missing required|forward",
                ):
                    self.release.verify_release(root, receipt_path)

    def test_task_definition_source_drift_is_rejected(self) -> None:
        root, receipt_path, receipt = self._fixture()
        task_source = root / receipt["taskDefinitionSource"]["path"]
        source = json.loads(task_source.read_text(encoding="utf-8"))
        source["tasks"][0]["acceptanceCriteria"] = ["tampered"]
        self._write_json(task_source, source)

        with self.assertRaisesRegex(
            self.release.ReleaseVerificationError,
            "Task definition source has drifted",
        ):
            self.release.verify_release(root, receipt_path)

    def test_release_block_cannot_be_cleared_or_weakened(self) -> None:
        for mutation in ("flag", "credential", "history", "install", "publish"):
            with self.subTest(mutation=mutation):
                root, receipt_path, receipt = self._fixture()
                if mutation == "flag":
                    receipt["releaseBlocked"] = False
                elif mutation == "credential":
                    receipt["releaseBlockers"].remove("credential-rotation-incomplete")
                elif mutation == "history":
                    receipt["releaseBlockers"].remove("upstream-history-scan-incomplete")
                elif mutation == "install":
                    receipt["installationAllowed"] = True
                else:
                    receipt["publicationAllowed"] = True
                self._write_json(receipt_path, receipt)
                with self.assertRaises(self.release.ReleaseVerificationError):
                    self.release.verify_release(root, receipt_path)

    def _fixture(
        self, *, change_trailer: str = "CHG-FIXTURE-001"
    ) -> tuple[Path, Path, dict]:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self._git(root, "init", "-q")
        self._git(root, "config", "user.name", "Fixture")
        self._git(root, "config", "user.email", "fixture@example.invalid")

        task_id = "RF-FIXTURE-001"
        change_id = "CHG-FIXTURE-001"
        receipt_id = "RCP-FIXTURE-001"
        runner = self.release._runner_contract()
        task = {
            "id": task_id,
            "dependsOn": [],
            "scopeFiles": ["src/product.py"],
            "acceptanceCriteria": ["fixture candidate is bound"],
            "checks": ["focused fixture check"],
            "externalOnly": False,
            "executionRole": "code-executor",
            "databaseMode": "none",
            "databaseCapabilities": [],
            "databaseScopes": [],
            "requiresApproval": False,
        }
        task["definitionHash"] = runner.compute_definition_hash(task)
        task_source_path = root / "contracts/tasks.json"
        self._write_json(task_source_path, {"schemaVersion": 1, "tasks": [task]})

        product = root / "src/product.py"
        product.parent.mkdir()
        product.write_text("VALUE = 1\n", encoding="utf-8")
        self._git(root, "add", "src/product.py", "contracts/tasks.json")
        self._git(root, "commit", "-qm", "base")
        base_sha = self._git(root, "rev-parse", "HEAD")

        product.write_text("VALUE = 2\n", encoding="utf-8")
        product_paths = ["src/product.py"]
        candidate_product_hash = self.release.compute_product_hash_at_worktree(
            root, product_paths
        )
        candidate_diff_hash = self._working_diff_hash(root, base_sha, product_paths)
        observed_at = "2026-07-12T10:30:00+08:00"
        review_path = root / "docs/evidence/validator-review-package.json"
        verdict_path = root / "docs/evidence/validator.json"
        verdict_path.parent.mkdir(parents=True)
        package = runner.build_review_package(
            task,
            base_sha,
            candidate_product_hash,
            candidate_diff_hash,
            [
                {
                    "command": "focused fixture check",
                    "exitCode": 0,
                    "outputHash": "1" * 64,
                    "checkedAt": observed_at,
                }
            ],
            executor_context_id="executor-fixture-context",
            validator_context_id="validator-fixture-context",
        )
        self._write_json(review_path, package)
        verdict = {
            "verdict": "PASS",
            "isolatedContext": True,
            "productSourceReadOnly": True,
            "committed": False,
            "taskId": task_id,
            "definitionHash": task["definitionHash"],
            "baseSha": base_sha,
            "productHash": candidate_product_hash,
            "diffHash": candidate_diff_hash,
            "executorContextId": package["executorContextId"],
            "validatorContextId": package["validatorContextId"],
            "trackedProductBeforeHash": candidate_product_hash,
            "trackedProductAfterHash": candidate_product_hash,
            "validatorInvocationHash": package["validatorInvocationHash"],
            "executionRole": "code-executor",
            "databaseValidationEvidence": None,
            "acceptance": [
                {"index": 0, "status": "pass", "evidenceRefs": ["check-0"]}
            ],
            "reviewItems": [],
        }
        runner.validate_verdict(package, verdict, candidate_product_hash)
        self._write_json(verdict_path, verdict)
        verdict_hash = self.release.hash_file(verdict_path)

        self._git(root, "add", "src/product.py")
        message = "\n".join(
            [
                "Keep the release candidate bound to independent evidence",
                "",
                f"Task-ID: {task_id}",
                f"Change-ID: {change_trailer}",
                f"Receipt-ID: {receipt_id}",
                f"Verdict-Hash: {verdict_hash}",
                "Confidence: high",
                "Scope-risk: moderate",
                "Tested: focused fixture check",
            ]
        )
        self._git(root, "commit", "-q", "-m", message)
        commit_a_sha = self._git(root, "rev-parse", "HEAD")
        bindings = self.release.compute_candidate_bindings(
            root,
            base_sha,
            commit_a_sha,
            product_paths,
        )
        self.assertEqual(bindings["candidateProductHash"], candidate_product_hash)
        self.assertEqual(bindings["candidateDiffHash"], candidate_diff_hash)

        evidence_paths = {
            "checks": root / "docs/evidence/checks.json",
            "eval": root / "docs/evidence/eval.json",
            "forward": root / "docs/evidence/forward.json",
            "sourceBaseline": root / "docs/evidence/source-baseline-verify.json",
        }
        for kind, path in evidence_paths.items():
            if kind == "sourceBaseline":
                payload = self._valid_source_evidence()
            elif kind == "checks":
                payload = self._valid_checks_evidence(observed_at)
            elif kind == "eval":
                payload = self._valid_eval_evidence()
            else:
                payload = self._valid_forward_evidence()
            self._write_json(path, payload)

        change_path = root / ".project-control/changes/CHG-FIXTURE-001.md"
        change_path.parent.mkdir(parents=True)
        change_path.write_text(
            "\n".join(
                [
                    "# CHG-FIXTURE-001 — fixture",
                    "",
                    "State: verified",
                    "",
                    "Preallocated Receipt-ID: RCP-FIXTURE-001",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        change_index_path = root / ".project-control/change-index.md"
        change_index_path.write_text(
            "# Change Index\n\n- CHG-FIXTURE-001: verified\n",
            encoding="utf-8",
        )

        def evidence_reference(path: Path) -> dict:
            return {
                "path": path.relative_to(root).as_posix(),
                "sha256": self.release.hash_file(path),
                "result": "PASS",
                "observedAt": observed_at,
                "taskId": task_id,
                "baseSha": base_sha,
                "commitASha": commit_a_sha,
                "candidateProductHash": candidate_product_hash,
                "candidateDiffHash": candidate_diff_hash,
            }

        receipt_path = root / "docs/evidence/refactor-receipt.json"
        metadata_paths = sorted(
            {
                receipt_path.relative_to(root).as_posix(),
                change_path.relative_to(root).as_posix(),
                change_index_path.relative_to(root).as_posix(),
                verdict_path.relative_to(root).as_posix(),
                review_path.relative_to(root).as_posix(),
                *(path.relative_to(root).as_posix() for path in evidence_paths.values()),
            }
        )
        receipt = {
            "schemaVersion": 1,
            "receiptId": receipt_id,
            "taskId": task_id,
            "changeId": change_id,
            "taskDefinitionHash": task["definitionHash"],
            "taskDefinitionSource": {
                "path": task_source_path.relative_to(root).as_posix(),
                "sha256": self.release.hash_file(task_source_path),
            },
            "receiptPath": receipt_path.relative_to(root).as_posix(),
            "baseSha": base_sha,
            "commitASha": commit_a_sha,
            "productPaths": product_paths,
            "metadataPaths": metadata_paths,
            "candidateProductHash": candidate_product_hash,
            "candidateDiffHash": candidate_diff_hash,
            "candidatePreparedAt": "2026-07-12T10:00:00+08:00",
            "issuedAt": "2026-07-12T11:00:00+08:00",
            "validator": {
                "path": verdict_path.relative_to(root).as_posix(),
                "sha256": verdict_hash,
                "reviewPackage": {
                    "path": review_path.relative_to(root).as_posix(),
                    "sha256": self.release.hash_file(review_path),
                },
                "verdict": "PASS",
                "observedAt": observed_at,
            },
            "verifiedChange": {
                "path": change_path.relative_to(root).as_posix(),
                "sha256": self.release.hash_file(change_path),
                "state": "verified",
            },
            "evidence": {
                kind: [evidence_reference(path)] for kind, path in evidence_paths.items()
            },
            "supplementalMetadata": [
                {
                    "path": change_index_path.relative_to(root).as_posix(),
                    "sha256": self.release.hash_file(change_index_path),
                    "kind": "project-control-index",
                }
            ],
            "postCommitBPolicy": {
                "directChildOfCommitA": True,
                "exactMetadataPaths": True,
                "preserveCandidateProductHash": True,
                "cleanWorktreeRequired": True,
                "messageTrailers": [
                    "Commit-A",
                    "Task-ID",
                    "Change-ID",
                    "Receipt-ID",
                    "Verdict-Hash",
                ],
            },
            "releaseBlocked": True,
            "releaseBlockers": [
                "credential-rotation-incomplete",
                "upstream-history-scan-incomplete",
            ],
            "installationAllowed": False,
            "publicationAllowed": False,
        }
        self._write_json(receipt_path, receipt)
        return root, receipt_path, receipt

    def _commit_b(
        self,
        root: Path,
        receipt: dict,
        *,
        trailer_overrides: dict[str, str] | None = None,
        extra_paths: list[str] | None = None,
    ) -> str:
        paths = [*receipt["metadataPaths"], *(extra_paths or [])]
        self._git(root, "add", "--", *paths)
        message = self._commit_b_message(
            receipt, trailer_overrides=trailer_overrides
        )
        self._git(root, "commit", "-q", "-m", message)
        return self._git(root, "rev-parse", "HEAD")

    @staticmethod
    def _commit_b_message(
        receipt: dict, *, trailer_overrides: dict[str, str] | None = None
    ) -> str:
        trailers = {
            "Commit-A": receipt["commitASha"],
            "Task-ID": receipt["taskId"],
            "Change-ID": receipt["changeId"],
            "Receipt-ID": receipt["receiptId"],
            "Verdict-Hash": receipt["validator"]["sha256"],
        }
        trailers.update(trailer_overrides or {})
        return "\n".join(
            [
                "Bind verified control metadata to the product candidate",
                "",
                *(f"{key}: {value}" for key, value in trailers.items()),
                "Confidence: high",
                "Scope-risk: narrow",
                "Tested: post-Commit-B receipt gate",
            ]
        )

    @staticmethod
    def _valid_source_evidence() -> dict:
        donor_hash = "1" * 64
        strict = {
            label: {
                "strictAggregateMatch": True,
                "expectedAggregateSha256": donor_hash,
                "actualAggregateSha256": donor_hash,
                "expectedFileCount": 1,
                "actualFileCount": 1,
                "expectedTotalSize": 1,
                "actualTotalSize": 1,
            }
            for label in ("installed-version", "new-snapshot", "ralph-provider")
        }
        oid = "a" * 40
        return {
            "schemaVersion": 1,
            "evidenceType": "source-baseline-integrity",
            "status": "PASS",
            "strictDonors": strict,
            "recruitingCase": {
                "strictAggregateMatch": False,
                "fullAggregateMatch": False,
                "expectedFullAggregateSha256": "2" * 64,
                "actualFullAggregateSha256": "3" * 64,
                "productSourceMethod": "stable-git-tracked-tree",
                "productSourceIntegrity": "PASS",
                "expectedProductAggregateSha256": "4" * 64,
                "actualProductAggregateSha256": "4" * 64,
                "baselineCommit": "b" * 40,
                "baselineCutoffEpoch": 200,
                "headCommitEpoch": 100,
                "latestReflogEpoch": 100,
                "headBefore": oid,
                "headAfter": oid,
                "headStable": True,
                "reflogTipBefore": oid,
                "reflogTipAfter": oid,
                "reflogStable": True,
                "trackedWorktreeClean": True,
                "indexClean": True,
                "driftRoots": [".omx"],
            },
        }

    @staticmethod
    def _valid_checks_evidence(observed_at: str) -> dict:
        identifiers = (
            "unit-tests",
            "official-skill-validation",
            "distribution-check",
            "git-diff-check",
            "secret-scan",
        )
        return {
            "schemaVersion": 1,
            "evidenceType": "checks-summary",
            "status": "PASS",
            "checks": [
                {
                    "id": identifier,
                    "command": identifier,
                    "exitCode": 0,
                    "outputHash": hashlib.sha256(identifier.encode()).hexdigest(),
                    "observedAt": observed_at,
                }
                for identifier in identifiers
            ],
        }

    @staticmethod
    def _valid_eval_evidence() -> dict:
        identifiers = sorted(
            {
                "action-engine",
                "runner-fail-closed",
                "runner-long-chain-policy",
                "wave-scheduler-planning-contract",
                "full-role-isolation-fixture",
                "two-commit-git-fixture",
                "release-receipt-git-gate",
                "database-migration-fail-closed",
                "hook-official-stdin",
                "provider-real-full-fixture",
                "bootstrap-permission-domains",
                "official-skill-quick-validate",
                "safe-scan",
            }
        )
        results = [
            {
                "id": identifier,
                "passed": True,
                "exitCode": 0,
                "outputSha256": hashlib.sha256(identifier.encode()).hexdigest(),
            }
            for identifier in identifiers
        ]
        return {
            "schemaVersion": 1,
            "passed": True,
            "caseCount": len(results),
            "passedCount": len(results),
            "results": results,
        }

    @staticmethod
    def _valid_forward_evidence() -> dict:
        return {
            "schemaVersion": 1,
            "evidenceType": "fresh-model-forward-tests",
            "status": "PASS",
            "receipts": [
                {
                    "surface": surface,
                    "contextId": f"{surface}-context",
                    "taskPromptHash": hashlib.sha256(
                        f"{surface}-prompt".encode()
                    ).hexdigest(),
                    "responseHash": hashlib.sha256(
                        f"{surface}-response".encode()
                    ).hexdigest(),
                    "isolatedContext": True,
                    "minimalContext": True,
                    "result": "PASS",
                    "assertions": [
                        {
                            "id": f"{surface}-contract",
                            "passed": True,
                            "evidenceHash": hashlib.sha256(
                                f"{surface}-assertion".encode()
                            ).hexdigest(),
                        }
                    ],
                }
                for surface in ("router", "runner")
            ],
        }

    @staticmethod
    def _write_json(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _git(root: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    @staticmethod
    def _working_diff_hash(root: Path, base_sha: str, paths: list[str]) -> str:
        payload = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "diff",
                "--binary",
                "--full-index",
                "--no-ext-diff",
                "--no-renames",
                base_sha,
                "--",
                *paths,
            ],
            check=True,
            capture_output=True,
        ).stdout
        return hashlib.sha256(payload).hexdigest()

    @staticmethod
    def _canonical_hash(value: dict) -> str:
        payload = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()


if __name__ == "__main__":
    unittest.main()
