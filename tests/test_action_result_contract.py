import json
from pathlib import Path
import unittest

from module_loader import load_module


BASE_SHA = "a" * 40
CONTRACT_HASH = "b" * 64
SOURCE_HASH = "c" * 64
REPAIR_HASH = "d" * 64
RECEIPT_HASH = "e" * 64


class ActionResultContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "action_result_contract",
            "packages/studio-runner/scripts/action_result_contract.py",
        )

    def structured_source(self) -> dict:
        return {
            "path": "contracts/run-contract.json",
            "sourceKind": "structured_contract",
            "contentHash": SOURCE_HASH,
            "mustReadFull": False,
            "readGroups": [
                {
                    "groupId": "acceptance",
                    "fields": ["taskId", "acceptanceCriteria", "checks"],
                }
            ],
        }

    def structured_full_source(self) -> dict:
        return {
            "path": "contracts/full-run-contract.json",
            "sourceKind": "structured_contract",
            "contentHash": "1" * 64,
            "mustReadFull": True,
            "readGroups": [],
        }

    def code_source(self) -> dict:
        return {
            "path": "src/action_result.py",
            "sourceKind": "code",
            "contentHash": SOURCE_HASH,
            "mustReadFull": True,
            "readGroups": [],
        }

    def next_action(self) -> dict:
        return {
            "action": "continue",
            "reason": "runner can pull the next bounded action",
            "sources": [self.structured_source(), self.code_source()],
            "writeTargets": [
                {
                    "targetId": "target-answer",
                    "path": "packages/studio-runner/references/pull-protocol.md",
                    "mode": "response",
                    "required": True,
                },
                {
                    "targetId": "target-note",
                    "path": "packages/studio-runner/schemas/action-result.schema.json",
                    "mode": "field_patch",
                    "required": False,
                },
            ],
            "submissionContract": {
                "action": "continue",
                "requiredTargetIds": ["target-answer"],
            },
        }

    def user_gate(self) -> dict:
        return {
            "gateId": "gate-1",
            "gateKind": "pre_response_read",
            "prompt": "Read the scoped contract fields before responding to the user.",
            "preResponseReadGate": {
                "required": True,
                "readBeforeResponding": True,
                "sources": [self.structured_source()],
            },
            "allowedActions": ["continue", "submit"],
        }

    def repair(self) -> dict:
        return {
            "fingerprint": REPAIR_HASH,
            "targetId": "repair-source-groups",
            "path": "packages/studio-runner/schemas/action-result.schema.json",
            "field": "readGroups",
            "writeScope": {
                "paths": ["packages/studio-runner/schemas/action-result.schema.json"],
                "mode": "field_patch",
            },
            "resubmit": {
                "action": "submit",
                "requiredFields": ["fingerprint", "targetId", "path", "field", "writeScope"],
            },
        }

    def build_result(self, **overrides: object) -> dict:
        args = {
            "result_id": "result-1",
            "run_id": "run-1",
            "task_id": "task-1",
            "status": "next_action_ready",
            "action": "continue",
            "expected_git_head": BASE_SHA,
            "contract_hash": CONTRACT_HASH,
            "summary": "Studio result is ready for the next pull action.",
            "sources": [self.structured_source(), self.code_source()],
            "next_action": self.next_action(),
        }
        args.update(overrides)
        return self.module.build_action_result(**args)

    def request_ref(self, result: dict) -> dict:
        return {
            "resultId": result["resultId"],
            "actionResultHash": result["studioActionResultHash"],
        }

    def structured_receipt(self) -> dict:
        return {
            "path": "contracts/run-contract.json",
            "sourceKind": "structured_contract",
            "contentHash": SOURCE_HASH,
            "fullRead": False,
            "deliveredGroupIds": ["acceptance"],
        }

    def code_receipt(self) -> dict:
        return {
            "path": "src/action_result.py",
            "sourceKind": "code",
            "contentHash": SOURCE_HASH,
            "fullRead": True,
            "deliveredGroupIds": [],
        }

    def target_receipt(self) -> dict:
        return {
            "targetId": "target-answer",
            "path": "packages/studio-runner/references/pull-protocol.md",
            "mode": "response",
            "submitted": True,
            "payloadHash": RECEIPT_HASH,
        }

    def repair_target_receipt(self) -> dict:
        return {
            "targetId": "repair-source-groups",
            "path": "packages/studio-runner/schemas/action-result.schema.json",
            "mode": "field_patch",
            "submitted": True,
            "payloadHash": RECEIPT_HASH,
        }

    def test_schema_files_are_closed_json_contracts(self) -> None:
        for relative_path in (
            "packages/studio-runner/schemas/action-result.schema.json",
            "packages/studio-runner/schemas/action-submission.schema.json",
        ):
            schema = json.loads(Path(relative_path).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
            self.assertIn("required semantic validator", schema["$comment"])

    def test_submission_accepts_only_continue_or_submit(self) -> None:
        result = self.build_result()
        submission = self.module.build_submission(
            action_id="action-1",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="submit",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source()],
            read_receipts=[self.structured_receipt()],
            target_receipts=[],
            payload={"answer": "ready"},
        )

        self.assertEqual(
            self.module.validate_action_submission(submission)["action"],
            "submit",
        )
        with self.assertRaises(self.module.ActionResultContractError):
            self.module.build_submission(
                action_id="action-2",
                request_ref=self.request_ref(result),
                run_id="run-1",
                task_id="task-1",
                action="resume",
                expected_git_head=BASE_SHA,
                contract_hash=CONTRACT_HASH,
                sources=[self.structured_source()],
                read_receipts=[self.structured_receipt()],
            )

    def test_submission_binds_to_result_hash_and_target_contract(self) -> None:
        result = self.build_result()
        submission = self.module.build_submission(
            action_id="action-1",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="continue",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source(), self.code_source()],
            read_receipts=[self.structured_receipt(), self.code_receipt()],
            target_receipts=[self.target_receipt()],
            payload={"answer": "ready"},
        )

        self.assertTrue(
            self.module.validate_submission_against_result(result, submission)["bound"]
        )

        bad_ref = dict(submission)
        bad_ref["requestRef"] = dict(bad_ref["requestRef"], actionResultHash="f" * 64)
        bad_ref["submissionHash"] = self.module._canonical_hash(
            {key: value for key, value in bad_ref.items() if key != "submissionHash"}
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "actionResultHash does not match",
        ):
            self.module.validate_submission_against_result(result, bad_ref)

        bad_context = dict(submission)
        bad_context["runId"] = "run-2"
        bad_context["submissionHash"] = self.module._canonical_hash(
            {key: value for key, value in bad_context.items() if key != "submissionHash"}
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "runId does not match",
        ):
            self.module.validate_submission_against_result(result, bad_context)

        bad_sources = self.module.build_submission(
            action_id="action-3",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="continue",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source()],
            read_receipts=[self.structured_receipt(), self.code_receipt()],
            target_receipts=[self.target_receipt()],
            payload={"answer": "ready"},
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "sources must exactly match",
        ):
            self.module.validate_submission_against_result(result, bad_sources)

        missing_target = self.module.build_submission(
            action_id="action-2",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="continue",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source(), self.code_source()],
            read_receipts=[self.structured_receipt(), self.code_receipt()],
            target_receipts=[],
            payload={"answer": "ready"},
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "missing submitted requiredTargetIds",
        ):
            self.module.validate_submission_against_result(result, missing_target)

        extra_receipt = self.structured_receipt()
        extra_receipt["path"] = "docs/PRD.md"
        extra_receipts = self.module.build_submission(
            action_id="action-extra-read",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="continue",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source(), self.code_source()],
            read_receipts=[
                self.structured_receipt(),
                self.code_receipt(),
                extra_receipt,
            ],
            target_receipts=[self.target_receipt()],
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "readReceipts must exactly match",
        ):
            self.module.validate_submission_against_result(result, extra_receipts)

    def test_next_action_requires_precise_required_target_ids(self) -> None:
        bad_next = self.next_action()
        bad_next["submissionContract"]["requiredTargetIds"] = [
            "target-answer",
            "target-note",
        ]
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "requiredTargetIds must match required writeTargets",
        ):
            self.build_result(next_action=bad_next)

        duplicate_path = self.next_action()
        duplicate_path["writeTargets"][1]["path"] = duplicate_path["writeTargets"][0]["path"]
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "path must be unique",
        ):
            self.build_result(next_action=duplicate_path)

        mismatched_sources = self.next_action()
        mismatched_sources["sources"] = [self.structured_source()]
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "sources must match",
        ):
            self.build_result(next_action=mismatched_sources)

    def test_unified_result_status_enum_is_exact(self) -> None:
        self.assertEqual(
            self.module.STATUS_VALUES,
            {
                "next_action_ready",
                "user_gate",
                "active_operation",
                "repair_required",
                "deferred",
                "done",
                "blocked",
                "failed",
            },
        )
        with self.assertRaises(self.module.ActionResultContractError):
            self.build_result(status="waiting")

        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "status-incompatible payload fields",
        ):
            self.build_result(
                status="done",
                next_action=None,
                deferred_reason="must not coexist with done",
            )

    def test_structured_contracts_use_read_groups_but_sources_must_read_full(self) -> None:
        accepted = self.module.validate_action_result(self.build_result())
        self.assertFalse(accepted["sources"][0]["mustReadFull"])
        self.assertEqual(accepted["sources"][0]["readGroups"][0]["fields"][0], "taskId")
        self.assertTrue(accepted["sources"][1]["mustReadFull"])

        full_sources = [self.structured_full_source(), self.code_source()]
        full_next_action = self.next_action()
        full_next_action["sources"] = full_sources
        full_structured = self.module.validate_action_result(
            self.build_result(
                sources=full_sources,
                next_action=full_next_action,
            )
        )
        self.assertTrue(full_structured["sources"][0]["mustReadFull"])
        self.assertEqual(full_structured["sources"][0]["readGroups"], [])

        bad_code_source = self.code_source()
        bad_code_source["mustReadFull"] = False
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "must require mustReadFull",
        ):
            self.build_result(sources=[self.structured_source(), bad_code_source])

        bad_structured_source = self.structured_source()
        bad_structured_source["readGroups"] = []
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "field-read source requires readGroups",
        ):
            self.build_result(sources=[bad_structured_source, self.code_source()])

        bad_structured_full = self.structured_full_source()
        bad_structured_full["readGroups"] = [
            {"groupId": "extra", "fields": ["taskId"]}
        ]
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "full-read source cannot use readGroups",
        ):
            self.build_result(sources=[bad_structured_full, self.code_source()])

    def test_user_gate_can_require_pre_response_read_gate(self) -> None:
        result = self.build_result(
            status="user_gate",
            next_action=None,
            user_gate=self.user_gate(),
            sources=[self.structured_source()],
        )

        gate = self.module.validate_action_result(result)["userGate"]
        self.assertEqual(gate["gateKind"], "pre_response_read")
        self.assertTrue(gate["preResponseReadGate"]["readBeforeResponding"])

        submission = self.module.build_submission(
            action_id="action-1",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="continue",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source()],
            read_receipts=[self.structured_receipt()],
            target_receipts=[],
            payload={"visibleQuestion": "ready after delivery"},
        )
        self.assertTrue(
            self.module.validate_pre_response_delivery(result, submission)["delivered"]
        )
        self.assertTrue(
            self.module.validate_submission_against_result(result, submission)["bound"]
        )

        extra_group = self.structured_receipt()
        extra_group["deliveredGroupIds"] = ["acceptance", "extra"]
        extra_delivery = self.module.build_submission(
            action_id="action-extra",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="continue",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source()],
            read_receipts=[extra_group],
            target_receipts=[],
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "exactly match required groups",
        ):
            self.module.validate_pre_response_delivery(result, extra_delivery)

        missing_delivery = self.module.build_submission(
            action_id="action-2",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="continue",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source()],
            read_receipts=[],
            target_receipts=[],
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "readReceipts must exactly match",
        ):
            self.module.validate_pre_response_delivery(result, missing_delivery)
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "readReceipts must exactly match",
        ):
            self.module.validate_submission_against_result(result, missing_delivery)

        bad_gate = self.user_gate()
        bad_gate["preResponseReadGate"]["readBeforeResponding"] = False
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "require reading before response",
        ):
            self.build_result(status="user_gate", next_action=None, user_gate=bad_gate)

    def test_repair_required_has_precise_envelope_and_resubmit_action(self) -> None:
        result = self.build_result(
            status="repair_required",
            action="submit",
            next_action=None,
            repair=self.repair(),
        )

        repair = self.module.validate_action_result(result)["repair"]
        self.assertEqual(repair["targetId"], "repair-source-groups")
        self.assertEqual(repair["path"], "packages/studio-runner/schemas/action-result.schema.json")
        self.assertEqual(repair["field"], "readGroups")
        self.assertEqual(repair["writeScope"]["paths"], ["packages/studio-runner/schemas/action-result.schema.json"])
        self.assertEqual(repair["resubmit"]["action"], "submit")

        repair_submission = self.module.build_submission(
            action_id="repair-action",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="submit",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source(), self.code_source()],
            read_receipts=[self.structured_receipt(), self.code_receipt()],
            target_receipts=[self.repair_target_receipt()],
            payload={
                "fingerprint": REPAIR_HASH,
                "targetId": "repair-source-groups",
                "path": "packages/studio-runner/schemas/action-result.schema.json",
                "field": "readGroups",
                "writeScope": {"mode": "field_patch"},
            },
        )
        self.assertTrue(
            self.module.validate_submission_against_result(result, repair_submission)["bound"]
        )

        missing_payload = self.module.build_submission(
            action_id="repair-action-missing",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="submit",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source(), self.code_source()],
            read_receipts=[self.structured_receipt(), self.code_receipt()],
            target_receipts=[self.repair_target_receipt()],
            payload={"fingerprint": REPAIR_HASH},
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "payload missing repair requiredFields",
        ):
            self.module.validate_submission_against_result(result, missing_payload)

        extra_target = self.target_receipt()
        extra_target["submitted"] = True
        extra_target_submission = self.module.build_submission(
            action_id="repair-action-extra",
            request_ref=self.request_ref(result),
            run_id="run-1",
            task_id="task-1",
            action="submit",
            expected_git_head=BASE_SHA,
            contract_hash=CONTRACT_HASH,
            sources=[self.structured_source(), self.code_source()],
            read_receipts=[self.structured_receipt(), self.code_receipt()],
            target_receipts=[self.repair_target_receipt(), extra_target],
            payload={
                "fingerprint": REPAIR_HASH,
                "targetId": "repair-source-groups",
                "path": "packages/studio-runner/schemas/action-result.schema.json",
                "field": "readGroups",
                "writeScope": {"mode": "field_patch"},
            },
        )
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "only the declared repair targetId",
        ):
            self.module.validate_submission_against_result(
                result, extra_target_submission
            )

        bad_repair = self.repair()
        bad_repair.pop("fingerprint")
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "repair fields are invalid",
        ):
            self.build_result(status="repair_required", next_action=None, repair=bad_repair)

        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "result.action must match repair resubmit action",
        ):
            self.build_result(status="repair_required", action="continue", next_action=None, repair=self.repair())

    def test_blocked_requires_actionable_blockers_and_low_signal_is_deferred(self) -> None:
        blocked = self.build_result(
            status="blocked",
            next_action=None,
            blockers=[
                {
                    "blockerId": "block-1",
                    "code": "missing_authority",
                    "target": "database approval",
                    "reason": "The environment owner has not approved the manifest.",
                    "actionable": True,
                    "nextAction": "Ask the environment owner for approval.",
                    "evidenceRefs": ["approval-log#missing"],
                }
            ],
        )
        self.assertEqual(
            self.module.validate_action_result(blocked)["blockers"][0]["code"],
            "missing_authority",
        )

        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "blocked requires actionable blockers",
        ):
            self.build_result(status="blocked", next_action=None)

        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "must be represented as deferred",
        ):
            self.build_result(
                status="blocked",
                next_action=None,
                blockers=[
                    {
                        "blockerId": "block-2",
                        "code": "low_signal",
                        "target": "provider projection",
                        "reason": "The provider emitted no actionable target.",
                        "actionable": True,
                        "nextAction": "Collect a fresh provider receipt.",
                        "evidenceRefs": ["provider#empty"],
                    }
                ],
            )

        deferred = self.build_result(
            status="deferred",
            next_action=None,
            deferred_reason="provider output is low-signal; wait for a fresh receipt",
        )
        self.assertEqual(deferred["status"], "deferred")

    def test_active_done_failed_and_hash_tampering_are_machine_checked(self) -> None:
        active = self.build_result(
            status="active_operation",
            next_action=None,
            operation={
                "operationId": "op-1",
                "provider": "studio-safe-runtime",
                "receiptHash": RECEIPT_HASH,
            },
        )
        self.assertEqual(self.module.validate_action_result(active)["operation"]["operationId"], "op-1")

        done = self.build_result(status="done", next_action=None, summary="Action completed.")
        self.assertEqual(self.module.validate_action_result(done)["status"], "done")

        failed = self.build_result(
            status="failed",
            next_action=None,
            failure={
                "code": "provider_error",
                "message": "Provider returned a non-zero result.",
                "evidenceRefs": ["provider-receipt#exit"],
            },
        )
        self.assertEqual(self.module.validate_action_result(failed)["failure"]["code"], "provider_error")

        tampered = dict(done)
        tampered["summary"] = "tampered"
        with self.assertRaisesRegex(
            self.module.ActionResultContractError,
            "normalization drifted",
        ):
            self.module.validate_action_result(tampered)


if __name__ == "__main__":
    unittest.main()
