#!/usr/bin/env python3
"""Preview and explicitly install the project-local Claude Hook adapter."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Dict, Mapping


class HookInstallError(RuntimeError):
    pass


RUNTIME_PATH = ".studio/runtime/claude/hook_adapter.py"
SETTINGS_PATH = ".claude/settings.json"
HOOK_COMMAND = 'python3 "${CLAUDE_PROJECT_DIR}/.studio/runtime/claude/hook_adapter.py" --project-root "${CLAUDE_PROJECT_DIR}"'
TOOL_MATCHER = "Write|Edit|MultiEdit|NotebookEdit|Bash"
HOOK_EVENTS = {
    "PreToolUse": TOOL_MATCHER,
    "PostToolUse": TOOL_MATCHER,
    "PostToolBatch": "",
    "SubagentStart": "",
    "SubagentStop": "",
    "TaskCompleted": "",
    "Stop": "",
    "ConfigChange": "",
    "TeammateIdle": "",
}


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _read(path: Path) -> bytes:
    return path.read_bytes() if path.exists() else b""


def _assert_regular_target(path: Path) -> None:
    if path.is_symlink():
        raise HookInstallError("Hook install target must not be a symlink")


def _handler(status_message: str) -> Dict[str, object]:
    return {
        "type": "command",
        "command": HOOK_COMMAND,
        "timeout": 10,
        "statusMessage": status_message,
    }


def _hook_entry(event: str, matcher: str) -> Dict[str, object]:
    entry = {
        "hooks": [
            _handler(f"Checking Studio {event} policy"),
        ],
    }
    if matcher:
        entry["matcher"] = matcher
    return entry


def _group_has_studio_handler(group: object) -> bool:
    return isinstance(group, dict) and any(
        isinstance(handler, dict) and handler.get("command") == HOOK_COMMAND
        for handler in group.get("hooks", [])
    )


def _merge_settings(payload: bytes) -> bytes:
    if payload:
        try:
            settings = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise HookInstallError("Project Claude settings are not valid JSON") from error
        if not isinstance(settings, dict):
            raise HookInstallError("Project Claude settings must be a JSON object")
    else:
        settings = {}
    merged = copy.deepcopy(settings)
    hooks = merged.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise HookInstallError("Project hooks setting must be an object")
    for event, matcher in HOOK_EVENTS.items():
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise HookInstallError(f"{event} setting must be a list")
        if not any(_group_has_studio_handler(group) for group in groups):
            groups.append(_hook_entry(event, matcher))
    return (
        json.dumps(merged, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def plan_install(project_root: Path, source_hook: Path) -> Dict[str, object]:
    project_root = project_root.resolve()
    if not project_root.is_dir():
        raise HookInstallError("Project root must be an existing directory")
    source_payload = source_hook.read_bytes()
    runtime = project_root / RUNTIME_PATH
    settings = project_root / SETTINGS_PATH
    _assert_regular_target(runtime)
    _assert_regular_target(settings)
    runtime_before = _read(runtime)
    settings_before = _read(settings)
    if runtime_before and runtime_before != source_payload:
        raise HookInstallError("Existing project Hook conflicts with Studio adapter")
    settings_after = _merge_settings(settings_before)
    changes = []
    if runtime_before != source_payload:
        changes.append(RUNTIME_PATH)
    if settings_before != settings_after:
        changes.append(SETTINGS_PATH)
    return {
        "schema_version": 1,
        "source_sha256": _sha(source_payload),
        "runtime_before_sha256": _sha(runtime_before),
        "settings_before_sha256": _sha(settings_before),
        "runtime_after": source_payload.decode("utf-8"),
        "settings_after": settings_after.decode("utf-8"),
        "changes": changes,
    }


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".studio-hook-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def apply_install(
    project_root: Path, source_hook: Path, plan: Mapping[str, object]
) -> Dict[str, object]:
    project_root = project_root.resolve()
    runtime = project_root / RUNTIME_PATH
    settings = project_root / SETTINGS_PATH
    _assert_regular_target(runtime)
    _assert_regular_target(settings)
    source_payload = source_hook.read_bytes()
    if _sha(source_payload) != plan.get("source_sha256"):
        raise HookInstallError("Hook source changed after preview")
    if _sha(_read(runtime)) != plan.get("runtime_before_sha256"):
        raise HookInstallError("Installed Hook changed after preview")
    if _sha(_read(settings)) != plan.get("settings_before_sha256"):
        raise HookInstallError("Project settings changed after preview")

    changes = list(plan.get("changes", []))
    if RUNTIME_PATH in changes:
        _atomic_write(runtime, str(plan["runtime_after"]).encode("utf-8"))
    if SETTINGS_PATH in changes:
        _atomic_write(settings, str(plan["settings_after"]).encode("utf-8"))
    receipt = {
        "schema_version": 1,
        "files": {
            RUNTIME_PATH: {
                "created": plan.get("runtime_before_sha256") == _sha(b""),
                "sha256": _sha(str(plan["runtime_after"]).encode("utf-8")),
            },
            SETTINGS_PATH: {
                "created": plan.get("settings_before_sha256") == _sha(b""),
                "sha256": _sha(str(plan["settings_after"]).encode("utf-8")),
            },
        },
    }
    return {"changed": len(changes), "paths": changes, "receipt": receipt}


def _settings_without_studio_hook(payload: bytes) -> bytes:
    settings = json.loads(payload.decode("utf-8"))
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        raise HookInstallError("Project hooks setting must be an object")
    for event in HOOK_EVENTS:
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise HookInstallError(f"{event} setting must be a list")
        retained = []
        for group in groups:
            if not isinstance(group, dict):
                retained.append(group)
                continue
            handlers = [
                handler
                for handler in group.get("hooks", [])
                if not (isinstance(handler, dict) and handler.get("command") == HOOK_COMMAND)
            ]
            if handlers:
                updated = copy.deepcopy(group)
                updated["hooks"] = handlers
                retained.append(updated)
        hooks[event] = retained
    return (
        json.dumps(settings, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def plan_uninstall(
    project_root: Path, receipt: Mapping[str, object]
) -> Dict[str, object]:
    project_root = project_root.resolve()
    files = receipt.get("files")
    if not isinstance(files, Mapping):
        raise HookInstallError("Uninstall requires an install receipt")
    runtime = project_root / RUNTIME_PATH
    settings = project_root / SETTINGS_PATH
    runtime_payload = _read(runtime)
    settings_payload = _read(settings)
    for relative, payload in (
        (RUNTIME_PATH, runtime_payload),
        (SETTINGS_PATH, settings_payload),
    ):
        record = files.get(relative)
        if not isinstance(record, Mapping) or _sha(payload) != record.get("sha256"):
            raise HookInstallError("Installed Hook artifact changed after installation")
    settings_after = _settings_without_studio_hook(settings_payload)
    return {
        "schema_version": 1,
        "runtime_before_sha256": _sha(runtime_payload),
        "settings_before_sha256": _sha(settings_payload),
        "remove_runtime": bool(files[RUNTIME_PATH].get("created")),
        "settings_after": settings_after.decode("utf-8"),
    }


def apply_uninstall(
    project_root: Path, plan: Mapping[str, object]
) -> Dict[str, object]:
    project_root = project_root.resolve()
    runtime = project_root / RUNTIME_PATH
    settings = project_root / SETTINGS_PATH
    if _sha(_read(runtime)) != plan.get("runtime_before_sha256"):
        raise HookInstallError("Installed Hook changed after uninstall preview")
    if _sha(_read(settings)) != plan.get("settings_before_sha256"):
        raise HookInstallError("Project settings changed after uninstall preview")
    removed = 0
    if plan.get("remove_runtime") and runtime.exists():
        runtime.unlink()
        removed += 1
    _atomic_write(settings, str(plan["settings_after"]).encode("utf-8"))
    return {"removed": removed, "updated": [SETTINGS_PATH]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("project_root", type=Path)
    parser.add_argument("--source-hook", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    plan = plan_install(args.project_root, args.source_hook)
    if args.apply:
        result = apply_install(args.project_root, args.source_hook, plan)
    else:
        result = {"changes": plan["changes"]}
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
