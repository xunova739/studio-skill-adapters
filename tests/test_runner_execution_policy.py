from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import unittest

from module_loader import load_module


CAPABILITIES = (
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


def execution_policy(max_stories: int = 3) -> dict:
    return {
        "maxStoriesPerBatch": max_stories,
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


def mission(role: str = "code-executor", max_stories: int = 3) -> dict:
    database = role == "database-schema-executor"
    return {
        "schemaVersion": 1,
        "explicitAuthorization": True,
        "mode": "full",
        "provider": "provider-1",
        "artifactMapHash": "1" * 64,
        "contractHash": "2" * 64,
        "engineHash": "3" * 64,
        "expectedGitHead": "a" * 40,
        "executionRole": role,
        "databaseMode": "migration-provider" if database else "none",
        "databaseCapabilities": {
            name: (
                "approval-required"
                if database and name in {"tables", "fields"}
                else "denied"
            )
            for name in CAPABILITIES
        },
        "databaseScopes": ["public.app_"] if database else [],
        "requiresApproval": database,
        "executionPolicy": execution_policy(max_stories),
        "limits": {
            "maxRounds": 10,
            "maxSeconds": 1800,
            "maxCostUsd": 5.0,
            "allowedPaths": ["db/"] if database else ["src/", "tests/"],
            "network": "deny",
            "externalWrites": "deny",
        },
    }


def task(
    module,
    task_id: str = "STORY-001",
    *,
    role: str = "code-executor",
    scope_files: list[str] | None = None,
    depends_on: list[str] | None = None,
    environment_requirements: list[str] | None = None,
    minimum_check_level: str | None = None,
    semantic_conflict_keys: list[str] | None = None,
) -> dict:
    database = role == "database-schema-executor"
    value = {
        "id": task_id,
        "dependsOn": depends_on or [],
        "scopeFiles": scope_files or (["db/manifests/story.json"] if database else ["src/story.py"]),
        "acceptanceCriteria": ["the story contract is satisfied"],
        "checks": ["python3 -m unittest tests.test_story"],
        "externalOnly": False,
        "executionRole": role,
        "databaseMode": "migration-provider" if database else "none",
        "databaseCapabilities": ["tables", "fields"] if database else [],
        "databaseScopes": ["public.app_"] if database else [],
        "requiresApproval": database,
    }
    if environment_requirements is not None:
        value["environmentRequirements"] = environment_requirements
    if minimum_check_level is not None:
        value["minimumCheckLevel"] = minimum_check_level
    if semantic_conflict_keys is not None:
        value["semanticConflictKeys"] = semantic_conflict_keys
    value["definitionHash"] = module.compute_definition_hash(value)
    return value


def contract_index() -> list[dict]:
    result = []
    for offset, artifact_id in enumerate(
        ("prd", "architecture", "permissions", "data", "tests"), start=1
    ):
        result.append(
            {
                "artifactId": artifact_id,
                "artifactHash": format(offset, "x") * 64,
                "sections": [
                    {
                        "sectionId": "story-contract",
                        "sectionHash": format(offset + 5, "x") * 64,
                    }
                ],
            }
        )
    return result


def story_refs(task_id: str = "STORY-001") -> dict:
    return {
        task_id: [
            {"artifactId": artifact_id, "sectionId": "story-contract"}
            for artifact_id in ("prd", "architecture", "permissions", "data", "tests")
        ]
    }


class RunnerExecutionPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runner = load_module(
            "runner_execution_policy",
            "packages/studio-runner/scripts/runner_contract.py",
        )

    def test_shipped_assets_match_runtime_contracts(self) -> None:
        root = Path(__file__).resolve().parents[1] / "packages" / "studio-runner" / "assets"
        code_mission = json.loads((root / "mission.template.json").read_text(encoding="utf-8"))
        database_mission = json.loads(
            (root / "database-migration-mission.template.json").read_text(encoding="utf-8")
        )
        database_task = json.loads(
            (root / "database-schema-task.template.json").read_text(encoding="utf-8")
        )
        bundle = json.loads(
            (root / "run-contract-bundle.template.json").read_text(encoding="utf-8")
        )
        self.assertEqual(self.runner.validate_mission(code_mission)["executionRole"], "code-executor")
        self.assertEqual(
            self.runner.validate_mission(database_mission)["executionRole"],
            "database-schema-executor",
        )
        self.assertEqual(
            self.runner.next_ready_task(
                [database_task],
                {database_task["id"]: {"status": "pending"}},
                database_mission,
            )["id"],
            database_task["id"],
        )
        self.assertEqual(len(self.runner.story_contract_refs_hash(bundle, "STORY-001")), 64)

    def test_execution_policy_is_strict_and_fails_closed(self) -> None:
        self.assertEqual(
            self.runner.validate_mission(mission())["executionPolicy"]["maxStoriesPerBatch"],
            3,
        )

        invalid_policies = []
        for invalid_max in (0, 6):
            candidate = execution_policy(invalid_max)
            invalid_policies.append(candidate)
        missing_stop = execution_policy()
        missing_stop["stopOn"].remove("paused")
        invalid_policies.append(missing_stop)
        wrong_cache = execution_policy()
        wrong_cache["contractCache"]["keyBy"] = ["contractHash"]
        invalid_policies.append(wrong_cache)
        too_many_readers = execution_policy()
        too_many_readers["parallelism"]["maxReadOnlyLanes"] = 9
        invalid_policies.append(too_many_readers)
        too_many_implementers = execution_policy()
        too_many_implementers["parallelism"]["maxImplementationLanes"] = 4
        invalid_policies.append(too_many_implementers)
        overlapping_writes = execution_policy()
        overlapping_writes["parallelism"]["overlappingWrites"] = "allow"
        invalid_policies.append(overlapping_writes)
        weak_reuse = execution_policy()
        weak_reuse["evidenceReuse"]["requireAncestorCommit"] = False
        invalid_policies.append(weak_reuse)
        global_environment_stop = execution_policy()
        global_environment_stop["environmentPolicy"]["missingDisposableDatabase"] = "blockRun"
        invalid_policies.append(global_environment_stop)

        for policy in invalid_policies:
            candidate_mission = mission()
            candidate_mission["executionPolicy"] = policy
            with self.subTest(policy=policy):
                with self.assertRaises(self.runner.MissionError):
                    self.runner.validate_mission(candidate_mission)

        eight_readers = mission()
        eight_readers["executionPolicy"]["parallelism"]["maxReadOnlyLanes"] = 8
        self.assertEqual(
            self.runner.validate_mission(eight_readers)["executionPolicy"]["parallelism"]["maxReadOnlyLanes"],
            8,
        )

    def test_semantic_conflict_keys_are_bounded_and_definition_bound(self) -> None:
        without_keys = task(self.runner)
        with_keys = task(
            self.runner,
            semantic_conflict_keys=["domain:recruiting", "schema:public.app_candidates"],
        )
        self.assertNotEqual(without_keys["definitionHash"], with_keys["definitionHash"])
        selected = self.runner.next_ready_task(
            [with_keys], {with_keys["id"]: {"status": "pending"}}, mission()
        )
        self.assertEqual(selected["semanticConflictKeys"], with_keys["semanticConflictKeys"])

        invalid = task(self.runner)
        invalid["semanticConflictKeys"] = [f"key-{index}" for index in range(17)]
        invalid["definitionHash"] = self.runner.compute_definition_hash(invalid)
        with self.assertRaises(self.runner.MissionError):
            self.runner.next_ready_task(
                [invalid], {invalid["id"]: {"status": "pending"}}, mission()
            )

    def test_schema_executor_scope_is_manifest_json_only(self) -> None:
        current_mission = mission("database-schema-executor")
        allowed = task(
            self.runner,
            "DB-MANIFEST",
            role="database-schema-executor",
            scope_files=["db/manifests/DB-MANIFEST.json"],
        )
        self.assertEqual(
            self.runner.next_ready_task(
                [allowed], {allowed["id"]: {"status": "pending"}}, current_mission
            )["id"],
            "DB-MANIFEST",
        )

        for unsafe_scope in (
            "src/database.ts",
            "db/manifests/raw.sql",
            "database/migrations/001.json",
            ".studio/database-manifests/../escape.json",
        ):
            unsafe = task(
                self.runner,
                "DB-UNSAFE",
                role="database-schema-executor",
                scope_files=[unsafe_scope],
            )
            with self.subTest(scope=unsafe_scope):
                with self.assertRaises(self.runner.MissionError):
                    self.runner.next_ready_task(
                        [unsafe],
                        {unsafe["id"]: {"status": "pending"}},
                        current_mission,
                    )

    def test_run_contract_bundle_initializes_once_hits_cache_and_invalidates_drift(self) -> None:
        contracts = contract_index()
        current_mission = mission()
        current_mission["artifactMapHash"] = "a" * 64
        current_mission["contractHash"] = self.runner.compute_contract_index_hash(contracts)

        initialized = self.runner.initialize_run_contract_bundle(
            "run-001",
            current_mission,
            contracts,
            story_refs(),
        )
        self.assertEqual(initialized["cacheStatus"], "initialized")
        bundle = initialized["bundle"]
        self.assertEqual(bundle["artifactMapHash"], "a" * 64)
        self.assertNotIn("content", repr(bundle).lower())

        hit = self.runner.initialize_run_contract_bundle(
            "run-001",
            current_mission,
            contracts,
            story_refs(),
            existing_bundle=bundle,
        )
        self.assertEqual(hit["cacheStatus"], "hit")
        self.assertEqual(hit["bundle"]["bundleHash"], bundle["bundleHash"])

        drifted = deepcopy(current_mission)
        drifted["artifactMapHash"] = "b" * 64
        status = self.runner.contract_bundle_cache_status(bundle, "run-001", drifted)
        self.assertEqual(status["status"], "invalidated")
        with self.assertRaises(self.runner.MissionError):
            self.runner.initialize_run_contract_bundle(
                "run-001",
                drifted,
                contracts,
                story_refs(),
                existing_bundle=bundle,
            )

    def test_contract_bundle_rejects_body_copy_and_unknown_section_refs(self) -> None:
        contracts = contract_index()
        current_mission = mission()
        current_mission["artifactMapHash"] = "a" * 64
        contracts_with_body = deepcopy(contracts)
        contracts_with_body[0]["content"] = "copied PRD body"
        current_mission["contractHash"] = "c" * 64
        with self.assertRaises(self.runner.MissionError):
            self.runner.initialize_run_contract_bundle(
                "run-001",
                current_mission,
                contracts_with_body,
                story_refs(),
            )

        current_mission["contractHash"] = self.runner.compute_contract_index_hash(contracts)
        invalid_refs = story_refs()
        invalid_refs["STORY-001"][0]["sectionId"] = "missing-section"
        with self.assertRaises(self.runner.MissionError):
            self.runner.initialize_run_contract_bundle(
                "run-001",
                current_mission,
                contracts,
                invalid_refs,
            )

    def test_check_plan_layers_and_never_downgrades_below_task_floor(self) -> None:
        current_task = task(self.runner)
        current_mission = mission(max_stories=3)
        story_plan = self.runner.build_check_plan(
            current_task,
            current_mission,
            stable_story_count=1,
            phase_complete=False,
            changed_files=["src/story.py"],
            high_risk_shared_paths=[],
        )
        self.assertEqual(story_plan["effectiveLevel"], "story")
        self.assertEqual([layer["name"] for layer in story_plan["layers"]], ["story"])
        self.assertEqual(story_plan["layers"][0]["checks"], current_task["checks"])

        batch_plan = self.runner.build_check_plan(
            current_task,
            current_mission,
            stable_story_count=3,
            phase_complete=False,
            changed_files=["src/story.py"],
            high_risk_shared_paths=[],
        )
        self.assertEqual(batch_plan["effectiveLevel"], "batch")
        self.assertEqual([layer["name"] for layer in batch_plan["layers"]], ["story", "batch"])

        phase_plan = self.runner.build_check_plan(
            current_task,
            current_mission,
            stable_story_count=1,
            phase_complete=True,
            changed_files=["src/story.py"],
            high_risk_shared_paths=[],
        )
        self.assertEqual(phase_plan["effectiveLevel"], "phase")
        self.assertEqual(
            [layer["name"] for layer in phase_plan["layers"]],
            ["story", "batch", "phase"],
        )

        high_risk = self.runner.build_check_plan(
            current_task,
            current_mission,
            stable_story_count=1,
            phase_complete=False,
            changed_files=["src/story.py"],
            high_risk_shared_paths=["src/"],
        )
        self.assertEqual(high_risk["effectiveLevel"], "batch")
        self.assertIn("high-risk-shared-path", high_risk["reasons"])

        phase_floor_task = task(self.runner, minimum_check_level="phase")
        floor_plan = self.runner.build_check_plan(
            phase_floor_task,
            current_mission,
            stable_story_count=0,
            phase_complete=False,
            changed_files=["src/story.py"],
            high_risk_shared_paths=[],
        )
        self.assertEqual(floor_plan["effectiveLevel"], "phase")

    def test_batch_stops_on_contract_status_or_finite_story_limit(self) -> None:
        current_mission = mission(max_stories=5)
        self.assertTrue(
            self.runner.batch_continuation(current_mission, 2, "passed")["continue"]
        )
        for status in ("retry", "deferred", "blocked", "paused"):
            with self.subTest(status=status):
                self.assertFalse(
                    self.runner.batch_continuation(current_mission, 2, status)["continue"]
                )
        at_limit = self.runner.batch_continuation(current_mission, 5, "passed")
        self.assertFalse(at_limit["continue"])
        self.assertEqual(at_limit["reason"], "batch-limit-reached")

    def test_exact_evidence_can_cross_runs_but_every_drift_invalidates_it(self) -> None:
        contracts = contract_index()
        current_task = task(self.runner)
        current_mission = mission()
        current_mission["artifactMapHash"] = "a" * 64
        current_mission["contractHash"] = self.runner.compute_contract_index_hash(contracts)
        bundle = self.runner.initialize_run_contract_bundle(
            "run-new",
            current_mission,
            contracts,
            story_refs(),
        )["bundle"]
        refs_hash = self.runner.story_contract_refs_hash(bundle, current_task["id"])
        prior = {
            "sourceRunId": "run-old",
            "verdict": "PASS",
            "definitionHash": current_task["definitionHash"],
            "acceptanceHash": self.runner.compute_acceptance_hash(current_task),
            "commitSha": "commit-old",
            "scopeProductHash": "scope-hash",
            "storyContractRefsHash": refs_hash,
            "checkCommands": current_task["checks"],
        }
        replay = [
            {
                "command": current_task["checks"][0],
                "exitCode": 0,
                "outputHash": "9" * 64,
                "checkedAt": "2026-07-12T00:00:00Z",
            }
        ]
        inherited = self.runner.reconcile_inherited_evidence(
            current_task,
            current_mission,
            prior_status="passed",
            prior_evidence=prior,
            current_run_id="run-new",
            current_scope_hash="scope-hash",
            current_story_contract_refs_hash=refs_hash,
            ancestor_commit=True,
            replayed_checks=replay,
        )
        self.assertEqual(inherited["decision"], "inherited")
        self.assertEqual(inherited["status"], "passed")
        self.assertTrue(inherited["crossRun"])

        mutations = [
            ("definitionHash", "stale-definition"),
            ("acceptanceHash", "stale-acceptance"),
            ("scopeProductHash", "stale-scope"),
            ("storyContractRefsHash", "stale-contract-refs"),
        ]
        for field, value in mutations:
            stale = {**prior, field: value}
            with self.subTest(field=field):
                decision = self.runner.reconcile_inherited_evidence(
                    current_task,
                    current_mission,
                    prior_status="passed",
                    prior_evidence=stale,
                    current_run_id="run-new",
                    current_scope_hash="scope-hash",
                    current_story_contract_refs_hash=refs_hash,
                    ancestor_commit=True,
                    replayed_checks=replay,
                )
                self.assertEqual(decision["decision"], "invalidated")

        not_ancestor = self.runner.reconcile_inherited_evidence(
            current_task,
            current_mission,
            prior_status="passed",
            prior_evidence=prior,
            current_run_id="run-new",
            current_scope_hash="scope-hash",
            current_story_contract_refs_hash=refs_hash,
            ancestor_commit=False,
            replayed_checks=replay,
        )
        self.assertEqual(not_ancestor["decision"], "invalidated")

        nonzero_replay = [{**replay[0], "exitCode": 1}]
        failed_replay = self.runner.reconcile_inherited_evidence(
            current_task,
            current_mission,
            prior_status="passed",
            prior_evidence=prior,
            current_run_id="run-new",
            current_scope_hash="scope-hash",
            current_story_contract_refs_hash=refs_hash,
            ancestor_commit=True,
            replayed_checks=nonzero_replay,
        )
        self.assertEqual(failed_replay["decision"], "invalidated")

        with self.assertRaises(self.runner.EvidenceError):
            self.runner.reconcile_inherited_evidence(
                current_task,
                current_mission,
                prior_status="passed",
                prior_evidence={"codeExists": True},
                current_run_id="run-new",
                current_scope_hash="scope-hash",
                current_story_contract_refs_hash=refs_hash,
                ancestor_commit=True,
                replayed_checks=replay,
            )

    def test_missing_disposable_database_defers_only_affected_tasks(self) -> None:
        current_mission = mission("database-schema-executor")
        dynamic = task(
            self.runner,
            "DB-DYNAMIC",
            role="database-schema-executor",
            scope_files=["db/manifests/dynamic.json"],
            environment_requirements=["disposable-database"],
        )
        static = task(
            self.runner,
            "DB-STATIC",
            role="database-schema-executor",
            scope_files=["db/manifests/static.json"],
            environment_requirements=[],
        )
        dependent = task(
            self.runner,
            "DB-DEPENDENT",
            role="database-schema-executor",
            scope_files=["db/manifests/dependent.json"],
            depends_on=["DB-DYNAMIC"],
            environment_requirements=[],
        )
        statuses = {
            "DB-DYNAMIC": {"status": "pending"},
            "DB-STATIC": {"status": "pending"},
            "DB-DEPENDENT": {"status": "pending"},
        }
        projected = self.runner.apply_environment_policy(
            [dynamic, static, dependent],
            statuses,
            current_mission,
            {"disposableDatabase": False},
        )
        self.assertEqual(projected["DB-DYNAMIC"]["status"], "deferred")
        self.assertTrue(projected["DB-DYNAMIC"]["environmentBlocked"])
        self.assertEqual(projected["DB-STATIC"]["status"], "pending")
        self.assertEqual(
            self.runner.next_ready_task(
                [dynamic, static, dependent], projected, current_mission
            )["id"],
            "DB-STATIC",
        )

        projected["DB-STATIC"]["status"] = "schema_verified"
        self.assertIsNone(
            self.runner.next_ready_task(
                [dynamic, static, dependent], projected, current_mission
            )
        )

    def test_recovery_envelope_preserves_work_and_binds_head_and_scope(self) -> None:
        current_task = task(self.runner)
        changed_paths = ["src/story.py"]
        review_items = [
            {
                "problem": "edge case remains",
                "fixDirection": "resume from the preserved diff",
            }
        ]
        recovered = self.runner.build_recovery_envelope(
            current_task,
            interrupted_status="building",
            expected_git_head="base-sha",
            current_git_head="base-sha",
            expected_scope_hash="scope-hash",
            current_scope_hash="scope-hash",
            changed_paths=changed_paths,
            review_items=review_items,
        )
        self.assertEqual(recovered["recoveryStatus"], "deferred")
        self.assertEqual(recovered["changedPaths"], changed_paths)
        self.assertEqual(recovered["reviewItems"], review_items)
        self.assertTrue(recovered["bindings"]["headMatches"])
        self.assertTrue(recovered["bindings"]["scopeMatches"])

        paused = self.runner.build_recovery_envelope(
            current_task,
            interrupted_status="validating",
            expected_git_head="base-sha",
            current_git_head="changed-head",
            expected_scope_hash="scope-hash",
            current_scope_hash="scope-hash",
            changed_paths=changed_paths,
            review_items=review_items,
        )
        self.assertEqual(paused["recoveryStatus"], "paused")
        self.assertEqual(paused["changedPaths"], changed_paths)


if __name__ == "__main__":
    unittest.main()
