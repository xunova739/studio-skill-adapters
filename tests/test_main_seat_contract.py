from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest

from module_loader import load_module


SHA = "a" * 64
GIT_SHA = "b" * 40
PRODUCT_SHA = "c" * 64


def iso(offset_seconds: int = 0) -> str:
    value = datetime(2026, 7, 13, tzinfo=timezone.utc) + timedelta(
        seconds=offset_seconds
    )
    return value.isoformat().replace("+00:00", "Z")


def denied_database_capabilities() -> dict[str, str]:
    return {
        name: "denied"
        for name in (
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
    }


def execution_policy() -> dict:
    return {
        "maxStoriesPerBatch": 3,
        "stopOn": ["retry", "deferred", "blocked", "paused"],
        "checks": {
            "story": "focused",
            "batch": ["typecheck", "build", "domain-tests"],
            "phase": ["full-tests", "security-review"],
        },
        "contractCache": {"keyBy": ["artifactMapHash", "contractHash"]},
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
            "missingDisposableDatabase": "deferAffectedTasks"
        },
    }


class MainSeatContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runner = load_module(
            "runner_contract_main_seat",
            "packages/studio-runner/scripts/runner_contract.py",
        )
        cls.main_seat = load_module(
            "main_seat_adapter_contract",
            "integrations/ralph-harness/scripts/main_seat_adapter.py",
        )

    def autonomy_policy(self) -> dict:
        return {
            "schemaVersion": 1,
            "mainSeatPromptHash": self.main_seat.compute_main_seat_prompt_hash(),
            "providerRuntimeVersion": "studio-safe-runtime-v1",
            "decisionAuthority": {
                "autoActions": [
                    "request_clarification",
                    "select_task",
                    "propose_wave",
                    "retry_current",
                    "defer_affected",
                    "escalate_approval",
                    "finalize_phase",
                ],
                "notifyActions": ["pause_run", "stop_run"],
                "approvalRequiredActions": [
                    "request_planning_revision",
                    "request_research",
                ],
                "forbiddenCapabilities": [
                    "approve_database",
                    "edit_product",
                    "expand_mission",
                    "install_global",
                    "merge_git",
                    "read_credentials",
                    "validate_own_work",
                    "weaken_checks",
                ],
            },
            "heartbeatPolicy": {
                "intervalSeconds": 30,
                "leaseSeconds": 120,
                "idleTickSeconds": 300,
                "maxIdleTicks": 3,
            },
            "maxConsecutiveRetries": 3,
            "notificationPolicy": "on-change",
            "skillRouting": {
                "governance": "skill-governance-router",
                "creator": "skill-creator",
                "refinement": "luban",
                "installer": "skill-installer",
                "installation": "explicit-only",
            },
        }

    def mission(self, *, automatic: bool = True) -> dict:
        mission = {
            "schemaVersion": 1,
            "explicitAuthorization": True,
            "mode": "full",
            "provider": "studio-safe-runtime",
            "artifactMapHash": "1" * 64,
            "contractHash": "2" * 64,
            "engineHash": "3" * 64,
            "expectedGitHead": GIT_SHA,
            "executionRole": "code-executor",
            "databaseMode": "none",
            "databaseCapabilities": denied_database_capabilities(),
            "databaseScopes": [],
            "requiresApproval": False,
            "executionPolicy": execution_policy(),
            "limits": {
                "maxRounds": 4,
                "maxSeconds": 600,
                "maxCostUsd": 2.0,
                "allowedPaths": ["src/", "tests/"],
                "network": "deny",
                "externalWrites": "deny",
            },
        }
        if automatic:
            mission.update(
                {
                    "controlMode": "autonomous",
                    "productHash": PRODUCT_SHA,
                    "taskIds": ["TASK-001", "TASK-002"],
                    "taskDefinitionHashes": {"TASK-001": SHA, "TASK-002": "d" * 64},
                    "autonomyPolicy": self.autonomy_policy(),
                }
            )
        return mission

    def authorization(self, mission: dict) -> dict:
        policy = mission["autonomyPolicy"]
        value = {
            "schemaVersion": 1,
            "authorizationId": "AUTH-001",
            "runId": "RUN-001",
            "issuedAt": iso(),
            "expiresAt": iso(3600),
            "missionHash": self.main_seat.compute_mission_hash(mission),
            "mainSeatPromptHash": policy["mainSeatPromptHash"],
            "providerRuntimeVersion": policy["providerRuntimeVersion"],
            "controlMode": "autonomous",
            "grantedActions": sorted(
                policy["decisionAuthority"]["autoActions"]
                + policy["decisionAuthority"]["notifyActions"]
                + policy["decisionAuthority"]["approvalRequiredActions"]
            ),
            "grantedByRef": "owner-user:request-001",
            "externalWrites": False,
            "network": False,
            "databaseApproval": False,
            "installationAllowed": False,
        }
        value["authorizationHash"] = self.main_seat.compute_authorization_hash(value)
        return value

    def state(self, mission: dict, authorization: dict) -> dict:
        return {
            "runId": authorization["runId"],
            "stateHash": "f" * 64,
            "status": "running",
            "missionHash": authorization["missionHash"],
            "contractHash": mission["contractHash"],
            "productHash": mission["productHash"],
            "expectedGitHead": mission["expectedGitHead"],
            "mainSeatPromptHash": authorization["mainSeatPromptHash"],
            "providerRuntimeVersion": authorization["providerRuntimeVersion"],
            "activeTaskIds": [],
            "budgetRemaining": {
                "rounds": 4,
                "seconds": 600,
                "costUsd": 2.0,
            },
            "grantedActions": authorization["grantedActions"],
        }

    def decision(
        self,
        mission: dict,
        authorization: dict,
        *,
        action: str = "select_task",
        task_ids: list[str] | None = None,
    ) -> dict:
        policy = mission["autonomyPolicy"]
        authority = self.main_seat.authority_for_action(policy, action)
        value = {
            "schemaVersion": 1,
            "decisionId": "DECISION-001",
            "eventId": "EVENT-DECISION-001",
            "runId": authorization["runId"],
            "createdAt": iso(30),
            "action": action,
            "authorityLevel": authority,
            "reasonCode": "dependency-ready",
            "stateHash": "f" * 64,
            "missionHash": authorization["missionHash"],
            "contractHash": mission["contractHash"],
            "productHash": mission["productHash"],
            "expectedGitHead": mission["expectedGitHead"],
            "mainSeatPromptHash": authorization["mainSeatPromptHash"],
            "providerRuntimeVersion": authorization["providerRuntimeVersion"],
            "budgetSnapshot": {
                "roundsRemaining": 4,
                "secondsRemaining": 600,
                "costRemainingUsd": 2.0,
            },
            "taskIds": ["TASK-001"] if task_ids is None else task_ids,
            "requiresApproval": authority == "approval-required",
            "notificationRequired": authority in {"notify", "approval-required"},
        }
        value["decisionHash"] = self.main_seat.compute_decision_hash(value)
        return value

    def test_manual_mission_remains_compatible_and_has_no_runtime_policy(self) -> None:
        validated = self.runner.validate_mission(self.mission(automatic=False))
        self.assertEqual(validated["controlMode"], "manual")
        self.assertNotIn("autonomyPolicy", validated)

    def test_autonomous_mission_requires_exact_prompt_bound_policy(self) -> None:
        mission = self.mission()
        validated = self.runner.validate_mission(mission)
        self.assertEqual(validated["controlMode"], "autonomous")
        self.assertEqual(
            validated["autonomyPolicy"]["mainSeatPromptHash"],
            self.main_seat.compute_main_seat_prompt_hash(),
        )
        for missing in ("productHash", "taskIds", "taskDefinitionHashes", "autonomyPolicy"):
            candidate = deepcopy(mission)
            candidate.pop(missing)
            with self.subTest(missing=missing), self.assertRaises(
                self.runner.MissionError
            ):
                self.runner.validate_mission(candidate)

    def test_authority_partition_cannot_hide_or_duplicate_actions(self) -> None:
        policy = self.autonomy_policy()
        self.main_seat.validate_autonomy_policy(policy)
        policy["decisionAuthority"]["autoActions"].append("pause_run")
        with self.assertRaises(self.main_seat.MainSeatContractError):
            self.main_seat.validate_autonomy_policy(policy)

    def test_prompt_hash_drift_invalidates_autonomous_policy(self) -> None:
        policy = self.autonomy_policy()
        policy["mainSeatPromptHash"] = SHA
        with self.assertRaises(self.main_seat.MainSeatContractError):
            self.main_seat.validate_autonomy_policy(policy)

    def test_autonomous_template_binds_current_prompt_and_validates(self) -> None:
        template = json.loads(
            Path(
                "packages/studio-runner/assets/autonomous-mission.template.json"
            ).read_text(encoding="utf-8")
        )
        validated = self.runner.validate_mission(template)
        self.assertEqual(validated["controlMode"], "autonomous")
        self.assertEqual(
            validated["autonomyPolicy"]["mainSeatPromptHash"],
            self.main_seat.compute_main_seat_prompt_hash(),
        )

    def test_safe_runtime_policy_does_not_claim_production_agent_support(self) -> None:
        provider = json.loads(
            Path("integrations/ralph-harness/provider-contract.json").read_text(
                encoding="utf-8"
            )
        )
        policy = json.loads(
            Path("integrations/ralph-harness/runtime-policy.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(provider["runtimePolicy"], "runtime-policy.json")
        self.assertEqual(
            provider["safeRuntime"]["productionAgentAdapter"], "unconfigured"
        )
        self.assertEqual(provider["safeRuntime"]["realRalphRunResume"], "blocked")
        self.assertEqual(policy["externalAgentExecution"], "adapter-required")
        self.assertFalse(policy["writes"]["product"])
        self.assertFalse(policy["writes"]["git"])

    def test_authorization_is_hash_bound_finite_and_non_escalating(self) -> None:
        mission = self.mission()
        authorization = self.authorization(mission)
        validated = self.main_seat.validate_run_authorization(
            authorization, mission, now=iso(10)
        )
        self.assertFalse(validated["externalWrites"])
        self.assertFalse(validated["installationAllowed"])

        for field, unsafe in (
            ("missionHash", SHA),
            ("externalWrites", True),
            ("databaseApproval", True),
            ("installationAllowed", True),
        ):
            candidate = deepcopy(authorization)
            candidate[field] = unsafe
            candidate["authorizationHash"] = self.main_seat.compute_authorization_hash(
                candidate
            )
            with self.subTest(field=field), self.assertRaises(
                self.main_seat.MainSeatContractError
            ):
                self.main_seat.validate_run_authorization(
                    candidate, mission, now=iso(10)
                )

        with self.assertRaises(self.main_seat.MainSeatContractError):
            self.main_seat.validate_run_authorization(
                authorization, mission, now=iso(7200)
            )

    def test_decision_binds_state_budget_prompt_and_ready_tasks(self) -> None:
        mission = self.mission()
        authorization = self.authorization(mission)
        state = self.state(mission, authorization)
        decision = self.decision(mission, authorization)
        validated = self.main_seat.validate_main_seat_decision(
            decision,
            mission["autonomyPolicy"],
            state,
            ready_task_ids=["TASK-001"],
        )
        self.assertEqual(validated["authorityLevel"], "auto")

        for field, drift in (
            ("stateHash", SHA),
            ("productHash", SHA),
            ("mainSeatPromptHash", SHA),
            ("expectedGitHead", "d" * 40),
        ):
            candidate = deepcopy(decision)
            candidate[field] = drift
            candidate["decisionHash"] = self.main_seat.compute_decision_hash(candidate)
            with self.subTest(field=field), self.assertRaises(
                self.main_seat.MainSeatContractError
            ):
                self.main_seat.validate_main_seat_decision(
                    candidate,
                    mission["autonomyPolicy"],
                    state,
                    ready_task_ids=["TASK-001"],
                )

    def test_approval_actions_never_become_auto_from_confidence(self) -> None:
        mission = self.mission()
        authorization = self.authorization(mission)
        state = self.state(mission, authorization)
        decision = self.decision(
            mission,
            authorization,
            action="request_planning_revision",
            task_ids=[],
        )
        decision["confidenceScore"] = 100
        decision["decisionHash"] = self.main_seat.compute_decision_hash(decision)
        validated = self.main_seat.validate_main_seat_decision(
            decision,
            mission["autonomyPolicy"],
            state,
            ready_task_ids=[],
        )
        self.assertEqual(validated["authorityLevel"], "approval-required")
        self.assertTrue(validated["requiresApproval"])

    def test_skill_workflow_routes_governance_creator_and_optional_refinement(self) -> None:
        self.assertEqual(
            self.main_seat.build_skill_workflow("create"),
            [
                "skill-governance-router",
                "skill-creator",
                "official-skill-validator",
                "fresh-validator",
            ],
        )
        self.assertEqual(
            self.main_seat.build_skill_workflow("refine"),
            [
                "skill-governance-router",
                "skill-creator",
                "official-skill-validator",
                "luban",
                "fresh-validator",
            ],
        )
        with self.assertRaises(self.main_seat.MainSeatContractError):
            self.main_seat.build_skill_workflow("create", install_authorized=True)

    def test_invocation_envelope_has_hashes_not_contract_bodies_or_raw_output(self) -> None:
        mission = self.mission()
        authorization = self.authorization(mission)
        state = self.state(mission, authorization)
        envelope = self.main_seat.build_invocation_envelope(
            mission,
            state,
            ready_tasks=[
                {
                    "id": "TASK-001",
                    "definitionHash": SHA,
                    "dependsOn": [],
                    "scopeHash": "d" * 64,
                    "semanticConflictKeys": ["shared-type:Candidate"],
                }
            ],
            recent_events=[
                {
                    "eventId": "EVENT-001",
                    "type": "task-ready",
                    "taskId": "TASK-001",
                    "eventHash": "e" * 64,
                }
            ],
        )
        self.assertEqual(
            envelope["mainSeatPromptHash"],
            self.main_seat.compute_main_seat_prompt_hash(),
        )
        self.assertEqual(envelope["stateHash"], state["stateHash"])
        keys: set[str] = set()

        def collect(value: object) -> None:
            if isinstance(value, dict):
                keys.update(str(key).lower() for key in value)
                for item in value.values():
                    collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        collect(envelope)
        for forbidden in ("contractbody", "rawoutput", "credentials", "password"):
            self.assertNotIn(forbidden, keys)


if __name__ == "__main__":
    unittest.main()
