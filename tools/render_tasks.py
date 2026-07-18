#!/usr/bin/env python3
"""Stamp the canonical machine Task source and render its read-only projection."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Dict, Mapping


class TaskProjectionError(ValueError):
    pass


MANIFEST_FIELDS = {
    "schemaVersion",
    "sourceOfTruth",
    "generatedProjection",
    "tasks",
}
TASK_FIELDS = {
    "id",
    "dependsOn",
    "scopeFiles",
    "acceptanceCriteria",
    "checks",
    "externalOnly",
    "executionRole",
    "databaseMode",
    "databaseCapabilities",
    "databaseScopes",
    "requiresApproval",
    "environmentRequirements",
    "minimumCheckLevel",
    "semanticConflictKeys",
    "priority",
    "definitionHash",
}
OPTIONAL_TASK_FIELDS = {
    "priority",
    "definitionHash",
    "environmentRequirements",
    "minimumCheckLevel",
    "semanticConflictKeys",
}
DYNAMIC_FIELDS = {
    "status",
    "attempt",
    "attempts",
    "retry",
    "retries",
    "result",
    "commit",
    "active",
}


def _canonical_hash(value: object) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _definition_hash(task: Mapping[str, object]) -> str:
    value = copy.deepcopy(dict(task))
    value.pop("definitionHash", None)
    return _canonical_hash(value)


def load_manifest(path: Path) -> Dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise TaskProjectionError("task manifest is unreadable or invalid") from error
    if not isinstance(value, dict):
        raise TaskProjectionError("task manifest must be an object")
    return value


def stamp_manifest(manifest: Mapping[str, object]) -> Dict[str, object]:
    value = copy.deepcopy(dict(manifest))
    if set(value) != MANIFEST_FIELDS:
        raise TaskProjectionError("task manifest fields do not match the contract")
    if value.get("schemaVersion") != 1 or value.get("sourceOfTruth") != "machine":
        raise TaskProjectionError("task manifest identity is invalid")
    if value.get("generatedProjection") != "docs/TASKS.md":
        raise TaskProjectionError("task projection path is invalid")
    tasks = value.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise TaskProjectionError("task manifest requires a non-empty tasks array")

    identifiers = set()
    stamped = []
    for raw in tasks:
        if not isinstance(raw, dict):
            raise TaskProjectionError("each task must be an object")
        if set(raw) & DYNAMIC_FIELDS:
            raise TaskProjectionError("dynamic execution state does not belong in tasks")
        if not set(raw) <= TASK_FIELDS:
            raise TaskProjectionError("task contains unsupported fields")
        required = TASK_FIELDS - OPTIONAL_TASK_FIELDS
        if not required <= set(raw):
            raise TaskProjectionError("task is missing required definition fields")
        task_id = raw.get("id")
        if not isinstance(task_id, str) or not task_id or task_id in identifiers:
            raise TaskProjectionError("task ids must be non-empty and unique")
        identifiers.add(task_id)
        role = raw.get("executionRole")
        database_mode = raw.get("databaseMode")
        capabilities = raw.get("databaseCapabilities")
        scopes = raw.get("databaseScopes")
        requires_approval = raw.get("requiresApproval")
        if not isinstance(capabilities, list) or not all(
            isinstance(item, str) and item for item in capabilities
        ):
            raise TaskProjectionError("task databaseCapabilities must be an array")
        if not isinstance(scopes, list) or not all(
            isinstance(item, str) and item for item in scopes
        ):
            raise TaskProjectionError("task databaseScopes must be an array")
        if not isinstance(requires_approval, bool):
            raise TaskProjectionError("task requiresApproval must be boolean")
        environment_requirements = raw.get("environmentRequirements", [])
        if (
            not isinstance(environment_requirements, list)
            or not all(isinstance(item, str) for item in environment_requirements)
            or len(environment_requirements) != len(set(environment_requirements))
            or any(item != "disposable-database" for item in environment_requirements)
        ):
            raise TaskProjectionError("task environmentRequirements are invalid")
        minimum_check_level = raw.get("minimumCheckLevel")
        if minimum_check_level not in {None, "story", "batch", "phase"}:
            raise TaskProjectionError("task minimumCheckLevel is invalid")
        semantic_keys = raw.get("semanticConflictKeys", [])
        if (
            not isinstance(semantic_keys, list)
            or len(semantic_keys) > 16
            or not all(isinstance(item, str) and item for item in semantic_keys)
            or len(semantic_keys) != len(set(semantic_keys))
        ):
            raise TaskProjectionError("task semanticConflictKeys are invalid")
        if role == "code-executor":
            if database_mode != "none" or capabilities or scopes or requires_approval:
                raise TaskProjectionError("code task may not request database authority")
        elif role == "database-schema-executor":
            if (
                database_mode != "migration-provider"
                or not capabilities
                or not scopes
                or requires_approval is not True
            ):
                raise TaskProjectionError(
                    "database task requires provider mode, scope, capabilities, and approval"
                )
        else:
            raise TaskProjectionError("task executionRole is unsupported")
        task = copy.deepcopy(raw)
        task["definitionHash"] = _definition_hash(task)
        stamped.append(task)
    value["tasks"] = stamped
    return value


def validate_manifest(manifest: Mapping[str, object]) -> Dict[str, object]:
    stamped = stamp_manifest(manifest)
    supplied_tasks = manifest.get("tasks", [])
    for supplied, expected in zip(supplied_tasks, stamped["tasks"]):
        if supplied.get("definitionHash") != expected["definitionHash"]:
            raise TaskProjectionError("task definitionHash is missing or stale")
    return copy.deepcopy(dict(manifest))


def render_projection(manifest: Mapping[str, object]) -> str:
    validated = validate_manifest(manifest)
    lines = [
        "<!-- generated projection; do not edit -->",
        "# Autonomous Studio Refactor Tasks",
        "",
        "Canonical source: contracts/tasks.json",
        "",
        "This page contains stable definitions only. Attempt, status, retry, result, and commit state belong to the Provider run.",
        "",
    ]
    for task in validated["tasks"]:
        lines.extend(
            [
                "## {}".format(task["id"]),
                "",
                "- Priority: {}".format(task.get("priority", "-")),
                "- Depends on: {}".format(", ".join(task["dependsOn"]) or "none"),
                "- External only: {}".format(str(task["externalOnly"]).lower()),
                "- Execution role: {}".format(task["executionRole"]),
                "- Database mode: {}".format(task["databaseMode"]),
                "- Database capabilities: {}".format(
                    ", ".join(task["databaseCapabilities"]) or "none"
                ),
                "- Database scopes: {}".format(
                    ", ".join(task["databaseScopes"]) or "none"
                ),
                "- Requires approval: {}".format(
                    str(task["requiresApproval"]).lower()
                ),
                "- Environment requirements: {}".format(
                    ", ".join(task.get("environmentRequirements", [])) or "none"
                ),
                "- Minimum check level: {}".format(
                    task.get("minimumCheckLevel", "story")
                ),
                "- Semantic conflict keys: {}".format(
                    ", ".join(task.get("semanticConflictKeys", [])) or "derived"
                ),
                "- Scope: {}".format(", ".join(task["scopeFiles"])),
                "- Definition hash: {}".format(task["definitionHash"]),
                "- Acceptance:",
            ]
        )
        lines.extend("  - {}".format(item) for item in task["acceptanceCriteria"])
        lines.append("- Checks:")
        lines.extend("  - {}".format(item) for item in task["checks"])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _atomic_write(path: Path, payload: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".tasks-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--projection", type=Path, required=True)
    parser.add_argument("--stamp", action="store_true")
    args = parser.parse_args()
    manifest = load_manifest(args.manifest)
    if args.stamp:
        manifest = stamp_manifest(manifest)
        _atomic_write(
            args.manifest,
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
    else:
        manifest = validate_manifest(manifest)
    _atomic_write(args.projection, render_projection(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
