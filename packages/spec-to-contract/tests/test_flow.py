"""Behavior checks for the handoff, including intentionally broken plans."""
import json
import unittest
import sys
import subprocess
from hashlib import sha256
import test_contract_tool as fixtures
tool = fixtures.contract_tool


class FlowChecks(unittest.TestCase):
    def setUp(self):
        temporary, self.root = fixtures.ContractToolTest().project()
        self.addCleanup(temporary.cleanup)
        self.plan = fixtures.ContractToolTest().contract()
        self.task = self.plan["tasks"][0]
        self.task["sourceRefs"] = ["modules.json#MOD-SET","prd.md#ACT-SAVE", "flow.json#ACT-SAVE", "current.json#R-ACCESS"]
        self.task["stateTransitions"] = [
            {"aggregate": "setting", "from": "draft", "action": "save", "to": "saved"}
        ]
        self.task["acceptanceCriteria"][0] = "[T1] " + self.task["acceptanceCriteria"][0]
        for path in ("flow.json", "current.json", "modules.json"):
            self.plan["sourceArtifacts"].append({"kind":"data", "path":path, "sha256":"0"*64})
        self.prd = "## ACT-SAVE Save\n## ACT-PUBLISH Not approved\n"
        self.policy = {"id":"R-ACCESS", "version":"v2", "status":"active", "effectiveFrom":"2020-01-01"}
        self.module = {"id":"MOD-SET","name":"Settings","aliases":["Options"],"pages":["PG-1"],
                       "responsibility":"Manage settings","owner":"Admin","status":"active"}
        self.flow = {
            "moduleSource":"modules.json", "checks":list(self.task["checks"]),
            "rules":[{"id":"R-ACCESS","version":"v2","source":"current.json"}],
            "actions":[
                {"id":"ACT-SAVE", "moduleId":"MOD-SET","pageId":"PG-1", "status":"approved", "rules":["R-ACCESS"], "cases":["T1"],
                 **{k:self.task[k] for k in ("actors","stateTransitions","writes","sideEffects","mustNot")}},
                {"id":"ACT-PUBLISH","moduleId":"MOD-SET","status":"blocked","reason":"permission undecided"}
            ]
        }

    def run_plan(self):
        self.flow["prdSha256"] = sha256(self.prd.encode()).hexdigest()
        for path, value in [("modules.json",json.dumps({"modules":[self.module]})), ("prd.md", self.prd), ("flow.json", json.dumps(self.flow)),
                            ("current.json", json.dumps({"rules":[self.policy]}))]:
            (self.root / path).write_text(value, encoding="utf-8")
        return tool._stamp(self.plan, self.root)

    def test_partial_scope_reports_blocks(self):
        report = tool._validate_contract(self.run_plan(), self.root, check_hash=True)
        self.assertEqual(report["blockedActions"], ["ACT-PUBLISH"])
        self.assertEqual(report["coveredActions"], ["ACT-SAVE"])

    def test_missing_action_in_projection(self):
        self.prd += "## ACT-UNDO Undo\n"
        with self.assertRaisesRegex(tool.ContractError, "ACT-UNDO"):
            self.run_plan()

    def test_no_silent_downgrade(self):
        self.plan["sourceArtifacts"].pop(1)
        self.task["sourceRefs"].pop(2)
        with self.assertRaisesRegex(tool.ContractError, "flow.json"):
            self.run_plan()

    def test_blocked_cannot_enter_task(self):
        self.task["sourceRefs"].append("prd.md#ACT-PUBLISH")
        with self.assertRaisesRegex(tool.ContractError, "ACT-PUBLISH"):
            self.run_plan()

    def test_each_requirement_checked(self):
        for key, bad in [("actors",{"allowed":[],"forbidden":[]}), ("checks",["placeholder-not-installed"]), ("writes",[]),
                         ("stateTransitions",[]), ("sideEffects",[]),
                         ("mustNot",["something else"]),("acceptanceCriteria",["[T10] Save and reload"])]:
            with self.subTest(key=key):
                old = self.task[key]
                self.task[key] = bad
                with self.assertRaises(tool.ContractError):
                    self.run_plan()
                self.task[key] = old

    def test_outdated_policy(self):
        for change in [{"version":"v3"}, {"status":"retired"}, {"effectiveTo":"2021-01-01"},
                       {"effectiveFrom":"2999-01-01"}]:
            old = dict(self.policy)
            self.policy.update(change)
            with self.subTest(change=change), self.assertRaisesRegex(tool.ContractError,"R-ACCESS"):
                self.run_plan()
            self.policy = old

    def test_reject_extra_authority(self):
        self.task["actors"] = {"allowed":["owner","other"],"forbidden":["viewer"]}
        with self.assertRaises(tool.ContractError):
            self.run_plan()

    def test_read_only_with_no_writes(self):
        for key in ("writes","sideEffects","stateTransitions"):
            self.flow["actions"][0][key]=self.task[key]=[]
        self.task["acceptanceCriteria"]=["[T1] A viewer reads the unchanged setting"]
        self.run_plan()

    def test_retired_wrong_page_or_ambiguous_module(self):
        changes: list[dict] = [{"status":"retired"}, {"pages":["PG-2"]}, {"aliases":[" Settings "]}]
        for change in changes:
            old=dict(self.module)
            self.module.update(change)
            with self.subTest(change=change), self.assertRaises(tool.ContractError):
                self.run_plan()
            self.module=old

    def test_expired_projection_after_prd_change(self):
        self.run_plan()
        (self.root / "prd.md").write_text(self.prd+"Updated rule",encoding="utf-8")
        with self.assertRaisesRegex(tool.ContractError, "prdSha256"):
            tool._stamp(self.plan,self.root)

    def test_extra_policy_or_module_reference(self):
        self.flow["actions"][0]["rules"] = []
        self.policy["status"] = "retired"
        with self.assertRaises(tool.ContractError):
            self.run_plan()

    def test_every_task_needs_case_even_when_split(self):
        subtask = dict(self.task, id="TASK-002", acceptanceCriteria=["The change is audited"])
        self.plan["tasks"].append(subtask)
        with self.assertRaises(tool.ContractError):
            self.run_plan()

    def test_only_leading_case_is_special(self):
        self.task["acceptanceCriteria"] = ["[T1] When permission is revoked, response is [403]"]
        self.run_plan()

    def test_ui_case_cannot_silently_point_outside_action_list(self):
        self.flow["uiCases"] = ["T2"]
        with self.assertRaisesRegex(tool.ContractError, "unbound UI"):
            self.run_plan()

    def test_rename_without_changing_identity_and_duplicate_alias(self):
        self.module.update(name="Preferences", aliases=["Settings"])
        self.run_plan()
        with self.assertRaisesRegex(tool.ContractError,"duplicate module name"):
            tool._catalog([self.module, dict(self.module,id="MOD-OTHER",name="Other",aliases=["SETTINGS"])])

    def test_legacy_is_distinguished(self):
        plan = fixtures.ContractToolTest().contract()
        result = tool._validate_contract(tool._stamp(plan,self.root),self.root,check_hash=True)
        self.assertEqual(result["coverageMode"],"legacy-structure-only")

    def test_strict_mode_cannot_write_legacy_contract(self):
        draft = self.root / "draft.json"
        output = self.root / "tasks.json"
        draft.write_text(json.dumps(fixtures.ContractToolTest().contract()))
        result = subprocess.run(
            [sys.executable, "-B", str(fixtures.SCRIPT), "stamp", "--require-flow",
             "--project-root", str(self.root), "--input", str(draft), "--output", str(output)],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("action coverage required", result.stdout)
        self.assertFalse(output.exists())

    def test_local_demo_cannot_grant_production_authority(self):
        self.flow["scope"] = "local-demo"
        self.task.update(environmentMode="company_only", externalOnly=True, requiresApproval=True)
        with self.assertRaisesRegex(tool.ContractError, "local-demo"):
            self.run_plan()

    def test_blocked_dependency_cannot_be_marked_approved(self):
        self.flow["actions"][0]["requires"] = ["ACT-PUBLISH"]
        with self.assertRaisesRegex(tool.ContractError,"ACT-PUBLISH"):
            self.run_plan()
