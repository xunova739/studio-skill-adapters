from __future__ import annotations

import copy
import json
from pathlib import Path
import unittest

from module_loader import load_module


class WaveSchedulerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "wave_scheduler_tests",
            "integrations/ralph-harness/scripts/wave_scheduler.py",
        )

    def policy(self, **overrides: object) -> dict:
        value = {
            "waveId": "wave-001",
            "executionRole": "code-executor",
            "stable": False,
            "implementationLanes": 2,
            "readOnlyLanes": 3,
            "databaseMigrationApplyConcurrency": 1,
            "integrationBranch": "studio/integration",
            "baseHeadHash": "a" * 64,
            "integrationHeadHash": "b" * 64,
        }
        value.update(overrides)
        return value

    def task(self, task_id: str, scope: str, **overrides: object) -> dict:
        value = {
            "id": task_id,
            "dependsOn": [],
            "scopeFiles": [scope],
            "checks": [f"focused-check-{task_id.lower()}"],
            "acceptanceCriteria": [f"acceptance-{task_id.lower()}"],
            "externalOnly": False,
            "environmentOnly": False,
            "executionRole": "code-executor",
            "definitionHash": (task_id[-1].lower() if task_id[-1].isalnum() else "d")
            * 64,
            "semanticConflictKeys": [],
            "databaseScopes": [],
            "databaseCapabilities": [],
            "sideEffects": [],
            "sharedResources": [],
            "resourceLocks": [],
        }
        value.update(overrides)
        return value

    def select(self, tasks: list[dict], statuses: dict[str, str], **policy: object) -> dict:
        return self.module.select_wave(tasks, statuses, self.policy(**policy))

    def verdict(self, lane: dict, wave: dict, **overrides: object) -> dict:
        focused_check_evidence = [
            {
                "id": f"check-{index}",
                "command": command,
                "exitCode": 0,
                "outputHash": f"{index + 1:x}" * 64,
            }
            for index, command in enumerate(lane["focusedChecks"])
        ]
        acceptance = [
            {
                "index": index,
                "status": "pass",
                "evidenceRefs": ["check-0"],
            }
            for index, _ in enumerate(lane["acceptanceCriteria"])
        ]
        values = {
            "verdict": "PASS",
            "baseHeadHash": "a" * 64,
            "integrationHeadHash": "b" * 64,
            "productHash": "c" * 64,
            "diffHash": "d" * 64,
            "validatorContextPlanHash": "e" * 64,
            "validatorDeliveryReceiptHash": "f" * 64,
            "validatorHashGateReceiptHash": "0" * 64,
            "focusedCheckEvidence": focused_check_evidence,
            "acceptance": acceptance,
            "reviewItems": [],
            "waveHash": wave["waveHash"],
        }
        values.update(overrides)
        return self.module.make_candidate_verdict(lane, **values)

    def test_lane_defaults_stability_gate_and_hard_caps(self) -> None:
        minimal = self.policy()
        minimal.pop("implementationLanes")
        minimal.pop("readOnlyLanes")
        normalized = self.module.validate_wave_policy(minimal)
        self.assertEqual(normalized["implementationLanes"], 2)
        self.assertEqual(normalized["readOnlyLanes"], 3)

        with self.assertRaises(self.module.WaveSchedulerError):
            self.module.validate_wave_policy(
                self.policy(implementationLanes=3, stable=False)
            )
        stable = self.module.validate_wave_policy(
            self.policy(implementationLanes=3, stable=True, readOnlyLanes=8)
        )
        self.assertEqual(stable["implementationLanes"], 3)
        self.assertEqual(stable["readOnlyLanes"], 8)

        for unsafe in (
            self.policy(implementationLanes=4, stable=True),
            self.policy(readOnlyLanes=9),
            self.policy(databaseMigrationApplyConcurrency=2),
        ):
            with self.subTest(unsafe=unsafe):
                with self.assertRaises(self.module.WaveSchedulerError):
                    self.module.validate_wave_policy(unsafe)

    def test_each_lane_has_one_task_isolated_surfaces_and_no_merge_authority(self) -> None:
        wave = self.select(
            [
                self.task("RA-001", "src/api/candidates.ts"),
                self.task("RA-002", "src/ui/candidates.tsx"),
            ],
            {"RA-001": "ready", "RA-002": "ready"},
        )
        self.assertFalse(wave["runnable"])
        self.assertEqual(wave["providerRunResume"], "blocked")
        self.assertEqual(wave["laneCount"], 2)
        branches = {lane["branch"] for lane in wave["lanes"]}
        worktrees = {lane["worktree"] for lane in wave["lanes"]}
        builders = {lane["builderContext"]["contextId"] for lane in wave["lanes"]}
        validators = {lane["validatorContext"]["contextId"] for lane in wave["lanes"]}
        self.assertEqual(len(branches), 2)
        self.assertEqual(len(worktrees), 2)
        self.assertEqual(len(builders), 2)
        self.assertEqual(len(validators), 2)
        self.assertTrue(builders.isdisjoint(validators))
        self.assertTrue(wave["rollingRefill"]["enabled"])
        self.assertFalse(wave["rollingRefill"]["waitForWholeWave"])
        self.assertFalse(
            wave["rollingRefill"]["readOnlyAuditQualifiesAsPreparedCandidate"]
        )
        self.assertEqual(
            wave["rollingRefill"]["staleWorktreePolicy"],
            "preserve-and-report",
        )
        self.assertFalse(wave["candidateTransport"]["remoteRequired"])
        self.assertFalse(wave["candidateTransport"]["preReviewCommitAllowed"])
        self.assertEqual(
            wave["candidateTransport"]["integrationApplyMode"],
            "no-official-commit",
        )
        self.assertTrue(
            wave["candidateTransport"]["freshIntegrationValidatorRequired"]
        )
        self.assertTrue(
            wave["retryEscalation"]["validatorReviewsAllAcceptanceCriteria"]
        )
        self.assertTrue(
            wave["retryEscalation"][
                "secondConsecutiveRetryRequiresRootCauseAudit"
            ]
        )
        for lane in wave["lanes"]:
            self.assertIsInstance(lane["taskId"], str)
            self.assertEqual(lane["tasksPerLane"], 1)
            self.assertEqual(lane["state"], "planned")
            self.assertEqual(lane["builderContext"]["productAccess"], "write")
            self.assertTrue(lane["validatorContext"]["fresh"])
            self.assertEqual(
                lane["validatorContext"]["productAccess"], "read-only"
            )
            self.assertNotEqual(
                lane["builderContext"]["contextId"],
                lane["validatorContext"]["contextId"],
            )
            self.assertTrue(lane["focusedChecks"])
            self.assertEqual(
                lane["checksHash"], self.module.canonical_hash(lane["focusedChecks"])
            )
            self.assertEqual(
                lane["acceptanceHash"],
                self.module.canonical_hash(lane["acceptanceCriteria"]),
            )
            self.assertEqual(
                lane["lifecycleStates"],
                [
                    "planned",
                    "builder_running",
                    "focused_checks",
                    "validator_running",
                    "retry",
                    "candidate_pass",
                    "queued",
                    "invalidated",
                ],
            )
            self.assertEqual(lane["terminalCandidateStates"], ["retry", "candidate_pass"])
            self.assertFalse(lane["candidatePassHasMergeAuthority"])

    def test_stable_wave_can_select_three_but_conflicts_are_never_relaxed_to_fill(self) -> None:
        tasks = [
            self.task("RA-001", "src/a.ts"),
            self.task("RA-002", "src/b.ts"),
            self.task(
                "RA-003",
                "src/c.ts",
                semanticConflictKeys=["shared-type:Candidate"],
            ),
            self.task(
                "RA-004",
                "src/d.ts",
                semanticConflictKeys=["shared-type:Candidate"],
            ),
        ]
        wave = self.select(
            tasks,
            {task["id"]: "ready" for task in tasks},
            implementationLanes=3,
            stable=True,
        )
        self.assertEqual([lane["taskId"] for lane in wave["lanes"]], ["RA-001", "RA-002", "RA-003"])
        rejected = {item["taskId"]: item["reason"] for item in wave["rejectedTasks"]}
        self.assertEqual(rejected["RA-004"], "semantic-conflict")

    def test_scope_overlap_is_serialized_by_path_segment(self) -> None:
        wave = self.select(
            [
                self.task("RA-001", "src/pages"),
                self.task("RA-002", "src/pages/candidates/detail.tsx"),
            ],
            {"RA-001": "ready", "RA-002": "ready"},
        )
        self.assertEqual([lane["taskId"] for lane in wave["lanes"]], ["RA-001"])
        self.assertEqual(wave["rejectedTasks"][0]["reason"], "scope-overlap")

    def test_case_colliding_task_ids_still_get_unique_branch_and_worktree_plans(self) -> None:
        tasks = [self.task("RA-A", "src/a"), self.task("ra-a", "src/b")]
        wave = self.select(tasks, {"RA-A": "ready", "ra-a": "ready"})
        self.assertEqual(wave["laneCount"], 2)
        self.assertEqual(len({lane["branch"].lower() for lane in wave["lanes"]}), 2)
        self.assertEqual(len({lane["worktree"].lower() for lane in wave["lanes"]}), 2)

    def test_database_scope_implicitly_derives_db_object_conflict(self) -> None:
        tasks = [
            self.task(
                "RA-001",
                "migrations/001.sql",
                databaseScopes=["public.candidates"],
                databaseCapabilities=["fields"],
            ),
            self.task(
                "RA-002",
                "migrations/002.sql",
                databaseScopes=["public.candidates"],
                databaseCapabilities=["indexes"],
            ),
        ]
        wave = self.select(tasks, {"RA-001": "ready", "RA-002": "ready"})
        self.assertEqual(wave["laneCount"], 1)
        self.assertIn("db-object:public.candidates", wave["lanes"][0]["semanticConflictKeys"])
        self.assertEqual(wave["rejectedTasks"][0]["reason"], "semantic-conflict")

    def test_dependency_must_be_passed_or_schema_verified(self) -> None:
        dependent = self.task("RA-002", "src/b.ts", dependsOn=["RA-001"])
        for unmet in ("ready", "candidate_pass", "pending"):
            with self.subTest(unmet=unmet):
                wave = self.select(
                    [dependent], {"RA-001": unmet, "RA-002": "ready"}
                )
                self.assertEqual(wave["laneCount"], 0)
                self.assertEqual(wave["rejectedTasks"][0]["reason"], "dependency-not-passed")
        for passed in ("passed", "schema_verified"):
            with self.subTest(passed=passed):
                wave = self.select(
                    [dependent], {"RA-001": passed, "RA-002": "ready"}
                )
                self.assertEqual(wave["laneCount"], 1)

    def test_external_environment_only_and_role_mismatch_are_not_selected(self) -> None:
        tasks = [
            self.task("RA-001", "src/a", externalOnly=True),
            self.task("RA-002", "src/b", environmentOnly=True),
            self.task(
                "RA-003",
                "db/manifests/003.json",
                executionRole="database-schema-executor",
            ),
        ]
        wave = self.select(tasks, {task["id"]: "ready" for task in tasks})
        self.assertEqual(wave["laneCount"], 0)
        self.assertEqual(
            {item["reason"] for item in wave["rejectedTasks"]},
            {
                "external-task",
                "external-environment-only-task",
                "execution-role-mismatch",
            },
        )

    def test_stop_states_abort_current_wave(self) -> None:
        tasks = [self.task("RA-001", "src/a"), self.task("RA-002", "src/b")]
        for status in ("retry", "deferred", "blocked", "paused"):
            with self.subTest(status=status):
                wave = self.select(
                    tasks, {"RA-001": status, "RA-002": "ready"}
                )
                self.assertTrue(wave["stop"])
                self.assertEqual(wave["stopReason"], status)
                self.assertEqual(wave["lanes"], [])

    def test_fixed_database_objects_do_not_erase_outbox_or_permission_conflicts(self) -> None:
        tasks = [
            self.task(
                "RA-001",
                "src/a.ts",
                databaseScopes=["public.candidates"],
                semanticConflictKeys=["outbox-event:candidate-updated"],
            ),
            self.task(
                "RA-002",
                "src/b.ts",
                databaseScopes=["public.jobs"],
                semanticConflictKeys=["outbox-event:candidate-updated"],
            ),
        ]
        wave = self.select(tasks, {"RA-001": "ready", "RA-002": "ready"})
        self.assertEqual(wave["laneCount"], 1)
        self.assertEqual(wave["rejectedTasks"][0]["reason"], "semantic-conflict")

    def test_semantic_categories_are_strict_and_can_be_derived(self) -> None:
        task = self.task(
            "RA-001",
            "src/a.ts",
            databaseScopes=["public.candidates"],
            databaseCapabilities=["rpc", "rls", "triggers"],
            sideEffects=["outbox-event:candidate-created", "cache-refresh"],
            sharedResources=["shared-type:Candidate", "database-provider"],
        )
        keys = self.module.derive_semantic_conflict_keys(task)
        self.assertIn("rpc-action:public.candidates", keys)
        self.assertIn("permission-role:public.candidates", keys)
        self.assertIn("state-transition:public.candidates", keys)
        self.assertIn("outbox-event:candidate-created", keys)
        self.assertIn("task-side-effect:cache-refresh", keys)
        self.assertIn("shared-type:Candidate", keys)
        self.assertIn("provider:database-provider", keys)
        workflow_keys = self.module.derive_semantic_conflict_keys(
            self.task(
                "RA-101",
                "src/offer.ts",
                semanticConflictKeys=["workflow-task:offer"],
            )
        )
        self.assertIn("workflow-task:offer", workflow_keys)
        with self.assertRaises(self.module.WaveSchedulerError):
            self.module.derive_semantic_conflict_keys(
                self.task(
                    "RA-002",
                    "src/b.ts",
                    semanticConflictKeys=["unknown-category:anything"],
                )
            )

    def test_schema_executor_requires_structured_manifest_json_only(self) -> None:
        for task_id, unsafe_scope in (
            ("DB-001", "src/product.ts"),
            ("DB-002", "migrations/002.sql"),
            ("DB-003", "db/manifests/003.sql"),
        ):
            with self.subTest(unsafe_scope=unsafe_scope):
                task = self.task(
                    task_id,
                    unsafe_scope,
                    executionRole="database-schema-executor",
                    databaseScopes=["public.candidates"],
                    databaseCapabilities=["tables"],
                )
                with self.assertRaises(self.module.WaveSchedulerError):
                    self.select(
                        [task],
                        {task_id: "ready"},
                        executionRole="database-schema-executor",
                    )

        valid = self.task(
            "DB-004",
            "database/manifests/004.json",
            executionRole="database-schema-executor",
            databaseScopes=["public.candidates"],
            databaseCapabilities=["tables"],
        )
        wave = self.select(
            [valid],
            {"DB-004": "ready"},
            executionRole="database-schema-executor",
        )
        self.assertEqual(wave["laneCount"], 1)

    def test_resource_locks_and_database_apply_concurrency_serialize_tasks(self) -> None:
        locked = [
            self.task("RA-001", "src/a", resourceLocks=["provider:shared"]),
            self.task("RA-002", "src/b", resourceLocks=["provider:shared"]),
        ]
        wave = self.select(locked, {"RA-001": "ready", "RA-002": "ready"})
        self.assertEqual(wave["laneCount"], 1)
        self.assertEqual(wave["rejectedTasks"][0]["reason"], "resource-lock-conflict")

        apply_tasks = [
            self.task("RA-003", "migrations/003.sql", sideEffects=["database-migration-apply"]),
            self.task("RA-004", "migrations/004.sql", sideEffects=["database-migration-apply"]),
        ]
        apply_wave = self.select(
            apply_tasks, {"RA-003": "ready", "RA-004": "ready"}
        )
        self.assertEqual(apply_wave["laneCount"], 1)
        self.assertEqual(
            apply_wave["rejectedTasks"][0]["reason"], "database-apply-concurrency"
        )

    def test_merge_queue_accepts_only_hash_bound_pass_verdicts(self) -> None:
        wave = self.select(
            [self.task("RA-001", "src/a"), self.task("RA-002", "src/b")],
            {"RA-001": "ready", "RA-002": "ready"},
        )
        verdicts = [self.verdict(lane, wave) for lane in wave["lanes"]]
        queue = self.module.create_merge_queue(wave, verdicts)
        self.assertEqual(queue["integrationBranch"], "studio/integration")
        self.assertEqual([entry["state"] for entry in queue["entries"]], ["queued", "queued"])
        self.assertFalse(queue["entries"][0]["candidatePassHasMergeAuthority"])
        for entry, lane in zip(queue["entries"], wave["lanes"]):
            self.assertEqual(entry["definitionHash"], lane["definitionHash"])
            self.assertEqual(entry["scopeHash"], lane["scopeHash"])
            self.assertEqual(entry["checksHash"], lane["checksHash"])
            self.assertEqual(entry["acceptanceHash"], lane["acceptanceHash"])
            self.assertEqual(entry["lanePlanHash"], lane["planHash"])
            self.assertEqual(entry["waveHash"], wave["waveHash"])

        fail = copy.deepcopy(verdicts[0])
        fail["verdict"] = "FAIL"
        fail["verdictHash"] = self.module.compute_verdict_hash(fail)
        with self.assertRaises(self.module.WaveSchedulerError):
            self.module.create_merge_queue(wave, [fail, verdicts[1]])

        wrong_branch = copy.deepcopy(verdicts[0])
        wrong_branch["branch"] = "studio/other"
        wrong_branch["verdictHash"] = self.module.compute_verdict_hash(wrong_branch)
        with self.assertRaises(self.module.WaveSchedulerError):
            self.module.create_merge_queue(wave, [wrong_branch, verdicts[1]])

        tampered_wave = copy.deepcopy(wave)
        tampered_wave["integrationBranch"] = "studio/tampered"
        with self.assertRaises(self.module.WaveSchedulerError):
            self.module.create_merge_queue(tampered_wave, verdicts)

    def test_candidate_pass_requires_fresh_validator_checks_and_acceptance(self) -> None:
        wave = self.select(
            [self.task("RA-001", "src/a")], {"RA-001": "ready"}
        )
        lane = wave["lanes"][0]
        valid = self.verdict(lane, wave)

        minimal_builder_claim = {
            "taskId": lane["taskId"],
            "branch": lane["branch"],
            "verdict": "PASS",
        }
        with self.assertRaises(self.module.WaveSchedulerError):
            self.module.create_merge_queue(wave, [minimal_builder_claim])

        mutations = []
        nonzero = copy.deepcopy(valid)
        nonzero["focusedCheckEvidence"][0]["exitCode"] = 1
        mutations.append(nonzero)
        missing_output = copy.deepcopy(valid)
        missing_output["focusedCheckEvidence"][0].pop("outputHash")
        mutations.append(missing_output)
        missing_acceptance = copy.deepcopy(valid)
        missing_acceptance["acceptance"] = []
        mutations.append(missing_acceptance)
        writable_validator = copy.deepcopy(valid)
        writable_validator["productSourceReadOnly"] = False
        mutations.append(writable_validator)
        same_context = copy.deepcopy(valid)
        same_context["validatorContextId"] = same_context["executorContextId"]
        mutations.append(same_context)
        inherited_context = copy.deepcopy(valid)
        inherited_context["validatorFresh"] = False
        mutations.append(inherited_context)
        committed = copy.deepcopy(valid)
        committed["committed"] = True
        mutations.append(committed)
        unresolved_review = copy.deepcopy(valid)
        unresolved_review["reviewItems"] = [{"problem": "not resolved"}]
        mutations.append(unresolved_review)
        missing_delivery_receipt = copy.deepcopy(valid)
        missing_delivery_receipt.pop("validatorDeliveryReceiptHash")
        mutations.append(missing_delivery_receipt)

        for mutation in mutations:
            if all(
                set(item) == {"id", "command", "exitCode", "outputHash"}
                for item in mutation.get("focusedCheckEvidence", [])
            ):
                mutation["focusedCheckHash"] = self.module.canonical_hash(
                    mutation["focusedCheckEvidence"]
                )
            mutation["verdictHash"] = self.module.compute_verdict_hash(mutation)
            with self.subTest(mutation=mutation):
                with self.assertRaises(self.module.WaveSchedulerError):
                    self.module.create_merge_queue(wave, [mutation])

    def test_queue_revalidates_full_candidate_evidence_snapshot(self) -> None:
        wave = self.select(
            [self.task("RA-001", "src/a")], {"RA-001": "ready"}
        )
        verdict = self.verdict(wave["lanes"][0], wave)
        queue = self.module.create_merge_queue(wave, [verdict])

        for field, value in (
            ("isolatedContext", False),
            ("productSourceReadOnly", False),
            ("committed", True),
            ("reviewItems", [{"problem": "forged"}]),
        ):
            drifted = copy.deepcopy(queue)
            candidate = drifted["entries"][0]["candidateVerdict"]
            candidate[field] = value
            candidate["verdictHash"] = self.module.compute_verdict_hash(candidate)
            drifted["entries"][0]["verdictHash"] = candidate["verdictHash"]
            drifted["queueHash"] = self.module.compute_queue_hash(drifted)
            with self.subTest(field=field):
                with self.assertRaises(self.module.WaveSchedulerError):
                    self.module.validate_merge_queue(drifted)

        drifted = copy.deepcopy(queue)
        drifted["entries"][0]["candidateHashes"][
            "validatorContextPlanHash"
        ] = "9" * 64
        drifted["queueHash"] = self.module.compute_queue_hash(drifted)
        with self.assertRaisesRegex(
            self.module.WaveSchedulerError, "candidate verdict bindings have drifted"
        ):
            self.module.validate_merge_queue(drifted)

    def test_verdict_and_queue_reject_every_frozen_binding_drift(self) -> None:
        wave = self.select(
            [self.task("RA-001", "src/a")], {"RA-001": "ready"}
        )
        lane = wave["lanes"][0]
        verdict = self.verdict(lane, wave)
        binding_fields = (
            "definitionHash",
            "scopeHash",
            "checksHash",
            "acceptanceHash",
            "lanePlanHash",
            "waveHash",
        )
        for field in binding_fields:
            with self.subTest(verdict_field=field):
                drifted = copy.deepcopy(verdict)
                drifted[field] = "9" * 64
                drifted["verdictHash"] = self.module.compute_verdict_hash(drifted)
                with self.assertRaises(self.module.WaveSchedulerError):
                    self.module.create_merge_queue(wave, [drifted])

        queue = self.module.create_merge_queue(wave, [verdict])
        for field in binding_fields:
            with self.subTest(queue_field=field):
                drifted_queue = copy.deepcopy(queue)
                drifted_queue["entries"][0][field] = "8" * 64
                drifted_queue["queueHash"] = self.module.compute_queue_hash(
                    drifted_queue
                )
                with self.assertRaises(self.module.WaveSchedulerError):
                    self.module.validate_merge_queue(drifted_queue)

    def test_merge_recomputes_hashes_and_invalidates_other_old_verdicts(self) -> None:
        wave = self.select(
            [self.task("RA-001", "src/a"), self.task("RA-002", "src/b")],
            {"RA-001": "ready", "RA-002": "ready"},
        )
        queue = self.module.create_merge_queue(
            wave, [self.verdict(lane, wave) for lane in wave["lanes"]]
        )
        merged = self.module.record_merge(
            queue,
            {
                "taskId": "RA-001",
                "branch": wave["lanes"][0]["branch"],
                "preIntegrationHeadHash": "b" * 64,
                "postIntegrationHeadHash": "f" * 64,
                "mergeCommitHash": "1" * 64,
                "productHash": "2" * 64,
                "diffHash": "3" * 64,
                "semanticHash": "4" * 64,
                "affectedScopeHash": "5" * 64,
            },
        )
        self.assertEqual(merged["entries"][0]["state"], "focused-revalidation-required")
        self.assertEqual(merged["entries"][1]["state"], "invalidated")
        self.assertTrue(merged["entries"][1]["retryRequired"])
        self.assertEqual(
            merged["entries"][1]["invalidationReason"], "integration-head-changed"
        )
        self.assertEqual(merged["integrationHeadHash"], "f" * 64)
        self.assertEqual(merged["entries"][0]["postMergeHashes"]["productHash"], "2" * 64)
        self.assertEqual(
            merged["revalidationRequired"]["focusedChecks"],
            wave["lanes"][0]["focusedChecks"],
        )

    def test_nonzero_integration_check_stops_queue_and_retries(self) -> None:
        wave = self.select(
            [self.task("RA-001", "src/a"), self.task("RA-002", "src/b")],
            {"RA-001": "ready", "RA-002": "ready"},
        )
        queue = self.module.create_merge_queue(
            wave, [self.verdict(lane, wave) for lane in wave["lanes"]]
        )
        queue = self.module.record_merge(
            queue,
            {
                "taskId": "RA-001",
                "branch": wave["lanes"][0]["branch"],
                "preIntegrationHeadHash": "b" * 64,
                "postIntegrationHeadHash": "f" * 64,
                "mergeCommitHash": "1" * 64,
                "productHash": "2" * 64,
                "diffHash": "3" * 64,
                "semanticHash": "4" * 64,
                "affectedScopeHash": "5" * 64,
            },
        )
        failed = self.module.record_focused_revalidation(
            queue,
            {
                "taskId": "RA-001",
                "integrationHeadHash": "f" * 64,
                "affectedScopeHash": "5" * 64,
                "focusedCheckHash": "6" * 64,
                "checkExitCode": 1,
            },
        )
        self.assertTrue(failed["stop"])
        self.assertEqual(failed["status"], "retry")
        self.assertEqual(failed["entries"][0]["state"], "retry")
        self.assertEqual(failed["stopReason"], "integration-check-failed")

    def test_external_head_or_base_change_invalidates_queued_verdicts(self) -> None:
        wave = self.select(
            [self.task("RA-001", "src/a")], {"RA-001": "ready"}
        )
        queue = self.module.create_merge_queue(
            wave, [self.verdict(wave["lanes"][0], wave)]
        )
        invalidated = self.module.invalidate_queue_on_head_change(
            queue, new_base_head_hash="7" * 64, new_integration_head_hash="8" * 64
        )
        self.assertEqual(invalidated["entries"][0]["state"], "invalidated")
        self.assertTrue(invalidated["entries"][0]["retryRequired"])
        self.assertEqual(invalidated["status"], "retry")

    def test_contract_and_schemas_are_planning_only(self) -> None:
        root = Path("integrations/ralph-harness")
        contract = json.loads((root / "wave-scheduler-contract.json").read_text(encoding="utf-8"))
        provider = json.loads((root / "provider-contract.json").read_text(encoding="utf-8"))
        wave_schema = json.loads(
            (root / "schemas/wave-plan.schema.json").read_text(encoding="utf-8")
        )
        queue_schema = json.loads(
            (root / "schemas/merge-queue.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual(contract["providerRunResume"], "blocked")
        self.assertEqual(contract["sideEffects"], "none")
        self.assertFalse(contract["runnable"])
        self.assertIn("workflow-task", contract["semanticConflictTypes"])
        self.assertEqual(contract["databaseMigrationApplyConcurrency"], 1)
        self.assertTrue(contract["rollingRefill"]["enabled"])
        self.assertFalse(contract["rollingRefill"]["waitForWholeWave"])
        self.assertFalse(
            contract["rollingRefill"]["readOnlyAuditQualifiesAsPreparedCandidate"]
        )
        self.assertEqual(
            contract["rollingRefill"]["preparedCandidateRequires"],
            [
                "task-revision",
                "base-head",
                "branch-worktree",
                "exact-changed-paths",
                "scope-semantic-resource-hashes",
                "acceptance-matrix",
                "focused-check-evidence",
                "builder-validator-contexts",
                "review-package",
            ],
        )
        self.assertFalse(contract["candidateTransport"]["remoteRequired"])
        self.assertTrue(
            provider["taskContext"]["semanticMismatchBlocksPass"]
        )
        self.assertEqual(
            provider["taskContext"]["semanticCompatibilityClosureGate"],
            "assert_semantic_compatibility_closed",
        )
        self.assertTrue(
            contract["candidateTransport"][
                "postPassTransportCommitRequiresExplicitGitAuthority"
            ]
        )
        self.assertFalse(
            contract["retryEscalation"][
                "literalReviewItemOnlyPatchEligibleForImmediateResubmission"
            ]
        )
        self.assertTrue(
            contract["retryEscalation"][
                "secondConsecutiveRetryRequiresBusinessEntryTrace"
            ]
        )
        self.assertTrue(
            contract["retryEscalation"][
                "secondConsecutiveRetryRequiresRoleStateMatrix"
            ]
        )
        self.assertFalse(
            contract["retryEscalation"]["rejectedClosureConsumesValidatorAttempt"]
        )
        self.assertEqual(
            contract["laneLifecycle"]["candidatePassEvidence"],
            {
                "isolatedContext": True,
                "productSourceReadOnly": True,
                "committed": False,
                "separateBuilderValidatorContexts": True,
                "validatorInvocationHashRequired": True,
                "validatorContextPlanHashRequired": True,
                "validatorDeliveryReceiptHashRequired": True,
                "validatorHashGateReceiptHashRequired": True,
                "focusedChecksRequireZeroExitAndOutputHash": True,
                "acceptanceRequiresEveryCriterionAndSuccessfulCheckRef": True,
                "reviewItemsMustBeEmpty": True,
            },
        )
        self.assertEqual(
            contract["mergeQueue"]["verdictBindings"],
            [
                "taskId",
                "branch",
                "executorContextId",
                "validatorContextId",
                "validatorFresh",
                "isolatedContext",
                "productSourceReadOnly",
                "committed",
                "validatorInvocationHash",
                "validatorContextPlanHash",
                "validatorDeliveryReceiptHash",
                "validatorHashGateReceiptHash",
                "definitionHash",
                "scopeHash",
                "checksHash",
                "acceptanceHash",
                "semanticHash",
                "lanePlanHash",
                "waveHash",
                "baseHeadHash",
                "integrationHeadHash",
                "productHash",
                "diffHash",
                "focusedCheckHash",
                "focusedCheckEvidence",
                "acceptance",
                "reviewItems",
            ],
        )
        self.assertEqual(
            contract["schemaExecutorAllowedScopePrefixes"],
            [
                ".studio/database-manifests/",
                "database/manifests/",
                "db/manifests/",
            ],
        )
        self.assertEqual(wave_schema["properties"]["runnable"]["const"], False)
        self.assertEqual(
            wave_schema["properties"]["rollingRefill"]["const"],
            contract["rollingRefill"],
        )
        self.assertEqual(
            wave_schema["properties"]["candidateTransport"]["const"],
            contract["candidateTransport"],
        )
        self.assertEqual(
            wave_schema["properties"]["retryEscalation"]["const"],
            contract["retryEscalation"],
        )
        self.assertEqual(queue_schema["properties"]["planningOnly"]["const"], True)
        self.assertEqual(
            provider["waveScheduler"],
            {
                "contract": "wave-scheduler-contract.json",
                "script": "scripts/wave_scheduler.py",
                "wavePlanSchema": "schemas/wave-plan.schema.json",
                "mergeQueueSchema": "schemas/merge-queue.schema.json",
                "planningOnly": True,
                "runnable": False,
            },
        )


if __name__ == "__main__":
    unittest.main()
