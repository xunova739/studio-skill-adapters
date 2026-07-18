from __future__ import annotations

from contextlib import ExitStack
import json
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from module_loader import load_module


class ProviderExecutionPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "provider_execution_policy",
            "integrations/ralph-harness/scripts/execution_policy.py",
        )
        cls.adapter = load_module(
            "provider_adapter_execution_policy_tests",
            "integrations/ralph-harness/scripts/provider_adapter.py",
        )

    def lane(
        self,
        lane_id: str,
        *,
        access: str,
        scopes: list[str],
        role: str = "builder",
        operation: str = "product-change",
        locks: list[str] | None = None,
    ) -> dict:
        return {
            "laneId": lane_id,
            "role": role,
            "access": access,
            "scopeFiles": scopes,
            "operation": operation,
            "resourceLocks": locks or [],
        }

    def test_non_overlapping_writes_can_run_in_parallel(self) -> None:
        report = self.module.plan_parallel_lanes(
            [
                self.lane("build-api", access="write", scopes=["src/api/"]),
                self.lane("build-ui", access="write", scopes=["src/ui/"]),
            ]
        )
        self.assertTrue(report["parallelAllowed"])
        self.assertEqual(report["reasons"], [])

    def test_shipped_policy_requires_real_rolling_candidates_and_retry_escalation(self) -> None:
        policy_path = (
            Path(__file__).resolve().parents[1]
            / "integrations"
            / "ralph-harness"
            / "execution-policy.json"
        )
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        rolling = policy["parallelism"]["rollingRefill"]
        transport = policy["parallelism"]["candidateTransport"]
        retry = policy["retryEscalation"]

        self.assertTrue(rolling["enabled"])
        self.assertTrue(rolling["freshReadinessProjectionRequired"])
        self.assertFalse(rolling["waitForWholeWave"])
        self.assertFalse(rolling["readOnlyAuditQualifiesAsImplementation"])
        self.assertFalse(transport["localWorktreeRemoteRequired"])
        self.assertFalse(transport["preReviewCommitAllowed"])
        self.assertEqual(
            transport["postPassTransportCommit"],
            "explicit-git-authority-only",
        )
        self.assertTrue(transport["freshIntegrationValidatorRequired"])
        self.assertEqual(
            retry["validatorCoverage"],
            "all-acceptance-criteria-one-pass",
        )
        self.assertEqual(
            retry["secondConsecutiveRetry"],
            "root-cause-audit-and-rebuild-acceptance-matrix",
        )
        self.assertEqual(
            retry["secondRetryClosureRequired"],
            [
                "root-cause-audit",
                "complete-acceptance-matrix",
                "business-entry-trace",
                "role-state-matrix",
                "same-pattern-scan",
                "review-item-repairs",
                "remaining-risks",
            ],
        )
        self.assertFalse(retry["rejectedClosureConsumesValidatorAttempt"])
        self.assertEqual(retry["literalItemOnlyResubmission"], "deny")

    def test_file_and_directory_overlap_use_path_segments_not_string_prefixes(self) -> None:
        self.assertTrue(
            self.module.scopes_overlap(
                ["src/pages"], ["src/pages/candidates/detail.tsx"]
            )
        )
        self.assertTrue(
            self.module.scopes_overlap(
                ["src/pages/candidates.tsx"], ["src/pages/candidates.tsx"]
            )
        )
        self.assertFalse(
            self.module.scopes_overlap(
                ["src/pages/candidates.tsx"], ["src/pages/candidates.tsx.bak"]
            )
        )

        report = self.module.plan_parallel_lanes(
            [
                self.lane("page-root", access="write", scopes=["src/pages"]),
                self.lane(
                    "page-detail",
                    access="write",
                    scopes=["src/pages/candidates/detail.tsx"],
                ),
            ]
        )
        self.assertFalse(report["parallelAllowed"])
        self.assertIn("scope-overlap", report["reasons"])

    def test_shared_migration_provider_or_page_lock_forces_serial_execution(self) -> None:
        for resource in (
            "migration:20260712_add_candidate_index",
            "provider:database-migration",
            "page:candidates-detail",
        ):
            with self.subTest(resource=resource):
                report = self.module.plan_parallel_lanes(
                    [
                        self.lane(
                            "left",
                            access="write",
                            scopes=["left/file"],
                            locks=[resource],
                        ),
                        self.lane(
                            "right",
                            access="write",
                            scopes=["right/file"],
                            locks=[resource],
                        ),
                    ]
                )
                self.assertFalse(report["parallelAllowed"])
                self.assertIn("resource-lock-overlap", report["reasons"])

    def test_git_and_database_apply_are_unconditionally_serial(self) -> None:
        for operation in ("git-stage", "git-commit", "database-migration-apply"):
            with self.subTest(operation=operation):
                report = self.module.plan_parallel_lanes(
                    [
                        self.lane(
                            "exclusive",
                            access="write",
                            scopes=["one/file"],
                            operation=operation,
                        ),
                        self.lane(
                            "unrelated",
                            access="read-only",
                            scopes=["two/file"],
                            role="validator",
                            operation="diff-review",
                        ),
                    ]
                )
                self.assertFalse(report["parallelAllowed"])
                self.assertIn("exclusive-operation", report["reasons"])

    def test_read_only_lanes_have_a_hard_limit_and_validator_cannot_write(self) -> None:
        lanes = [
            self.lane(
                f"review-{index}",
                access="read-only",
                scopes=[f"review/{index}"],
                role="validator",
                operation="contract-review",
            )
            for index in range(3)
        ]
        self.assertTrue(self.module.plan_parallel_lanes(lanes)["parallelAllowed"])

        with self.assertRaises(self.module.ExecutionPolicyError):
            self.module.plan_parallel_lanes(
                lanes
                + [
                    self.lane(
                        "review-3",
                        access="read-only",
                        scopes=["review/3"],
                        role="validator",
                        operation="security-review",
                    )
                ]
            )
        expanded = [
            self.lane(
                f"expanded-review-{index}",
                access="read-only",
                scopes=[f"expanded/{index}"],
                role="validator",
                operation="contract-review",
            )
            for index in range(8)
        ]
        expanded_report = self.module.plan_parallel_lanes(
            expanded,
            read_only_lane_limit=8,
            implementation_lane_count=3,
            stable=True,
        )
        self.assertTrue(expanded_report["parallelAllowed"])
        self.assertEqual(expanded_report["maxReadOnlyLanes"], 8)
        with self.assertRaises(self.module.ExecutionPolicyError):
            self.module.plan_parallel_lanes(
                expanded
                + [
                    self.lane(
                        "expanded-review-8",
                        access="read-only",
                        scopes=["expanded/8"],
                        role="validator",
                        operation="contract-review",
                    )
                ],
                read_only_lane_limit=8,
                implementation_lane_count=3,
                stable=True,
            )

        three_writes = [
            self.lane(
                f"builder-{index}",
                access="write",
                scopes=[f"product/{index}"],
            )
            for index in range(3)
        ]
        with self.assertRaises(self.module.ExecutionPolicyError):
            self.module.plan_parallel_lanes(
                three_writes,
                implementation_lane_count=3,
                read_only_lane_limit=3,
                stable=False,
            )
        self.assertTrue(
            self.module.plan_parallel_lanes(
                three_writes,
                implementation_lane_count=3,
                read_only_lane_limit=3,
                stable=True,
            )["parallelAllowed"]
        )
        for role in ("validator", "Validator"):
            with self.subTest(role=role):
                with self.assertRaises(self.module.ExecutionPolicyError):
                    self.module.plan_parallel_lanes(
                        [
                            self.lane(
                                "validator-write",
                                access="write",
                                scopes=["src/product.ts"],
                                role=role,
                            )
                        ]
                    )

    def test_batch_size_is_bounded_and_every_stop_state_stops_immediately(self) -> None:
        policy = self.module.validate_batch_policy(
            {
                "maxStoriesPerBatch": 5,
                "stopOn": ["retry", "deferred", "blocked", "paused"],
            }
        )
        self.assertEqual(policy["maxStoriesPerBatch"], 5)

        with self.assertRaises(self.module.ExecutionPolicyError):
            self.module.validate_batch_policy(
                {
                    "maxStoriesPerBatch": 200,
                    "stopOn": ["retry", "deferred", "blocked", "paused"],
                }
            )
        task_ids = [f"RA-{index:03d}" for index in range(1, 6)]
        self.assertEqual(
            self.module.validate_batch_task_ids(task_ids, policy=policy), task_ids
        )
        with self.assertRaises(self.module.ExecutionPolicyError):
            self.module.validate_batch_task_ids(
                [f"RA-{index:03d}" for index in range(1, 201)], policy=policy
            )

        for status in ("retry", "deferred", "blocked", "paused"):
            with self.subTest(status=status):
                decision = self.module.evaluate_batch_progress(
                    [{"taskId": "RA-056", "status": status}],
                    dependency_map={"RA-057": ["RA-056"], "RA-090": []},
                    policy=policy,
                )
                self.assertTrue(decision["stop"])
                self.assertEqual(decision["stoppedTaskId"], "RA-056")
                self.assertEqual(decision["suspendedDependentTaskIds"], ["RA-057"])
                self.assertNotIn("RA-090", decision["suspendedDependentTaskIds"])

    def test_batch_rejects_execution_after_a_mandatory_stop(self) -> None:
        with self.assertRaises(self.module.ExecutionPolicyError):
            self.module.evaluate_batch_progress(
                [
                    {"taskId": "RA-056", "status": "retry"},
                    {"taskId": "RA-057", "status": "passed"},
                ],
                dependency_map={"RA-057": ["RA-056"]},
            )

    def test_metrics_are_aggregated_without_retaining_raw_payloads(self) -> None:
        result = self.module.aggregate_metrics(
            [
                {
                    "runId": "run-001",
                    "builderDurationMs": 120,
                    "validatorDurationMs": 40,
                    "testDurationMs": 80,
                    "retryCount": 1,
                    "contractCacheHits": 3,
                    "contractCacheMisses": 1,
                    "slowestCheck": {"checkId": "domain-tests", "durationMs": 80},
                    "remainingTaskCount": 12,
                    "remainingTaskIds": [f"RA-{index:03d}" for index in range(1, 13)],
                    "environmentBlockers": ["missing-disposable-database"],
                    "artifactMapHash": "a" * 64,
                },
                {
                    "runId": "run-001",
                    "builderDurationMs": 30,
                    "validatorDurationMs": 20,
                    "testDurationMs": 100,
                    "retryCount": 0,
                    "contractCacheHits": 1,
                    "contractCacheMisses": 0,
                    "slowestCheck": {"checkId": "typecheck", "durationMs": 100},
                    "remainingTaskCount": 11,
                    "remainingTaskIds": [f"RA-{index:03d}" for index in range(2, 13)],
                    "environmentBlockers": [],
                    "artifactMapHash": "a" * 64,
                },
            ]
        )
        self.assertEqual(result["builderDurationMs"], 150)
        self.assertEqual(result["validatorDurationMs"], 60)
        self.assertEqual(result["testDurationMs"], 180)
        self.assertEqual(result["retryCount"], 1)
        self.assertEqual(result["contractCacheHitRate"], 0.8)
        self.assertEqual(result["slowestCheck"]["checkId"], "typecheck")
        self.assertEqual(result["remainingTaskCount"], 11)
        self.assertEqual(
            result["remainingTaskIds"],
            [f"RA-{index:03d}" for index in range(2, 13)],
        )
        serialized = str(result).lower()
        self.assertNotIn("raw", serialized)
        self.assertNotIn("contracttext", serialized)

    def test_metrics_reject_sensitive_raw_or_non_finite_values(self) -> None:
        base = {
            "runId": "run-001",
            "builderDurationMs": 1,
            "validatorDurationMs": 1,
            "testDurationMs": 1,
            "retryCount": 0,
            "contractCacheHits": 1,
            "contractCacheMisses": 0,
            "slowestCheck": {"checkId": "unit-tests", "durationMs": 1},
            "remainingTaskCount": 1,
            "remainingTaskIds": ["RA-001"],
            "environmentBlockers": [],
            "artifactMapHash": "b" * 64,
        }
        forbidden = (
            {"rawOutput": "all tests passed"},
            {"contractText": "full PRD body"},
            {"token": "secret-value"},
            {"personalPath": str(Path.home() / "private")},
        )
        for extra in forbidden:
            with self.subTest(extra=next(iter(extra))):
                with self.assertRaises(self.module.ExecutionPolicyError):
                    self.module.validate_metric_sample({**base, **extra})

        with self.assertRaises(self.module.ExecutionPolicyError):
            self.module.validate_metric_sample(
                {**base, "builderDurationMs": math.inf}
            )
        with self.assertRaises(self.module.ExecutionPolicyError):
            self.module.validate_metric_sample(
                {**base, "remainingTaskCount": 2}
            )

    def test_existing_provider_high_risk_run_gate_remains_blocked(self) -> None:
        contract = self.module.load_provider_contract()
        capabilities = contract["capabilities"]
        self.assertEqual(capabilities["runResume"], "blocked")
        self.assertTrue(capabilities["unsafePermissionFlags"])
        self.assertTrue(capabilities["autoGitSideEffects"])

    def test_all_agent_surface_sentinels_block_preview_apply_overwrite(self) -> None:
        sentinel_paths = (
            ".claude/AGENTS-template.md",
            ".agents/AGENTS-template.md",
            ".cursor/AGENTS-template.md",
            ".codex/skills/prd/SKILL.md",
            "scripts/ralph/ralph.py",
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            target = root / "target"
            staging.mkdir()
            target.mkdir()
            provider_contract = self.adapter.load_provider_contract()
            for relative in provider_contract["manifest"]["allowedFiles"]:
                source = staging / relative
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_text("provider fixture\n", encoding="utf-8")

            before: dict[str, bytes] = {}
            for index, relative in enumerate(sentinel_paths):
                sentinel = target / relative
                sentinel.parent.mkdir(parents=True, exist_ok=True)
                sentinel.write_text(f"user sentinel {index}\n", encoding="utf-8")
                before[relative] = sentinel.read_bytes()

            report = self.adapter.inspect_staging(staging, target)
            for relative in sentinel_paths:
                self.assertIn(relative, report["conflicts"])
                self.assertEqual((target / relative).read_bytes(), before[relative])
            with self.assertRaises(self.adapter.ProviderError):
                self.adapter.apply_staging(staging, target, report)
            for relative in sentinel_paths:
                self.assertEqual((target / relative).read_bytes(), before[relative])

    def test_overwrite_and_force_requests_are_unsupported(self) -> None:
        safe_contract = {
            "capabilities": {
                "runResume": "supported",
                "unsafePermissionFlags": False,
                "autoGitSideEffects": False,
            },
            "forbiddenArguments": [
                "--overwrite",
                "--overwrite-ralph",
                "--force-template-refresh",
            ],
        }
        base_mission = {
            "externalWrites": "deny",
            "network": "deny",
            "overwrite": False,
            "arguments": [],
        }
        for unsafe in (
            {**base_mission, "overwrite": True},
            {**base_mission, "arguments": ["--overwrite"]},
            {**base_mission, "arguments": ["--overwrite-ralph=yes"]},
            {**base_mission, "arguments": ["--force-template-refresh"]},
            {**base_mission, "externalWrites": "allow"},
            {**base_mission, "network": "allow"},
        ):
            with self.subTest(mission=unsafe):
                with self.assertRaises(self.adapter.ProviderError):
                    self.adapter.assert_run_allowed(safe_contract, unsafe)

        for capability in ("unsafePermissionFlags", "autoGitSideEffects"):
            unsafe_contract = {
                **safe_contract,
                "capabilities": {**safe_contract["capabilities"], capability: True},
            }
            with self.subTest(capability=capability):
                with self.assertRaises(self.adapter.ProviderError):
                    self.adapter.assert_run_allowed(unsafe_contract, base_mission)

    def test_policy_functions_declare_no_git_or_global_write_side_effects(self) -> None:
        policy = self.module.load_execution_policy()
        self.assertEqual(policy["sideEffects"], "none")
        self.assertFalse(policy["writes"]["git"])
        self.assertFalse(policy["writes"]["global"])
        self.assertFalse(policy["writes"]["runState"])
        self.assertEqual(
            policy["parallelism"]["implementationLanes"],
            {
                "default": 2,
                "hardMaximum": 3,
                "stableRequiredForThree": True,
                "tasksPerLane": 1,
            },
        )
        self.assertEqual(
            policy["parallelism"]["readOnlyLanes"],
            {
                "default": 3,
                "safeMaximum": 8,
                "freshValidatorPerImplementationLane": True,
            },
        )
        for retain_key in (
            "retainContractBody",
            "retainRawOutput",
            "retainCredentials",
            "retainPersonalPaths",
        ):
            self.assertFalse(policy["metrics"][retain_key])

    def test_parallelism_and_metrics_are_pure_under_write_tripwires(self) -> None:
        sample = {
            "runId": "run-pure",
            "builderDurationMs": 1,
            "validatorDurationMs": 1,
            "testDurationMs": 1,
            "retryCount": 0,
            "contractCacheHits": 1,
            "contractCacheMisses": 0,
            "slowestCheck": {"checkId": "focused-test", "durationMs": 1},
            "remainingTaskCount": 1,
            "remainingTaskIds": ["RA-001"],
            "environmentBlockers": [],
            "artifactMapHash": "c" * 64,
        }
        tripwire = AssertionError("pure policy attempted an external write")
        with ExitStack() as stack:
            for method in ("write_text", "write_bytes", "mkdir", "unlink"):
                stack.enter_context(patch.object(Path, method, side_effect=tripwire))
            stack.enter_context(patch.object(subprocess, "run", side_effect=tripwire))
            self.module.plan_parallel_lanes(
                [
                    self.lane(
                        "review-pure",
                        access="read-only",
                        scopes=["src"],
                        role="validator",
                        operation="diff-review",
                    )
                ]
            )
            self.module.aggregate_metrics([sample])


if __name__ == "__main__":
    unittest.main()
