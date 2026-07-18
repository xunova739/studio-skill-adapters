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
        self.assertEqual(len(evals["evals"]), 6)
        prompts = "\n".join(item["prompt"] for item in evals["evals"])
        self.assertIn("文件或链接", prompts)
        self.assertIn("审批组件", prompts)
        self.assertIn("还没想清楚", prompts)
        self.assertIn("选中段落批注", prompts)
        self.assertIn("日期格式显示错了", prompts)
        self.assertIn("不要写一份很长的 PRD", prompts)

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


if __name__ == "__main__":
    unittest.main()
