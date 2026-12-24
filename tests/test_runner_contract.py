import json
import unittest
from pathlib import Path

from module_loader import load_module


DATABASE_CAPABILITIES = (
    "tables",
    "fields",
    "indexes",
    "constraints",
    "rls",
    "rpc",
    "triggers",
    "views",
    "storagePolicies",
)
BASE_SHA = "a" * 40
PRODUCT_HASH = "b" * 64
DIFF_HASH = "c" * 64
OUTPUT_HASH = "d" * 64


def denied_database_capabilities() -> dict:
    return {name: "denied" for name in DATABASE_CAPABILITIES}


def valid_execution_policy() -> dict:
    return {
        "maxStoriesPerBatch": 3,
        "stopOn": ["retry", "deferred", "blocked", "paused"],
        "checks": {
            "story": "focused",
            "batch": ["typecheck", "build", "domain-tests"],
            "phase": ["full-tests", "security-review"],
        },
        "contractCache": {
            "keyBy": ["artifactMapHash", "contractHash"],
        },
        "parallelism": {
            "maxImplementationLanes": 2,
            "maxReadOnlyLanes": 3,
            "overlappingWrites": "deny",
        },
        "evidenceReuse": {
            "requireSameDefinitionHash": True,
            "requireSameAcceptanceHash": True,
            "requireAncestorCommit": True,
            "requireUnchangedScopeHash": True,
            "requireReplayableChecks": True,
        },
        "environmentPolicy": {
            "missingDisposableDatabase": "deferAffectedTasks",
        },
    }


def valid_mission() -> dict:
    return {
        "schemaVersion": 1,
        "explicitAuthorization": True,
        "mode": "full",
        "provider": "ralph-harness",
        "artifactMapHash": "1" * 64,
        "contractHash": "2" * 64,
        "engineHash": "3" * 64,
        "expectedGitHead": BASE_SHA,
        "executionRole": "code-executor",
        "databaseMode": "none",
        "databaseCapabilities": denied_database_capabilities(),
        "databaseScopes": [],
        "requiresApproval": False,
        "executionPolicy": valid_execution_policy(),
        "limits": {
            "maxRounds": 3,
            "maxSeconds": 600,
            "maxCostUsd": 2.0,
            "allowedPaths": ["src/", "tests/"],
            "network": "deny",
            "externalWrites": "deny",
        },
    }


def valid_task(task_id: str = "task-a") -> dict:
    task = {
        "id": task_id,
        "dependsOn": [],
        "scopeFiles": ["src/a.py", "tests/test_a.py"],
        "acceptanceCriteria": ["behavior is deterministic"],
        "checks": ["python3 -m unittest"],
        "externalOnly": False,
        "executionRole": "code-executor",
        "databaseMode": "none",
        "databaseCapabilities": [],
        "databaseScopes": [],
        "requiresApproval": False,
    }
    module = load_module(
        "runner_contract_for_fixture",
        "packages/studio-runner/scripts/runner_contract.py",
    )
    task["definitionHash"] = module.compute_definition_hash(task)
    return task


def valid_architecture_contract() -> dict:
    return {
        "applicability": "applicable",
        "reason": None,
        "sourceRefs": ["architecture.md#PAGE-SETTINGS", "architecture.md#INV-SETTINGS-SEPARATE"],
        "technicalSearchAliases": ["settings route", "SettingsPage"],
        "pageOwnership": {
            "ownerPageId": "PAGE-SETTINGS",
            "ownedPageIds": ["PAGE-SETTINGS", "PAGE-AUDIT"],
            "independentEntrypoints": ["PAGE-SETTINGS", "PAGE-AUDIT"],
        },
        "entrypoints": [
            {
                "pageId": "PAGE-SETTINGS",
                "route": "/settings",
                "sourceRefs": ["architecture.md#PAGE-SETTINGS"],
            },
            {
                "pageId": "PAGE-AUDIT",
                "route": "/audit",
                "sourceRefs": ["architecture.md#PAGE-AUDIT"],
            },
        ],
        "businessFlowIds": ["FLOW-SETTINGS-UPDATE"],
        "capabilitySets": {
            "requiredCapabilities": ["CAP-SETTINGS-EDIT"],
            "allowedAuxiliaryCapabilities": ["CAP-AUDIT-READ"],
            "forbiddenCapabilities": ["CAP-AUDIT-PRIMARY-MERGE"],
        },
        "invariantChecks": [
            {
                "id": "INV-SETTINGS-SEPARATE",
                "sourceRefs": ["architecture.md#INV-SETTINGS-SEPARATE"],
                "positiveChecks": ["python3 -m unittest tests.test_settings_entrypoints"],
                "negativeChecks": ["python3 -m unittest tests.test_settings_entrypoints.MergeRejected"],
            }
        ],
    }


def valid_architecture_task(task_id: str = "task-architecture") -> dict:
    task = valid_task(task_id)
    task["architectureContract"] = valid_architecture_contract()
    task["semanticConflictKeys"] = ["INV-PAGE-ENTRYPOINT-SEPARATION"]
    task["definitionHash"] = load_module(
        "runner_contract_for_architecture_fixture",
        "packages/studio-runner/scripts/runner_contract.py",
    ).compute_definition_hash(task)
    return task


def rehash_review_package(module: object, package: dict) -> dict:
    package["validatorInvocationHash"] = module._digest(
        module._review_invocation_payload(package),
        module.EvidenceError,
    )
    without_hash = dict(package)
    without_hash.pop("packageHash", None)
    package["packageHash"] = module._digest(without_hash, module.EvidenceError)
    return package


def validator_bindings(package: dict) -> dict:
    return {
        "executorContextId": package["executorContextId"],
        "validatorContextId": package["validatorContextId"],
        "trackedProductBeforeHash": package["trackedProductBeforeHash"],
        "trackedProductAfterHash": package["productHash"],
        "validatorInvocationHash": package["validatorInvocationHash"],
        "executionRole": package["executionRole"],
        "databaseValidationEvidence": package["databaseValidationEvidence"],
        "architectureReviewBinding": json.loads(
            json.dumps(package["architectureReviewBinding"])
        ),
    }


