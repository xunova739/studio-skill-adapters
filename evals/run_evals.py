#!/usr/bin/env python3
"""Execute trigger and fixture evals; record hashes instead of raw output."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Dict, List, Mapping


class EvalError(ValueError):
    pass


RUNNER_PATTERN = re.compile(
    r"(?:run-id\s+[A-Za-z0-9._-]+|resume\s+run-id|(?:持续|全自动|自动)执行\s*run-id|恢复\s*run-id)",
    re.IGNORECASE,
)
SELF_IMPROVE_PATTERNS = (
    re.compile(
        r"(?=.*(?:Skill|代码|仓库|实现|适配器))"
        r"(?=.*(?:独立假设|多个假设|竞争假设))"
        r"(?=.*(?:最多.{0,8}轮|不超过.{0,8}轮|有限.{0,8}轮))"
        r"(?=.*(?:评测分数|基准|benchmark|分数比较|指标比较))"
        r"(?=.*(?:迭代|优化|改进))",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?=.*(?:codebase|skill|adapter|implementation|repository|代码|仓库|实现|适配器))"
        r"(?=.*(?:sealed benchmark|benchmark|冻结评测|基准))"
        r"(?=.*(?:competing hypotheses|independent hypotheses|多个假设|独立假设|竞争假设))"
        r"(?=.*(?:at most|max(?:imum)?.{0,12}rounds?|finite rounds?|最多.{0,8}轮))"
        r"(?=.*(?:improv|optimi|迭代优化|迭代改进))",
        re.IGNORECASE,
    ),
)
ROUTER_PATTERNS = (
    re.compile(r"项目.*(?:阶段|下一步)"),
    re.compile(r"(?:现有|existing).*(?:PRD|任务|task)", re.IGNORECASE),
    re.compile(r"(?:what stage|what.*next action)", re.IGNORECASE),
    re.compile(r"(?:开启|进入|使用).*(?:自动模式|自主模式)"),
)
DEMAND_DISCOVERY_PATTERNS = (
    re.compile(r"(?:需求还没想清楚|先.*聊清.*需求|先.*问清楚)"),
    re.compile(r"(?:业务流程|业务事实).*(?:推导|收敛|数据对象|表)"),
    re.compile(r"(?:表太多|多少张表|表.*(?:合并|拆分|收敛)|(?:页面|状态).*一张表)"),
    re.compile(r"(?:clarify|discover).*(?:requirements|business facts|workflow)", re.IGNORECASE),
)
PM_SPEC_PATTERNS = (
    re.compile(r"(?:写|编写|完善|修改|评审|梳理|输出).*(?:PRD|产品需求|需求文档|产品规格|功能方案)", re.IGNORECASE),
    re.compile(r"(?:PRD|产品需求|需求文档|产品规格).*(?:推荐方案|上下游|异常|权限|数据)", re.IGNORECASE),
    re.compile(r"(?:write|draft|revise|review).*(?:PRD|product spec|feature brief)", re.IGNORECASE),
)
SPEC_TO_CONTRACT_PATTERNS = (
    re.compile(
        r"(?:已确认|已批准|Approved).*(?:PRD|产品规格).*(?:Story|Task|实施合同|scopeFiles|机器合同)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:PRD|产品规格).*(?:拆成|转换为|编译为).*(?:Story|Task|实施合同|机器任务)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:review|validate|检查).*(?:task contract|implementation contract|scopeFiles|machine DAG)",
        re.IGNORECASE,
    ),
)
ONEDAY_PATTERNS = (
    re.compile(
        r"(?:OneDay|1d\s*平台|WebContainer|OneDay\s*Cloud|oneday-frontend-sdk).*(?:适配|检查|缺口|灰度|发布|迁移|门禁)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:适配|检查|缺口|灰度|发布|迁移|门禁).*(?:OneDay|1d\s*平台|WebContainer|BUC|OneDay\s*Cloud)",
        re.IGNORECASE,
    ),
)
COMMAND_PREFIX = ["python3", "-m", "unittest"]


def route_prompt(prompt: str) -> str:
    if RUNNER_PATTERN.search(prompt):
        return "studio-runner"
    if any(pattern.search(prompt) for pattern in SELF_IMPROVE_PATTERNS):
        return "studio-self-improve"
    if any(pattern.search(prompt) for pattern in ONEDAY_PATTERNS):
        return "1d-platform-dev"
    if any(pattern.search(prompt) for pattern in SPEC_TO_CONTRACT_PATTERNS):
        return "spec-to-contract"
    if any(pattern.search(prompt) for pattern in DEMAND_DISCOVERY_PATTERNS):
        return "demand-discovery"
    if any(pattern.search(prompt) for pattern in PM_SPEC_PATTERNS):
        return "pm-spec"
    if any(pattern.search(prompt) for pattern in ROUTER_PATTERNS):
        return "autonomous-studio"
    return "none"


def load_cases(path: Path) -> List[Dict[str, object]]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schemaVersion") != 1 or not isinstance(value.get("cases"), list):
        raise EvalError("eval file has an invalid schema")
    identifiers = [case.get("id") for case in value["cases"]]
    if any(not isinstance(identifier, str) or not identifier for identifier in identifiers):
        raise EvalError("eval case ids must be non-empty strings")
    if len(identifiers) != len(set(identifiers)):
        raise EvalError("eval case ids must be unique")
    return value["cases"]


def _run_case(case: Mapping[str, object], repo_root: Path) -> Dict[str, object]:
    kind = case.get("kind")
    if kind == "trigger":
        actual = route_prompt(str(case.get("prompt", "")))
        expected = case.get("expectedRoute")
        return {
            "id": case["id"],
            "passed": actual == expected,
            "actualRoute": actual,
            "expectedRoute": expected,
        }
    if kind != "command":
        raise EvalError("eval case kind is unsupported")
    command = case.get("command")
    if not isinstance(command, list) or not all(
        isinstance(item, str) and item for item in command
    ):
        raise EvalError("eval command must be a string array")
    if command[:3] != COMMAND_PREFIX:
        raise EvalError("eval command is outside the unittest allowlist")
    required_environment = case.get("requiresEnv", [])
    if not isinstance(required_environment, list) or not all(
        isinstance(item, str) and item for item in required_environment
    ):
        raise EvalError("eval requiresEnv must be a string array")
    missing_environment = sorted(
        name for name in required_environment if not os.environ.get(name)
    )
    if missing_environment:
        return {
            "id": case["id"],
            "passed": False,
            "exitCode": None,
            "missingEnvironment": missing_environment,
        }
    completed = subprocess.run(
        command,
        cwd=repo_root,
        capture_output=True,
        check=False,
    )
    combined = completed.stdout + completed.stderr
    return {
        "id": case["id"],
        "passed": completed.returncode == 0,
        "exitCode": completed.returncode,
        "outputSha256": hashlib.sha256(combined).hexdigest(),
    }


def run_evals(cases_path: Path, repo_root: Path) -> Dict[str, object]:
    results = [_run_case(case, repo_root) for case in load_cases(cases_path)]
    return {
        "schemaVersion": 1,
        "passed": all(result["passed"] for result in results),
        "caseCount": len(results),
        "passedCount": sum(bool(result["passed"]) for result in results),
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path(__file__).with_name("evals.json"),
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[1]
    report = run_evals(args.cases, repo_root)
    serialized = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
