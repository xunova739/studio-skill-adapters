from copy import deepcopy
import hashlib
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


class DatabaseMigrationContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.database = load_module(
            "database_migration_contract",
            "integrations/database-migration/scripts/database_contract.py",
        )
        cls.runner = load_module(
            "database_runner_contract",
            "packages/studio-runner/scripts/runner_contract.py",
        )

    def task(self) -> dict:
        task = {
            "id": "DB-001",
            "dependsOn": [],
            "scopeFiles": ["db/manifests/DB-001.json"],
            "acceptanceCriteria": [
                "table and field are applied and independently verified"
            ],
            "checks": ["database-provider verify DB-001"],
            "externalOnly": False,
            "executionRole": "database-schema-executor",
            "databaseMode": "migration-provider",
            "databaseCapabilities": ["tables", "fields"],
            "databaseScopes": ["public.app_"],
            "requiresApproval": True,
        }
        task["definitionHash"] = self.runner.compute_definition_hash(task)
        return task

    def mission(self) -> dict:
        return {
            "schemaVersion": 1,
            "explicitAuthorization": True,
            "mode": "full",
            "provider": "ralph-harness",
            "artifactMapHash": "a" * 64,
            "contractHash": "b" * 64,
            "engineHash": "c" * 64,
            "expectedGitHead": "d" * 40,
            "executionRole": "database-schema-executor",
            "databaseMode": "migration-provider",
            "databaseCapabilities": {
                name: (
                    "approval-required" if name in {"tables", "fields"} else "denied"
                )
                for name in CAPABILITIES
            },
            "databaseScopes": ["public.app_"],
            "requiresApproval": True,
            "executionPolicy": {
                "maxStoriesPerBatch": 2,
                "stopOn": ["retry", "deferred", "blocked", "paused"],
                "checks": {
                    "story": "focused",
                    "batch": ["manifest-order", "object-dependencies"],
                    "phase": ["full-tests", "security-review"],
                },
                "contractCache": {
                    "keyBy": ["artifactMapHash", "contractHash"]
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
                    "missingDisposableDatabase": "deferAffectedTasks"
                },
            },
            "limits": {
                "maxRounds": 2,
                "maxSeconds": 600,
                "maxCostUsd": 1.0,
                "allowedPaths": ["db/manifests/"],
                "network": "deny",
                "externalWrites": "deny",
            },
        }

    def manifest(self) -> dict:
        manifest = {
            "schemaVersion": 1,
            "manifestId": "MIG-DB-001",
            "taskId": "DB-001",
            "taskDefinitionHash": self.task()["definitionHash"],
            "providerId": "database-migration-provider",
            "connectionRef": "external-prod-primary",
            "baseSchemaHash": "e" * 64,
            "allowedScopes": ["public.app_"],
            "operations": [
                {
                    "id": "op-table",
                    "capability": "tables",
                    "action": "create",
                    "resource": "public.app_users",
                    "definition": {
                        "columns": [
                            {"name": "id", "type": "uuid", "nullable": False}
                        ]
                    },
                },
                {
                    "id": "op-field",
                    "capability": "fields",
                    "action": "add",
                    "resource": "public.app_users.email",
                    "definition": {"type": "text", "nullable": True},
                },
            ],
            "rollbackStrategy": "provider-transaction",
        }
        manifest["idempotencyKey"] = self.database.compute_idempotency_key(manifest)
        manifest["manifestHash"] = self.database.compute_manifest_hash(manifest)
        return manifest

    def approval(self, manifest: dict) -> dict:
        return {
            "schemaVersion": 1,
            "approvalId": "APR-001",
            "changeTicket": "CHANGE-001",
            "approvedByRef": "environment-owner-reviewers",
            "approvedAt": "2026-07-12T00:00:00Z",
            "manifestHash": manifest["manifestHash"],
            "scopeHash": self.database.compute_scope_hash(
                manifest["allowedScopes"]
            ),
            "capabilities": ["tables", "fields"],
            "connectionRef": manifest["connectionRef"],
        }

    def provider(self, **overrides: object) -> dict:
        provider = {
            "configured": True,
            "connectionRefs": ["external-prod-primary"],
            "credentialAccess": "provider-only",
            "arbitrarySql": False,
        }
        provider.update(overrides)
        return provider

    def apply_receipt(
        self, manifest: dict, approval: dict, operation_status: str = "applied"
    ) -> dict:
        operation_results = [
            {
                "operationId": operation["id"],
                "status": operation_status,
                "evidenceHash": hashlib.sha256(
                    ("apply-evidence:" + operation["id"]).encode("utf-8")
                ).hexdigest(),
            }
            for operation in manifest["operations"]
        ]
        receipt = {
            "schemaVersion": 1,
            "providerId": "database-migration-provider",
            "manifestHash": manifest["manifestHash"],
            "approvalId": approval["approvalId"],
            "idempotencyKey": manifest["idempotencyKey"],
            "connectionRef": manifest["connectionRef"],
            "operationResults": operation_results,
            "capabilityReport": self.database.build_capability_report(
                manifest,
                self.mission(),
                applied_operation_ids=[
                    operation["id"] for operation in manifest["operations"]
                ],
                verified_operation_ids=[],
            ),
            "rolledBack": False,
            "appliedAt": "2026-07-12T00:01:00Z",
        }
        receipt["providerReceiptHash"] = self.database.compute_receipt_hash(receipt)
        return receipt

    def verification_receipt(
        self, manifest: dict, apply_receipt: dict
    ) -> dict:
        operation_ids = [operation["id"] for operation in manifest["operations"]]
        verification = {
            "schemaVersion": 1,
            "manifestHash": manifest["manifestHash"],
            "applyReceiptHash": apply_receipt["providerReceiptHash"],
            "verifiedAt": "2026-07-12T00:02:00Z",
            "operationEvidence": [
                {
                    "operationId": operation_id,
                    "status": "verified",
                    "evidenceHash": hashlib.sha256(
                        ("verification-evidence:" + operation_id).encode("utf-8")
                    ).hexdigest(),
                }
                for operation_id in operation_ids
            ],
            "capabilityReport": self.database.build_capability_report(
                manifest,
                self.mission(),
                applied_operation_ids=operation_ids,
                verified_operation_ids=operation_ids,
            ),
        }
        verification["verificationReceiptHash"] = (
            self.database.compute_receipt_hash(verification)
        )
        return verification

    def test_valid_manifest_approval_apply_and_verify_state_chain(self) -> None:
        task = self.task()
        mission = self.mission()
        self.runner.validate_mission(mission)
        manifest = self.manifest()
        self.database.validate_manifest(manifest, task, mission)
        approval = self.approval(manifest)
        self.database.validate_approval(approval, manifest, mission)
        provider = self.provider()
        authorization = self.database.authorize_connection(provider, manifest, approval)
        self.assertTrue(authorization["authorized"])
        self.assertEqual(len(authorization["authorizationHash"]), 64)
        apply_receipt = self.apply_receipt(manifest, approval)
        self.assertEqual(
            self.database.validate_apply_receipt(
                apply_receipt, manifest, approval, mission, provider
            ),
            "schema_applied",
        )
        verification = self.verification_receipt(manifest, apply_receipt)
        self.assertEqual(
            self.database.validate_verification_receipt(
                verification, apply_receipt, manifest, approval, mission, provider
            ),
            "schema_verified",
        )
        state = "migration_authored"
        for event, expected in (
            ("manifest-validated", "validated"),
            ("approval-required", "awaiting_approval"),
            ("apply-succeeded", "schema_applied"),
            ("verify-succeeded", "schema_verified"),
        ):
            state = self.database.transition_state(state, event)
            self.assertEqual(state, expected)

    def test_manifest_drift_invalidates_approval(self) -> None:
        manifest = self.manifest()
        approval = self.approval(manifest)
        changed = deepcopy(manifest)
        changed["operations"][1]["definition"]["nullable"] = False
        changed["idempotencyKey"] = self.database.compute_idempotency_key(changed)
        changed["manifestHash"] = self.database.compute_manifest_hash(changed)
        with self.assertRaises(self.database.DatabaseApprovalError):
            self.database.validate_approval(approval, changed, self.mission())

    def test_task_or_mission_authority_drift_invalidates_manifest(self) -> None:
        manifest = self.manifest()
        task = self.task()
        changed_task = deepcopy(task)
        changed_task["databaseScopes"] = ["public.other_"]
        changed_task["definitionHash"] = self.runner.compute_definition_hash(
            changed_task
        )
        with self.assertRaises(self.database.DatabaseContractError):
            self.database.validate_manifest(
                manifest, changed_task, self.mission()
            )

        changed_mission = self.mission()
        changed_mission["databaseCapabilities"]["tables"] = "denied"
        with self.assertRaises(self.database.DatabaseContractError):
            self.database.validate_manifest(manifest, task, changed_mission)

    def test_raw_sql_out_of_scope_dml_and_drop_are_rejected(self) -> None:
        variants = []
        raw_sql = self.manifest()
        raw_sql["operations"][0]["definition"]["rawSql"] = "CREATE TABLE x"
        variants.append(raw_sql)
        out_of_scope = self.manifest()
        out_of_scope["operations"][0]["resource"] = "private.audit"
        variants.append(out_of_scope)
        dml = self.manifest()
        dml["operations"][0]["action"] = "insert"
        variants.append(dml)
        drop = self.manifest()
        drop["operations"][0]["action"] = "drop"
        variants.append(drop)
        for manifest in variants:
            manifest["idempotencyKey"] = self.database.compute_idempotency_key(
                manifest
            )
            manifest["manifestHash"] = self.database.compute_manifest_hash(manifest)
            with self.subTest(manifest=manifest["operations"][0]["action"]):
                with self.assertRaises(self.database.DatabaseContractError):
                    self.database.validate_manifest(
                        manifest, self.task(), self.mission()
                    )

    def test_environment_capability_action_matrix_allows_only_create_table_and_add_field(self) -> None:
        variants = []
        table_alter = self.manifest()
        table_alter["operations"][0]["action"] = "alter"
        variants.append(table_alter)
        field_rename = self.manifest()
        field_rename["operations"][1]["action"] = "rename"
        variants.append(field_rename)
        field_create = self.manifest()
        field_create["operations"][1]["action"] = "create"
        variants.append(field_create)
        for manifest in variants:
            manifest["idempotencyKey"] = self.database.compute_idempotency_key(
                manifest
            )
            manifest["manifestHash"] = self.database.compute_manifest_hash(manifest)
            with self.subTest(operation=manifest["operations"]):
                with self.assertRaises(self.database.DatabaseContractError):
                    self.database.validate_manifest(
                        manifest, self.task(), self.mission()
                    )

    def test_partial_application_never_becomes_schema_applied(self) -> None:
        manifest = self.manifest()
        approval = self.approval(manifest)
        receipt = self.apply_receipt(manifest, approval)
        receipt["operationResults"][1]["status"] = "failed"
        receipt["providerReceiptHash"] = self.database.compute_receipt_hash(receipt)
        with self.assertRaises(self.database.DatabaseEvidenceError):
            self.database.validate_apply_receipt(
                receipt, manifest, approval, self.mission(), self.provider()
            )

    def test_idempotent_unchanged_receipt_is_valid(self) -> None:
        manifest = self.manifest()
        approval = self.approval(manifest)
        receipt = self.apply_receipt(manifest, approval, operation_status="unchanged")
        self.assertEqual(
            self.database.validate_apply_receipt(
                receipt, manifest, approval, self.mission(), self.provider()
            ),
            "schema_applied",
        )

    def test_rollback_strategy_and_rolled_back_receipt_do_not_complete(self) -> None:
        manifest = self.manifest()
        missing = deepcopy(manifest)
        missing.pop("rollbackStrategy")
        missing["idempotencyKey"] = self.database.compute_idempotency_key(missing)
        missing["manifestHash"] = self.database.compute_manifest_hash(missing)
        with self.assertRaises(self.database.DatabaseContractError):
            self.database.validate_manifest(missing, self.task(), self.mission())

        approval = self.approval(manifest)
        receipt = self.apply_receipt(manifest, approval)
        receipt["rolledBack"] = True
        receipt["providerReceiptHash"] = self.database.compute_receipt_hash(receipt)
        with self.assertRaises(self.database.DatabaseEvidenceError):
            self.database.validate_apply_receipt(
                receipt, manifest, approval, self.mission(), self.provider()
            )

    def test_unauthorized_connection_is_rejected_without_credential_access(self) -> None:
        manifest = self.manifest()
        approval = self.approval(manifest)
        base = {
            "configured": True,
            "connectionRefs": [manifest["connectionRef"]],
            "credentialAccess": "provider-only",
            "arbitrarySql": False,
        }
        variants = {
            "not-configured": dict(base, configured=False),
            "unknown-reference": dict(base, connectionRefs=["external-other"]),
            "caller-credential-access": dict(base, credentialAccess="caller"),
            "arbitrary-sql": dict(base, arbitrarySql=True),
        }
        for name, provider in variants.items():
            with self.subTest(name=name):
                with self.assertRaises(self.database.DatabaseApprovalError):
                    self.database.authorize_connection(provider, manifest, approval)

    def test_missing_external_approval_blocks_connection_and_apply(self) -> None:
        manifest = self.manifest()
        valid_approval = self.approval(manifest)
        provider = {
            "configured": True,
            "connectionRefs": [manifest["connectionRef"]],
            "credentialAccess": "provider-only",
            "arbitrarySql": False,
        }
        with self.assertRaises(self.database.DatabaseApprovalError):
            self.database.authorize_connection(provider, manifest, {})

        receipt = self.apply_receipt(manifest, valid_approval)
        with self.assertRaises(self.database.DatabaseApprovalError):
            self.database.validate_apply_receipt(
                receipt, manifest, {}, self.mission(), self.provider()
            )

    def test_verification_rechecks_current_approval_and_provider_authorization(self) -> None:
        manifest = self.manifest()
        approval = self.approval(manifest)
        forged_apply = self.apply_receipt(manifest, approval)
        forged_apply["approvalId"] = "APR-FORGED"
        forged_apply["providerReceiptHash"] = self.database.compute_receipt_hash(
            forged_apply
        )
        verification = self.verification_receipt(manifest, forged_apply)
        with self.assertRaises(self.database.DatabaseEvidenceError):
            self.database.validate_verification_receipt(
                verification,
                forged_apply,
                manifest,
                approval,
                self.mission(),
                self.provider(),
            )

        valid_apply = self.apply_receipt(manifest, approval)
        valid_verification = self.verification_receipt(manifest, valid_apply)
        with self.assertRaises(self.database.DatabaseApprovalError):
            self.database.validate_verification_receipt(
                valid_verification,
                valid_apply,
                manifest,
                approval,
                self.mission(),
                self.provider(connectionRefs=["external-other"]),
            )

    def test_closed_database_validation_evidence_binds_every_terminal_proof(self) -> None:
        manifest = self.manifest()
        approval = self.approval(manifest)
        apply_receipt = self.apply_receipt(manifest, approval)
        verification = self.verification_receipt(manifest, apply_receipt)
        evidence = self.database.build_database_validation_evidence(
            self.task(),
            self.mission(),
            manifest,
            approval,
            self.provider(),
            apply_receipt,
            verification,
        )
        self.assertEqual(evidence["state"], "schema_verified")
        self.assertEqual(set(evidence["capabilityReport"]), set(CAPABILITIES))
        self.assertEqual(
            {item["operationId"] for item in evidence["operationEvidence"]},
            {operation["id"] for operation in manifest["operations"]},
        )
        self.assertEqual(
            self.database.validate_database_validation_evidence(evidence), evidence
        )
        package = self.runner.build_review_package(
            self.task(),
            "d" * 40,
            "1" * 64,
            "2" * 64,
            [
                {
                    "command": "database-provider verify DB-001",
                    "exitCode": 0,
                    "outputHash": "3" * 64,
                    "checkedAt": "2026-07-12T00:03:00Z",
                }
            ],
            executor_context_id="schema-executor-context",
            validator_context_id="fresh-database-validator-context",
            database_validation_evidence=evidence,
        )
        self.assertEqual(
            self.runner.validate_review_package(package)[
                "databaseValidationEvidence"
            ],
            evidence,
        )

        drifted = deepcopy(evidence)
        drifted["approvalBinding"]["approvalHash"] = "f" * 64
        drifted["evidenceHash"] = (
            self.database.compute_database_validation_evidence_hash(drifted)
        )
        with self.assertRaises(self.database.DatabaseEvidenceError):
            self.database.validate_database_validation_evidence(drifted)

        partial = deepcopy(evidence)
        partial["operationEvidence"][0]["verificationStatus"] = "partial"
        partial["evidenceHash"] = (
            self.database.compute_database_validation_evidence_hash(partial)
        )
        with self.assertRaises(self.database.DatabaseEvidenceError):
            self.database.validate_database_validation_evidence(partial)

    def test_database_provider_defaults_and_evidence_schema_are_closed(self) -> None:
        root = Path("integrations/database-migration")
        contract = json.loads(
            (root / "provider-contract.json").read_text(encoding="utf-8")
        )
        self.assertEqual(contract["capabilities"]["tables"], "approval-required")
        self.assertEqual(contract["capabilities"]["fields"], "approval-required")
        for capability in set(CAPABILITIES) - {"tables", "fields"}:
            self.assertEqual(contract["capabilities"][capability], "denied")
        self.assertEqual(
            contract["manifestPolicy"]["capabilityActionMatrix"]["tables"],
            ["create"],
        )
        self.assertEqual(
            contract["manifestPolicy"]["capabilityActionMatrix"]["fields"],
            ["add"],
        )
        schema_path = root / contract["schemas"]["databaseValidationEvidence"]
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            schema["properties"]["state"]["const"], "schema_verified"
        )
        task_template = json.loads(
            Path("packages/studio-runner/assets/database-schema-task.template.json")
            .read_text(encoding="utf-8")
        )
        self.assertEqual(task_template["minimumCheckLevel"], "story")
        self.assertNotIn("environmentRequirements", task_template)
        self.assertEqual(
            task_template["semanticConflictKeys"], ["db-object:public.app_"]
        )
        self.assertEqual(
            task_template["definitionHash"],
            self.runner.compute_definition_hash(task_template),
        )

    def test_approval_scope_capability_and_connection_drift_are_rejected(self) -> None:
        manifest = self.manifest()
        valid = self.approval(manifest)
        variants = {
            "scope": dict(valid, scopeHash="different-scope"),
            "capability": dict(valid, capabilities=["tables"]),
            "connection": dict(valid, connectionRef="external-other"),
        }
        for name, approval in variants.items():
            with self.subTest(name=name):
                with self.assertRaises(self.database.DatabaseApprovalError):
                    self.database.validate_approval(
                        approval, manifest, self.mission()
                    )

    def test_apply_and_verification_receipt_drift_are_rejected(self) -> None:
        manifest = self.manifest()
        approval = self.approval(manifest)
        valid_apply = self.apply_receipt(manifest, approval)

        wrong_approval = deepcopy(valid_apply)
        wrong_approval["approvalId"] = "APR-OTHER"
        wrong_approval["providerReceiptHash"] = self.database.compute_receipt_hash(
            wrong_approval
        )
        missing_capability = deepcopy(valid_apply)
        missing_capability["capabilityReport"].pop("views")
        missing_capability["providerReceiptHash"] = (
            self.database.compute_receipt_hash(missing_capability)
        )
        stale_hash = deepcopy(valid_apply)
        stale_hash["operationResults"][0]["evidenceHash"] = "changed"
        stale_hash["providerReceiptHash"] = self.database.compute_receipt_hash(
            stale_hash
        )
        for name, receipt in {
            "approval": wrong_approval,
            "capability-report": missing_capability,
            "receipt-hash": stale_hash,
        }.items():
            with self.subTest(name=name):
                with self.assertRaises(self.database.DatabaseEvidenceError):
                    self.database.validate_apply_receipt(
                        receipt, manifest, approval, self.mission(), self.provider()
                    )

        valid_verification = self.verification_receipt(manifest, valid_apply)
        wrong_apply = deepcopy(valid_verification)
        wrong_apply["applyReceiptHash"] = "different-apply"
        wrong_apply["verificationReceiptHash"] = (
            self.database.compute_receipt_hash(wrong_apply)
        )
        missing_operation = deepcopy(valid_verification)
        missing_operation["operationEvidence"].pop()
        missing_operation["verificationReceiptHash"] = (
            self.database.compute_receipt_hash(missing_operation)
        )
        stale_verification_hash = deepcopy(valid_verification)
        stale_verification_hash["operationEvidence"][0]["evidenceHash"] = "changed"
        stale_verification_hash["verificationReceiptHash"] = (
            self.database.compute_receipt_hash(stale_verification_hash)
        )
        for name, receipt in {
            "apply-binding": wrong_apply,
            "operation-coverage": missing_operation,
            "receipt-hash": stale_verification_hash,
        }.items():
            with self.subTest(name=name):
                with self.assertRaises(self.database.DatabaseEvidenceError):
                    self.database.validate_verification_receipt(
                        receipt,
                        valid_apply,
                        manifest,
                        approval,
                        self.mission(),
                        self.provider(),
                    )

    def test_manifest_rejects_credential_material_and_connection_uris(self) -> None:
        variants = []
        credential = self.manifest()
        credential_key = "".join(("pass", "word"))
        credential["operations"][0]["definition"][credential_key] = "fixture-only"
        variants.append(credential)
        connection_uri = self.manifest()
        connection_uri["operations"][0]["definition"]["endpoint"] = (
            "://".join(("postgresql", "fixture.invalid/example"))
        )
        variants.append(connection_uri)
        for manifest in variants:
            manifest["idempotencyKey"] = self.database.compute_idempotency_key(
                manifest
            )
            manifest["manifestHash"] = self.database.compute_manifest_hash(manifest)
            with self.assertRaises(self.database.DatabaseContractError):
                self.database.validate_manifest(
                    manifest, self.task(), self.mission()
                )

    def test_database_state_machine_rejects_skips_and_reentry(self) -> None:
        for state, event in (
            ("migration_authored", "apply-succeeded"),
            ("validated", "verify-succeeded"),
            ("awaiting_approval", "verify-succeeded"),
            ("schema_applied", "approval-required"),
            ("schema_verified", "verify-succeeded"),
        ):
            with self.subTest(state=state, event=event):
                with self.assertRaises(self.database.DatabaseStateError):
                    self.database.transition_state(state, event)

    def test_capability_report_has_all_environment_permission_categories(self) -> None:
        manifest = self.manifest()
        report = self.database.build_capability_report(
            manifest,
            self.mission(),
            applied_operation_ids=[],
            verified_operation_ids=[],
        )
        self.assertEqual(set(report), set(CAPABILITIES))
        self.assertEqual(report["tables"]["status"], "awaiting_approval")
        self.assertEqual(report["indexes"]["status"], "denied")

    def test_database_checks_are_layered_without_replaying_every_story(self) -> None:
        manifest = self.manifest()
        operation_ids = [operation["id"] for operation in manifest["operations"]]

        story = self.database.build_database_check_plan(
            manifest,
            paired_operation_ids=operation_ids,
            batch_boundary=False,
            phase_boundary=False,
            disposable_database_available=False,
        )
        self.assertEqual(
            story["story"],
            [
                "manifest-contract",
                "forbidden-operation-scan",
                "operation-test-pairing",
            ],
        )
        self.assertEqual(story["batch"], [])
        self.assertEqual(story["phase"], [])
        self.assertEqual(story["deferred"], [])

        batch = self.database.build_database_check_plan(
            manifest,
            paired_operation_ids=operation_ids,
            batch_boundary=True,
            phase_boundary=False,
            disposable_database_available=False,
        )
        self.assertEqual(
            batch["batch"],
            [
                "manifest-order",
                "object-dependencies",
                "function-signatures",
            ],
        )
        self.assertEqual(batch["phase"], [])

        phase_without_database = self.database.build_database_check_plan(
            manifest,
            paired_operation_ids=operation_ids,
            batch_boundary=True,
            phase_boundary=True,
            disposable_database_available=False,
        )
        self.assertEqual(phase_without_database["phase"], [])
        self.assertEqual(
            phase_without_database["deferred"],
            [
                "empty-database-replay",
                "rls-runtime-verification",
                "concurrency-verification",
                "rollback-drill",
            ],
        )

        phase_with_database = self.database.build_database_check_plan(
            manifest,
            paired_operation_ids=operation_ids,
            batch_boundary=True,
            phase_boundary=True,
            disposable_database_available=True,
        )
        self.assertEqual(phase_with_database["deferred"], [])
        self.assertEqual(
            phase_with_database["phase"],
            phase_without_database["deferred"],
        )

    def test_database_story_check_requires_a_test_pair_for_every_operation(self) -> None:
        manifest = self.manifest()
        with self.assertRaises(self.database.DatabaseEvidenceError):
            self.database.build_database_check_plan(
                manifest,
                paired_operation_ids=["op-table"],
                batch_boundary=False,
                phase_boundary=False,
                disposable_database_available=False,
            )


if __name__ == "__main__":
    unittest.main()
