from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class TaskContextContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.contract = load_module(
            "task_context_contract_tests",
            "packages/studio-runner/scripts/task_context_contract.py",
        )
        cls.provider = load_module(
            "task_context_provider_tests",
            "integrations/ralph-harness/scripts/task_context_provider.py",
        )

    @staticmethod
    def task(task_id: str = "RA-115") -> dict:
        return {
            "id": task_id,
            "definitionHash": "a" * 64,
            "scopeFiles": ["src/pages/Notifications.tsx"],
        }

    @staticmethod
    def entry(path: str, payload: str, mode: str) -> dict:
        return {
            "path": path,
            "contentHash": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            "lineCount": len(payload.splitlines()),
            "estimatedTokens": max(1, (len(payload) + 3) // 4),
            "mode": mode,
        }

    def plan(self) -> dict:
        page = "import { useRetry } from '../hooks/useRetry';\nexport const Page = useRetry;\n"
        hook = "export const useRetry = () => 'ok';\n"
        contract = "export type RetryState = 'ready' | 'failed';\n"
        return self.contract.build_context_plan(
            self.task(),
            expected_git_head="1" * 40,
            repository_snapshot_hash="2" * 64,
            must_read_full=[
                self.entry("src/pages/Notifications.tsx", page, "full"),
                self.entry("src/hooks/useRetry.ts", hook, "full"),
            ],
            must_inspect=[self.entry("src/types/retry.ts", contract, "inspect")],
            discovery_roots=["src", "tests"],
            model_profile={
                "profileId": "company-standard",
                "contextBudgetTokens": 32768,
                "maxSourceShare": 0.6,
                "structuredOutput": True,
                "reliableToolReads": True,
            },
        )

    def delivery(self, plan: dict) -> list[dict]:
        return [
            {
                "path": item["path"],
                "contentHash": item["contentHash"],
                "requiredMode": "full",
                "deliveredMode": "full",
                "lineCount": item["lineCount"],
                "deliveredLineCount": item["lineCount"],
            }
            for item in plan["mustReadFull"]
        ]

    def test_context_plan_is_sidecar_and_requires_full_write_scope_coverage(self) -> None:
        task = self.task()
        plan = self.plan()
        self.assertEqual(task["definitionHash"], "a" * 64)
        self.assertEqual(plan["taskDefinitionHash"], task["definitionHash"])
        self.assertEqual(plan["writeScopes"], task["scopeFiles"])
        self.assertEqual(plan["mustReadFull"][0]["mode"], "full")
        self.assertEqual(self.contract.validate_context_plan(plan), plan)

        missing_write_file = [
            self.entry("src/hooks/useRetry.ts", "export const x = 1;\n", "full")
        ]
        with self.assertRaisesRegex(
            self.contract.TaskContextError, "write scope must have full-read coverage"
        ):
            self.contract.build_context_plan(
                task,
                expected_git_head="1" * 40,
                repository_snapshot_hash="2" * 64,
                must_read_full=missing_write_file,
                must_inspect=[],
                discovery_roots=["src"],
                model_profile={
                    "profileId": "small",
                    "contextBudgetTokens": 4096,
                    "maxSourceShare": 0.5,
                    "structuredOutput": True,
                    "reliableToolReads": True,
                },
            )

    def test_delivery_gate_rejects_missing_truncated_and_stale_full_reads(self) -> None:
        plan = self.plan()
        delivered = self.delivery(plan)
        receipt = self.contract.build_delivery_receipt(
            plan, context_id="builder-ctx-1", delivered_files=delivered
        )
        self.assertEqual(receipt["gate"], "context-ready")
        self.assertEqual(receipt["fullReadCoverage"], 1.0)
        self.assertEqual(self.contract.validate_delivery_receipt(plan, receipt), receipt)

        forged = dict(receipt)
        forged["contextId"] = "model-claimed-context"
        with self.assertRaisesRegex(
            self.contract.TaskContextError, "normalization or hash drifted"
        ):
            self.contract.validate_delivery_receipt(plan, forged)

        with self.assertRaisesRegex(self.contract.TaskContextError, "context_missing"):
            self.contract.build_delivery_receipt(
                plan, context_id="builder-ctx-2", delivered_files=delivered[:-1]
            )
        truncated = [dict(item) for item in delivered]
        truncated[0]["deliveredMode"] = "truncated"
        truncated[0]["deliveredLineCount"] -= 1
        with self.assertRaisesRegex(self.contract.TaskContextError, "context_truncated"):
            self.contract.build_delivery_receipt(
                plan, context_id="builder-ctx-3", delivered_files=truncated
            )
        stale = [dict(item) for item in delivered]
        stale[0]["contentHash"] = "f" * 64
        with self.assertRaisesRegex(self.contract.TaskContextError, "context_stale"):
            self.contract.build_delivery_receipt(
                plan, context_id="builder-ctx-4", delivered_files=stale
            )

    def test_context_overflow_stops_instead_of_truncating_required_source(self) -> None:
        huge = self.entry(
            "src/pages/Notifications.tsx", "x" * 12000, "full"
        )
        with self.assertRaisesRegex(self.contract.TaskContextError, "context_overflow"):
            self.contract.build_context_plan(
                self.task(),
                expected_git_head="1" * 40,
                repository_snapshot_hash="2" * 64,
                must_read_full=[huge],
                must_inspect=[],
                discovery_roots=["src"],
                model_profile={
                    "profileId": "small-company-model",
                    "contextBudgetTokens": 4096,
                    "maxSourceShare": 0.5,
                    "structuredOutput": True,
                    "reliableToolReads": False,
                },
            )

    def test_scope_gap_expands_reading_freely_but_gates_new_writes(self) -> None:
        gap = self.contract.build_scope_gap(
            self.task(),
            requested_write_paths=[
                "src/pages/Notifications.tsx",
                "src/data/retryRepository.ts",
            ],
            reason="Acceptance AC-3 needs refresh persistence.",
            acceptance_refs=["AC-3"],
        )
        self.assertEqual(gap["status"], "scope-gap")
        self.assertEqual(gap["outsideScopePaths"], ["src/data/retryRepository.ts"])
        self.assertTrue(gap["requiresCoordinatorReview"])

        owned = self.contract.resolve_scope_gap_ownership(
            gap,
            [
                self.task(),
                {
                    "id": "RA-120",
                    "scopeFiles": ["src/data/retryRepository.ts"],
                },
            ],
            {"RA-120": "pending"},
            current_acceptance_requires_change=True,
        )
        self.assertEqual(owned["action"], "defer-to-existing-task")
        self.assertFalse(owned["mutatesCanonicalTask"])

        amendment = self.contract.resolve_scope_gap_ownership(
            gap,
            [self.task()],
            {},
            current_acceptance_requires_change=True,
        )
        self.assertEqual(amendment["action"], "request-minimal-amendment")

        no_change = self.contract.resolve_scope_gap_ownership(
            gap,
            [self.task()],
            {},
            current_acceptance_requires_change=False,
        )
        self.assertEqual(no_change["action"], "leave-out-of-scope")

    def test_semantic_mismatch_routes_to_active_target_and_blocks_pass(self) -> None:
        event = self.contract.build_semantic_compatibility_event(
            source_task_id="RA-101",
            target_task_id="RA-094",
            semantic_key="workflow-task:offer",
            expected_values=["offer.confirm_version", "offer.revise_draft"],
            actual_values=["offer.confirm_internal", "offer.fill_real_draft"],
            evidence=[
                {
                    "side": "expected",
                    "path": "migrations/offer_commands.sql",
                    "contentHash": "1" * 64,
                    "symbol": "offer task creation",
                },
                {
                    "side": "actual",
                    "path": "migrations/risk_restore.sql",
                    "contentHash": "2" * 64,
                    "symbol": "restore task mapping",
                },
            ],
        )
        self.assertEqual(event["status"], "mismatch")
        self.assertTrue(event["blocksPass"])

        building_route = self.contract.route_semantic_compatibility_event(
            event, target_status="building"
        )
        self.assertEqual(building_route["action"], "append-review-item")
        self.assertTrue(building_route["requiresFreshValidator"])

        validating_route = self.contract.route_semantic_compatibility_event(
            event, target_status="validating"
        )
        self.assertEqual(
            validating_route["action"],
            "invalidate-validator-and-append-review-item",
        )
        self.assertFalse(validating_route["mutatesRuntime"])

        passed_route = self.contract.route_semantic_compatibility_event(
            event, target_status="passed"
        )
        self.assertEqual(passed_route["action"], "reconcile-passed-evidence")

        with self.assertRaisesRegex(
            self.contract.TaskContextError, "semantic_contract_mismatch"
        ):
            self.contract.assert_semantic_compatibility_closed(
                [event], [], target_task_id="RA-094"
            )

        resolution = self.contract.build_semantic_compatibility_resolution(
            event,
            repaired_values=["offer.confirm_version", "offer.revise_draft"],
            evidence=[
                {
                    "side": "actual",
                    "path": "migrations/risk_restore.sql",
                    "contentHash": "3" * 64,
                    "symbol": "repaired restore task mapping",
                }
            ],
        )
        closure = self.contract.assert_semantic_compatibility_closed(
            [event], [resolution], target_task_id="RA-094"
        )
        self.assertEqual(closure["gate"], "semantic-compatibility-closed")
        self.assertEqual(closure["resolvedCount"], 1)

    def test_semantic_mismatch_requires_both_sides_and_exact_repair(self) -> None:
        with self.assertRaisesRegex(
            self.contract.TaskContextError, "expected and actual sides"
        ):
            self.contract.build_semantic_compatibility_event(
                source_task_id="RA-101",
                target_task_id="RA-094",
                semantic_key="workflow-task:offer",
                expected_values=["offer.confirm_version"],
                actual_values=["offer.confirm_internal"],
                evidence=[
                    {
                        "side": "actual",
                        "path": "migrations/risk_restore.sql",
                        "contentHash": "2" * 64,
                        "symbol": "restore task mapping",
                    }
                ],
            )

        compatible = self.contract.build_semantic_compatibility_event(
            source_task_id="RA-101",
            target_task_id="RA-094",
            semantic_key="workflow-task:offer",
            expected_values=["offer.confirm_version"],
            actual_values=["offer.confirm_version"],
            evidence=[
                {
                    "side": "expected",
                    "path": "migrations/offer_commands.sql",
                    "contentHash": "1" * 64,
                    "symbol": "offer task creation",
                },
                {
                    "side": "actual",
                    "path": "migrations/risk_restore.sql",
                    "contentHash": "2" * 64,
                    "symbol": "restore task mapping",
                },
            ],
        )
        self.assertEqual(compatible["status"], "compatible")
        route = self.contract.route_semantic_compatibility_event(
            compatible, target_status="building"
        )
        self.assertEqual(route["action"], "no-action")
        self.assertFalse(route["blocksPass"])

    def test_semantic_event_and_resolution_schemas_are_distributed(self) -> None:
        provider = json.loads(
            Path("integrations/ralph-harness/provider-contract.json").read_text(
                encoding="utf-8"
            )
        )
        task_context = provider["taskContext"]
        for field in (
            "semanticCompatibilityEventSchema",
            "semanticCompatibilityResolutionSchema",
        ):
            schema_path = (
                Path("integrations/ralph-harness") / task_context[field]
            ).resolve()
            self.assertTrue(schema_path.is_file())
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            task_context["semanticCompatibilityEventBuilder"],
            "build_semantic_compatibility_event",
        )
        self.assertEqual(
            task_context["semanticCompatibilityRouter"],
            "route_semantic_compatibility_event",
        )

    def test_provider_hashes_semantic_evidence_and_closes_repaired_values(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "migrations").mkdir()
            authority = root / "migrations/offer_commands.sql"
            target = root / "migrations/risk_restore.sql"
            authority.write_text("offer.confirm_version\n", encoding="utf-8")
            target.write_text("offer.confirm_internal\n", encoding="utf-8")

            evaluated = self.provider.evaluate_semantic_compatibility(
                root,
                source_task_id="RA-101",
                target_task_id="RA-094",
                semantic_key="workflow-task:offer",
                expected_values=["offer.confirm_version"],
                actual_values=["offer.confirm_internal"],
                evidence_refs=[
                    {
                        "side": "expected",
                        "path": "migrations/offer_commands.sql",
                        "symbol": "normal offer task",
                    },
                    {
                        "side": "actual",
                        "path": "migrations/risk_restore.sql",
                        "symbol": "restored offer task",
                    },
                ],
                target_status="building",
            )
            event = evaluated["event"]
            self.assertEqual(event["status"], "mismatch")
            self.assertEqual(evaluated["route"]["action"], "append-review-item")
            expected_evidence = next(
                item for item in event["evidence"] if item["side"] == "expected"
            )
            self.assertEqual(
                expected_evidence["contentHash"],
                hashlib.sha256(authority.read_bytes()).hexdigest(),
            )

            target.write_text("offer.confirm_version\n", encoding="utf-8")
            closed = self.provider.resolve_semantic_compatibility(
                root,
                event=event,
                repaired_values=["offer.confirm_version"],
                evidence_refs=[
                    {
                        "side": "actual",
                        "path": "migrations/risk_restore.sql",
                        "symbol": "repaired restored offer task",
                    }
                ],
            )
            self.assertEqual(
                closed["closure"]["gate"], "semantic-compatibility-closed"
            )
            self.assertTrue(closed["requiresFreshValidator"])

    def test_occupancy_blocks_duplicate_predevelopment_and_keeps_free_task_ready(self) -> None:
        projection = self.contract.build_occupancy_projection(
            ["RA-115", "RA-122"],
            claims=[],
            worktrees=[
                {
                    "taskId": "RA-115",
                    "path": "parallel-worktrees/dev-ra-115-lane2",
                    "head": "3" * 40,
                    "branch": None,
                }
            ],
            candidates=[
                {
                    "taskId": "RA-115",
                    "status": "candidate",
                    "baseHead": "3" * 40,
                    "candidateCommit": "4" * 40,
                    "worktree": "parallel-worktrees/dev-ra-115-lane2",
                }
            ],
            observed_at="2026-07-18T08:20:00Z",
        )
        with self.assertRaisesRegex(self.contract.TaskContextError, "task_occupied"):
            self.contract.assert_task_available(
                projection, "RA-115", requester_context_id="fresh-agent"
            )
        self.contract.assert_task_available(
            projection, "RA-122", requester_context_id="fresh-agent"
        )

    def test_no_idle_selector_walks_predecessor_and_reuses_candidate(self) -> None:
        dependencies = {
            "RA-108": [],
            "RA-121": ["RA-108"],
            "RA-122": ["RA-121"],
            "RA-134": [],
        }
        projection = self.contract.build_occupancy_projection(
            list(dependencies),
            claims=[
                {
                    "taskId": "RA-134",
                    "laneId": "lane-b",
                    "ownerContextId": "other-agent",
                    "leaseExpiresAt": "2026-07-18T10:00:00Z",
                }
            ],
            worktrees=[],
            candidates=[
                {
                    "taskId": "RA-108",
                    "status": "candidate",
                    "baseHead": "3" * 40,
                    "candidateCommit": "4" * 40,
                    "worktree": "parallel-worktrees/ra-108",
                }
            ],
            observed_at="2026-07-18T08:20:00Z",
        )
        action = self.contract.select_no_idle_action(
            dependencies,
            {task_id: "pending" for task_id in dependencies},
            projection,
            preferred_task_id="RA-122",
            eligible_task_ids=list(dependencies),
            requester_context_id="fresh-agent",
        )
        self.assertEqual(action["action"], "rebase-existing-candidate")
        self.assertEqual(action["taskId"], "RA-108")

        free_projection = self.contract.build_occupancy_projection(
            list(dependencies),
            claims=[],
            worktrees=[],
            candidates=[],
            observed_at="2026-07-18T08:20:00Z",
        )
        action = self.contract.select_no_idle_action(
            dependencies,
            {task_id: "pending" for task_id in dependencies},
            free_projection,
            preferred_task_id="RA-122",
            eligible_task_ids=list(dependencies),
            requester_context_id="fresh-agent",
        )
        self.assertEqual(action["action"], "build-predecessor")
        self.assertEqual(action["taskId"], "RA-108")

    def test_no_idle_selector_reports_real_resource_saturation(self) -> None:
        dependencies = {"RA-108": [], "RA-134": []}
        projection = self.contract.build_occupancy_projection(
            list(dependencies),
            claims=[
                {
                    "taskId": task_id,
                    "laneId": f"lane-{index}",
                    "ownerContextId": f"other-agent-{index}",
                    "leaseExpiresAt": "2026-07-18T10:00:00Z",
                }
                for index, task_id in enumerate(dependencies)
            ],
            worktrees=[],
            candidates=[],
            observed_at="2026-07-18T08:20:00Z",
        )
        action = self.contract.select_no_idle_action(
            dependencies,
            {task_id: "pending" for task_id in dependencies},
            projection,
            preferred_task_id="RA-108",
            eligible_task_ids=list(dependencies),
            requester_context_id="fresh-agent",
        )
        self.assertEqual(action["action"], "resource-saturated")
        self.assertEqual(len(action["occupied"]), 2)

    def test_handoff_points_to_hashes_instead_of_copying_source_bodies(self) -> None:
        plan = self.plan()
        receipt = self.contract.build_delivery_receipt(
            plan,
            context_id="builder-ctx-1",
            delivered_files=self.delivery(plan),
        )
        pointer = self.contract.build_handoff_pointer(
            plan,
            receipt,
            run_id="RUN-123",
            open_review_items=["retry refresh after partial success"],
            next_safe_action="repair-review-items",
        )
        self.assertEqual(pointer["contextPlanHash"], plan["contextPlanHash"])
        self.assertNotIn("deliveredFiles", pointer)
        self.assertNotIn("source", pointer)

    def test_provider_discovers_direct_dependencies_consumers_tests_and_symbols(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            files = {
                "src/pages/Notifications.tsx": "import { useRetry } from '../hooks/useRetry';\nexport const Page = useRetry;\n",
                "src/hooks/useRetry.ts": "export const useRetry = () => 'retry_notification';\n",
                "src/App.tsx": "import { Page } from './pages/Notifications';\nexport default Page;\n",
                "tests/notifications.test.ts": "import { Page } from '../src/pages/Notifications';\nvoid Page;\n",
                "src/data/retryRepository.ts": "export const action = 'retry_notification';\n",
                "src/unrelated.ts": "export const value = 'ignore';\n",
            }
            for relative, payload in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(payload, encoding="utf-8")
            discovery = self.provider.discover_task_context(
                root,
                scope_files=["src/pages/Notifications.tsx"],
                semantic_symbols=["retry_notification"],
            )
            full_paths = {item["path"] for item in discovery["mustReadFull"]}
            inspect_paths = {item["path"] for item in discovery["mustInspect"]}
            self.assertEqual(
                full_paths,
                {
                    "src/App.tsx",
                    "src/hooks/useRetry.ts",
                    "src/pages/Notifications.tsx",
                    "tests/notifications.test.ts",
                },
            )
            self.assertEqual(inspect_paths, {"src/data/retryRepository.ts"})

    def test_provider_prepares_machine_hashes_and_rechecks_each_phase(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            page = root / "src/pages/Notifications.tsx"
            page.parent.mkdir(parents=True)
            page.write_text("export const Page = 'ready';\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            subprocess.run(
                [
                    "git", "-C", str(root), "-c", "user.name=Studio Test",
                    "-c", "user.email=studio@example.invalid", "commit", "-qm", "fixture",
                ],
                check=True,
            )
            bundle = self.provider.prepare_role_context(
                root,
                task=self.task(),
                context_id="validator-fresh-1",
                model_profile={
                    "profileId": "company-standard",
                    "contextBudgetTokens": 32768,
                    "maxSourceShare": 0.6,
                    "structuredOutput": True,
                    "reliableToolReads": True,
                },
            )
            self.assertEqual(bundle["persistenceRule"], "persist-hashes-and-receipt-only")
            self.assertEqual(bundle["sourcePayload"][0]["content"], "export const Page = 'ready';\n")
            gate = self.provider.verify_role_context(
                root,
                context_plan=bundle["contextPlan"],
                delivery_receipt=bundle["deliveryReceipt"],
                phase="validator-start",
            )
            self.assertEqual(gate["status"], "verified")
            self.assertEqual(
                gate["deliveryReceiptHash"],
                bundle["deliveryReceipt"]["deliveryReceiptHash"],
            )

            page.write_text("export const Page = 'changed';\n", encoding="utf-8")
            with self.assertRaisesRegex(
                self.provider.TaskContextProviderError, "required file drifted"
            ):
                self.provider.verify_role_context(
                    root,
                    context_plan=bundle["contextPlan"],
                    delivery_receipt=bundle["deliveryReceipt"],
                    phase="finalize",
                )

    def test_provider_reads_shared_git_worktree_registry(self) -> None:
        with TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            repository = temporary_root / "main"
            repository.mkdir()
            subprocess.run(["git", "init", "-q", str(repository)], check=True)
            (repository / "README.md").write_text("fixture\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repository), "add", "README.md"], check=True)
            subprocess.run(
                [
                    "git", "-C", str(repository), "-c", "user.name=Studio Test",
                    "-c", "user.email=studio@example.invalid", "commit", "-qm", "fixture",
                ],
                check=True,
            )
            worktree = temporary_root / "dev-ra-115-lane2"
            subprocess.run(
                ["git", "-C", str(repository), "worktree", "add", "-q", "--detach", str(worktree)],
                check=True,
            )
            evidence = self.provider.discover_git_worktree_occupancy(
                repository, ["RA-115", "RA-122"]
            )
            self.assertEqual([item["taskId"] for item in evidence], ["RA-115"])
            self.assertIn("dev-ra-115-lane2", evidence[0]["path"])


if __name__ == "__main__":
    unittest.main()
