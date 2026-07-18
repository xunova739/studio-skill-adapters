import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class TwoCommitGitFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runner = load_module(
            "runner_two_commit_git_fixture",
            "packages/studio-runner/scripts/runner_contract.py",
        )

    def test_real_git_commits_bind_candidate_then_metadata_without_product_drift(
        self,
    ) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(
                ["git", "init", "-q", str(root)], check=True, capture_output=True
            )
            subprocess.run(
                ["git", "-C", str(root), "config", "user.name", "Fixture"],
                check=True,
            )
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(root),
                    "config",
                    "user.email",
                    "fixture@example.invalid",
                ],
                check=True,
            )
            product = root / "src/product.py"
            product.parent.mkdir()
            product.write_text("VALUE = 1\n", encoding="utf-8")
            subprocess.run(
                ["git", "-C", str(root), "add", "src/product.py"], check=True
            )
            subprocess.run(
                ["git", "-C", str(root), "commit", "-qm", "base"], check=True
            )
            base_sha = self._git(root, "rev-parse", "HEAD")

            product.write_text("VALUE = 2\n", encoding="utf-8")
            candidate_product_hash = hashlib.sha256(product.read_bytes()).hexdigest()
            candidate_diff = subprocess.run(
                [
                    "git",
                    "-C",
                    str(root),
                    "diff",
                    "--binary",
                    base_sha,
                    "--",
                    "src/product.py",
                ],
                check=True,
                capture_output=True,
            ).stdout
            candidate_diff_hash = hashlib.sha256(candidate_diff).hexdigest()
            task = {
                "id": "COMMIT-001",
                "dependsOn": [],
                "scopeFiles": ["src/product.py"],
                "acceptanceCriteria": ["product value changes"],
                "checks": ["focused-check"],
                "externalOnly": False,
                "executionRole": "code-executor",
                "databaseMode": "none",
                "databaseCapabilities": [],
                "databaseScopes": [],
                "requiresApproval": False,
            }
            task["definitionHash"] = self.runner.compute_definition_hash(task)
            check_hash = hashlib.sha256(b"focused-check:pass").hexdigest()
            package = self.runner.build_review_package(
                task,
                base_sha,
                candidate_product_hash,
                candidate_diff_hash,
                [
                    {
                        "command": "focused-check",
                        "exitCode": 0,
                        "outputHash": check_hash,
                        "checkedAt": "2026-07-12T00:00:00Z",
                    }
                ],
                executor_context_id="executor-fixture",
                validator_context_id="validator-fixture",
            )
            verdict = {
                "verdict": "PASS",
                "isolatedContext": True,
                "productSourceReadOnly": True,
                "committed": False,
                "taskId": task["id"],
                "definitionHash": task["definitionHash"],
                "baseSha": base_sha,
                "productHash": candidate_product_hash,
                "diffHash": candidate_diff_hash,
                "executorContextId": package["executorContextId"],
                "validatorContextId": package["validatorContextId"],
                "trackedProductBeforeHash": package["trackedProductBeforeHash"],
                "trackedProductAfterHash": package["productHash"],
                "validatorInvocationHash": package["validatorInvocationHash"],
                "executionRole": package["executionRole"],
                "databaseValidationEvidence": None,
                "acceptance": [
                    {"index": 0, "status": "pass", "evidenceRefs": ["check-0"]}
                ],
                "reviewItems": [],
            }
            plan = self.runner.build_commit_plan(
                task,
                change_id="CHG-FIXTURE-001",
                receipt_id="RCP-FIXTURE-001",
                review_package=package,
                verdict=verdict,
                candidate_paths=["src/product.py"],
                metadata_paths=[".project-control/receipt.json"],
                base_sha=base_sha,
                candidate_product_hash=candidate_product_hash,
                candidate_diff_hash=candidate_diff_hash,
            )

            subprocess.run(
                ["git", "-C", str(root), "add", "src/product.py"], check=True
            )
            commit_a_message = "\n".join(
                [
                    "Prove the candidate before control metadata is finalized",
                    "",
                    *plan["commitA"]["messageBindings"],
                    "Tested: focused fixture check",
                ]
            )
            subprocess.run(
                ["git", "-C", str(root), "commit", "-q", "-m", commit_a_message],
                check=True,
            )
            commit_a = self._git(root, "rev-parse", "HEAD")
            self.assertEqual(self._git(root, "rev-parse", "HEAD^"), base_sha)
            commit_a_paths = self._git(
                root, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"
            ).splitlines()

            metadata = root / ".project-control/receipt.json"
            metadata.parent.mkdir()
            receipt = {
                "schemaVersion": 1,
                "receiptId": plan["receiptId"],
                "taskId": plan["taskId"],
                "changeId": plan["changeId"],
                "verdictHash": plan["verdictHash"],
                "productCommitSha": commit_a,
                "candidateProductHash": plan["candidateProductHash"],
                "candidateDiffHash": plan["candidateDiffHash"],
            }
            metadata.write_text(
                json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8"
            )
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(root),
                    "add",
                    ".project-control/receipt.json",
                ],
                check=True,
            )
            commit_b_message = "\n".join(
                [
                    "Bind verified metadata to the immutable product commit",
                    "",
                    *plan["commitB"]["messageBindings"],
                    f"Commit-A: {commit_a}",
                    "Tested: receipt binding fixture",
                ]
            )
            subprocess.run(
                ["git", "-C", str(root), "commit", "-q", "-m", commit_b_message],
                check=True,
            )
            commit_b = self._git(root, "rev-parse", "HEAD")
            commit_b_paths = self._git(
                root, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"
            ).splitlines()
            evidence = {
                "verdictHash": plan["verdictHash"],
                "commitA": {
                    "sha": commit_a,
                    "parentSha": base_sha,
                    "productHash": hashlib.sha256(product.read_bytes()).hexdigest(),
                    "diffHash": hashlib.sha256(
                        subprocess.run(
                            [
                                "git",
                                "-C",
                                str(root),
                                "diff",
                                "--binary",
                                base_sha,
                                commit_a,
                                "--",
                                "src/product.py",
                            ],
                            check=True,
                            capture_output=True,
                        ).stdout
                    ).hexdigest(),
                    "paths": commit_a_paths,
                    "message": self._git(root, "log", "-1", "--format=%B", commit_a),
                },
                "commitB": {
                    "sha": commit_b,
                    "parentSha": self._git(root, "rev-parse", "HEAD^"),
                    "productHash": hashlib.sha256(product.read_bytes()).hexdigest(),
                    "paths": commit_b_paths,
                    "message": self._git(root, "log", "-1", "--format=%B", commit_b),
                    "receipt": json.loads(metadata.read_text(encoding="utf-8")),
                },
            }
            validated = self.runner.validate_commit_evidence(
                plan,
                package,
                verdict,
                evidence,
                current_product_hash=candidate_product_hash,
            )
            self.assertEqual(validated["commitB"]["parentSha"], commit_a)

            for field, wrong in (
                ("productCommitSha", "wrong-a-sha"),
                ("receiptId", "RCP-WRONG"),
                ("verdictHash", "wrong-verdict-hash"),
                ("changeId", "CHG-WRONG"),
            ):
                tampered = {
                    **evidence,
                    "commitB": {
                        **evidence["commitB"],
                        "receipt": {**evidence["commitB"]["receipt"], field: wrong},
                    },
                }
                with self.assertRaises(self.runner.EvidenceError):
                    self.runner.validate_commit_evidence(
                        plan,
                        package,
                        verdict,
                        tampered,
                        current_product_hash=candidate_product_hash,
                    )

            missing_message_binding = {
                **evidence,
                "commitA": {
                    **evidence["commitA"],
                    "message": evidence["commitA"]["message"].replace(
                        f"Change-ID: {plan['changeId']}", "Change-ID: CHG-WRONG"
                    ),
                },
            }
            with self.assertRaises(self.runner.EvidenceError):
                self.runner.validate_commit_evidence(
                    plan,
                    package,
                    verdict,
                    missing_message_binding,
                    current_product_hash=candidate_product_hash,
                )

            product.write_text("VALUE = 3\n", encoding="utf-8")
            with self.assertRaises(self.runner.EvidenceError):
                self.runner.validate_commit_evidence(
                    plan,
                    package,
                    verdict,
                    evidence,
                    current_product_hash=hashlib.sha256(product.read_bytes()).hexdigest(),
                )

    @staticmethod
    def _git(root: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()


if __name__ == "__main__":
    unittest.main()
