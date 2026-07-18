#!/usr/bin/env python3
"""Configure a path-neutral Agent Center indirection as an explicit action."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Dict, Mapping


class AgentCenterConfigError(RuntimeError):
    pass


CONFIG_RELATIVE_PATH = ".studio/providers/ralph.json"


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _payload(variable: str) -> bytes:
    if (
        not variable
        or not variable.replace("_", "").isalnum()
        or variable.upper() != variable
    ):
        raise AgentCenterConfigError("Agent Center variable name is invalid")
    value = {
        "schemaVersion": 1,
        "providerId": "ralph-ai-coding-harness",
        "agentCenter": {
            "mode": "environment",
            "variable": variable,
            "required": True,
        },
        "experienceCapability": "unsupported-until-runtime-path-shim",
        "harnessLibraryGeneration": "disabled",
        "runResume": "blocked",
    }
    return (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def plan_configuration(
    target_root: Path,
    explicit: bool,
    variable: str = "RALPH_AGENT_CENTER",
) -> Dict[str, object]:
    if explicit is not True:
        raise AgentCenterConfigError(
            "configure-agent-center requires an explicit request"
        )
    target_root = target_root.resolve()
    if not target_root.is_dir():
        raise AgentCenterConfigError("Target root must be an existing directory")
    target = target_root / CONFIG_RELATIVE_PATH
    if target.is_symlink():
        raise AgentCenterConfigError("Agent Center config must not be a symlink")
    before = target.read_bytes() if target.exists() else b""
    after = _payload(variable)
    return {
        "schema_version": 1,
        "action": "configure-agent-center",
        "before_sha256": _sha(before),
        "after_sha256": _sha(after),
        "after": after.decode("utf-8"),
        "changed": before != after,
    }


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".ralph-config-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def apply_configuration(
    target_root: Path, plan: Mapping[str, object]
) -> Dict[str, object]:
    if plan.get("action") != "configure-agent-center":
        raise AgentCenterConfigError("Invalid Agent Center configuration preview")
    target_root = target_root.resolve()
    target = target_root / CONFIG_RELATIVE_PATH
    if target.is_symlink():
        raise AgentCenterConfigError("Agent Center config must not be a symlink")
    before = target.read_bytes() if target.exists() else b""
    if _sha(before) != plan.get("before_sha256"):
        raise AgentCenterConfigError("Agent Center config changed after preview")
    after = str(plan.get("after", "")).encode("utf-8")
    if _sha(after) != plan.get("after_sha256"):
        raise AgentCenterConfigError("Agent Center preview hash is invalid")
    if not plan.get("changed"):
        return {"changed": 0, "paths": []}
    _atomic_write(target, after)
    return {"changed": 1, "paths": [CONFIG_RELATIVE_PATH]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("target_root", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    plan = plan_configuration(args.target_root, explicit=True)
    result = (
        apply_configuration(args.target_root, plan)
        if args.apply
        else {"changed": int(bool(plan["changed"])), "paths": [CONFIG_RELATIVE_PATH]}
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
