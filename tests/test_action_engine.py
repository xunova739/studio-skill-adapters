import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from module_loader import REPO_ROOT, load_module


class ActionEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "studio_action",
            "packages/autonomous-studio/scripts/studio_action.py",
        )

    def test_existing_contract_root_is_reused_without_docs_duplication(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".planning").mkdir()
            (root / ".planning" / "prd.md").write_text("# PRD\n", encoding="utf-8")
            (root / ".planning" / "tasks.json").write_text(
                '{"tasks": []}\n', encoding="utf-8"
            )
            (root / ".specs").mkdir()
            (root / ".specs" / "architecture.md").write_text(
                "# Architecture\n", encoding="utf-8"
            )

            artifact_map = self.module.discover_artifact_map(root)

            self.assertEqual(artifact_map["authority_root"], ".")
            self.assertEqual(
                artifact_map["artifacts"]["product"]["path"], ".planning/prd.md"
            )
            self.assertEqual(
                artifact_map["artifacts"]["tasks"]["path"], ".planning/tasks.json"
            )
            self.assertFalse((root / "docs").exists())

    def test_two_editable_task_sources_are_rejected(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "docs" / "TASKS.md").write_text("# Tasks\n", encoding="utf-8")
            (root / ".studio").mkdir()
            (root / ".studio" / "tasks.json").write_text(
                '{"tasks": []}\n', encoding="utf-8"
            )

            with self.assertRaises(self.module.ContractError):
                self.module.discover_artifact_map(root)

    def test_explicit_artifact_map_declares_machine_source_and_projection(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / "contracts").mkdir()
            (root / "docs").mkdir()
            (root / "docs/PRD.md").write_text("# PRD\n", encoding="utf-8")
            (root / "docs/ARCHITECTURE.md").write_text(
                "# Architecture\n", encoding="utf-8"
            )
            (root / "contracts/tasks.json").write_text(
                '{"schemaVersion": 1, "tasks": []}\n', encoding="utf-8"
            )
            (root / "docs/TASKS.md").write_text(
                "<!-- generated projection; do not edit -->\n", encoding="utf-8"
            )
            (root / ".studio/artifact-map.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "authorityRoot": ".",
                        "conflictPolicy": "fail-and-report",
                        "artifacts": [
                            {
                                "kind": "product",
                                "path": "docs/PRD.md",
                                "editable": True,
                            },
                            {
                                "kind": "architecture",
                                "path": "docs/ARCHITECTURE.md",
                                "editable": True,
                            },
                            {
                                "kind": "tasks",
                                "path": "contracts/tasks.json",
                                "editable": True,
                            },
                            {
                                "kind": "tasks-human-projection",
                                "path": "docs/TASKS.md",
                                "editable": False,
                                "generatedFrom": "contracts/tasks.json",
                            },
                        ],
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            artifact_map = self.module.discover_artifact_map(root)

            self.assertEqual(
                artifact_map["artifacts"]["tasks"]["path"], "contracts/tasks.json"
            )
            self.assertEqual(
                artifact_map["artifacts"]["tasks"]["projections"], ["docs/TASKS.md"]
            )

    def test_repository_root_uses_contract_tasks_as_canonical_source(self) -> None:
        artifact_map = self.module.discover_artifact_map(REPO_ROOT)

        self.assertEqual(artifact_map["source"], ".studio/artifact-map.json")
        self.assertEqual(
            artifact_map["artifacts"]["tasks"]["path"], "contracts/tasks.json"
        )
        self.assertTrue(artifact_map["artifacts"]["tasks"]["editable"])
        self.assertEqual(
            artifact_map["artifacts"]["tasks"]["projections"], ["docs/TASKS.md"]
        )

    def test_default_inspect_is_read_only_and_selects_one_action(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            before = sorted(path.relative_to(root) for path in root.rglob("*"))

            decision = self.module.decide_action(
                {
                    "requested_action": None,
                    "explicit": False,
                    "spec_approved": False,
                }
            )
            artifact_map = self.module.discover_artifact_map(root)

            after = sorted(path.relative_to(root) for path in root.rglob("*"))
            self.assertEqual(decision, "inspect")
            self.assertEqual(before, after)
            self.assertEqual(
                artifact_map["artifacts"]["product"]["path"], "docs/PRD.md"
            )

    def test_side_effect_action_requires_explicit_request(self) -> None:
        artifact_map = {
            "schema_version": 1,
            "authority_root": ".",
            "artifacts": {},
        }
        with self.assertRaises(self.module.ContractError):
            self.module.validate_action_request(
                {"action": "bootstrap-full", "explicit": False}, artifact_map
            )

    def test_finalize_requires_structured_fresh_evidence(self) -> None:
        artifact_map = {
            "schema_version": 1,
            "authority_root": ".",
            "artifacts": {},
        }
        with self.assertRaises(self.module.ContractError):
            self.module.validate_action_request(
                {"action": "finalize", "explicit": True, "evidence": {}},
                artifact_map,
            )

    def test_definition_drift_invalidates_downstream_evidence(self) -> None:
        statuses = {"task-a": "passed", "task-b": "passed"}
        result = self.module.invalidate_downstream(
            "old-definition", "new-definition", statuses
        )
        self.assertEqual(result, {"task-a": "invalidated", "task-b": "invalidated"})

    def test_discovery_can_precede_product_specification(self) -> None:
        self.assertIn("discover", self.module.ACTIONS)
        self.assertIn("inspect", self.module.ACTION_PREDECESSORS["discover"])
        self.assertIn("discover", self.module.ACTION_PREDECESSORS["specify"])

    def test_project_state_write_is_compare_and_swap(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            current = {
                "schema_version": 1,
                "revision": 0,
                "artifact_map_hash": "map-a",
                "last_action": "inspect",
            }
            current_hash = self.module.write_project_state(root, None, current)
            loaded = json.loads(
                (root / ".studio" / "project-state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(loaded["revision"], 0)

            next_state = dict(current, revision=1, last_action="specify")
            with self.assertRaises(self.module.ContractError):
                self.module.write_project_state(root, "wrong-hash", next_state)

            current_hash = self.module.write_project_state(
                root, current_hash, next_state
            )
            illegal_jump = dict(next_state, revision=2, last_action="finalize")
            with self.assertRaises(self.module.ContractError):
                self.module.write_project_state(root, current_hash, illegal_jump)
            loaded = json.loads(
                (root / ".studio" / "project-state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(loaded["last_action"], "specify")

    def test_workflow_weight_uses_the_lightest_sufficient_contract(self) -> None:
        cases = (
            (
                {
                    "changeKind": "single-file-bug",
                    "scopeFileCount": 1,
                    "hasAuthoritativeContract": True,
                    "contractChange": False,
                    "highRisk": False,
                    "explicitContinuousRun": False,
                    "databaseSchemaChange": False,
                    "businessBoundaryChange": False,
                    "singleBusinessModule": True,
                    "researchQuestionIds": [],
                },
                "lite",
            ),
            (
                {
                    "changeKind": "small-direct-change",
                    "scopeFileCount": 1,
                    "hasAuthoritativeContract": True,
                    "contractChange": False,
                    "highRisk": False,
                    "explicitContinuousRun": False,
                    "databaseSchemaChange": False,
                    "businessBoundaryChange": False,
                    "singleBusinessModule": True,
                    "researchQuestionIds": [],
                },
                "lite",
            ),
            (
                {
                    "changeKind": "new-requirement",
                    "scopeFileCount": 0,
                    "hasAuthoritativeContract": False,
                    "contractChange": True,
                    "highRisk": False,
                    "explicitContinuousRun": False,
                    "databaseSchemaChange": False,
                    "businessBoundaryChange": True,
                    "singleBusinessModule": False,
                    "researchQuestionIds": [],
                },
                "standard",
            ),
            (
                {
                    "changeKind": "existing-spec",
                    "scopeFileCount": 3,
                    "hasAuthoritativeContract": True,
                    "contractChange": False,
                    "highRisk": False,
                    "explicitContinuousRun": False,
                    "databaseSchemaChange": False,
                    "businessBoundaryChange": False,
                    "singleBusinessModule": False,
                    "researchQuestionIds": [],
                },
                "standard",
            ),
            (
                {
                    "changeKind": "long-chain",
                    "scopeFileCount": 20,
                    "hasAuthoritativeContract": True,
                    "contractChange": False,
                    "highRisk": False,
                    "explicitContinuousRun": True,
                    "databaseSchemaChange": False,
                    "businessBoundaryChange": True,
                    "singleBusinessModule": False,
                    "researchQuestionIds": [],
                },
                "full",
            ),
            (
                {
                    "changeKind": "schema-migration",
                    "scopeFileCount": 1,
                    "hasAuthoritativeContract": True,
                    "contractChange": False,
                    "highRisk": True,
                    "explicitContinuousRun": False,
                    "databaseSchemaChange": True,
                    "businessBoundaryChange": True,
                    "singleBusinessModule": True,
                    "researchQuestionIds": [],
                },
                "full",
            ),
            (
                {
                    "changeKind": "small-direct-change",
                    "scopeFileCount": 3,
                    "hasAuthoritativeContract": True,
                    "contractChange": False,
                    "highRisk": False,
                    "explicitContinuousRun": False,
                    "databaseSchemaChange": False,
                    "businessBoundaryChange": False,
                    "singleBusinessModule": True,
                    "researchQuestionIds": [],
                },
                "lite",
            ),
            (
                {
                    "changeKind": "single-file-bug",
                    "scopeFileCount": 1,
                    "hasAuthoritativeContract": True,
                    "contractChange": False,
                    "highRisk": False,
                    "explicitContinuousRun": False,
                    "databaseSchemaChange": False,
                    "businessBoundaryChange": True,
                    "singleBusinessModule": True,
                    "researchQuestionIds": [],
                },
                "standard",
            ),
        )
        for context, expected in cases:
            with self.subTest(change_kind=context["changeKind"]):
                self.assertEqual(
                    self.module.select_workflow_weight(context), expected
                )

        missing_boundary = dict(cases[0][0])
        del missing_boundary["businessBoundaryChange"]
        with self.assertRaisesRegex(
            self.module.ContractError, "businessBoundaryChange"
        ):
            self.module.select_workflow_weight(missing_boundary)


if __name__ == "__main__":
    unittest.main()
