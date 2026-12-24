import json
import os
import hashlib
from pathlib import Path
import subprocess
import stat
import sys
from tempfile import TemporaryDirectory
import unittest

from module_loader import REPO_ROOT, load_module


class HookContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "claude_hook_adapter",
            "adapters/claude-code/hook_adapter.py",
        )
        cls.script = REPO_ROOT / "adapters/claude-code/hook_adapter.py"

    def snapshot_entry(self, path: Path, root: Path) -> dict:
        file_stat = path.stat()
        mode = "100755" if file_stat.st_mode & stat.S_IXUSR else "100644"
        digest = hashlib.sha256()
        digest.update(mode.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        return {
            "path": path.relative_to(root).as_posix(),
            "mode": mode,
            "sha256": digest.hexdigest(),
        }

    def provider_pass_evidence(self, root: Path, event: str = "TaskCompleted") -> dict:
        gate = "complete"
        package_hash = "a" * 64
        verdict_hash = "b" * 64
        decision_core = {
            "schemaVersion": 1,
            "allowed": True,
            "reason": "validated-pass",
            "reviewPackageHash": package_hash,
            "verdictHash": verdict_hash,
            "verdict": "PASS",
        }
        decision = {
            **decision_core,
            "gate": gate,
            "decisionHash": self.module._canonical_hash(decision_core),
        }
        product = root / "src" / "product.txt"
        evidence_core = {
            "schemaVersion": 1,
            "source": "provider",
            "reviewerAvailable": True,
            "executorContextId": "executor-context-1",
            "validatorContextId": "validator-context-1",
            "productSourceReadOnly": True,
            "currentProductHash": "c" * 64,
            "reviewPackageHash": package_hash,
            "verdictHash": verdict_hash,
            "trackedSnapshot": [self.snapshot_entry(product, root)],
            "decision": decision,
        }
        return {
            **evidence_core,
            "evidenceHash": self.module._canonical_hash(evidence_core),
        }

    def active_root(self, tmp: str) -> Path:
        root = Path(tmp)
        (root / ".studio").mkdir()
        (root / ".studio" / "project-state.json").write_text(
            '{"schema_version": 1}\n', encoding="utf-8"
        )
        (root / "src").mkdir()
        (root / "src" / "product.txt").write_text("reviewed\n", encoding="utf-8")
        return root

    def write_projection(self, root: Path, evidence: dict) -> None:
        projection = root / ".studio/runtime/provider/review-gate.json"
        projection.parent.mkdir(parents=True, exist_ok=True)
        projection.write_text(
            json.dumps(evidence, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def run_projection_producer(self, root: Path, evidence: dict) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                str(self.script),
                "--project-root",
                str(root),
                "--write-provider-projection",
            ],
            input=json.dumps(evidence),
            text=True,
            capture_output=True,
            check=False,
        )

    def test_official_stdin_envelope_blocks_direct_state_write(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio" / "project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "cwd": str(root),
                "tool_input": {
                    "file_path": str(root / ".studio" / "project-state.json"),
                    "content": "{}",
                },
            }
            decision = self.module.evaluate_event(payload, root)
            self.assertEqual(
                decision["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_provider_projection_write_is_protected_but_not_a_second_state_source(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            projection = root / ".studio/runtime/provider/review-gate.json"
            decision = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "cwd": str(root),
                    "tool_input": {
                        "file_path": str(projection),
                        "content": "{}",
                    },
                },
                root,
            )
            self.assertEqual(
                decision["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_provider_projection_producer_writes_validated_evidence_atomically(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            projection = root / ".studio/runtime/provider/review-gate.json"
            evidence = self.provider_pass_evidence(root, "TaskCompleted")

            completed = self.run_projection_producer(root, evidence)

            self.assertEqual(completed.returncode, 0, completed.stderr)
            result = json.loads(completed.stdout)
            self.assertEqual(result["path"], ".studio/runtime/provider/review-gate.json")
            self.assertEqual(
                json.loads(projection.read_text(encoding="utf-8")),
                evidence,
            )
            self.assertIsNone(
                self.module.evaluate_event({"hook_event_name": "TaskCompleted"}, root)
            )

            original = projection.read_text(encoding="utf-8")
            forged = self.provider_pass_evidence(root, "TaskCompleted")
            forged["decision"]["decisionHash"] = "0" * 64
            core = dict(forged)
            core.pop("evidenceHash")
            forged["evidenceHash"] = self.module._canonical_hash(core)
            rejected = self.run_projection_producer(root, forged)
            self.assertEqual(rejected.returncode, 2)
            self.assertEqual(projection.read_text(encoding="utf-8"), original)

            drifted = self.provider_pass_evidence(root, "TaskCompleted")
            (root / "src" / "product.txt").write_text("mutated\n", encoding="utf-8")
            rejected = self.run_projection_producer(root, drifted)
            self.assertEqual(rejected.returncode, 2)
            self.assertEqual(projection.read_text(encoding="utf-8"), original)

    def test_legacy_environment_cannot_override_stdin(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            state = root / ".studio" / "project-state.json"
            state.write_text('{"schema_version": 1}\n', encoding="utf-8")
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "cwd": str(root),
                "tool_input": {"file_path": str(state), "content": "{}"},
            }
            environment = dict(os.environ)
            environment.update(
                {
                    "CLAUDE_HOOK_EVENT": "PostToolUse",
                    "CLAUDE_HOOK_TOOL_NAME": "Read",
                    "CLAUDE_TOOL_INPUT": "{}",
                }
            )
            completed = subprocess.run(
                [sys.executable, str(self.script), "--project-root", str(root)],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                env=environment,
                check=False,
            )
            self.assertEqual(completed.returncode, 0)
            output = json.loads(completed.stdout)
            self.assertEqual(
                output["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_malformed_input_fails_closed_for_active_project(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio" / "project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            completed = subprocess.run(
                [sys.executable, str(self.script), "--project-root", str(root)],
                input="{malformed",
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 2)
            self.assertNotIn("{malformed", completed.stderr)

    def test_inactive_project_is_noop(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {"file_path": str(root / "file.txt")},
            }
            self.assertIsNone(self.module.evaluate_event(payload, root))

    def test_bash_cannot_hide_relative_state_write_or_indirect_writer(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio/project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            commands = (
                "cd .studio && printf x > project-state.json",
                "TARGET=.studio/project-state.json; printf x > $TARGET",
                "python3 -c 'open(\".studio/project-state.json\",\"w\").write(\"x\")'",
                "perl -e 'open F,\">.studio/project-state.json\"'",
            )
            for command in commands:
                with self.subTest(command=command):
                    decision = self.module.evaluate_event(
                        {
                            "hook_event_name": "PreToolUse",
                            "tool_name": "Bash",
                            "cwd": str(root),
                            "tool_input": {"command": command},
                        },
                        root,
                    )
                    self.assertEqual(
                        decision["hookSpecificOutput"]["permissionDecision"], "deny"
                    )

    def test_bash_cwd_and_read_only_allowlist_fail_closed(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio/project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            allowed = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "cwd": str(root),
                    "tool_input": {"command": "git status --short"},
                },
                root,
            )
            self.assertIsNone(allowed)

            for cwd in (str(root / ".studio"), str(root.parent)):
                with self.subTest(cwd=cwd):
                    decision = self.module.evaluate_event(
                        {
                            "hook_event_name": "PreToolUse",
                            "tool_name": "Bash",
                            "cwd": cwd,
                            "tool_input": {"command": "git status"},
                        },
                        root,
                    )
                    self.assertEqual(
                        decision["hookSpecificOutput"]["permissionDecision"], "deny"
                    )

            with self.assertRaises(self.module.HookInputError):
                self.module.evaluate_event(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Bash",
                        "tool_input": {"command": "git status"},
                    },
                    root,
                )

    def test_relative_write_target_is_resolved_from_official_cwd(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio/project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            nested = root / "nested"
            nested.mkdir()
            decision = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "cwd": str(nested),
                    "tool_input": {
                        "file_path": "../.studio/project-state.json",
                        "content": "{}",
                    },
                },
                root,
            )
            self.assertEqual(
                decision["hookSpecificOutput"]["permissionDecision"], "deny"
            )
            outside = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "cwd": str(nested),
                    "tool_input": {
                        "file_path": "../../outside-project.txt",
                        "content": "forbidden",
                    },
                },
                root,
            )
            self.assertEqual(
                outside["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_allowed_read_paths_must_stay_inside_project_and_avoid_credentials(
        self,
    ) -> None:
        with TemporaryDirectory() as tmp, TemporaryDirectory() as external_tmp:
            root = Path(tmp)
            (root / ".studio").mkdir()
            (root / ".studio/project-state.json").write_text(
                '{"schema_version": 1}\n', encoding="utf-8"
            )
            (root / "src").mkdir()
            (root / "src/readme.txt").write_text("safe\n", encoding="utf-8")
            (root / ".env").write_text("fixture-only\n", encoding="utf-8")
            external = Path(external_tmp) / "outside.txt"
            external.write_text("outside\n", encoding="utf-8")
            (root / "outside-link").symlink_to(external)

            allowed = (
                "git status --short",
                "git diff -- src/readme.txt",
                "cat src/readme.txt",
                "head -n 1 src/readme.txt",
                "ls -la src",
                "rg --no-config safe src",
            )
            for command in allowed:
                with self.subTest(allowed=command):
                    self.assertIsNone(
                        self.module.evaluate_event(
                            {
                                "hook_event_name": "PreToolUse",
                                "tool_name": "Bash",
                                "cwd": str(root),
                                "tool_input": {"command": command},
                            },
                            root,
                        )
                    )

            denied = (
                "cat ../outside.txt",
                "cat /etc/passwd",
                "cat ~/.ssh/id_rsa",
                "cat .env",
                "cat outside-link",
                "head -n 1 ../outside.txt",
                "ls ../",
                "git diff -- ../outside.txt",
                "git show HEAD:.env",
                "rg safe src",
                "rg --no-config safe ../",
                "rg --no-config --files-from paths.txt safe src",
                "rg --no-config --pre helper safe src",
                "rg --no-config --hostname-bin helper safe src",
                "rg --no-config --ignore-file .env safe src",
                "rg --no-config --hidden safe .",
                "rg --no-config --no-ignore safe .",
                "rg --no-config --unrestricted safe .",
                "rg --no-config -u safe .",
            )
            for command in denied:
                with self.subTest(denied=command):
                    decision = self.module.evaluate_event(
                        {
                            "hook_event_name": "PreToolUse",
                            "tool_name": "Bash",
                            "cwd": str(root),
                            "tool_input": {"command": command},
                        },
                        root,
                    )
                    self.assertEqual(
                        decision["hookSpecificOutput"]["permissionDecision"],
                        "deny",
                    )

            secret_cwd = root / ".ssh"
            secret_cwd.mkdir()
            cwd_decision = self.module.evaluate_event(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "cwd": str(secret_cwd),
                    "tool_input": {"command": "rg --no-config safe"},
                },
                root,
            )
            self.assertEqual(
                cwd_decision["hookSpecificOutput"]["permissionDecision"], "deny"
            )

    def test_task_completed_blocks_without_provider_pass_and_uses_exit2(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            payload = {"hook_event_name": "TaskCompleted"}

            decision = self.module.evaluate_event(payload, root)
            self.assertEqual(decision["decision"], "block")
            self.assertIn("missing-review-gate-evidence", decision["reason"])

            completed = subprocess.run(
                [sys.executable, str(self.script), "--project-root", str(root)],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 2)
            self.assertIn("Studio review gate blocked TaskCompleted", completed.stderr)

    def test_teammate_idle_blocks_without_provider_pass_and_uses_exit2(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            completed = subprocess.run(
                [sys.executable, str(self.script), "--project-root", str(root)],
                input=json.dumps({"hook_event_name": "TeammateIdle"}),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 2)
            self.assertIn("Studio review gate blocked TeammateIdle", completed.stderr)

    def test_stop_events_use_json_block_and_stop_hook_active_allows_exit(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            completed = subprocess.run(
                [sys.executable, str(self.script), "--project-root", str(root)],
                input=json.dumps({"hook_event_name": "Stop"}),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertEqual(json.loads(completed.stdout)["decision"], "block")

            guarded = subprocess.run(
                [sys.executable, str(self.script), "--project-root", str(root)],
                input=json.dumps(
                    {"hook_event_name": "Stop", "stop_hook_active": True}
                ),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(guarded.returncode, 0)
            self.assertEqual(guarded.stdout, "")
            self.assertEqual(guarded.stderr, "")

    def test_task_completed_allows_only_provider_authored_hash_bound_pass(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            payload = {
                "hook_event_name": "TaskCompleted",
            }
            self.write_projection(root, self.provider_pass_evidence(root, "TaskCompleted"))
            self.assertIsNone(self.module.evaluate_event(payload, root))

            forged = self.provider_pass_evidence(root, "TaskCompleted")
            forged["decision"]["decisionHash"] = "0" * 64
            core = dict(forged)
            core.pop("evidenceHash")
            forged["evidenceHash"] = self.module._canonical_hash(core)
            self.write_projection(root, forged)
            decision = self.module.evaluate_event(payload, root)
            self.assertEqual(decision["decision"], "block")
            self.assertIn("decision-hash-mismatch", decision["reason"])

            http_fail_open = self.provider_pass_evidence(root, "TaskCompleted")
            http_fail_open["source"] = "http"
            core = dict(http_fail_open)
            core.pop("evidenceHash")
            http_fail_open["evidenceHash"] = self.module._canonical_hash(core)
            self.write_projection(root, http_fail_open)
            decision = self.module.evaluate_event(payload, root)
            self.assertEqual(decision["decision"], "block")
            self.assertIn("provider-authored", decision["reason"])

    def test_lifecycle_rejects_same_context_non_read_only_and_unavailable_reviewer(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            cases = []
            same_context = self.provider_pass_evidence(root, "TaskCompleted")
            same_context["validatorContextId"] = same_context["executorContextId"]
            core = dict(same_context)
            core.pop("evidenceHash")
            same_context["evidenceHash"] = self.module._canonical_hash(core)
            cases.append(("same-context", same_context, "distinct-context"))

            not_read_only = self.provider_pass_evidence(root, "TaskCompleted")
            not_read_only["productSourceReadOnly"] = False
            core = dict(not_read_only)
            core.pop("evidenceHash")
            not_read_only["evidenceHash"] = self.module._canonical_hash(core)
            cases.append(("non-read-only", not_read_only, "read-only"))

            unavailable = self.provider_pass_evidence(root, "TaskCompleted")
            unavailable["reviewerAvailable"] = False
            core = dict(unavailable)
            core.pop("evidenceHash")
            unavailable["evidenceHash"] = self.module._canonical_hash(core)
            cases.append(("unavailable", unavailable, "reviewer-unavailable"))

            for name, evidence, expected in cases:
                with self.subTest(name=name):
                    self.write_projection(root, evidence)
                    decision = self.module.evaluate_event(
                        {"hook_event_name": "TaskCompleted"},
                        root,
                    )
                    self.assertEqual(decision["decision"], "block")
                    self.assertIn(expected, decision["reason"])

    def test_lifecycle_rejects_tracked_snapshot_drift_after_pass(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            self.write_projection(root, self.provider_pass_evidence(root, "TaskCompleted"))
            (root / "src" / "product.txt").write_text("mutated\n", encoding="utf-8")

            decision = self.module.evaluate_event({"hook_event_name": "TaskCompleted"}, root)

            self.assertEqual(decision["decision"], "block")
            self.assertIn("tracked-snapshot-drift:src/product.txt", decision["reason"])

    def test_lifecycle_rejects_tracked_snapshot_mode_change_after_pass(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            product = root / "src" / "product.txt"
            self.write_projection(root, self.provider_pass_evidence(root, "TaskCompleted"))
            product.chmod(stat.S_IMODE(product.stat().st_mode) | stat.S_IXUSR)

            decision = self.module.evaluate_event({"hook_event_name": "TaskCompleted"}, root)

            self.assertEqual(decision["decision"], "block")
            self.assertIn("tracked-snapshot-drift:src/product.txt", decision["reason"])

    def test_lifecycle_rejects_tracked_snapshot_symlink_and_path_escape(self) -> None:
        with TemporaryDirectory() as tmp, TemporaryDirectory() as external_tmp:
            root = self.active_root(tmp)
            external = Path(external_tmp) / "outside.txt"
            external.write_text("outside\n", encoding="utf-8")
            symlink = root / "src" / "linked.txt"
            symlink.symlink_to(external)

            symlink_evidence = self.provider_pass_evidence(root, "TaskCompleted")
            symlink_evidence["trackedSnapshot"] = [
                {
                    "path": "src/linked.txt",
                    "mode": "100644",
                    "sha256": "0" * 64,
                }
            ]
            core = dict(symlink_evidence)
            core.pop("evidenceHash")
            symlink_evidence["evidenceHash"] = self.module._canonical_hash(core)
            self.write_projection(root, symlink_evidence)
            decision = self.module.evaluate_event({"hook_event_name": "TaskCompleted"}, root)
            self.assertEqual(decision["decision"], "block")
            self.assertIn("tracked-snapshot-symlink-path", decision["reason"])

            escape_evidence = self.provider_pass_evidence(root, "TaskCompleted")
            escape_evidence["trackedSnapshot"][0]["path"] = "../outside.txt"
            core = dict(escape_evidence)
            core.pop("evidenceHash")
            escape_evidence["evidenceHash"] = self.module._canonical_hash(core)
            self.write_projection(root, escape_evidence)
            decision = self.module.evaluate_event({"hook_event_name": "TaskCompleted"}, root)
            self.assertEqual(decision["decision"], "block")
            self.assertIn("invalid-tracked-snapshot-path", decision["reason"])

    def test_stop_subagent_stop_recursion_guard_and_pass_semantics(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            missing = self.module.evaluate_event({"hook_event_name": "Stop"}, root)
            self.assertEqual(missing["decision"], "block")

            guarded = self.module.evaluate_event(
                {"hook_event_name": "Stop", "stop_hook_active": True},
                root,
            )
            self.assertIsNone(guarded)

            capped = self.module.evaluate_event(
                {"hook_event_name": "SubagentStop", "stop_hook_count": 8},
                root,
            )
            self.assertIsNone(capped)

            passed = self.module.evaluate_event(
                {"hook_event_name": "SubagentStop"},
                root,
            )
            self.assertEqual(passed["decision"], "block")
            self.write_projection(root, self.provider_pass_evidence(root, "SubagentStop"))
            passed = self.module.evaluate_event({"hook_event_name": "SubagentStop"}, root)
            self.assertIsNone(passed)

    def test_non_blocking_events_only_add_context(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            for event in ("PostToolUse", "PostToolBatch", "SubagentStart"):
                with self.subTest(event=event):
                    decision = self.module.evaluate_event(
                        {"hook_event_name": event},
                        root,
                    )
                    self.assertNotEqual(decision.get("decision"), "block")
                    self.assertIn("additionalContext", decision["hookSpecificOutput"])

    def test_config_change_blocks_review_downgrade_but_not_policy_settings(self) -> None:
        with TemporaryDirectory() as tmp:
            root = self.active_root(tmp)
            downgrade = self.module.evaluate_event(
                {
                    "hook_event_name": "ConfigChange",
                    "changes": [{"path": "review_gate.enabled", "after": False}],
                },
                root,
            )
            self.assertEqual(downgrade["decision"], "block")

            policy_settings = self.module.evaluate_event(
                {
                    "hook_event_name": "ConfigChange",
                    "source": "policy_settings",
                    "file_path": ".claude/settings.json",
                },
                root,
            )
            self.assertNotEqual(policy_settings.get("decision"), "block")

            project_settings = self.module.evaluate_event(
                {
                    "hook_event_name": "ConfigChange",
                    "source": "project_settings",
                    "file_path": ".claude/settings.json",
                },
                root,
            )
            self.assertEqual(project_settings["decision"], "block")

            local_settings = self.module.evaluate_event(
                {
                    "hook_event_name": "ConfigChange",
                    "source": "local_settings",
                    "file_path": ".claude/settings.json",
                },
                root,
            )
            self.assertEqual(local_settings["decision"], "block")


if __name__ == "__main__":
    unittest.main()
