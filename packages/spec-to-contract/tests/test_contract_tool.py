from __future__ import annotations

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SCRIPT = Path(__file__).parents[1] / "scripts" / "contract_tool.py"
SPEC = importlib.util.spec_from_file_location("contract_tool", SCRIPT)
assert SPEC and SPEC.loader
contract_tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(contract_tool)


def base_task() -> dict:
    return {
        "id": "TASK-001",
        "title": "Persist one approved setting",
        "sourceRefs": ["prd.md#US-001"],
        "dependsOn": [],
        "scopeFiles": ["src/feature.ts"],
        "acceptanceCriteria": [
            "Given an authorized owner, when the setting is saved, then refresh returns the new value and a failed save leaves the prior value unchanged"
        ],
        "checks": ["npm run test -- feature"],
        "mustNot": ["Do not change unrelated settings"],
        "actors": {"allowed": ["owner"], "forbidden": ["viewer"]},
        "stateTransitions": [],
        "writes": ["settings.current_value"],
        "sideEffects": ["audit_event"],
        "semanticConflictKeys": ["shared-type:settings-contract"],
        "executionRole": "code-executor",
        "environmentMode": "none",
        "databaseCapabilities": [],
        "databaseScopes": [],
        "externalOnly": False,
        "requiresApproval": False,
        "minimumCheckLevel": "story",
        "definitionHash": "0" * 64,
    }


def architecture_contract() -> dict:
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


