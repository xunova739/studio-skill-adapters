from pathlib import Path
import subprocess
import unittest

from module_loader import REPO_ROOT, load_module


class DistributionContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "check_distribution",
            "tools/check_distribution.py",
        )

    def test_only_governed_installable_skills_and_names_are_unique(self) -> None:
        report = self.module.check_distribution(REPO_ROOT)
        self.assertEqual(
            sorted(report["skill_names"]),
            [
                "1d-platform-dev",
                "autonomous-studio",
                "demand-discovery",
                "pm-spec",
                "spec-to-contract",
                "studio-runner",
            ],
        )
        self.assertEqual(report["errors"], [])

    def test_skill_entries_are_thin_and_have_only_standard_frontmatter(self) -> None:
        for name in (
            "1d-platform-dev",
            "autonomous-studio",
            "demand-discovery",
            "pm-spec",
            "spec-to-contract",
            "studio-runner",
        ):
            path = REPO_ROOT / "packages" / name / "SKILL.md"
            self.assertLessEqual(len(path.read_text(encoding="utf-8").splitlines()), 200)
            frontmatter = self.module.read_frontmatter(path)
            self.assertEqual(set(frontmatter), {"name", "description"})

    def test_runner_trigger_requires_explicit_run_or_resume(self) -> None:
        path = REPO_ROOT / "packages/studio-runner/SKILL.md"
        description = self.module.read_frontmatter(path)["description"].lower()
        self.assertIn("explicit", description)
        self.assertIn("run-id", description)

    def test_router_and_runner_expose_adjacent_governance_gates(self) -> None:
        router = (REPO_ROOT / "packages/autonomous-studio/SKILL.md").read_text(
            encoding="utf-8"
        )
        runner = (REPO_ROOT / "packages/studio-runner/SKILL.md").read_text(
            encoding="utf-8"
        )
        security = (
            REPO_ROOT / "packages/studio-runner/references/security-closure.md"
        ).read_text(encoding="utf-8")
        for required in (
            "agents-map",
            "1d-platform-dev",
            "excalidraw-diagram",
            "ponytail-review",
            "ponytail-audit",
            "长表单",
            "双层草稿",
            "pm-spec",
            "demand-discovery",
        ):
            self.assertIn(required, router)
        for required in (
            "differential-review",
            "CodeQL/Semgrep",
            "database/RLS/RPC",
            "whole Task acceptance chain",
        ):
            self.assertIn(required, security)

        complexity = (
            REPO_ROOT / "packages/studio-runner/references/complexity-closure.md"
        ).read_text(encoding="utf-8")
        for required in (
            "after the Builder's focused checks",
            "before the fresh Validator",
            "does not modify code",
            "prove correctness",
            "inspect security",
            "never a per-Story prerequisite",
            "reruns affected focused checks",
        ):
            self.assertIn(required, complexity)

        triage = (
            REPO_ROOT / "packages/autonomous-studio/references/change-triage.md"
        ).read_text(encoding="utf-8")
        for required in (
            "Lite bug fix",
            "Boundary bug / Mini Spec",
            "Full PM Spec",
            "Dynamic escalation",
        ):
            self.assertIn(required, triage)

        business_delivery = (
            REPO_ROOT
            / "packages/studio-runner/references/business-readable-delivery.md"
        ).read_text(encoding="utf-8")
        for required in (
            "Never present a bare path",
            "plain-language business label",
            "before -> after -> business effect",
        ):
            self.assertIn(required, business_delivery)

        review_freeze = (
            REPO_ROOT
            / "packages/studio-runner/references/review-freeze-parallelism.md"
        ).read_text(encoding="utf-8")
        for required in (
            "freezes the reviewed lane, not the whole run",
            "already-existing independent worktree",
            "detached HEAD",
            "does not create commits, branches, tags, worktrees",
            "implement code and tests",
            "read-only audit",
            "label it `prepared`",
            "runtime `passed`",
            "Recompute every",
            "binding and use a fresh Validator",
        ):
            self.assertIn(required, review_freeze)

        adversarial = (
            REPO_ROOT
            / "packages/studio-runner/references/evidence-led-adversarial-review.md"
        ).read_text(encoding="utf-8")
        for required in (
            "confirmation bias",
            "try to falsify",
            "complete Task",
            "codeEvidence",
            "reproductionOrReasoning",
            "Do not report a style preference",
        ):
            self.assertIn(required, adversarial)

        verdict_recovery = (
            REPO_ROOT
            / "packages/studio-runner/references/verdict-finalize-recovery.md"
        ).read_text(encoding="utf-8")
        for required in (
            "review_ready",
            "validator_running",
            "verdict_recorded",
            "finalizing",
            "interactive, open-ended stdin",
            "Replaying the same artifact is",
            "official Git-entry snapshot",
            "do not repeat already successful checks",
            "finalize receipt missing",
            "Formal workspace and test isolation",
            "invocation-specific",
            "same `.test-build`",
            "control-plane contamination",
            "Monotonic attempt and invocation history",
            "must not reset",
            "Provider conformance gate",
            "does not retrofit a running Provider",
            "contract updated; Provider",
        ):
            self.assertIn(required, verdict_recovery)

        for required in (
            "verdict-to-finalize recovery contract",
            "forbid open-ended stdin",
            "without repeating unchanged work",
        ):
            self.assertIn(required, runner)

    def test_runtime_state_is_ignored_but_authority_artifact_is_distributable(self) -> None:
        runtime_paths = [
            ".studio/run-state.json",
            ".ralph/state.json",
            ".codex/git-sessions/current/status-before.txt",
            "runtime/events.jsonl",
            "runs/run-001/status.json",
            "evidence/runtime/review.json",
            "debug.log",
            "worker.pid",
            "provider.lock",
            "candidate.patch",
            ".env.local",
        ]
        completed = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "check-ignore", "--stdin"],
            input="\n".join(runtime_paths) + "\n",
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.stdout.splitlines(), runtime_paths)
        authority = subprocess.run(
            [
                "git",
                "-C",
                str(REPO_ROOT),
                "check-ignore",
                "-q",
                ".studio/artifact-map.json",
            ],
            check=False,
        )
        self.assertEqual(authority.returncode, 1)

    def test_prd_review_provider_is_internal_and_distributable(self) -> None:
        provider = REPO_ROOT / "integrations/prd-review"
        for relative in (
            "provider-contract.json",
            "scripts/prd_review_provider.py",
            "assets/review-shell.html",
            "assets/review.css",
            "assets/review.js",
        ):
            self.assertTrue((provider / relative).is_file(), relative)
        contract = __import__("json").loads(
            (provider / "provider-contract.json").read_text(encoding="utf-8")
        )
        self.assertFalse(contract["directPrdMutationFromBrowser"])
        self.assertFalse(contract["automaticPublicMapping"])


if __name__ == "__main__":
    unittest.main()
