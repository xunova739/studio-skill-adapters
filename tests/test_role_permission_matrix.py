from __future__ import annotations

import copy
import unittest

from module_loader import load_module


H = {
    name: (name[0] * 64)
    for name in ("a", "b", "c", "d", "e", "f", "1", "2", "3")
}


class RolePermissionMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.protocol = load_module(
            "studio_runner_role_protocol",
            "packages/studio-runner/scripts/role_protocol.py",
        )

    def full_contract(self, *, research: bool = False) -> dict:
        questions = ["RQ-001"] if research else []
        input_hashes = {
            "specify": H["a"],
            "freeze": H["b"],
            "prepare-change": H["c"],
            "execute-one": H["d"],
            "verify": H["e"],
            "commit-product": H["f"],
            "commit-metadata": H["1"],
            "finalize": H["2"],
        }
        context_ids = {
            "planner": "ctx-planner",
            "executor": "ctx-executor",
            "validator": "ctx-validator-fresh",
            "coordinator": "ctx-coordinator",
        }
        research_paths = []
        if research:
            input_hashes["research"] = H["3"]
            context_ids["researcher"] = "ctx-researcher"
            research_paths = ["docs/RESEARCH.md"]
        return self.protocol.build_role_contract(
            "full",
            task_id="ROLE-001",
            task_scope_files=["src/app.py", "tests/test_app.py"],
            planner_artifact_paths=[
                "docs/PRD.md",
                "docs/ARCHITECTURE.md",
                "contracts/tasks.json",
            ],
            research_artifact_paths=research_paths,
            validator_sandbox_roots=[".studio/validator-sandbox/"],
            validator_verdict_paths=[".studio/verdicts/ROLE-001.json"],
            coordinator_metadata_paths=[
                ".project-control/changes/ROLE-001.md",
                ".project-control/receipts/ROLE-001.json",
            ],
            research_question_ids=questions,
            required_machine_checks=["python -m unittest tests.test_app"],
            context_ids=context_ids,
            input_artifact_hashes=input_hashes,
            execution_role="code-executor",
            database_mode="none",
            database_capabilities=[],
            database_scopes=[],
            requires_approval=False,
        )

    def schema_contract(self, **overrides: object) -> dict:
        code = self.full_contract()
        kwargs = {
            "task_id": "DB-ROLE-001",
            "task_scope_files": ["db/manifests/DB-ROLE-001.json"],
            "planner_artifact_paths": code["plannerArtifactPaths"],
            "research_artifact_paths": [],
            "validator_sandbox_roots": code["validatorSandboxRoots"],
            "validator_verdict_paths": [
                ".studio/verdicts/DB-ROLE-001.json"
            ],
            "coordinator_metadata_paths": [
                ".project-control/changes/DB-ROLE-001.md",
                ".project-control/receipts/DB-ROLE-001.json",
            ],
            "research_question_ids": [],
            "required_machine_checks": [
                "database-provider validate DB-ROLE-001"
            ],
            "context_ids": code["contextIds"],
            "input_artifact_hashes": code["inputArtifactHashes"],
            "execution_role": "database-schema-executor",
            "database_mode": "migration-provider",
            "database_capabilities": ["tables", "fields"],
            "database_scopes": ["public.app_"],
            "requires_approval": True,
        }
        kwargs.update(overrides)
        return self.protocol.build_role_contract("full", **kwargs)

    def event(
        self,
        contract: dict,
        action: str,
        *,
        status: str = "completed",
        paths: list[str] | None = None,
        role: str | None = None,
        overrides: dict | None = None,
    ) -> dict:
        role_by_action = {
            "specify": "planner",
            "research": "researcher",
            "freeze": "planner",
            "prepare-change": "coordinator",
            "execute-one": "executor",
            "verify": "validator",
            "commit-product": "coordinator",
            "commit-metadata": "coordinator",
            "finalize": "coordinator",
        }
        selected_role = role or role_by_action[action]
        default_paths = {
            "specify": ["docs/PRD.md"],
            "research": ["docs/RESEARCH.md"],
            "freeze": ["contracts/tasks.json"],
            "prepare-change": [".project-control/changes/ROLE-001.md"],
            "execute-one": ["src/app.py"],
            "verify": [".studio/verdicts/ROLE-001.json"],
            "commit-product": ["src/app.py"],
            "commit-metadata": [".project-control/receipts/ROLE-001.json"],
            "finalize": [".project-control/changes/ROLE-001.md"],
        }
        kwargs = {
            "event_id": f"event-{action}",
            "role": selected_role,
            "action": action,
            "status": status,
            "context_id": contract["contextIds"].get(selected_role, "ctx-invalid"),
            "input_artifact_hash": contract["inputArtifactHashes"].get(
                action, H["a"]
            ),
            "paths": default_paths[action] if paths is None else paths,
        }
        if action == "research":
            kwargs["research_question_ids"] = contract["researchQuestionIds"]
        if action == "verify":
            kwargs.update(
                {
                    "machine_checks": [
                        {
                            "command": contract["requiredMachineChecks"][0],
                            "exitCode": 0,
                            "outputHash": H["3"],
                        }
                    ],
                    "isolated_context": True,
                    "product_source_read_only": True,
                    "executor_context_id": contract["contextIds"]["executor"],
                    "tracked_product_before_hash": H["f"],
                    "tracked_product_after_hash": H["f"],
                }
            )
        if overrides:
            kwargs.update(overrides)
        return self.protocol.build_role_event(contract, **kwargs)

    def test_lite_and_standard_do_not_create_role_events_or_runtime_ledger(self) -> None:
        for weight in ("lite", "standard"):
            with self.subTest(weight=weight):
                contract = self.protocol.build_role_contract(
                    weight,
                    task_id="ignored",
                    research_question_ids=["RQ-ignored"],
                )
                self.assertEqual(contract["roleEvents"], [])
                self.assertNotIn("runtimeLedger", contract)
                self.assertEqual(self.protocol.plan_role_events(contract), [])
                self.assertIsNone(self.protocol.initial_role_state(contract))
                self.assertIsNone(self.protocol.validate_role_stream(contract, []))

    def test_full_plan_contains_hash_bound_roles_and_optional_researcher(self) -> None:
        for research, expected_actions in (
            (
                False,
                [
                    "specify",
                    "freeze",
                    "prepare-change",
                    "execute-one",
                    "verify",
                    "commit-product",
                    "commit-metadata",
                    "finalize",
                ],
            ),
            (
                True,
                [
                    "specify",
                    "research",
                    "freeze",
                    "prepare-change",
                    "execute-one",
                    "verify",
                    "commit-product",
                    "commit-metadata",
                    "finalize",
                ],
            ),
        ):
            with self.subTest(research=research):
                contract = self.full_contract(research=research)
                plan = self.protocol.plan_role_events(contract)
                self.assertEqual([item["action"] for item in plan], expected_actions)
                self.assertTrue(all(item["inputArtifactHash"] for item in plan))
                self.assertTrue(all(item["status"] == "planned" for item in plan))
                self.assertTrue(all(item["taskId"] == "ROLE-001" for item in plan))
                self.assertEqual(
                    any(item["role"] == "researcher" for item in plan), research
                )
                self.assertNotIn("runtimeLedger", contract)

    def test_researcher_presence_is_bound_to_research_question_ids(self) -> None:
        invalid_cases = (
            {"context_ids": {"researcher": "ctx-researcher"}},
            {"research_artifact_paths": ["docs/RESEARCH.md"]},
            {"input_artifact_hashes": {"research": H["3"]}},
        )
        base = self.full_contract()
        for patch in invalid_cases:
            with self.subTest(patch=patch):
                kwargs = {
                    "task_id": base["taskId"],
                    "task_scope_files": base["taskScopeFiles"],
                    "planner_artifact_paths": base["plannerArtifactPaths"],
                    "research_artifact_paths": base["researchArtifactPaths"],
                    "validator_sandbox_roots": base["validatorSandboxRoots"],
                    "validator_verdict_paths": base["validatorVerdictPaths"],
                    "coordinator_metadata_paths": base[
                        "coordinatorMetadataPaths"
                    ],
                    "research_question_ids": [],
                    "required_machine_checks": base["requiredMachineChecks"],
                    "context_ids": dict(base["contextIds"]),
                    "input_artifact_hashes": dict(base["inputArtifactHashes"]),
                    "execution_role": base["executionRole"],
                    "database_mode": base["databaseMode"],
                    "database_capabilities": base["databaseCapabilities"],
                    "database_scopes": base["databaseScopes"],
                    "requires_approval": base["requiresApproval"],
                }
                for key, value in patch.items():
                    if key in ("context_ids", "input_artifact_hashes"):
                        kwargs[key].update(value)
                    else:
                        kwargs[key] = value
                with self.assertRaises(self.protocol.RoleProtocolError):
                    self.protocol.build_role_contract("full", **kwargs)
        with self.assertRaises(self.protocol.RoleProtocolError):
            self.event(self.full_contract(), "research", status="completed")

    def test_planner_and_researcher_cannot_write_product(self) -> None:
        contract = self.full_contract(research=True)
        cases = (
            ("specify", "planner"),
            ("research", "researcher"),
            ("freeze", "planner"),
        )
        for action, role in cases:
            with self.subTest(action=action, role=role):
                with self.assertRaises(self.protocol.RoleProtocolError):
                    self.event(contract, action, paths=["src/app.py"])

    def test_executor_is_limited_to_task_scope_and_cannot_self_pass_or_publish(self) -> None:
        contract = self.full_contract()
        valid = self.event(
            contract,
            "execute-one",
            status="candidate_ready",
            paths=["src/app.py", "tests/test_app.py"],
        )
        self.assertEqual(valid["status"], "candidate_ready")
        invalid_cases = (
            {"action": "execute-one", "status": "PASS", "paths": ["src/app.py"]},
            {
                "action": "execute-one",
                "status": "candidate_ready",
                "paths": ["src/outside.py"],
            },
            {
                "action": "finalize",
                "status": "completed",
                "paths": [".project-control/changes/ROLE-001.md"],
            },
        )
        for case in invalid_cases:
            with self.subTest(case=case):
                with self.assertRaises(self.protocol.RoleProtocolError):
                    self.event(
                        contract,
                        case["action"],
                        role="executor",
                        status=case["status"],
                        paths=case["paths"],
                    )
        with self.assertRaises(self.protocol.RoleProtocolError):
            self.protocol.validate_role_action(
                contract,
                role="executor",
                action="publish",
                context_id=contract["contextIds"]["executor"],
                paths=[],
            )

    def test_schema_executor_is_a_distinct_manifest_only_execution_role(self) -> None:
        contract = self.schema_contract()
        self.assertEqual(contract["executionRole"], "database-schema-executor")
        self.assertEqual(contract["databaseMode"], "migration-provider")
        self.assertTrue(contract["requiresApproval"])
        self.assertTrue(
            all(
                event["executionRole"] == "database-schema-executor"
                and event["databaseMode"] == "migration-provider"
                for event in self.protocol.plan_role_events(contract)
            )
        )
        event = self.event(
            contract,
            "execute-one",
            status="candidate_ready",
            paths=["db/manifests/DB-ROLE-001.json"],
        )
        self.assertEqual(event["executionRole"], "database-schema-executor")

        invalid_contracts = (
            {"task_scope_files": ["src/product.py"]},
            {"task_scope_files": ["migrations/001.sql"]},
            {"database_mode": "none"},
            {"database_capabilities": ["indexes"]},
            {"database_scopes": []},
            {"requires_approval": False},
            {
                "required_machine_checks": [
                    "database-provider apply DB-ROLE-001"
                ]
            },
            {"required_machine_checks": ["psql external-prod-primary"]},
        )
        for overrides in invalid_contracts:
            with self.subTest(overrides=overrides):
                with self.assertRaises(self.protocol.RoleProtocolError):
                    self.schema_contract(**overrides)

    def test_schema_executor_cannot_apply_commit_or_drift_into_code_executor(self) -> None:
        contract = self.schema_contract()
        for action in ("database-migration-apply", "commit-product", "finalize"):
            with self.subTest(action=action):
                with self.assertRaises(self.protocol.RoleProtocolError):
                    self.protocol.validate_role_action(
                        contract,
                        role="executor",
                        action=action,
                        context_id=contract["contextIds"]["executor"],
                        paths=["db/manifests/DB-ROLE-001.json"],
                    )
        event = self.event(
            contract,
            "execute-one",
            status="candidate_ready",
            paths=["db/manifests/DB-ROLE-001.json"],
        )
        event["executionRole"] = "code-executor"
        with self.assertRaises(self.protocol.RoleProtocolError):
            self.protocol.validate_role_event(contract, event)

    def test_validator_pass_requires_fresh_read_only_context_and_machine_checks(self) -> None:
        contract = self.full_contract()
        valid = self.event(contract, "verify", status="PASS")
        self.assertEqual(valid["status"], "PASS")
        invalid_overrides = (
            {"machine_checks": []},
            {
                "machine_checks": [
                    {
                        "command": contract["requiredMachineChecks"][0],
                        "exitCode": 1,
                        "outputHash": H["3"],
                    }
                ]
            },
            {"isolated_context": False},
            {"product_source_read_only": False},
            {"executor_context_id": contract["contextIds"]["validator"]},
            {"tracked_product_after_hash": H["a"]},
        )
        for overrides in invalid_overrides:
            with self.subTest(overrides=overrides):
                with self.assertRaises(self.protocol.RoleProtocolError):
                    self.event(
                        contract,
                        "verify",
                        status="PASS",
                        overrides=overrides,
                    )
        with self.assertRaises(self.protocol.RoleProtocolError):
            self.event(contract, "verify", status="PASS", paths=["src/app.py"])

    def test_contract_rejects_same_executor_and_validator_context(self) -> None:
        valid = self.full_contract()
        contexts = dict(valid["contextIds"])
        contexts["validator"] = contexts["executor"]
        with self.assertRaises(self.protocol.RoleProtocolError):
            self.protocol.build_role_contract(
                "full",
                task_id=valid["taskId"],
                task_scope_files=valid["taskScopeFiles"],
                planner_artifact_paths=valid["plannerArtifactPaths"],
                research_artifact_paths=[],
                validator_sandbox_roots=valid["validatorSandboxRoots"],
                validator_verdict_paths=valid["validatorVerdictPaths"],
                coordinator_metadata_paths=valid["coordinatorMetadataPaths"],
                research_question_ids=[],
                required_machine_checks=valid["requiredMachineChecks"],
                context_ids=contexts,
                input_artifact_hashes=valid["inputArtifactHashes"],
                execution_role=valid["executionRole"],
                database_mode=valid["databaseMode"],
                database_capabilities=valid["databaseCapabilities"],
                database_scopes=valid["databaseScopes"],
                requires_approval=valid["requiresApproval"],
            )

    def test_only_coordinator_can_finalize_and_commit_metadata(self) -> None:
        contract = self.full_contract()
        for action, paths in (
            ("commit-product", ["src/app.py"]),
            ("commit-metadata", [".project-control/receipts/ROLE-001.json"]),
            ("finalize", [".project-control/changes/ROLE-001.md"]),
        ):
            with self.subTest(action=action):
                self.event(contract, action, status="completed", paths=paths)
                with self.assertRaises(self.protocol.RoleProtocolError):
                    self.event(
                        contract,
                        action,
                        role="executor",
                        status="completed",
                        paths=paths,
                    )
        with self.assertRaises(self.protocol.RoleProtocolError):
            self.event(
                contract,
                "commit-metadata",
                paths=["docs/not-authorized.md"],
            )

    def test_valid_role_stream_reaches_completed_and_retry_returns_to_executor(self) -> None:
        contract = self.full_contract()
        actions = (
            ("specify", "completed"),
            ("freeze", "completed"),
            ("prepare-change", "completed"),
            ("execute-one", "candidate_ready"),
            ("verify", "RETRY"),
            ("execute-one", "candidate_ready"),
            ("verify", "PASS"),
            ("commit-product", "completed"),
            ("commit-metadata", "completed"),
            ("finalize", "completed"),
        )
        events = [self.event(contract, action, status=status) for action, status in actions]
        for index, event in enumerate(events):
            event["eventId"] = f"event-{index}"
        self.assertEqual(
            self.protocol.validate_role_stream(contract, events), "completed"
        )

    def test_hash_status_action_and_order_drift_fail_closed(self) -> None:
        contract = self.full_contract()
        cases = []
        wrong_hash = self.event(contract, "specify")
        wrong_hash["inputArtifactHash"] = H["3"]
        cases.append([wrong_hash])

        wrong_status = self.event(contract, "specify")
        wrong_status["status"] = "PASS"
        cases.append([wrong_status])

        unknown_action = copy.deepcopy(self.event(contract, "specify"))
        unknown_action["action"] = "publish"
        cases.append([unknown_action])

        out_of_order = [
            self.event(contract, "execute-one", status="candidate_ready")
        ]
        cases.append(out_of_order)

        for events in cases:
            with self.subTest(events=events):
                with self.assertRaises(self.protocol.RoleProtocolError):
                    self.protocol.validate_role_stream(contract, events)


if __name__ == "__main__":
    unittest.main()