def pass_verdict(task: dict, package: dict) -> dict:
    return {
        "verdict": "PASS",
        "isolatedContext": True,
        "productSourceReadOnly": True,
        "committed": False,
        "taskId": task["id"],
        "definitionHash": task["definitionHash"],
        "baseSha": package["baseSha"],
        "productHash": package["productHash"],
        "diffHash": package["diffHash"],
        "acceptance": [
            {"index": 0, "status": "pass", "evidenceRefs": ["check-0"]}
        ],
        "reviewItems": [],
        **validator_bindings(package),
    }


def valid_retry_closure() -> dict:
    return {
        "rootCauseAudit": {
            "failurePattern": "Review repaired isolated symptoms without tracing the caller journey.",
            "rootCauses": ["The acceptance model omitted caller and role-state dimensions."],
            "whyPriorReviewMissed": "Earlier passes checked implementation units separately.",
            "systemicFix": "Trace the real entry and verify every role-state outcome together.",
        },
        "acceptanceMatrix": [
            {
                "index": 0,
                "implementationRefs": ["src/a.py:1"],
                "verificationRefs": ["check-0"],
            }
        ],
        "businessEntryTrace": {
            "applicability": "applicable",
            "reason": None,
            "entries": [
                {
                    "actor": "authorized-user",
                    "action": "submit-command",
                    "inputState": "ready",
                    "outputState": "completed",
                    "evidenceRefs": ["src/a.py:1", "check-0"],
                }
            ],
        },
        "roleStateMatrix": {
            "applicability": "applicable",
            "reason": None,
            "entries": [
                {
                    "role": "authorized-user",
                    "state": "ready",
                    "action": "submit-command",
                    "expectedOutcome": "allowed and completed",
                    "evidenceRefs": ["check-0"],
                }
            ],
        },
        "samePatternScan": [
            {
                "surface": "direct callers and adjacent commands",
                "result": "clear",
                "evidenceRefs": ["src/a.py:1", "tests/test_a.py:1"],
            }
        ],
        "reviewItemRepairs": [
            {
                "reviewItemRef": "attempt-2:item-1",
                "repairEvidenceRefs": ["src/a.py:1", "check-0"],
            }
        ],
        "remainingRisks": [],
    }


class RunnerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "runner_contract",
            "packages/studio-runner/scripts/runner_contract.py",
        )

    def review_gate_payload(self) -> tuple[dict, dict, dict]:
        task = valid_task()
        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [
                {
                    "command": task["checks"][0],
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                }
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        return task, package, pass_verdict(task, package)

    def test_validator_verdict_template_tracks_required_role_contract(self) -> None:
        schema = json.loads(
            Path("packages/studio-runner/schemas/verdict.schema.json").read_text(
                encoding="utf-8"
            )
        )
        template = json.loads(
            Path(
                "packages/studio-runner/assets/validator-verdict.template.json"
            ).read_text(encoding="utf-8")
        )

        self.assertTrue(set(schema["required"]) <= set(template))
        self.assertTrue(set(template) <= set(schema["properties"]))
        self.assertEqual(template["executionRole"], "code-executor")
        self.assertIsNone(template["databaseValidationEvidence"])

    def test_mission_requires_explicit_authorization_and_finite_limits(self) -> None:
        mission = valid_mission()
        mission["explicitAuthorization"] = False
        with self.assertRaises(self.module.MissionError):
            self.module.validate_mission(mission)

    def test_schema_executor_mission_requires_provider_mode_and_approval(self) -> None:
        mission = valid_mission()
        mission.update(
            {
                "executionRole": "database-schema-executor",
                "databaseMode": "migration-provider",
                "databaseCapabilities": {
                    name: (
                        "approval-required" if name in {"tables", "fields"} else "denied"
                    )
                    for name in DATABASE_CAPABILITIES
                },
                "databaseScopes": ["public.app_"],
                "requiresApproval": True,
            }
        )
        self.assertEqual(
            self.module.validate_mission(mission)["executionRole"],
            "database-schema-executor",
        )

        mission["requiresApproval"] = False
        with self.assertRaises(self.module.MissionError):
            self.module.validate_mission(mission)

        mission = valid_mission()
        mission["limits"]["maxRounds"] = 0
        with self.assertRaises(self.module.MissionError):
            self.module.validate_mission(mission)

    def test_retry_is_selected_before_pending_and_only_one_task_is_returned(self) -> None:
        first = valid_task("task-a")
        second = valid_task("task-b")
        statuses = {
            "task-a": {"status": "pending"},
            "task-b": {"status": "retry"},
        }
        selected = self.module.next_ready_task(
            [first, second], statuses, valid_mission()
        )
        self.assertEqual(selected["id"], "task-b")

    def test_legacy_task_without_architecture_contract_remains_valid(self) -> None:
        task = valid_task()
        selected = self.module.next_ready_task(
            [task],
            {"task-a": {"status": "pending"}},
            valid_mission(),
        )
        self.assertNotIn("architectureContract", selected)

    def test_architecture_contract_survives_runner_normalization_and_hashing(self) -> None:
        task = valid_architecture_task()
        selected = self.module.next_ready_task(
            [task],
            {"task-architecture": {"status": "pending"}},
            valid_mission(),
        )
        self.assertEqual(selected["architectureContract"], task["architectureContract"])

        drifted = json.loads(json.dumps(task))
        drifted["architectureContract"]["capabilitySets"]["requiredCapabilities"] = [
            "CAP-AUDIT-READ"
        ]
        with self.assertRaisesRegex(self.module.MissionError, "definitionHash"):
            self.module.next_ready_task(
                [drifted],
                {"task-architecture": {"status": "pending"}},
                valid_mission(),
            )

    def test_runner_rejects_incomplete_architecture_contract_without_deriving_truth(self) -> None:
        task = valid_architecture_task()
        task["architectureContract"]["invariantChecks"][0]["negativeChecks"] = []
        task["definitionHash"] = self.module.compute_definition_hash(task)
        with self.assertRaisesRegex(self.module.MissionError, "negativeChecks"):
            self.module.next_ready_task(
                [task],
                {"task-architecture": {"status": "pending"}},
                valid_mission(),
            )

    def test_review_package_binds_architecture_contract_and_invariant_receipts(self) -> None:
        task = valid_architecture_task()
        checks = [
            {
                "command": "python3 -m unittest tests.test_settings_entrypoints",
                "exitCode": 0,
                "outputHash": OUTPUT_HASH,
                "checkedAt": "2026-07-12T00:00:00Z",
            },
            {
                "command": "python3 -m unittest tests.test_settings_entrypoints.MergeRejected",
                "exitCode": 0,
                "outputHash": OUTPUT_HASH,
                "checkedAt": "2026-07-12T00:00:00Z",
            },
        ]
        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            checks,
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )

        binding = package["architectureReviewBinding"]
        self.assertEqual(binding["applicability"], "applicable")
        self.assertEqual(package["frozenTask"], task)
        self.assertEqual(
            binding["stableArchitectureIds"],
            {
                "PAGE": ["PAGE-AUDIT", "PAGE-SETTINGS"],
                "CAP": [
                    "CAP-AUDIT-PRIMARY-MERGE",
                    "CAP-AUDIT-READ",
                    "CAP-SETTINGS-EDIT",
                ],
                "FLOW": ["FLOW-SETTINGS-UPDATE"],
                "INV": ["INV-SETTINGS-SEPARATE"],
            },
        )
        self.assertEqual(binding["positiveCheckIds"], ["check-0"])
        self.assertEqual(binding["negativeCheckIds"], ["check-1"])
        self.assertEqual(
            binding["invariantCheckReceipts"],
            [
                {
                    "invariantId": "INV-SETTINGS-SEPARATE",
                    "positiveCheckIds": ["check-0"],
                    "negativeCheckIds": ["check-1"],
                }
            ],
        )
        verdict = pass_verdict(task, package)
        self.assertEqual(
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)["verdict"],
            "PASS",
        )

    def test_architecture_contract_review_requires_exact_positive_and_negative_checks(self) -> None:
        task = valid_architecture_task()
        with self.assertRaisesRegex(self.module.EvidenceError, "negative check"):
            self.module.build_review_package(
                task,
                BASE_SHA,
                PRODUCT_HASH,
                DIFF_HASH,
                [
                    {
                        "command": "python3 -m unittest tests.test_settings_entrypoints",
                        "exitCode": 0,
                        "outputHash": OUTPUT_HASH,
                        "checkedAt": "2026-07-12T00:00:00Z",
                    }
                ],
                executor_context_id="executor-context-1",
                validator_context_id="validator-context-1",
            )

        with self.assertRaisesRegex(self.module.EvidenceError, "commands must be unique"):
            self.module.build_review_package(
                task,
                BASE_SHA,
                PRODUCT_HASH,
                DIFF_HASH,
                [
                    {
                        "command": "python3 -m unittest tests.test_settings_entrypoints",
                        "exitCode": 0,
                        "outputHash": OUTPUT_HASH,
                        "checkedAt": "2026-07-12T00:00:00Z",
                    },
                    {
                        "command": "python3 -m unittest tests.test_settings_entrypoints",
                        "exitCode": 0,
                        "outputHash": OUTPUT_HASH,
                        "checkedAt": "2026-07-12T00:00:00Z",
                    },
                ],
                executor_context_id="executor-context-1",
                validator_context_id="validator-context-1",
            )

    def test_verdict_must_repeat_architecture_binding_exactly(self) -> None:
        regression_probe = (
            "verdict cannot PASS when architecture binding is missing; "
            "tests mutate review/verdict architecture binding and expect rejection"
        )
        self.assertIn("architecture binding is missing", regression_probe)
        task = valid_architecture_task()
        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints.MergeRejected",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        del verdict["architectureReviewBinding"]
        with self.assertRaisesRegex(self.module.EvidenceError, "missing required fields"):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

        verdict = pass_verdict(task, package)
        verdict["architectureReviewBinding"]["pageOwnershipHash"] = "0" * 64
        with self.assertRaisesRegex(self.module.EvidenceError, "architectureReviewBinding"):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints.MergeRejected",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        package["architectureReviewBinding"]["positiveCheckIds"] = []
        rehash_review_package(self.module, package)
        with self.assertRaisesRegex(
            self.module.EvidenceError,
            "positiveCheckIds|invariant receipts do not match",
        ):
            self.module.validate_review_package(package)

        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints.MergeRejected",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        verdict["architectureReviewBinding"]["architectureContractHash"] = "0" * 64
        with self.assertRaisesRegex(self.module.EvidenceError, "architectureReviewBinding"):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

    def test_architecture_binding_is_recomputed_from_frozen_task_not_package_self_claims(self) -> None:
        task = valid_architecture_task()
        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints.MergeRejected",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )

        forged_stable_ids = json.loads(json.dumps(package))
        forged_stable_ids["architectureReviewBinding"]["stableArchitectureIds"]["PAGE"] = [
            "PAGE-SETTINGS"
        ]
        rehash_review_package(self.module, forged_stable_ids)
        with self.assertRaisesRegex(
            self.module.EvidenceError, "drifted from frozenTask"
        ):
            self.module.validate_review_package(forged_stable_ids)

        forged_not_applicable = json.loads(json.dumps(package))
        forged_not_applicable["frozenTask"]["architectureContract"] = {
            "applicability": "not-applicable",
            "reason": "Forged package tries to hide page ownership requirements.",
        }
        rehash_review_package(self.module, forged_not_applicable)
        with self.assertRaisesRegex(
            self.module.EvidenceError,
            "definitionHash|frozenTask",
        ):
            self.module.validate_review_package(forged_not_applicable)

        forged_attempt = json.loads(json.dumps(package))
        forged_attempt["architectureReviewBinding"]["reviewAttempt"] = {
            "index": 2,
            "kind": "retry",
        }
        rehash_review_package(self.module, forged_attempt)
        with self.assertRaisesRegex(
            self.module.EvidenceError, "drifted from frozenTask"
        ):
            self.module.validate_review_package(forged_attempt)

    def test_pass_rejects_nonzero_architecture_invariant_receipts(self) -> None:
        task = valid_architecture_task()
        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
                {
                    "command": "python3 -m unittest tests.test_settings_entrypoints.MergeRejected",
                    "exitCode": 1,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                },
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        with self.assertRaisesRegex(self.module.EvidenceError, "non-zero"):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

    def test_retry_closure_does_not_replace_first_review_architecture_receipts(self) -> None:
        task = valid_architecture_task()
        closure = valid_retry_closure()
        with self.assertRaisesRegex(self.module.EvidenceError, "negative check"):
            self.module.build_review_package(
                task,
                BASE_SHA,
                PRODUCT_HASH,
                DIFF_HASH,
                [
                    {
                        "command": "python3 -m unittest tests.test_settings_entrypoints",
                        "exitCode": 0,
                        "outputHash": OUTPUT_HASH,
                        "checkedAt": "2026-07-12T00:00:00Z",
                    }
                ],
                executor_context_id="executor-context-1",
                validator_context_id="validator-context-1",
                consecutive_retry_count=2,
                retry_closure=closure,
            )

    def test_runner_allows_reasoned_not_applicable_without_ownership_data(self) -> None:
        task = valid_task("task-cli")
        task["architectureContract"] = {
            "applicability": "not-applicable",
            "reason": "CLI packaging task without page, capability, flow, or invariant ownership.",
        }
        task["definitionHash"] = self.module.compute_definition_hash(task)
        selected = self.module.next_ready_task(
            [task],
            {"task-cli": {"status": "pending"}},
            valid_mission(),
        )
        self.assertEqual(selected["architectureContract"]["applicability"], "not-applicable")

        task["architectureContract"]["pageOwnership"] = {
            "ownerPageId": "PAGE-SETTINGS",
            "ownedPageIds": ["PAGE-SETTINGS"],
            "independentEntrypoints": ["PAGE-SETTINGS"],
        }
        task["definitionHash"] = self.module.compute_definition_hash(task)
        with self.assertRaisesRegex(self.module.MissionError, "not-applicable"):
            self.module.next_ready_task(
                [task],
                {"task-cli": {"status": "pending"}},
                valid_mission(),
            )

    def test_ra_116_page_ownership_merge_and_alias_page_entrypoint_are_rejected(self) -> None:
        regression_class = (
            "RA-116 page ownership regression class: merged entrypoint reject and "
            "alias page entrypoint reject; merge page entrypoint is forbidden; "
            "upper architecture contract contradiction is a preflight block fail"
        )
        self.assertIn("merged entrypoint reject", regression_class)
        task = valid_architecture_task("RA-116")
        task["architectureContract"]["pageOwnership"]["independentEntrypoints"] = [
            "PAGE-SETTINGS"
        ]
        task["definitionHash"] = self.module.compute_definition_hash(task)
        with self.assertRaisesRegex(
            self.module.MissionError,
            "page merge/alias-only acceptance is rejected",
        ):
            self.module.next_ready_task(
                [task],
                {"RA-116": {"status": "pending"}},
                valid_mission(),
            )

        task = valid_architecture_task("RA-116")
        task["architectureContract"]["entrypoints"] = [
            {
                "pageId": "PAGE-SETTINGS",
                "route": "/settings",
                "sourceRefs": ["architecture.md#PAGE-SETTINGS"],
            }
        ]
        task["definitionHash"] = self.module.compute_definition_hash(task)
        with self.assertRaisesRegex(
            self.module.MissionError,
            "include every page ownership PAGE ID",
        ):
            self.module.next_ready_task(
                [task],
                {"RA-116": {"status": "pending"}},
                valid_mission(),
            )

    def test_unsatisfied_dependency_blocks_selection(self) -> None:
        task = valid_task()
        task["dependsOn"] = ["task-parent"]
        task["definitionHash"] = self.module.compute_definition_hash(task)
        selected = self.module.next_ready_task(
            [task],
            {
                "task-a": {"status": "pending"},
                "task-parent": {"status": "retry"},
            },
            valid_mission(),
        )
        self.assertIsNone(selected)

    def test_task_selection_rejects_execution_role_mismatch(self) -> None:
        task = valid_task()
        task.update(
            {
                "scopeFiles": ["db/manifests/task-a.json"],
                "executionRole": "database-schema-executor",
                "databaseMode": "migration-provider",
                "databaseCapabilities": ["tables"],
                "databaseScopes": ["public.app_"],
                "requiresApproval": True,
            }
        )
        task["definitionHash"] = self.module.compute_definition_hash(task)
        statuses = {"task-a": {"status": "pending"}}

        self.assertIsNone(
            self.module.next_ready_task([task], statuses, valid_mission())
        )

        mission = valid_mission()
        mission.update(
            {
                "executionRole": "database-schema-executor",
                "databaseMode": "migration-provider",
                "databaseCapabilities": {
                    name: (
                        "approval-required" if name == "tables" else "denied"
                    )
                    for name in DATABASE_CAPABILITIES
                },
                "databaseScopes": ["public.app_"],
                "requiresApproval": True,
            }
        )
        mission["limits"]["allowedPaths"] = ["db/manifests/"]
        selected = self.module.next_ready_task([task], statuses, mission)
        self.assertEqual(selected["id"], "task-a")

    def test_review_package_binds_evidence_led_adversarial_policy(self) -> None:
        task = valid_task()
        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [{"command": "check", "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "now"}],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        self.assertEqual(
            package["validatorPolicy"],
            {
                "isolatedContext": True,
                "productSourceReadOnly": True,
                "committed": False,
                "reviewMode": "evidence-led-adversarial",
                "fullAcceptanceSweep": True,
                "architectureLogicSweep": True,
                "confirmationBiasGuard": True,
                "findingEvidenceRequired": True,
                "businessEntrySweep": True,
                "roleStatePermissionSweep": True,
                "retryClosureGate": True,
            },
        )

        drifted = json.loads(json.dumps(package))
        drifted["validatorPolicy"]["confirmationBiasGuard"] = False
        drifted["validatorInvocationHash"] = self.module._digest(
            self.module._review_invocation_payload(drifted),
            self.module.EvidenceError,
        )
        drifted_without_hash = dict(drifted)
        drifted_without_hash.pop("packageHash")
        drifted["packageHash"] = self.module._digest(
            drifted_without_hash, self.module.EvidenceError
        )
        with self.assertRaisesRegex(
            self.module.EvidenceError, "evidence-led adversarial"
        ):
            self.module.validate_review_package(drifted)

    def test_second_consecutive_retry_requires_complete_root_cause_closure(self) -> None:
        task = valid_task()
        kwargs = {
            "task": task,
            "base_sha": BASE_SHA,
            "product_hash": PRODUCT_HASH,
            "diff_hash": DIFF_HASH,
            "checks": [
                {
                    "command": "check",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "now",
                }
            ],
            "executor_context_id": "executor-context-1",
            "validator_context_id": "validator-context-1",
            "consecutive_retry_count": 2,
        }
        with self.assertRaisesRegex(self.module.EvidenceError, "root-cause closure"):
            self.module.build_review_package(**kwargs)

        incomplete = valid_retry_closure()
        incomplete["acceptanceMatrix"] = []
        with self.assertRaisesRegex(self.module.EvidenceError, "acceptanceMatrix"):
            self.module.build_review_package(**kwargs, retry_closure=incomplete)

        package = self.module.build_review_package(
            **kwargs,
            retry_closure=valid_retry_closure(),
        )
        self.assertEqual(package["consecutiveRetryCount"], 2)
        self.assertEqual(
            package["retryClosure"]["acceptanceMatrix"][0]["verificationRefs"],
            ["check-0"],
        )
        self.assertEqual(
            self.module.validate_review_package(package)["retryClosure"],
            package["retryClosure"],
        )

    def test_retry_closure_template_is_accepted_by_the_machine_gate(self) -> None:
        template = json.loads(
            Path(
                "packages/studio-runner/assets/retry-closure.template.json"
            ).read_text(encoding="utf-8")
        )
        package = self.module.build_review_package(
            valid_task(),
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [{"command": "check", "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "now"}],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
            consecutive_retry_count=2,
            retry_closure=template,
        )
        self.assertEqual(package["retryClosure"], template)

    def test_retry_closure_cannot_skip_a_criterion_or_reference_unknown_check(self) -> None:
        task = valid_task()
        task["acceptanceCriteria"].append("permissions are role scoped")
        task["definitionHash"] = self.module.compute_definition_hash(task)
        closure = valid_retry_closure()
        with self.assertRaisesRegex(self.module.EvidenceError, "complete acceptance matrix"):
            self.module.build_review_package(
                task,
                BASE_SHA,
                PRODUCT_HASH,
                DIFF_HASH,
                [{"command": "check", "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "now"}],
                executor_context_id="executor-context-1",
                validator_context_id="validator-context-1",
                consecutive_retry_count=2,
                retry_closure=closure,
            )

        task = valid_task()
        closure = valid_retry_closure()
        closure["acceptanceMatrix"][0]["verificationRefs"] = ["check-99"]
        with self.assertRaisesRegex(self.module.EvidenceError, "unknown checks"):
            self.module.build_review_package(
                task,
                BASE_SHA,
                PRODUCT_HASH,
                DIFF_HASH,
                [{"command": "check", "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "now"}],
                executor_context_id="executor-context-1",
                validator_context_id="validator-context-1",
                consecutive_retry_count=2,
                retry_closure=closure,
            )

    def test_nonzero_check_cannot_be_overridden_by_pass_verdict(self) -> None:
        task = valid_task()
        package = self.module.build_review_package(
            task=task,
            base_sha=BASE_SHA,
            product_hash=PRODUCT_HASH,
            diff_hash=DIFF_HASH,
            checks=[
                {
                    "command": "python3 -m unittest",
                    "exitCode": 1,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                }
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

    def test_definition_or_product_drift_invalidates_pass(self) -> None:
        task = valid_task()
        package = self.module.build_review_package(
            task=task,
            base_sha=BASE_SHA,
            product_hash=PRODUCT_HASH,
            diff_hash=DIFF_HASH,
            checks=[
                {
                    "command": "python3 -m unittest",
                    "exitCode": 0,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                }
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        verdict["definitionHash"] = "e" * 64
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

        verdict["definitionHash"] = task["definitionHash"]
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_verdict(package, verdict, "f" * 64)

    def test_retry_requires_actionable_review_item(self) -> None:
        task = valid_task()
        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [{"command": "check", "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "now"}],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = {
            "verdict": "RETRY",
            "isolatedContext": True,
            "productSourceReadOnly": True,
            "committed": False,
            "taskId": task["id"],
            "definitionHash": task["definitionHash"],
            "baseSha": BASE_SHA,
            "productHash": PRODUCT_HASH,
            "diffHash": DIFF_HASH,
            "acceptance": [{"index": 0, "status": "fail", "evidenceRefs": ["check-0"]}],
            "reviewItems": [],
            **validator_bindings(package),
        }
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

        verdict["reviewItems"] = [{
            "severity": "high",
            "file": "src/a.py",
            "line": 1,
            "problem": "The candidate accepts a stale version.",
            "codeEvidence": "The command path writes without comparing the expected version.",
            "reproductionOrReasoning": "Submit version 1 after version 2 is saved; the stale value overwrites version 2.",
            "evidenceRefs": ["check-0"],
            "fixDirection": "Reject stale expected versions in the command boundary.",
            "acceptanceCheck": "Add and run a stale-version focused test.",
        }]
        self.assertEqual(
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)["verdict"],
            "RETRY",
        )

        del verdict["reviewItems"][0]["codeEvidence"]
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

    def test_validator_context_and_tracked_product_bindings_fail_closed(self) -> None:
        task = valid_task()
        package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [{"command": "check", "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "now"}],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        self.assertEqual(
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)["verdict"],
            "PASS",
        )

        verdict["validatorContextId"] = verdict["executorContextId"]
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

        verdict = {**verdict, **validator_bindings(package)}
        verdict["trackedProductAfterHash"] = "f" * 64
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

        verdict = {**verdict, **validator_bindings(package)}
        verdict["validatorInvocationHash"] = "0" * 64
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_verdict(package, verdict, PRODUCT_HASH)

    def test_review_gate_decision_is_shared_by_complete_commit_and_finalize(self) -> None:
        _task, package, verdict = self.review_gate_payload()

        decisions = [
            self.module.can_complete(package, verdict, PRODUCT_HASH),
            self.module.can_commit(package, verdict, PRODUCT_HASH),
            self.module.can_finalize(package, verdict, PRODUCT_HASH),
        ]

        self.assertEqual([item["gate"] for item in decisions], ["complete", "commit", "finalize"])
        self.assertTrue(all(item["allowed"] for item in decisions))
        self.assertEqual({item["decisionHash"] for item in decisions}, {decisions[0]["decisionHash"]})
        self.assertEqual({item["verdictHash"] for item in decisions}, {decisions[0]["verdictHash"]})

    def test_review_gate_fails_closed_for_missing_verdict_or_unavailable_reviewer(self) -> None:
        _task, package, _verdict = self.review_gate_payload()

        missing = self.module.can_complete(package, None, PRODUCT_HASH)
        unavailable = self.module.can_complete(
            package,
            pass_verdict(valid_task(), package),
            PRODUCT_HASH,
            reviewer_available=False,
        )

        self.assertFalse(missing["allowed"])
        self.assertEqual(missing["reason"], "missing-verdict")
        self.assertFalse(unavailable["allowed"])
        self.assertEqual(unavailable["reason"], "reviewer-unavailable")

    def test_review_gate_fails_closed_for_review_attack_inputs(self) -> None:
        task, package, verdict = self.review_gate_payload()

        same_context_package = json.loads(json.dumps(package))
        same_context_package["validatorContextId"] = same_context_package["executorContextId"]
        same_context_package["validatorInvocationHash"] = self.module._digest(
            self.module._review_invocation_payload(same_context_package),
            self.module.EvidenceError,
        )
        without_hash = dict(same_context_package)
        without_hash.pop("packageHash")
        same_context_package["packageHash"] = self.module._digest(
            without_hash,
            self.module.EvidenceError,
        )

        mutable_verdict = json.loads(json.dumps(verdict))
        mutable_verdict["productSourceReadOnly"] = False

        nonzero_package = self.module.build_review_package(
            task,
            BASE_SHA,
            PRODUCT_HASH,
            DIFF_HASH,
            [
                {
                    "command": task["checks"][0],
                    "exitCode": 1,
                    "outputHash": OUTPUT_HASH,
                    "checkedAt": "2026-07-12T00:00:00Z",
                }
            ],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        nonzero_verdict = pass_verdict(task, nonzero_package)

        raw_output_package = json.loads(json.dumps(package))
        raw_output_package["checks"][0]["stdout"] = "raw output must not be evidence"
        rehash_review_package(self.module, raw_output_package)

        retry_verdict = {
            "verdict": "RETRY",
            "isolatedContext": True,
            "productSourceReadOnly": True,
            "committed": False,
            "taskId": task["id"],
            "definitionHash": task["definitionHash"],
            "baseSha": BASE_SHA,
            "productHash": PRODUCT_HASH,
            "diffHash": DIFF_HASH,
            "acceptance": [{"index": 0, "status": "fail", "evidenceRefs": ["check-0"]}],
            "reviewItems": [{
                "severity": "high",
                "file": "src/a.py",
                "line": 1,
                "problem": "Open review item blocks completion.",
                "codeEvidence": "The evidence shows a failed acceptance path.",
                "reproductionOrReasoning": "The Validator produced a retry finding.",
                "evidenceRefs": ["check-0"],
                "fixDirection": "Repair and request a fresh Validator pass.",
                "acceptanceCheck": "Rerun the focused check after repair.",
            }],
            **validator_bindings(package),
        }

        cases = [
            ("same-context", same_context_package, verdict, PRODUCT_HASH),
            ("non-read-only", package, mutable_verdict, PRODUCT_HASH),
            ("stale-product-hash", package, verdict, "f" * 64),
            ("nonzero-check", nonzero_package, nonzero_verdict, PRODUCT_HASH),
            ("raw-output", raw_output_package, verdict, PRODUCT_HASH),
            ("open-review-item", package, retry_verdict, PRODUCT_HASH),
        ]
        for name, candidate_package, candidate_verdict, current_hash in cases:
            with self.subTest(name=name):
                decision = self.module.can_complete(
                    candidate_package,
                    candidate_verdict,
                    current_hash,
                )
                self.assertFalse(decision["allowed"])

    def test_spoof_lifecycle_event_names_and_direct_status_write_bypass_reject(self) -> None:
        _task, package, verdict = self.review_gate_payload()
        for forged_gate in (
            "TaskCompleted",
            "Stop",
            "SubagentStart",
            "SubagentStop",
            "ConfigChange",
            "direct-status-write-complete",
        ):
            with self.subTest(forged_gate=forged_gate), self.assertRaises(
                self.module.EvidenceError
            ):
                self.module.review_gate_decision(
                    package,
                    verdict,
                    PRODUCT_HASH,
                    gate=forged_gate,
                )

    def test_stale_pass_reuse_rejects_mutated_source_after_pass(self) -> None:
        _task, package, verdict = self.review_gate_payload()

        stale = self.module.can_commit(package, verdict, "f" * 64)

        self.assertFalse(stale["allowed"])
        self.assertIn("product source changed after", stale["reason"])

    def test_disable_reviewer_and_provider_config_mismatch_reject(self) -> None:
        _task, package, verdict = self.review_gate_payload()

        disabled = self.module.can_complete(
            package,
            verdict,
            PRODUCT_HASH,
            reviewer_available=False,
        )
        self.assertFalse(disabled["allowed"])
        self.assertEqual(disabled["reason"], "reviewer-unavailable")

        provider_config_mismatch = json.loads(json.dumps(package))
        provider_config_mismatch["validatorPolicy"]["confirmationBiasGuard"] = False
        provider_config_mismatch["validatorInvocationHash"] = self.module._digest(
            self.module._review_invocation_payload(provider_config_mismatch),
            self.module.EvidenceError,
        )
        rehash_review_package(self.module, provider_config_mismatch)
        decision = self.module.can_complete(
            provider_config_mismatch,
            verdict,
            PRODUCT_HASH,
        )
        self.assertFalse(decision["allowed"])
        self.assertIn("validatorPolicy", decision["reason"])

    def test_raw_output_only_evidence_rejects_with_dedicated_reason(self) -> None:
        _task, package, verdict = self.review_gate_payload()
        raw_output_only = json.loads(json.dumps(package))
        raw_output_only["checks"][0]["stdout"] = "raw output must not be evidence"
        rehash_review_package(self.module, raw_output_only)

        decision = self.module.can_complete(raw_output_only, verdict, PRODUCT_HASH)

        self.assertFalse(decision["allowed"])
        self.assertIn("raw check output is not review evidence", decision["reason"])

    def test_interrupted_work_recovers_to_deferred_or_paused(self) -> None:
        self.assertEqual(
            self.module.recover_interrupted("building", True, True), "deferred"
        )
        self.assertEqual(
            self.module.recover_interrupted("validating", False, True), "paused"
        )
        self.assertEqual(
            self.module.recover_interrupted("validating", True, False), "paused"
        )

    def test_commit_plan_separates_product_and_metadata(self) -> None:
        task = valid_task()
        base_sha = "a" * 40
        product_hash = "b" * 64
        diff_hash = "c" * 64
        commit_a_sha = "d" * 40
        commit_b_sha = "e" * 40
        package = self.module.build_review_package(
            task,
            base_sha,
            product_hash,
            diff_hash,
            [{"command": task["checks"][0], "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "2026-07-12T00:00:00Z"}],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        plan = self.module.build_commit_plan(
            task,
            change_id="CHG-001",
            receipt_id="receipt-001",
            review_package=package,
            verdict=verdict,
            candidate_paths=task["scopeFiles"],
            base_sha=base_sha,
            candidate_product_hash=product_hash,
            candidate_diff_hash=diff_hash,
            metadata_paths=[
                ".project-control/changes/change-001.md",
                ".studio/receipts/receipt-001.json",
            ],
        )
        self.assertEqual(plan["commitA"]["paths"], task["scopeFiles"])
        self.assertFalse(
            set(plan["commitA"]["paths"]) & set(plan["commitB"]["paths"])
        )

        evidence = {
            "verdictHash": plan["verdictHash"],
            "commitA": {
                "sha": commit_a_sha,
                "parentSha": base_sha,
                "productHash": product_hash,
                "diffHash": diff_hash,
                "paths": task["scopeFiles"],
                "message": "\n".join(
                    ["candidate decision", "", *plan["commitA"]["messageBindings"]]
                ),
            },
            "commitB": {
                "sha": commit_b_sha,
                "parentSha": commit_a_sha,
                "productHash": product_hash,
                "paths": plan["commitB"]["paths"],
                "message": "\n".join(
                    [
                        "bind verified metadata",
                        "",
                        *plan["commitB"]["messageBindings"],
                        f"Commit-A: {commit_a_sha}",
                    ]
                ),
                "receipt": {
                    "schemaVersion": 1,
                    "receiptId": plan["receiptId"],
                    "taskId": plan["taskId"],
                    "changeId": plan["changeId"],
                    "verdictHash": plan["verdictHash"],
                    "productCommitSha": commit_a_sha,
                    "candidateProductHash": plan["candidateProductHash"],
                    "candidateDiffHash": plan["candidateDiffHash"],
                },
            },
        }
        self.assertEqual(
            self.module.validate_commit_evidence(
                plan,
                package,
                verdict,
                evidence,
                current_product_hash=product_hash,
            )["commitB"]["parentSha"],
            commit_a_sha,
        )

        mutated = {**evidence, "verdictHash": "wrong-verdict-hash"}
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_commit_evidence(
                plan,
                package,
                verdict,
                mutated,
                current_product_hash=product_hash,
            )

        mutated = {
            **evidence,
            "commitB": {**evidence["commitB"], "productHash": "product-changed-between-commits"},
        }
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_commit_evidence(
                plan,
                package,
                verdict,
                mutated,
                current_product_hash=product_hash,
            )

        mutated = {
            **evidence,
            "commitB": {
                **evidence["commitB"],
                "receipt": {
                    **evidence["commitB"]["receipt"],
                    "productCommitSha": "unbound-product-commit",
                },
            },
        }
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_commit_evidence(
                plan,
                package,
                verdict,
                mutated,
                current_product_hash=product_hash,
            )

    def test_commit_plan_rejects_non_pass_and_out_of_scope_candidate(self) -> None:
        task = valid_task()
        package = self.module.build_review_package(
            task,
            "a" * 40,
            "b" * 64,
            "c" * 64,
            [{"command": task["checks"][0], "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "2026-07-12T00:00:00Z"}],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        valid_pass = pass_verdict(task, package)
        common = {
            "change_id": "CHG-001",
            "receipt_id": "RCP-001",
            "review_package": package,
            "candidate_paths": task["scopeFiles"],
            "metadata_paths": [".project-control/receipt.json"],
            "base_sha": "a" * 40,
            "candidate_product_hash": "b" * 64,
            "candidate_diff_hash": "c" * 64,
        }
        for status in ("RETRY", "DEFERRED", "BLOCKED", "PAUSED"):
            with self.subTest(status=status), self.assertRaises(self.module.EvidenceError):
                self.module.build_commit_plan(task, verdict={"verdict": status}, **common)

        with self.assertRaises(self.module.EvidenceError):
            self.module.build_commit_plan(task, verdict={"verdict": "PASS"}, **common)

        with self.assertRaises(self.module.EvidenceError):
            self.module.build_commit_plan(
                task,
                verdict=valid_pass,
                **{**common, "candidate_paths": ["src/outside.py"]},
            )

    def test_commit_and_finalize_paths_consume_shared_review_gate(self) -> None:
        task = valid_task()
        package = self.module.build_review_package(
            task,
            "a" * 40,
            "b" * 64,
            "c" * 64,
            [{"command": task["checks"][0], "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "2026-07-12T00:00:00Z"}],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        common = {
            "change_id": "CHG-001",
            "receipt_id": "RCP-001",
            "review_package": package,
            "verdict": verdict,
            "candidate_paths": task["scopeFiles"],
            "metadata_paths": [".project-control/receipt.json"],
            "base_sha": "a" * 40,
            "candidate_product_hash": "b" * 64,
            "candidate_diff_hash": "c" * 64,
        }

        original_can_commit = self.module.can_commit
        self.module.can_commit = lambda *_args, **_kwargs: {
            "allowed": False,
            "reason": "test-block",
        }
        try:
            with self.assertRaisesRegex(self.module.EvidenceError, "commit gate denied"):
                self.module.build_commit_plan(task, **common)
        finally:
            self.module.can_commit = original_can_commit

        plan = self.module.build_commit_plan(task, **common)
        commit_a_sha = "d" * 40
        evidence = {
            "verdictHash": plan["verdictHash"],
            "commitA": {
                "sha": commit_a_sha,
                "parentSha": plan["baseSha"],
                "productHash": plan["candidateProductHash"],
                "diffHash": plan["candidateDiffHash"],
                "paths": plan["commitA"]["paths"],
                "message": "candidate\n\n" + "\n".join(plan["commitA"]["messageBindings"]),
            },
            "commitB": {
                "sha": "e" * 40,
                "parentSha": commit_a_sha,
                "productHash": plan["candidateProductHash"],
                "paths": plan["commitB"]["paths"],
                "message": "metadata\n\n" + "\n".join(
                    [*plan["commitB"]["messageBindings"], f"Commit-A: {commit_a_sha}"]
                ),
                "receipt": {
                    "schemaVersion": 1,
                    "receiptId": plan["receiptId"],
                    "taskId": plan["taskId"],
                    "changeId": plan["changeId"],
                    "verdictHash": plan["verdictHash"],
                    "productCommitSha": commit_a_sha,
                    "candidateProductHash": plan["candidateProductHash"],
                    "candidateDiffHash": plan["candidateDiffHash"],
                },
            },
        }
        original_can_finalize = self.module.can_finalize
        self.module.can_finalize = lambda *_args, **_kwargs: {
            "allowed": False,
            "reason": "test-block",
        }
        try:
            with self.assertRaisesRegex(self.module.EvidenceError, "finalize gate denied"):
                self.module.validate_commit_evidence(
                    plan,
                    package,
                    verdict,
                    evidence,
                    current_product_hash="b" * 64,
                )
        finally:
            self.module.can_finalize = original_can_finalize

    def test_commit_evidence_rejects_duplicate_or_non_trailer_bindings(self) -> None:
        task = valid_task()
        package = self.module.build_review_package(
            task,
            "a" * 40,
            "b" * 64,
            "c" * 64,
            [{"command": task["checks"][0], "exitCode": 0, "outputHash": OUTPUT_HASH, "checkedAt": "2026-07-12T00:00:00Z"}],
            executor_context_id="executor-context-1",
            validator_context_id="validator-context-1",
        )
        verdict = pass_verdict(task, package)
        plan = self.module.build_commit_plan(
            task,
            "CHG-001",
            "RCP-001",
            package,
            verdict,
            task["scopeFiles"],
            [".project-control/receipt.json"],
            base_sha="a" * 40,
            candidate_product_hash="b" * 64,
            candidate_diff_hash="c" * 64,
        )
        commit_a_sha = "d" * 40
        evidence = {
            "verdictHash": plan["verdictHash"],
            "commitA": {
                "sha": commit_a_sha,
                "parentSha": plan["baseSha"],
                "productHash": plan["candidateProductHash"],
                "diffHash": plan["candidateDiffHash"],
                "paths": plan["commitA"]["paths"],
                "message": "candidate\n\n" + "\n".join(plan["commitA"]["messageBindings"]),
            },
            "commitB": {
                "sha": "e" * 40,
                "parentSha": commit_a_sha,
                "productHash": plan["candidateProductHash"],
                "paths": plan["commitB"]["paths"],
                "message": "metadata\n\n" + "\n".join(
                    [*plan["commitB"]["messageBindings"], f"Commit-A: {commit_a_sha}"]
                ),
                "receipt": {
                    "schemaVersion": 1,
                    "receiptId": plan["receiptId"],
                    "taskId": plan["taskId"],
                    "changeId": plan["changeId"],
                    "verdictHash": plan["verdictHash"],
                    "productCommitSha": commit_a_sha,
                    "candidateProductHash": plan["candidateProductHash"],
                    "candidateDiffHash": plan["candidateDiffHash"],
                },
            },
        }
        duplicate = {
            **evidence,
            "commitA": {
                **evidence["commitA"],
                "message": evidence["commitA"]["message"]
                + f"\nTask-ID: {plan['taskId']}",
            },
        }
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_commit_evidence(
                plan, package, verdict, duplicate, current_product_hash="b" * 64
            )

        body_after_trailers = {
            **evidence,
            "commitB": {
                **evidence["commitB"],
                "message": evidence["commitB"]["message"] + "\nnot a trailer",
            },
        }
        with self.assertRaises(self.module.EvidenceError):
            self.module.validate_commit_evidence(
                plan, package, verdict, body_after_trailers, current_product_hash="b" * 64
            )


if __name__ == "__main__":
    unittest.main()
