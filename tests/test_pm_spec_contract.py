from pathlib import Path
import json
import unittest

from module_loader import REPO_ROOT


class PmSpecContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.skill = (
            REPO_ROOT / "packages/pm-spec/SKILL.md"
        ).read_text(encoding="utf-8")
        self.checklist = (
            REPO_ROOT / "packages/pm-spec/references/b2b-decision-checklist.md"
        ).read_text(encoding="utf-8")

    def test_recommendation_follows_full_chain_analysis(self) -> None:
        for required in (
            "画完整业务链",
            "固定产品数据语义",
            "横扫异常与补偿",
            "比较方案，不先押答案",
            "通过推荐闸门",
            "明确不影响",
            "条件式推荐",
        ):
            self.assertIn(required, self.skill)

    def test_b2b_checklist_covers_shared_components_and_failure_modes(self) -> None:
        for required in (
            "角色与责任",
            "产品数据事实",
            "共享组件与复用边界",
            "并发、幂等与重复",
            "失败、补偿与恢复",
            "文件与外部系统",
            "运营、审计与可观察性",
        ):
            self.assertIn(required, self.checklist)

    def test_product_boundary_does_not_turn_into_technical_design(self) -> None:
        self.assertIn("不等于指定数据库实现", self.skill)
        self.assertIn("不替研发选择表名、框架、SDK 或部署方案", self.skill)
        self.assertIn("`spec-to-contract`", self.skill)

    def test_eval_cases_cover_data_component_and_ambiguous_demand(self) -> None:
        evals = json.loads(
            (REPO_ROOT / "packages/pm-spec/evals/evals.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(evals["skill_name"], "pm-spec")
        ids = [item["id"] for item in evals["evals"]]
        self.assertEqual(len(ids), len(set(ids)))
        for item in evals["evals"]:
            self.assertTrue(item["expected_output"].strip())
        prompts = "\n".join(item["prompt"] for item in evals["evals"])
        self.assertIn("文件或链接", prompts)
        self.assertIn("审批组件", prompts)
        self.assertIn("还没想清楚", prompts)
        self.assertIn("选中段落批注", prompts)
        self.assertIn("日期格式显示错了", prompts)
        self.assertIn("不要写一份很长的 PRD", prompts)
        self.assertIn("换电脑继续填写", prompts)

    def test_product_decisions_are_testable_without_deploying(self) -> None:
        for marker in (
            "产品架构",
            "交互取舍",
            "角色",
            "结果未知",
            "## ACT-EDIT",
            "interactive-prototype",
            "flow.json",
        ):
            self.assertIn(marker, self.skill)
        cases = json.loads(
            (REPO_ROOT / "packages/pm-spec/evals/evals.json").read_text(encoding="utf-8")
        )["evals"]
        # Check the oracle for each independent risk, not a frozen case count.
        for scenario, expected in (
            ("统一模块命名", ("模块目录", "旧名", "停用")),
            ("批量借出", ("模块", "数据流", "部分成功", "保留")),
            ("生效日期", ("在途", "待确认", "重算")),
            ("仅复刻", ("interactive-prototype", "1:1")),
            ("实施合同", ("spec-to-contract", "不重写")),
        ):
            with self.subTest(scenario=scenario):
                self.assertTrue(any(
                    scenario in case["prompt"] and
                    all(term in case["expected_output"] for term in expected)
                    for case in cases
                ))

    def test_new_projects_and_renames_use_one_module_directory(self) -> None:
        architecture = (
            REPO_ROOT / "packages/pm-spec/references/product-architecture.md"
        ).read_text(encoding="utf-8")
        for key in ("moduleSource", "moduleId", "pageId"):
            self.assertIn(key, self.skill)
        for term in ("modules.json", "aliases", "retired", "查重", "改名", "停用"):
            self.assertIn(term, architecture)

    def test_optional_handoffs_do_not_replace_product_contract(self) -> None:
        self.assertIn("`agents-map`", self.skill)
        self.assertIn("`excalidraw-diagram`", self.skill)
        self.assertIn("不得替代", self.skill)

    def test_browser_review_is_an_explicit_provider_handoff(self) -> None:
        for required in (
            "浏览器评审闭环",
            "PRD Review Provider",
            "review-complete.json",
            "Markdown 是唯一 canonical PRD",
            "公网写入必须",
        ):
            self.assertIn(required, self.skill)
        review = (
            REPO_ROOT / "packages/pm-spec/references/review-loop.md"
        ).read_text(encoding="utf-8")
        self.assertIn("planning/prd/archive/Vx/Vx.y/", review)
        self.assertIn("不会被浏览器自动唤醒", review)

    def test_change_depth_and_business_readability_are_explicit(self) -> None:
        for required in (
            "Studio Lite",
            "Mini Spec",
            "不得用裸路径",
            "业务模块",
        ):
            self.assertIn(required, self.skill)
        reference = (
            REPO_ROOT
            / "packages/pm-spec/references/change-depth-and-business-review.md"
        ).read_text(encoding="utf-8")
        for required in (
            "轻量 Bug",
            "边界 Bug / Mini Spec",
            "路径不得裸列",
            "修改前发生什么 / 修改后发生什么",
        ):
            self.assertIn(required, reference)

    def test_long_form_draft_recovery_is_a_product_decision(self) -> None:
        self.assertIn("长表单与草稿恢复", self.skill)
        reference = (
            REPO_ROOT
            / "packages/pm-spec/references/form-draft-recovery.md"
        ).read_text(encoding="utf-8")
        for required in (
            "浏览器临时草稿",
            "服务端正式草稿",
            "双层草稿",
            "sessionStorage",
            "敏感数据",
            "attachment_id",
            "提交结果未知",
            "不得触发正式流程",
        ):
            self.assertIn(required, reference)
        self.assertIn("长表单、草稿与中断恢复", self.checklist)


if __name__ == "__main__":
    unittest.main()
