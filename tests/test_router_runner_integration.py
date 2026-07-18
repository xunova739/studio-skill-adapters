import hashlib
import json
import unittest

from module_loader import load_module


class RouterRunnerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.router = load_module(
            "studio_action_integration",
            "packages/autonomous-studio/scripts/studio_action.py",
        )
        cls.runner = load_module(
            "runner_contract_integration",
            "packages/studio-runner/scripts/runner_contract.py",
        )

    def test_runner_pass_can_be_wrapped_as_router_finalize_evidence(self) -> None:
        base_sha = "a" * 40
        product_hash = "b" * 64
        diff_hash = "c" * 64
        task = {
            "id": "task-a",
            "dependsOn": [],
            "scopeFiles": ["src/a.py"],
            "acceptanceCriteria": ["behavior is deterministic"],
            "checks": ["python3 -m unittest"],
            "externalOnly": False,
            "executionRole": "code-executor",
            "databaseMode": "none",
            "databaseCapabilities": [],
            "databaseScopes": [],
            "requiresApproval": False,
        }
        task["definitionHash"] = self.runner.compute_definition_hash(task)
        checks = [
            {
                "command": "python3 -m unittest",
                "exitCode": 0,
                "outputHash": "d" * 64,
                "checkedAt": "2026-07-12T00:00:00Z",
            }
        ]
        package = self.runner.build_review_package(
            task,
            base_sha,
            product_hash,
            diff_hash,
            checks,
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = {
            "verdict": "PASS",
            "isolatedContext": True,
            "productSourceReadOnly": True,
            "committed": False,
            "taskId": "task-a",
            "definitionHash": task["definitionHash"],
            "baseSha": base_sha,
            "productHash": product_hash,
            "diffHash": diff_hash,
            "acceptance": [{"index": 0, "status": "pass", "evidenceRefs": ["check-0"]}],
            "reviewItems": [],
            "executorContextId": package["executorContextId"],
            "validatorContextId": package["validatorContextId"],
            "trackedProductBeforeHash": package["trackedProductBeforeHash"],
            "trackedProductAfterHash": package["productHash"],
            "validatorInvocationHash": package["validatorInvocationHash"],
            "executionRole": "code-executor",
            "databaseValidationEvidence": None,
        }
        validated = self.runner.validate_verdict(
            package, verdict, product_hash
        )
        verdict_hash = hashlib.sha256(
            json.dumps(
                validated,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        artifact_map = {
            "schema_version": 1,
            "authority_root": ".",
            "artifacts": {},
        }
        action = self.router.validate_action_request(
            {
                "action": "finalize",
                "explicit": True,
                "evidence": {
                    "fresh": True,
                    "verdict": validated,
                    "verdictHash": verdict_hash,
                    "checks": package["checks"],
                },
            },
            artifact_map,
        )
        self.assertEqual(action, "finalize")


if __name__ == "__main__":
    unittest.main()
