#!/usr/bin/env python3
"""Run the pinned upstream full installer only inside a disposable staging root."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Dict


SCRIPT_ROOT = Path(__file__).resolve().parent
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))
import provider_adapter as adapter


class StagingError(RuntimeError):
    pass


REWRITE_PATHS = (
    "scripts/ralph/dashboard.py",
    "scripts/ralph/prompts/AGENTS.md",
    "scripts/ralph/prompts/CLAUDE.md",
)


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _contained(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as error:
        raise StagingError("staging path must stay inside the disposable root") from error
    return resolved


def _rewrite_staging(staging: Path) -> Dict[str, Dict[str, str]]:
    receipts: Dict[str, Dict[str, str]] = {}
    dashboard = staging / REWRITE_PATHS[0]
    before = dashboard.read_bytes()
    text = before.decode("utf-8")
    replacement = (
        'EXPERIENCE_LIBRARY_ROOT = '
        'Path(os.environ["RALPH_AGENT_CENTER"]).expanduser().resolve()'
    )
    text, count = re.subn(
        r"^EXPERIENCE_LIBRARY_ROOT\s*=\s*Path\(.+\)$",
        replacement,
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise StagingError("dashboard Agent Center rewrite did not match the pinned source")
    after = text.encode("utf-8")
    dashboard.write_bytes(after)
    receipts[REWRITE_PATHS[0]] = {
        "rule": "agent-center-from-environment-fail-closed",
        "beforeSha256": _sha(before),
        "afterSha256": _sha(after),
    }

    safe_lines = {
        REWRITE_PATHS[1]: (
            "- 可复用经验只通过项目配置生成的 "
            "scripts/ralph/prompts/HARNESS_LIBRARY.md 入口解析；未配置时停止经验库操作。"
        ),
        REWRITE_PATHS[2]: (
            "0. 可复用经验只通过项目配置生成的 "
            "scripts/ralph/prompts/HARNESS_LIBRARY.md 入口解析；未配置时停止经验库操作。"
        ),
    }
    for relative, safe_line in safe_lines.items():
        path = staging / relative
        before = path.read_bytes()
        lines = before.decode("utf-8").splitlines()
        matching = [index for index, line in enumerate(lines) if "/Users/" in line]
        if len(matching) != 1:
            raise StagingError("prompt Agent Center rewrite did not match the pinned source")
        lines[matching[0]] = safe_line
        after = ("\n".join(lines).rstrip() + "\n").encode("utf-8")
        path.write_bytes(after)
        receipts[relative] = {
            "rule": "relative-harness-library-entry",
            "beforeSha256": _sha(before),
            "afterSha256": _sha(after),
        }
    return receipts


def stage_full(
    provider_root: Path,
    sandbox_root: Path,
    target_root: Path,
) -> Dict[str, object]:
    provider_root = provider_root.resolve()
    target_root = target_root.resolve()
    sandbox_root.mkdir(parents=True, exist_ok=True)
    sandbox_root = sandbox_root.resolve()
    if sandbox_root.is_symlink() or target_root.is_symlink():
        raise StagingError("sandbox and target roots must not be symlinks")

    staging = _contained(sandbox_root / "staging-project", sandbox_root)
    agent_center = _contained(sandbox_root / "agent-center", sandbox_root)
    home = _contained(sandbox_root / "home", sandbox_root)
    temporary = _contained(sandbox_root / "tmp", sandbox_root)
    for path in (home, temporary):
        path.mkdir(parents=True, exist_ok=True)
    if staging.exists() and any(staging.iterdir()):
        raise StagingError("staging project must start empty")
    staging.mkdir(parents=True, exist_ok=True)

    before = adapter.verify_provider_version(provider_root)
    installer = provider_root / "bootstrap/install_full_harness.py"
    environment = {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", ""),
        "PYTHONNOUSERSITE": "1",
        "RALPH_AGENT_CENTER": str(agent_center),
        "TMPDIR": str(temporary),
    }
    completed = subprocess.run(
        [
            sys.executable,
            str(installer),
            str(staging),
            "--agent-center",
            str(agent_center),
        ],
        cwd=provider_root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if completed.returncode != 0:
        raise StagingError("pinned provider installer failed inside disposable staging")
    after = adapter.verify_provider_version(provider_root)
    if before != after:
        raise StagingError("provider source changed while staging")

    pointer = staging / "scripts/ralph/prompts/HARNESS_LIBRARY.md"
    if not pointer.is_file():
        raise StagingError("pinned installer did not generate the expected pointer")
    pointer.unlink()
    rewrites = _rewrite_staging(staging)
    report = adapter.inspect_staging(staging, target_root)
    return {
        "stagingRoot": staging,
        "agentCenterRoot": agent_center,
        "report": report,
        "rewriteReceipt": rewrites,
        "providerFiles": before,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider-root", type=Path, required=True)
    parser.add_argument("--sandbox-root", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    staged = stage_full(args.provider_root, args.sandbox_root, args.target)
    report = staged["report"]
    summary = {
        "allowed": len(report["allowed"]),
        "denied": len(report["denied"]),
        "blocked": len(report["blocked"]),
        "conflicts": len(report["conflicts"]),
        "unknown": len(report["unknown"]),
        "rewritten": len(staged["rewriteReceipt"]),
    }
    if args.apply:
        result = adapter.apply_staging(
            staged["stagingRoot"], args.target, report
        )
        summary["created"] = len(result["created"])
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