class ContractToolTest(unittest.TestCase):
    def project(self) -> tuple[tempfile.TemporaryDirectory, Path]:
        temporary = tempfile.TemporaryDirectory()
        root = Path(temporary.name)
        (root / "prd.md").write_text("# PRD\n\n## US-001\n", encoding="utf-8")
        (root / "architecture.md").write_text(
            "\n".join(
                [
                    "# Architecture",
                    "PAGE-SETTINGS",
                    "PAGE-AUDIT",
                    "FLOW-SETTINGS-UPDATE",
                    "CAP-SETTINGS-EDIT",
                    "CAP-AUDIT-READ",
                    "CAP-AUDIT-PRIMARY-MERGE",
                    "INV-SETTINGS-SEPARATE",
                ]
            ),
            encoding="utf-8",
        )
        (root / "src").mkdir()
        (root / "src/feature.ts").write_text("export {};\n", encoding="utf-8")
        return temporary, root

    def contract(self) -> dict:
        return {
            "schemaVersion": 1,
            "sourceArtifacts": [
                {"kind": "prd", "path": "prd.md", "sha256": "0" * 64},
                {"kind": "architecture", "path": "architecture.md", "sha256": "0" * 64},
            ],
            "tasks": [base_task()],
        }

    def test_stamp_and_validate_bind_source_and_task_hash(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        stamped = contract_tool._stamp(self.contract(), root)
        summary = contract_tool._validate_contract(stamped, root, check_hash=True)
        self.assertEqual(summary["tasks"], 1)
        self.assertNotEqual(stamped["sourceArtifacts"][0]["sha256"], "0" * 64)
        self.assertNotEqual(stamped["tasks"][0]["definitionHash"], "0" * 64)

    def test_missing_source_anchor_fails_closed(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        contract["tasks"][0]["sourceRefs"] = ["prd.md#US-404"]
        with self.assertRaisesRegex(contract_tool.ContractError, "anchor is missing"):
            contract_tool._stamp(contract, root)

    def test_company_only_requires_external_approval(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        contract["tasks"][0]["environmentMode"] = "company_only"
        with self.assertRaisesRegex(contract_tool.ContractError, "company_only requires"):
            contract_tool._stamp(contract, root)

    def test_dependency_cycle_fails_closed(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        second = base_task()
        second["id"] = "TASK-002"
        second["dependsOn"] = ["TASK-001"]
        contract["tasks"][0]["dependsOn"] = ["TASK-002"]
        contract["tasks"].append(second)
        with self.assertRaisesRegex(contract_tool.ContractError, "dependency cycle"):
            contract_tool._stamp(contract, root)

    def test_runtime_state_key_is_rejected(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        contract["tasks"][0]["status"] = "passed"
        with self.assertRaisesRegex(contract_tool.ContractError, "runtime state"):
            contract_tool._stamp(contract, root)

    def test_declared_schema_key_drift_fails_closed(self) -> None:
        schema = json.loads(
            contract_tool.DECLARED_SCHEMA_PATH.read_text(encoding="utf-8")
        )
        drifted = deepcopy(schema)
        drifted["$defs"]["task"]["required"].remove("definitionHash")
        with self.assertRaisesRegex(
            contract_tool.ContractError, r"declared schema \$defs.task.required drifted"
        ):
            contract_tool._validate_declared_schema(drifted)

    def test_legacy_task_may_omit_architecture_contract(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        stamped = contract_tool._stamp(self.contract(), root)
        self.assertNotIn("architectureContract", stamped["tasks"][0])

    def test_applicable_architecture_contract_is_hash_bound(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        contract["tasks"][0]["architectureContract"] = architecture_contract()

        stamped = contract_tool._stamp(contract, root)
        baseline_hash = stamped["tasks"][0]["definitionHash"]
        stamped["tasks"][0]["architectureContract"]["capabilitySets"][
            "requiredCapabilities"
        ] = ["CAP-AUDIT-READ"]

        with self.assertRaisesRegex(contract_tool.ContractError, "definitionHash drifted"):
            contract_tool._validate_contract(stamped, root, check_hash=True)
        self.assertNotEqual(
            baseline_hash,
            contract_tool._task_definition_hash(
                stamped["tasks"][0],
                {
                    source["path"]: source["sha256"]
                    for source in stamped["sourceArtifacts"]
                },
            ),
        )

    def test_architecture_source_content_is_hash_bound(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        contract["tasks"][0]["architectureContract"] = architecture_contract()

        baseline = contract_tool._stamp(contract, root)
        architecture_path = root / "architecture.md"
        architecture_path.write_text(
            architecture_path.read_text(encoding="utf-8")
            + "\nThe workbench and analytics board remain independent entrypoints.\n",
            encoding="utf-8",
        )
        changed = contract_tool._stamp(contract, root)

        self.assertNotEqual(
            baseline["tasks"][0]["definitionHash"],
            changed["tasks"][0]["definitionHash"],
        )

    def test_applicable_architecture_contract_requires_complete_evidence(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        contract["tasks"][0]["architectureContract"] = architecture_contract()
        contract["tasks"][0]["architectureContract"]["invariantChecks"][0][
            "negativeChecks"
        ] = []

        with self.assertRaisesRegex(contract_tool.ContractError, "negativeChecks"):
            contract_tool._stamp(contract, root)

    def test_not_applicable_architecture_contract_forbids_ownership_data(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        contract["tasks"][0]["architectureContract"] = {
            "applicability": "not-applicable",
            "reason": "CLI packaging task without page, capability, flow, or invariant ownership.",
        }
        stamped = contract_tool._stamp(contract, root)
        self.assertEqual(
            stamped["tasks"][0]["architectureContract"]["applicability"],
            "not-applicable",
        )

        contract["tasks"][0]["architectureContract"]["pageOwnership"] = {
            "ownerPageId": "PAGE-SETTINGS",
            "ownedPageIds": ["PAGE-SETTINGS"],
            "independentEntrypoints": ["PAGE-SETTINGS"],
        }
        with self.assertRaisesRegex(contract_tool.ContractError, "not-applicable"):
            contract_tool._stamp(contract, root)

    def test_page_owner_and_capability_conflicts_fail_before_implementation(self) -> None:
        temporary, root = self.project()
        self.addCleanup(temporary.cleanup)
        contract = self.contract()
        contract["tasks"][0]["architectureContract"] = architecture_contract()
        contract["tasks"][0]["architectureContract"]["pageOwnership"]["ownerPageId"] = "PAGE-MISSING"
        with self.assertRaisesRegex(contract_tool.ContractError, "page owner conflict"):
            contract_tool._stamp(contract, root)

        contract = self.contract()
        contract["tasks"][0]["architectureContract"] = architecture_contract()
        contract["tasks"][0]["architectureContract"]["capabilitySets"][
            "forbiddenCapabilities"
        ] = ["CAP-SETTINGS-EDIT"]
        with self.assertRaisesRegex(contract_tool.ContractError, "forbidden capability"):
            contract_tool._stamp(contract, root)


if __name__ == "__main__":
    unittest.main()
