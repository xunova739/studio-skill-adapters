from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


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


class ProviderRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runner = load_module(
            "runner_contract_runtime",
            "packages/studio-runner/scripts/runner_contract.py",
        )
        cls.main_seat = load_module(
            "main_seat_adapter_runtime",
            "integrations/ralph-harness/scripts/main_seat_adapter.py",
        )
        cls.runtime = load_module(
            "runtime_provider_tests",
            "integrations/ralph-harness/scripts/runtime_provider.py",
        )

    def policy(self) -> dict:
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

    def mission(self) -> dict:
        return {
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
            "controlMode": "autonomous",
            "productHash": PRODUCT_SHA,
            "taskIds": ["TASK-001", "TASK-002"],
            "taskDefinitionHashes": {"TASK-001": "d" * 64, "TASK-002": "e" * 64},
            "autonomyPolicy": self.policy(),
        }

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

    def decision(
        self,
        state: dict,
        mission: dict,
        *,
        action: str,
        event_id: str,
        task_ids: list[str],
    ) -> dict:
        policy = mission["autonomyPolicy"]
        authority = self.main_seat.authority_for_action(policy, action)
        value = {
            "schemaVersion": 1,
            "decisionId": f"DECISION-{event_id}",
            "eventId": event_id,
            "runId": state["runId"],
            "createdAt": state["updatedAt"],
            "action": action,
            "authorityLevel": authority,
            "reasonCode": "runtime-fixture",
            "stateHash": state["stateHash"],
            "missionHash": state["missionHash"],
            "contractHash": state["contractHash"],
            "productHash": state["productHash"],
            "expectedGitHead": state["expectedGitHead"],
            "mainSeatPromptHash": state["mainSeatPromptHash"],
            "providerRuntimeVersion": state["providerRuntimeVersion"],
            "budgetSnapshot": {
                "roundsRemaining": state["budgetRemaining"]["rounds"],
                "secondsRemaining": state["budgetRemaining"]["seconds"],
                "costRemainingUsd": state["budgetRemaining"]["costUsd"],
            },
            "taskIds": task_ids,
            "requiresApproval": authority == "approval-required",
            "notificationRequired": authority in {"notify", "approval-required"},
        }
        value["decisionHash"] = self.main_seat.compute_decision_hash(value)
        return value

    def create(self, root: Path) -> tuple[dict, dict, dict]:
        mission = self.mission()
        authorization = self.authorization(mission)
        state = self.runtime.create_run(root, mission, authorization, now=iso())
        return mission, authorization, state

    def phase_receipt(self, state: dict) -> dict:
        value = {
            "schemaVersion": 1,
            "runId": state["runId"],
            "missionHash": state["missionHash"],
            "contractHash": state["contractHash"],
            "productHash": state["productHash"],
            "expectedGitHead": state["expectedGitHead"],
            "requiredTaskIds": state["requiredTaskIds"],
            "completedTaskIds": state["completedTaskIds"],
            "checks": [{"checkId": "phase", "exitCode": 0, "outputHash": "9" * 64}],
        }
        value["evidenceHash"] = self.runtime._hash(value)
        return value

    def task_receipt(self, state: dict, task_id: str, result: str, output_hash: str) -> dict:
        value = {
            "schemaVersion": 1,
            "runId": state["runId"],
            "taskId": task_id,
            "result": result,
            "missionHash": state["missionHash"],
            "productHash": state["productHash"],
            "expectedGitHead": state["expectedGitHead"],
            "definitionHash": state["taskDefinitionHashes"][task_id],
            "builderContextId": f"BUILDER-{task_id}",
            "validatorContextId": f"VALIDATOR-{task_id}",
            "isolatedReadOnly": True,
            "checks": [{"checkId": "focused", "exitCode": 0, "outputHash": output_hash}],
        }
        value["receiptHash"] = self.runtime._hash(value)
        return value

    def test_create_run_is_authorized_finite_and_writes_provider_state_only(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission, authorization, state = self.create(root)
            self.assertEqual(state["status"], "running")
            self.assertEqual(state["controlMode"], "autonomous")
            self.assertEqual(state["authorizationHash"], authorization["authorizationHash"])
            self.assertTrue((root / "RUN-001" / "state.json").is_file())
            self.assertTrue((root / "RUN-001" / "events.jsonl").is_file())
            self.assertFalse((root / ".git").exists())
            self.assertEqual(self.runtime.verify_event_chain(root, "RUN-001")["eventCount"], 1)

            manual = deepcopy(mission)
            manual.pop("autonomyPolicy")
            manual.pop("productHash")
            manual.pop("taskIds")
            manual.pop("taskDefinitionHashes")
            manual["controlMode"] = "manual"
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.create_run(root / "manual", manual, authorization, now=iso())

    def test_heartbeat_is_deterministic_idempotent_and_uses_no_model(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission, _, state = self.create(root)
            first = self.runtime.heartbeat(
                root,
                state["runId"],
                event_id="HB-001",
                now=iso(30),
                expected_revision=state["revision"],
            )
            second = self.runtime.heartbeat(
                root,
                state["runId"],
                event_id="HB-001",
                now=iso(30),
                expected_revision=state["revision"],
            )
            self.assertEqual(first, second)
            self.assertEqual(first["heartbeatCount"], 1)
            self.assertEqual(first["modelInvocationCount"], 0)
            self.assertEqual(self.runtime.verify_event_chain(root, "RUN-001")["eventCount"], 2)
            self.assertEqual(
                first["leaseExpiresAt"],
                iso(30 + mission["autonomyPolicy"]["heartbeatPolicy"]["leaseSeconds"]),
            )

    def test_revision_cas_rejects_concurrent_or_stale_writer(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, _, state = self.create(root)
            current = self.runtime.pause_run(
                root,
                "RUN-001",
                reason="user-request",
                event_id="PAUSE-001",
                now=iso(10),
                expected_revision=state["revision"],
            )
            self.assertEqual(current["status"], "paused")
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.stop_run(
                    root,
                    "RUN-001",
                    reason="stale-writer",
                    event_id="STOP-STALE",
                    now=iso(11),
                    expected_revision=state["revision"],
                )

    def test_stop_is_terminal_and_watchdog_cannot_restart_it(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission, authorization, state = self.create(root)
            stopped = self.runtime.stop_run(
                root,
                "RUN-001",
                reason="user-request",
                event_id="STOP-001",
                now=iso(10),
                expected_revision=state["revision"],
            )
            self.assertEqual(stopped["status"], "stopped")
            for operation in ("heartbeat", "recover"):
                with self.subTest(operation=operation), self.assertRaises(
                    self.runtime.ProviderRuntimeError
                ):
                    if operation == "heartbeat":
                        self.runtime.heartbeat(
                            root,
                            "RUN-001",
                            event_id="HB-AFTER-STOP",
                            now=iso(20),
                            expected_revision=stopped["revision"],
                        )
                    else:
                        self.runtime.recover_run(
                            root,
                            "RUN-001",
                            authorization,
                            current_git_head=GIT_SHA,
                            current_product_hash=PRODUCT_SHA,
                            event_id="RECOVER-AFTER-STOP",
                            now=iso(200),
                            expected_revision=stopped["revision"],
                        )

    def test_expired_lease_pauses_and_requires_hash_bound_recovery(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, authorization, state = self.create(root)
            paused = self.runtime.expire_lease(
                root,
                "RUN-001",
                event_id="LEASE-EXPIRED",
                now=iso(121),
                expected_revision=state["revision"],
            )
            self.assertEqual(paused["status"], "paused")
            self.assertEqual(paused["pauseReason"], "lease-expired")

            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.recover_run(
                    root,
                    "RUN-001",
                    authorization,
                    current_git_head="d" * 40,
                    current_product_hash=PRODUCT_SHA,
                    event_id="RECOVER-DRIFT",
                    now=iso(130),
                    expected_revision=paused["revision"],
                )

            recovered = self.runtime.recover_run(
                root,
                "RUN-001",
                authorization,
                current_git_head=GIT_SHA,
                current_product_hash=PRODUCT_SHA,
                event_id="RECOVER-001",
                now=iso(130),
                expected_revision=paused["revision"],
            )
            self.assertEqual(recovered["status"], "running")

    def test_user_pause_requires_explicit_hash_bound_resume(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, authorization, state = self.create(root)
            paused = self.runtime.pause_run(
                root,
                "RUN-001",
                reason="user-request",
                event_id="PAUSE-USER",
                now=iso(10),
                expected_revision=state["revision"],
            )
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.resume_run(
                    root,
                    "RUN-001",
                    authorization,
                    current_git_head=GIT_SHA,
                    current_product_hash="d" * 64,
                    event_id="RESUME-DRIFT",
                    now=iso(20),
                    expected_revision=paused["revision"],
                )
            resumed = self.runtime.resume_run(
                root,
                "RUN-001",
                authorization,
                current_git_head=GIT_SHA,
                current_product_hash=PRODUCT_SHA,
                event_id="RESUME-USER",
                now=iso(20),
                expected_revision=paused["revision"],
            )
            self.assertEqual(resumed["status"], "running")
            self.assertIsNone(resumed["pauseReason"])

    def test_idle_ticks_pause_without_spending_model_calls(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission = self.mission()
            mission["autonomyPolicy"]["heartbeatPolicy"]["idleTickSeconds"] = 30
            authorization = self.authorization(mission)
            current = self.runtime.create_run(root, mission, authorization, now=iso())
            for number, offset in enumerate((30, 60, 90), start=1):
                current = self.runtime.idle_tick(
                    root,
                    "RUN-001",
                    event_id=f"IDLE-{number}",
                    now=iso(offset),
                    expected_revision=current["revision"],
                )
            self.assertEqual(current["idleTicks"], 3)
            self.assertEqual(current["status"], "paused")
            self.assertEqual(current["pauseReason"], "idle-limit")
            self.assertEqual(current["modelInvocationCount"], 0)

    def test_budget_exhaustion_stops_run_without_false_completion(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, _, state = self.create(root)
            exhausted = self.runtime.record_usage(
                root,
                "RUN-001",
                seconds_used=601,
                cost_used_usd=0.0,
                event_id="USAGE-001",
                now=iso(10),
                expected_revision=state["revision"],
            )
            self.assertEqual(exhausted["status"], "stopped")
            self.assertEqual(exhausted["pauseReason"], "budget-exhausted")
            self.assertEqual(exhausted["budgetRemaining"]["seconds"], 0)
            self.assertNotEqual(exhausted["status"], "completed")

    def test_phase_completion_requires_hash_bound_gate_and_no_active_task(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission = self.mission()
            mission["taskIds"] = ["TASK-001"]
            mission["taskDefinitionHashes"] = {"TASK-001": "d" * 64}
            authorization = self.authorization(mission)
            state = self.runtime.create_run(root, mission, authorization, now=iso())
            selected = self.runtime.apply_main_seat_decision(
                root, "RUN-001", mission,
                self.decision(state, mission, action="select_task", event_id="SELECT-PHASE", task_ids=["TASK-001"]),
                ready_task_ids=["TASK-001"], now=iso(5), expected_revision=state["revision"],
            )
            done = self.runtime.record_task_result(
                root, "RUN-001", task_id="TASK-001", result="passed",
                evidence_hash=self.task_receipt(selected, "TASK-001", "passed", "8" * 64), event_id="RESULT-PHASE", now=iso(6),
                expected_revision=selected["revision"],
            )
            decision = self.decision(
                done,
                mission,
                action="finalize_phase",
                event_id="FINALIZE-PHASE",
                task_ids=[],
            )
            phase_complete = self.runtime.apply_main_seat_decision(
                root,
                "RUN-001",
                mission,
                decision,
                ready_task_ids=[],
                now=iso(10),
                expected_revision=done["revision"],
            )
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.complete_run(
                    root, "RUN-001", phase_gate_receipt=self.phase_receipt(phase_complete),
                    event_id="RUN-COMPLETE-LATE", now=iso(4000),
                    expected_revision=phase_complete["revision"],
                )
            completed = self.runtime.complete_run(
                root,
                "RUN-001",
                phase_gate_receipt=self.phase_receipt(phase_complete),
                event_id="RUN-COMPLETE",
                now=iso(20),
                expected_revision=phase_complete["revision"],
            )
            self.assertEqual(completed["status"], "completed")
            self.assertEqual(completed["completionEvidenceHash"], self.phase_receipt(phase_complete)["evidenceHash"])

    def test_already_finalized_run_rejects_duplicate_review_challenge_evidence(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission = self.mission()
            mission["taskIds"] = ["TASK-001"]
            mission["taskDefinitionHashes"] = {"TASK-001": "d" * 64}
            authorization = self.authorization(mission)
            state = self.runtime.create_run(root, mission, authorization, now=iso())
            selected = self.runtime.apply_main_seat_decision(
                root,
                "RUN-001",
                mission,
                self.decision(
                    state,
                    mission,
                    action="select_task",
                    event_id="SELECT-TERMINAL",
                    task_ids=["TASK-001"],
                ),
                ready_task_ids=["TASK-001"],
                now=iso(5),
                expected_revision=state["revision"],
            )
            done = self.runtime.record_task_result(
                root,
                "RUN-001",
                task_id="TASK-001",
                result="passed",
                evidence_hash=self.task_receipt(
                    selected, "TASK-001", "passed", "8" * 64
                ),
                event_id="RESULT-TERMINAL",
                now=iso(6),
                expected_revision=selected["revision"],
            )
            phase_complete = self.runtime.apply_main_seat_decision(
                root,
                "RUN-001",
                mission,
                self.decision(
                    done,
                    mission,
                    action="finalize_phase",
                    event_id="FINALIZE-TERMINAL",
                    task_ids=[],
                ),
                ready_task_ids=[],
                now=iso(10),
                expected_revision=done["revision"],
            )
            completed = self.runtime.complete_run(
                root,
                "RUN-001",
                phase_gate_receipt=self.phase_receipt(phase_complete),
                event_id="COMPLETE-TERMINAL",
                now=iso(20),
                expected_revision=phase_complete["revision"],
            )
            event_count = self.runtime.verify_event_chain(root, "RUN-001")["eventCount"]

            duplicate_decisions = (
                ("select_task", ["TASK-001"], ["TASK-001"]),
                ("request_planning_revision", [], []),
                ("finalize_phase", [], []),
            )
            for offset, (action, task_ids, ready_task_ids) in enumerate(
                duplicate_decisions, start=21
            ):
                with self.subTest(action=action), self.assertRaisesRegex(
                    self.runtime.ProviderRuntimeError,
                    "already-finalized.*duplicate review/challenge",
                ):
                    self.runtime.apply_main_seat_decision(
                        root,
                        "RUN-001",
                        mission,
                        self.decision(
                            completed,
                            mission,
                            action=action,
                            event_id=f"DUPLICATE-{action}",
                            task_ids=task_ids,
                        ),
                        ready_task_ids=ready_task_ids,
                        now=iso(offset),
                        expected_revision=completed["revision"],
                    )

            with self.assertRaisesRegex(
                self.runtime.ProviderRuntimeError,
                "already-finalized.*duplicate review/challenge",
            ):
                self.runtime.record_task_result(
                    root,
                    "RUN-001",
                    task_id="TASK-001",
                    result="passed",
                    evidence_hash=self.task_receipt(
                        completed, "TASK-001", "passed", "7" * 64
                    ),
                    event_id="DUPLICATE-RESULT",
                    now=iso(30),
                    expected_revision=completed["revision"],
                )

            self.assertEqual(
                self.runtime.verify_event_chain(root, "RUN-001")["eventCount"],
                event_count,
            )

    def test_phase_finalization_rejects_ready_work_and_future_decisions(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission, _, state = self.create(root)
            finalize = self.decision(
                state,
                mission,
                action="finalize_phase",
                event_id="FINALIZE-EARLY",
                task_ids=[],
            )
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.apply_main_seat_decision(
                    root,
                    "RUN-001",
                    mission,
                    finalize,
                    ready_task_ids=["TASK-001"],
                    now=iso(10),
                    expected_revision=state["revision"],
                )

            future = self.decision(
                state,
                mission,
                action="select_task",
                event_id="FUTURE-DECISION",
                task_ids=["TASK-001"],
            )
            future["createdAt"] = iso(300)
            future["decisionHash"] = self.main_seat.compute_decision_hash(future)
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.apply_main_seat_decision(
                    root,
                    "RUN-001",
                    mission,
                    future,
                    ready_task_ids=["TASK-001"],
                    now=iso(10),
                    expected_revision=state["revision"],
                )

    def test_main_seat_selects_one_task_then_completes_two_task_chain(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission, _, state = self.create(root)
            first_decision = self.decision(
                state,
                mission,
                action="select_task",
                event_id="DECIDE-001",
                task_ids=["TASK-001"],
            )
            selected = self.runtime.apply_main_seat_decision(
                root,
                "RUN-001",
                mission,
                first_decision,
                ready_task_ids=["TASK-001"],
                now=iso(60),
                expected_revision=state["revision"],
            )
            self.assertEqual(selected["activeTaskIds"], ["TASK-001"])
            self.assertEqual(selected["modelInvocationCount"], 1)
            first_done = self.runtime.record_task_result(
                root,
                "RUN-001",
                task_id="TASK-001",
                result="passed",
                evidence_hash=self.task_receipt(selected, "TASK-001", "passed", "e" * 64),
                event_id="RESULT-001",
                now=iso(90),
                expected_revision=selected["revision"],
            )
            self.assertEqual(first_done["completedTaskIds"], ["TASK-001"])

            renewed = self.runtime.heartbeat(
                root,
                "RUN-001",
                event_id="HEARTBEAT-SECOND",
                now=iso(110),
                expected_revision=first_done["revision"],
            )
            second_decision = self.decision(
                renewed,
                mission,
                action="select_task",
                event_id="DECIDE-002",
                task_ids=["TASK-002"],
            )
            selected_second = self.runtime.apply_main_seat_decision(
                root,
                "RUN-001",
                mission,
                second_decision,
                ready_task_ids=["TASK-002"],
                now=iso(120),
                expected_revision=renewed["revision"],
            )
            second_done = self.runtime.record_task_result(
                root,
                "RUN-001",
                task_id="TASK-002",
                result="passed",
                evidence_hash=self.task_receipt(selected_second, "TASK-002", "passed", "f" * 64),
                event_id="RESULT-002",
                now=iso(150),
                expected_revision=selected_second["revision"],
            )
            self.assertEqual(
                second_done["completedTaskIds"], ["TASK-001", "TASK-002"]
            )

    def test_retry_limit_pauses_only_current_run(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission, _, state = self.create(root)
            selected = self.runtime.apply_main_seat_decision(
                root,
                "RUN-001",
                mission,
                self.decision(
                    state,
                    mission,
                    action="select_task",
                    event_id="DECIDE-RETRY",
                    task_ids=["TASK-001"],
                ),
                ready_task_ids=["TASK-001"],
                now=iso(10),
                expected_revision=state["revision"],
            )
            current = selected
            for attempt in range(1, 5):
                current = self.runtime.record_task_result(
                    root,
                    "RUN-001",
                    task_id="TASK-001",
                    result="retry",
                    evidence_hash=self.task_receipt(current, "TASK-001", "retry", f"{attempt}" * 64),
                    event_id=f"RETRY-{attempt}",
                    now=iso(10 + attempt),
                    expected_revision=current["revision"],
                )
            self.assertEqual(current["status"], "paused")
            self.assertEqual(current["pauseReason"], "retry-limit")

    def test_task_pass_rejects_naked_hash_and_non_independent_validator(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission, _, state = self.create(root)
            selected = self.runtime.apply_main_seat_decision(
                root, "RUN-001", mission,
                self.decision(state, mission, action="select_task", event_id="SELECT-RECEIPT", task_ids=["TASK-001"]),
                ready_task_ids=["TASK-001"], now=iso(10), expected_revision=state["revision"],
            )
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.record_task_result(
                    root, "RUN-001", task_id="TASK-001", result="passed",
                    evidence_hash="0" * 64, event_id="NAKED", now=iso(11),
                    expected_revision=selected["revision"],
                )
            forged = self.task_receipt(selected, "TASK-001", "passed", "1" * 64)
            forged["validatorContextId"] = forged["builderContextId"]
            forged["receiptHash"] = self.runtime._hash({k: v for k, v in forged.items() if k != "receiptHash"})
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.record_task_result(
                    root, "RUN-001", task_id="TASK-001", result="passed",
                    evidence_hash=forged, event_id="FORGED", now=iso(11),
                    expected_revision=selected["revision"],
                )

    def test_approval_required_decision_has_no_execution_side_effect(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission, _, state = self.create(root)
            decision = self.decision(
                state,
                mission,
                action="request_planning_revision",
                event_id="APPROVAL-001",
                task_ids=[],
            )
            waiting = self.runtime.apply_main_seat_decision(
                root,
                "RUN-001",
                mission,
                decision,
                ready_task_ids=[],
                now=iso(60),
                expected_revision=state["revision"],
            )
            self.assertEqual(waiting["status"], "awaiting-approval")
            self.assertEqual(waiting["activeTaskIds"], [])

    def test_corrupted_event_chain_is_detected(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, _, _ = self.create(root)
            events = root / "RUN-001" / "events.jsonl"
            payload = json.loads(events.read_text(encoding="utf-8").splitlines()[0])
            payload["type"] = "tampered"
            events.write_text(json.dumps(payload) + "\n", encoding="utf-8")
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.verify_event_chain(root, "RUN-001")

    def test_expired_authorization_and_conflicting_event_reuse_fail_closed(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mission = self.mission()
            mission["autonomyPolicy"]["heartbeatPolicy"]["leaseSeconds"] = 7200
            authorization = self.authorization(mission)
            state = self.runtime.create_run(root, mission, authorization, now=iso())
            late = self.decision(
                state, mission, action="select_task", event_id="LATE", task_ids=["TASK-001"]
            )
            late["createdAt"] = iso(4000)
            late["decisionHash"] = self.main_seat.compute_decision_hash(late)
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.apply_main_seat_decision(
                    root, "RUN-001", mission, late, ready_task_ids=["TASK-001"],
                    now=iso(4000), expected_revision=state["revision"],
                )

            beat = self.runtime.heartbeat(
                root, "RUN-001", event_id="SAME-ID", now=iso(10),
                expected_revision=state["revision"],
            )
            with self.assertRaises(self.runtime.ProviderRuntimeError):
                self.runtime.stop_run(
                    root, "RUN-001", reason="user-request", event_id="SAME-ID",
                    now=iso(11), expected_revision=beat["revision"],
                )

    def test_pending_transition_replays_after_snapshot_write_failure(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, _, state = self.create(root)
            original = self.runtime._atomic_write_json
            failed = {"once": False}

            def fail_state_once(path: Path, value: dict) -> None:
                if path.name == "state.json" and not failed["once"]:
                    failed["once"] = True
                    raise self.runtime.ProviderRuntimeError("fixture crash")
                original(path, value)

            self.runtime._atomic_write_json = fail_state_once
            try:
                with self.assertRaises(self.runtime.ProviderRuntimeError):
                    self.runtime.heartbeat(
                        root, "RUN-001", event_id="JOURNAL-001", now=iso(10),
                        expected_revision=state["revision"],
                    )
            finally:
                self.runtime._atomic_write_json = original
            recovered = self.runtime.read_state(root, "RUN-001")
            self.assertEqual(recovered["revision"], state["revision"] + 1)
            self.assertFalse((root / "RUN-001" / "pending-transition.json").exists())
            self.assertEqual(self.runtime.verify_event_chain(root, "RUN-001")["eventCount"], 2)


if __name__ == "__main__":
    unittest.main()
