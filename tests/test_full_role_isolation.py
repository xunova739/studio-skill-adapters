import errno
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import textwrap
import unittest

from module_loader import load_module


class FullRoleIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runner = load_module(
            "runner_full_role_isolation",
            "packages/studio-runner/scripts/runner_contract.py",
        )
        cls.roles = load_module(
            "role_protocol_full_role_isolation",
            "packages/studio-runner/scripts/role_protocol.py",
        )

    def test_fresh_validator_subprocess_reruns_focused_check_without_product_write(
        self,
    ) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            product = root / "product"
            validator_sandbox = root / "validator-sandbox"
            product.mkdir()
            validator_sandbox.mkdir()
            subprocess.run(
                ["git", "init", "-q", str(product)],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                ["git", "-C", str(product), "config", "user.name", "Fixture"],
                check=True,
            )
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(product),
                    "config",
                    "user.email",
                    "fixture@example.invalid",
                ],
                check=True,
            )
            source = product / "src/app.py"
            source.parent.mkdir()
            source.write_text("VALUE = 1\n", encoding="utf-8")
            subprocess.run(
                ["git", "-C", str(product), "add", "src/app.py"], check=True
            )
            subprocess.run(
                ["git", "-C", str(product), "commit", "-qm", "fixture base"],
                check=True,
            )
            base_sha = subprocess.run(
                ["git", "-C", str(product), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()

            source.write_text("VALUE = 2\n", encoding="utf-8")
            source_bytes = source.read_bytes()
            product_hash = hashlib.sha256(source_bytes).hexdigest()
            diff_bytes = subprocess.run(
                ["git", "-C", str(product), "diff", "--binary", "--", "src/app.py"],
                check=True,
                capture_output=True,
            ).stdout
            diff_hash = hashlib.sha256(diff_bytes).hexdigest()
            compile(source.read_text(encoding="utf-8"), "src/app.py", "exec")
            check_output_hash = hashlib.sha256(b"in-memory-compile:pass").hexdigest()
            task = {
                "id": "FULL-001",
                "dependsOn": [],
                "scopeFiles": ["src/app.py"],
                "acceptanceCriteria": ["the focused source compiles"],
                "checks": ["in-memory-python-compile src/app.py"],
                "externalOnly": False,
                "executionRole": "code-executor",
                "databaseMode": "none",
                "databaseCapabilities": [],
                "databaseScopes": [],
                "requiresApproval": False,
                "semanticConflictKeys": ["shared-type:app-value"],
            }
            task["definitionHash"] = self.runner.compute_definition_hash(task)
            checks = [
                {
                    "command": task["checks"][0],
                    "exitCode": 0,
                    "outputHash": check_output_hash,
                    "checkedAt": "2026-07-12T00:00:00Z",
                }
            ]
            package = self.runner.build_review_package(
                task,
                base_sha,
                product_hash,
                diff_hash,
                checks,
                executor_context_id="executor-process-1",
                validator_context_id="validator-process-2",
            )
            package_path = validator_sandbox / "review-package.json"
            package_path.write_text(
                json.dumps(package, sort_keys=True) + "\n", encoding="utf-8"
            )
            before_diff = subprocess.run(
                ["git", "-C", str(product), "diff", "--binary"],
                check=True,
                capture_output=True,
            ).stdout

            def git_text(*arguments: str) -> str:
                return subprocess.run(
                    ["git", "-C", str(product), *arguments],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            def whole_tree_hash() -> str:
                digest = hashlib.sha256()
                for path in [product, *sorted(product.rglob("*"))]:
                    relative = (
                        "."
                        if path == product
                        else path.relative_to(product).as_posix()
                    )
                    metadata = path.lstat()
                    digest.update(relative.encode("utf-8"))
                    digest.update(b"\0")
                    digest.update(str(stat.S_IFMT(metadata.st_mode)).encode("ascii"))
                    digest.update(b"\0")
                    digest.update(str(stat.S_IMODE(metadata.st_mode)).encode("ascii"))
                    digest.update(b"\0")
                    digest.update(str(metadata.st_flags).encode("ascii"))
                    digest.update(b"\0")
                    if path.is_symlink():
                        digest.update(os.readlink(path).encode("utf-8"))
                    elif path.is_file():
                        digest.update(path.read_bytes())
                    digest.update(b"\0")
                return digest.hexdigest()

            def immutable_snapshot() -> dict[str, str]:
                return {
                    "wholeTreeHash": whole_tree_hash(),
                    "gitTreeHash": git_text("rev-parse", "HEAD^{tree}"),
                    "indexHash": hashlib.sha256(
                        (product / ".git/index").read_bytes()
                    ).hexdigest(),
                    "head": git_text("rev-parse", "HEAD"),
                    "commitCount": git_text("rev-list", "--count", "HEAD"),
                }

            source.chmod(0o444)
            source.parent.chmod(0o555)

            validator_program = textwrap.dedent(
                """
                import hashlib
                import json
                from pathlib import Path
                import sys

                package = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
                product_file = Path(sys.argv[2]) / "src/app.py"
                before = product_file.read_bytes()
                compile(before.decode("utf-8"), "src/app.py", "exec")
                after = product_file.read_bytes()
                before_hash = hashlib.sha256(before).hexdigest()
                after_hash = hashlib.sha256(after).hexdigest()
                verdict = {
                    "verdict": "PASS",
                    "isolatedContext": True,
                    "productSourceReadOnly": True,
                    "committed": False,
                    "taskId": package["taskId"],
                    "definitionHash": package["definitionHash"],
                    "baseSha": package["baseSha"],
                    "productHash": package["productHash"],
                    "diffHash": package["diffHash"],
                    "executorContextId": package["executorContextId"],
                    "validatorContextId": package["validatorContextId"],
                    "trackedProductBeforeHash": before_hash,
                    "trackedProductAfterHash": after_hash,
                    "validatorInvocationHash": package["validatorInvocationHash"],
                    "executionRole": package["executionRole"],
                    "databaseValidationEvidence": package["databaseValidationEvidence"],
                    "acceptance": [
                        {"index": 0, "status": "pass", "evidenceRefs": ["check-0"]}
                    ],
                    "reviewItems": [],
                }
                print(json.dumps(verdict, sort_keys=True))
                """
            )
            self.assertEqual(sys.platform, "darwin")
            replacement = validator_sandbox / "replacement.py"
            replacement.write_text("VALUE = 999\n", encoding="utf-8")
            try:
                protect = subprocess.run(
                    ["chflags", "-R", "uchg", str(product)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(protect.returncode, 0, protect.stderr)
                protected_paths = [product, *sorted(product.rglob("*"))]
                self.assertIn(product / ".git", protected_paths)
                self.assertIn(source, protected_paths)
                for path in protected_paths:
                    with self.subTest(protected_path=path.relative_to(root)):
                        self.assertTrue(
                            path.lstat().st_flags & stat.UF_IMMUTABLE,
                            f"missing uchg protection: {path}",
                        )

                before_snapshot = immutable_snapshot()

                def append_source() -> None:
                    with source.open("ab") as handle:
                        handle.write(b"# forbidden append\n")

                denied_operations = (
                    ("write", lambda: source.write_bytes(b"VALUE = 3\n")),
                    ("append", append_source),
                    ("touch", source.touch),
                    (
                        "create",
                        lambda: (product / "created-by-validator.py").write_text(
                            "forbidden\n", encoding="utf-8"
                        ),
                    ),
                    ("mkdir", lambda: (product / "created-dir").mkdir()),
                    ("unlink", source.unlink),
                    ("replace", lambda: os.replace(replacement, source)),
                    ("chmod", lambda: source.chmod(0o600)),
                )
                os_denied = {errno.EPERM, errno.EACCES, errno.EROFS}
                for operation, attempt in denied_operations:
                    with self.subTest(denied_operation=operation):
                        with self.assertRaises(OSError) as caught:
                            attempt()
                        self.assertIn(caught.exception.errno, os_denied)

                commit_attempt = subprocess.run(
                    [
                        "git",
                        "-C",
                        str(product),
                        "commit",
                        "--allow-empty",
                        "-m",
                        "forbidden validator commit",
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(commit_attempt.returncode, 0)
                commit_error = (
                    commit_attempt.stdout + "\n" + commit_attempt.stderr
                ).lower()
                self.assertTrue(
                    any(
                        marker in commit_error
                        for marker in (
                            "operation not permitted",
                            "permission denied",
                            "read-only file system",
                        )
                    ),
                    commit_error,
                )

                completed = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-c",
                        validator_program,
                        str(package_path),
                        str(product),
                    ],
                    cwd=validator_sandbox,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                after_snapshot = immutable_snapshot()
            finally:
                cleanup = subprocess.run(
                    ["chflags", "-R", "nouchg", str(product)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(cleanup.returncode, 0, cleanup.stderr)
                source.parent.chmod(0o755)
                source.chmod(0o644)

            self.assertEqual(after_snapshot, before_snapshot)
            verdict = json.loads(completed.stdout)
            validated = self.runner.validate_verdict(
                package, verdict, product_hash
            )
            after_diff = subprocess.run(
                ["git", "-C", str(product), "diff", "--binary"],
                check=True,
                capture_output=True,
            ).stdout
            commit_count = subprocess.run(
                ["git", "-C", str(product), "rev-list", "--count", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()

            self.assertEqual(validated["verdict"], "PASS")
            self.assertEqual(after_diff, before_diff)
            self.assertEqual(commit_count, "1")
            with self.assertRaises(self.runner.EvidenceError):
                self.runner.build_review_package(
                    task,
                    base_sha,
                    product_hash,
                    diff_hash,
                    checks,
                    executor_context_id="same-context",
                    validator_context_id="same-context",
                )

    def test_schema_executor_full_contract_is_manifest_only_and_has_no_apply_authority(
        self,
    ) -> None:
        hashes = {name: name * 64 for name in "abcdef12"}
        contract = self.roles.build_role_contract(
            "full",
            task_id="DB-FULL-001",
            task_scope_files=["db/manifests/DB-FULL-001.json"],
            planner_artifact_paths=["docs/PRD.md", "contracts/tasks.json"],
            research_artifact_paths=[],
            validator_sandbox_roots=[".studio/validator-sandbox/"],
            validator_verdict_paths=[".studio/verdicts/DB-FULL-001.json"],
            coordinator_metadata_paths=[
                ".project-control/changes/DB-FULL-001.md",
                ".project-control/receipts/DB-FULL-001.json",
            ],
            research_question_ids=[],
            required_machine_checks=[
                "database-provider validate DB-FULL-001"
            ],
            context_ids={
                "planner": "ctx-db-planner",
                "executor": "ctx-db-schema-executor",
                "validator": "ctx-db-validator-fresh",
                "coordinator": "ctx-db-coordinator",
            },
            input_artifact_hashes={
                action: digest
                for action, digest in zip(
                    (
                        "specify",
                        "freeze",
                        "prepare-change",
                        "execute-one",
                        "verify",
                        "commit-product",
                        "commit-metadata",
                        "finalize",
                    ),
                    hashes.values(),
                )
            },
            execution_role="database-schema-executor",
            database_mode="migration-provider",
            database_capabilities=["tables", "fields"],
            database_scopes=["public.app_"],
            requires_approval=True,
        )
        valid = self.roles.validate_role_action(
            contract,
            role="executor",
            action="execute-one",
            context_id=contract["contextIds"]["executor"],
            paths=["db/manifests/DB-FULL-001.json"],
        )
        self.assertEqual(valid["executionRole"], "database-schema-executor")

        for forbidden_path in ("src/product.py", "migrations/DB-FULL-001.sql"):
            with self.subTest(forbidden_path=forbidden_path):
                with self.assertRaises(self.roles.RoleProtocolError):
                    self.roles.validate_role_action(
                        contract,
                        role="executor",
                        action="execute-one",
                        context_id=contract["contextIds"]["executor"],
                        paths=[forbidden_path],
                    )
        for forbidden_action in ("database-migration-apply", "commit-product"):
            with self.subTest(forbidden_action=forbidden_action):
                with self.assertRaises(self.roles.RoleProtocolError):
                    self.roles.validate_role_action(
                        contract,
                        role="executor",
                        action=forbidden_action,
                        context_id=contract["contextIds"]["executor"],
                        paths=["db/manifests/DB-FULL-001.json"],
                    )


if __name__ == "__main__":
    unittest.main()
