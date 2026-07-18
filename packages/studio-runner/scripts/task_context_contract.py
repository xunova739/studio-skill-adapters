#!/usr/bin/env python3
"""Pure Task context, delivery, occupancy, scope-gap, and handoff contracts.

The module writes no files and starts no processes. Provider adapters own
repository discovery, model delivery, leases, and runtime persistence.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import PurePosixPath
import re
from typing import Any, Mapping, Optional, Sequence


class TaskContextError(ValueError):
    """Raised when Task context evidence is incomplete, stale, or unsafe."""


_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_GIT_HEAD = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_PROFILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_NEXT_ACTIONS = frozenset(
    {"resume-building", "resume-validating", "repair-review-items", "scope-review"}
)
_OCCUPANCY_STATES = frozenset(
    {"free", "observed-worktree", "claimed", "prepared", "candidate"}
)
_COMPLETED_STATUSES = frozenset({"passed", "schema_verified"})
_SEMANTIC_TARGET_STATES = frozenset(
    {
        "pending",
        "prepared",
        "candidate",
        "building",
        "retrying",
        "validating",
        "passed",
        "schema_verified",
    }
)


def _canonical_hash(value: Mapping[str, Any]) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _object(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TaskContextError(f"{label} must be an object")
    return value


def _exact_fields(value: Mapping[str, Any], fields: set[str], label: str) -> None:
    if set(value) != fields:
        raise TaskContextError(f"{label} fields are invalid")


def _identifier(value: Any, label: str, pattern: re.Pattern[str] = _TASK_ID) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise TaskContextError(f"{label} is invalid")
    return value


def _hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _HASH.fullmatch(value):
        raise TaskContextError(f"{label} must be a sha256")
    return value


def _path(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise TaskContextError(f"{label} is invalid")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or value != path.as_posix():
        raise TaskContextError(f"{label} escapes the repository")
    return value


def _paths(values: Any, label: str) -> list[str]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise TaskContextError(f"{label} must be an array")
    normalized = [_path(value, f"{label}[]") for value in values]
    if len(normalized) != len(set(normalized)):
        raise TaskContextError(f"{label} must be unique")
    return sorted(normalized)


def _semantic_values(values: Any, label: str) -> list[str]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise TaskContextError(f"{label} must be an array")
    normalized: list[str] = []
    for value in values:
        if (
            not isinstance(value, str)
            or not value
            or len(value) > 256
            or "\x00" in value
            or "\n" in value
            or "\r" in value
        ):
            raise TaskContextError(f"{label} contains an invalid semantic value")
        normalized.append(value)
    if not normalized or len(normalized) != len(set(normalized)):
        raise TaskContextError(f"{label} must be non-empty and unique")
    return sorted(normalized)


def _semantic_evidence(values: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise TaskContextError(f"{label} must be an array")
    normalized: list[dict[str, Any]] = []
    for raw in values:
        entry = _object(raw, f"{label}[]")
        _exact_fields(entry, {"side", "path", "contentHash", "symbol"}, f"{label}[]")
        side = entry.get("side")
        symbol = entry.get("symbol")
        if side not in {"expected", "actual"}:
            raise TaskContextError(f"{label}[].side is invalid")
        if (
            not isinstance(symbol, str)
            or not symbol
            or len(symbol) > 256
            or "\x00" in symbol
            or "\n" in symbol
            or "\r" in symbol
        ):
            raise TaskContextError(f"{label}[].symbol is invalid")
        normalized.append(
            {
                "side": side,
                "path": _path(entry.get("path"), f"{label}[].path"),
                "contentHash": _hash(
                    entry.get("contentHash"), f"{label}[].contentHash"
                ),
                "symbol": symbol,
            }
        )
    if not normalized:
        raise TaskContextError(f"{label} must not be empty")
    identity = [
        (item["side"], item["path"], item["contentHash"], item["symbol"])
        for item in normalized
    ]
    if len(identity) != len(set(identity)):
        raise TaskContextError(f"{label} must be unique")
    return sorted(
        normalized,
        key=lambda item: (item["side"], item["path"], item["symbol"]),
    )


def _validate_semantic_compatibility_event(event: Mapping[str, Any]) -> dict[str, Any]:
    event = _object(event, "semanticCompatibilityEvent")
    expected_hash = _hash(
        event.get("compatibilityEventHash"),
        "semanticCompatibilityEvent.compatibilityEventHash",
    )
    body = dict(event)
    body.pop("compatibilityEventHash")
    if _canonical_hash(body) != expected_hash:
        raise TaskContextError("semantic compatibility event hash does not match")
    rebuilt = build_semantic_compatibility_event(
        source_task_id=event.get("sourceTaskId"),
        target_task_id=event.get("targetTaskId"),
        semantic_key=event.get("semanticKey"),
        expected_values=event.get("expectedValues"),
        actual_values=event.get("actualValues"),
        evidence=event.get("evidence"),
    )
    if rebuilt != dict(event):
        raise TaskContextError("semantic compatibility event normalization drifted")
    return rebuilt


def build_semantic_compatibility_event(
    *,
    source_task_id: str,
    target_task_id: str,
    semantic_key: str,
    expected_values: Sequence[str],
    actual_values: Sequence[str],
    evidence: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Bind one cross-Task producer/consumer comparison to source evidence."""

    source = _identifier(source_task_id, "source_task_id")
    target = _identifier(target_task_id, "target_task_id")
    if source == target:
        raise TaskContextError("semantic comparison requires two distinct Tasks")
    key = _identifier(semantic_key, "semantic_key")
    expected = _semantic_values(expected_values, "expected_values")
    actual = _semantic_values(actual_values, "actual_values")
    normalized_evidence = _semantic_evidence(evidence, "evidence")
    evidence_sides = {item["side"] for item in normalized_evidence}
    if evidence_sides != {"expected", "actual"}:
        raise TaskContextError(
            "semantic compatibility evidence must cover expected and actual sides"
        )
    compatible = expected == actual
    event = {
        "schemaVersion": 1,
        "eventType": "semantic-contract-compatibility",
        "sourceTaskId": source,
        "targetTaskId": target,
        "semanticKey": key,
        "expectedValues": expected,
        "actualValues": actual,
        "evidence": normalized_evidence,
        "status": "compatible" if compatible else "mismatch",
        "blocksPass": not compatible,
    }
    event["compatibilityEventHash"] = _canonical_hash(event)
    return event


def route_semantic_compatibility_event(
    event: Mapping[str, Any], *, target_status: str
) -> dict[str, Any]:
    """Choose the mandatory Coordinator action without mutating runtime state."""

    normalized = _validate_semantic_compatibility_event(event)
    if target_status not in _SEMANTIC_TARGET_STATES:
        raise TaskContextError("target_status is invalid")
    if normalized["status"] == "compatible":
        action = "no-action"
        fresh_context = False
        fresh_validator = False
    elif target_status in {"building", "retrying"}:
        action = "append-review-item"
        fresh_context = True
        fresh_validator = True
    elif target_status == "validating":
        action = "invalidate-validator-and-append-review-item"
        fresh_context = True
        fresh_validator = True
    elif target_status in _COMPLETED_STATUSES:
        action = "reconcile-passed-evidence"
        fresh_context = True
        fresh_validator = True
    else:
        action = "attach-preflight-blocker"
        fresh_context = True
        fresh_validator = True
    route = {
        "schemaVersion": 1,
        "compatibilityEventHash": normalized["compatibilityEventHash"],
        "sourceTaskId": normalized["sourceTaskId"],
        "targetTaskId": normalized["targetTaskId"],
        "targetStatus": target_status,
        "action": action,
        "blocksPass": normalized["blocksPass"],
        "requiresFreshContext": fresh_context,
        "requiresFreshValidator": fresh_validator,
        "mutatesRuntime": False,
    }
    route["routeHash"] = _canonical_hash(route)
    return route


def build_semantic_compatibility_resolution(
    event: Mapping[str, Any],
    *,
    repaired_values: Sequence[str],
    evidence: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Resolve a mismatch only when fresh target evidence matches the authority values."""

    normalized = _validate_semantic_compatibility_event(event)
    if normalized["status"] != "mismatch":
        raise TaskContextError("only a semantic mismatch requires a resolution")
    repaired = _semantic_values(repaired_values, "repaired_values")
    if repaired != normalized["expectedValues"]:
        raise TaskContextError("repaired semantic values still differ from expected values")
    normalized_evidence = _semantic_evidence(evidence, "evidence")
    if {item["side"] for item in normalized_evidence} != {"actual"}:
        raise TaskContextError("semantic resolution evidence must cover the repaired target")
    resolution = {
        "schemaVersion": 1,
        "compatibilityEventHash": normalized["compatibilityEventHash"],
        "targetTaskId": normalized["targetTaskId"],
        "semanticKey": normalized["semanticKey"],
        "repairedValues": repaired,
        "evidence": normalized_evidence,
        "status": "resolved",
        "requiresFreshValidator": True,
    }
    resolution["resolutionHash"] = _canonical_hash(resolution)
    return resolution


def assert_semantic_compatibility_closed(
    events: Sequence[Mapping[str, Any]],
    resolutions: Sequence[Mapping[str, Any]],
    *,
    target_task_id: str,
) -> dict[str, Any]:
    """Reject candidate PASS while any mismatch for the target lacks a valid resolution."""

    target = _identifier(target_task_id, "target_task_id")
    normalized_events = [
        _validate_semantic_compatibility_event(event) for event in events
    ]
    resolution_by_event: dict[str, Mapping[str, Any]] = {}
    for raw in resolutions:
        resolution = _object(raw, "semanticCompatibilityResolutions[]")
        supplied_hash = _hash(
            resolution.get("resolutionHash"),
            "semanticCompatibilityResolutions[].resolutionHash",
        )
        body = dict(resolution)
        body.pop("resolutionHash")
        if _canonical_hash(body) != supplied_hash:
            raise TaskContextError("semantic compatibility resolution hash does not match")
        event_hash = _hash(
            resolution.get("compatibilityEventHash"),
            "semanticCompatibilityResolutions[].compatibilityEventHash",
        )
        if event_hash in resolution_by_event:
            raise TaskContextError("semantic mismatch has duplicate resolutions")
        resolution_by_event[event_hash] = resolution

    unresolved: list[str] = []
    relevant = 0
    known_event_hashes = {
        event["compatibilityEventHash"] for event in normalized_events
    }
    unknown_resolutions = sorted(set(resolution_by_event) - known_event_hashes)
    if unknown_resolutions:
        raise TaskContextError(
            "semantic compatibility resolution references an unknown event"
        )
    for event in normalized_events:
        if event["targetTaskId"] != target or event["status"] != "mismatch":
            continue
        relevant += 1
        resolution = resolution_by_event.get(event["compatibilityEventHash"])
        if resolution is None:
            unresolved.append(event["compatibilityEventHash"])
            continue
        try:
            rebuilt_resolution = build_semantic_compatibility_resolution(
                event,
                repaired_values=resolution.get("repairedValues"),
                evidence=resolution.get("evidence"),
            )
        except TaskContextError:
            unresolved.append(event["compatibilityEventHash"])
            continue
        if rebuilt_resolution != dict(resolution):
            unresolved.append(event["compatibilityEventHash"])
    if unresolved:
        raise TaskContextError(
            "semantic_contract_mismatch: unresolved compatibility events: "
            + ", ".join(sorted(unresolved))
        )
    result = {
        "taskId": target,
        "mismatchCount": relevant,
        "resolvedCount": relevant,
        "gate": "semantic-compatibility-closed",
    }
    result["closureHash"] = _canonical_hash(result)
    return result


def _is_within(path: str, scope: str) -> bool:
    path_parts = PurePosixPath(path).parts
    scope_parts = PurePosixPath(scope).parts
    return path_parts[: len(scope_parts)] == scope_parts


def _file_entry(value: Any, label: str, allowed_modes: set[str]) -> dict[str, Any]:
    entry = _object(value, label)
    _exact_fields(entry, {"path", "contentHash", "lineCount", "estimatedTokens", "mode"}, label)
    mode = entry["mode"]
    if mode not in allowed_modes:
        raise TaskContextError(f"{label}.mode is invalid")
    line_count = entry["lineCount"]
    estimated_tokens = entry["estimatedTokens"]
    if not isinstance(line_count, int) or line_count < 0:
        raise TaskContextError(f"{label}.lineCount is invalid")
    if not isinstance(estimated_tokens, int) or estimated_tokens < 0:
        raise TaskContextError(f"{label}.estimatedTokens is invalid")
    return {
        "path": _path(entry["path"], f"{label}.path"),
        "contentHash": _hash(entry["contentHash"], f"{label}.contentHash"),
        "lineCount": line_count,
        "estimatedTokens": estimated_tokens,
        "mode": mode,
    }


def _file_entries(values: Any, label: str, allowed_modes: set[str]) -> list[dict[str, Any]]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise TaskContextError(f"{label} must be an array")
    entries = [_file_entry(value, f"{label}[]", allowed_modes) for value in values]
    paths = [entry["path"] for entry in entries]
    if len(paths) != len(set(paths)):
        raise TaskContextError(f"{label} paths must be unique")
    return sorted(entries, key=lambda entry: entry["path"])


def build_context_plan(
    task: Mapping[str, Any],
    *,
    expected_git_head: str,
    repository_snapshot_hash: str,
    must_read_full: Sequence[Mapping[str, Any]],
    must_inspect: Sequence[Mapping[str, Any]],
    discovery_roots: Sequence[str],
    model_profile: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a sidecar plan without changing the frozen Task definition."""

    task = _object(task, "task")
    task_id = _identifier(task.get("id"), "task.id")
    definition_hash = _hash(task.get("definitionHash"), "task.definitionHash")
    write_scopes = _paths(task.get("scopeFiles"), "task.scopeFiles")
    if not write_scopes:
        raise TaskContextError("task.scopeFiles must not be empty")
    if not isinstance(expected_git_head, str) or not _GIT_HEAD.fullmatch(expected_git_head):
        raise TaskContextError("expected_git_head is invalid")
    snapshot_hash = _hash(repository_snapshot_hash, "repository_snapshot_hash")

    full_entries = _file_entries(must_read_full, "mustReadFull", {"full"})
    inspect_entries = _file_entries(must_inspect, "mustInspect", {"inspect"})
    full_paths = {entry["path"] for entry in full_entries}
    inspect_paths = {entry["path"] for entry in inspect_entries}
    if full_paths & inspect_paths:
        raise TaskContextError("a context file cannot be both full and inspect")
    for scope in write_scopes:
        if not any(_is_within(path, scope) or _is_within(scope, path) for path in full_paths):
            raise TaskContextError("every write scope must have full-read coverage")

    roots = _paths(discovery_roots, "discoveryRoots")
    profile = _object(model_profile, "modelProfile")
    _exact_fields(
        profile,
        {
            "profileId",
            "contextBudgetTokens",
            "maxSourceShare",
            "structuredOutput",
            "reliableToolReads",
        },
        "modelProfile",
    )
    profile_id = _identifier(profile["profileId"], "modelProfile.profileId", _PROFILE_ID)
    context_budget = profile["contextBudgetTokens"]
    source_share = profile["maxSourceShare"]
    if not isinstance(context_budget, int) or context_budget < 4096:
        raise TaskContextError("modelProfile.contextBudgetTokens is invalid")
    if not isinstance(source_share, (int, float)) or not 0.1 <= source_share <= 0.8:
        raise TaskContextError("modelProfile.maxSourceShare is invalid")
    for flag in ("structuredOutput", "reliableToolReads"):
        if not isinstance(profile[flag], bool):
            raise TaskContextError(f"modelProfile.{flag} must be boolean")
    required_tokens = sum(entry["estimatedTokens"] for entry in full_entries)
    if required_tokens > int(context_budget * float(source_share)):
        raise TaskContextError("context_overflow: full-read files exceed the source budget")

    plan = {
        "schemaVersion": 1,
        "taskId": task_id,
        "taskDefinitionHash": definition_hash,
        "expectedGitHead": expected_git_head,
        "repositorySnapshotHash": snapshot_hash,
        "writeScopes": write_scopes,
        "mustReadFull": full_entries,
        "mustInspect": inspect_entries,
        "discoveryRoots": roots,
        "modelProfile": {
            "profileId": profile_id,
            "contextBudgetTokens": context_budget,
            "maxSourceShare": float(source_share),
            "structuredOutput": profile["structuredOutput"],
            "reliableToolReads": profile["reliableToolReads"],
        },
        "requiredFullReadTokens": required_tokens,
    }
    plan["contextPlanHash"] = _canonical_hash(plan)
    return plan


def validate_context_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    plan = _object(plan, "contextPlan")
    expected_hash = _hash(plan.get("contextPlanHash"), "contextPlan.contextPlanHash")
    body = dict(plan)
    body.pop("contextPlanHash")
    if _canonical_hash(body) != expected_hash:
        raise TaskContextError("context plan hash does not match")
    rebuilt = build_context_plan(
        {
            "id": plan.get("taskId"),
            "definitionHash": plan.get("taskDefinitionHash"),
            "scopeFiles": plan.get("writeScopes"),
        },
        expected_git_head=plan.get("expectedGitHead"),
        repository_snapshot_hash=plan.get("repositorySnapshotHash"),
        must_read_full=plan.get("mustReadFull"),
        must_inspect=plan.get("mustInspect"),
        discovery_roots=plan.get("discoveryRoots"),
        model_profile=plan.get("modelProfile"),
    )
    if rebuilt != dict(plan):
        raise TaskContextError("context plan normalization drifted")
    return rebuilt


def build_delivery_receipt(
    plan: Mapping[str, Any],
    *,
    context_id: str,
    delivered_files: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Fail closed unless every full-read byte range was delivered."""

    normalized_plan = validate_context_plan(plan)
    context_id = _identifier(context_id, "context_id", _PROFILE_ID)
    if not isinstance(delivered_files, Sequence) or isinstance(delivered_files, (str, bytes)):
        raise TaskContextError("delivered_files must be an array")
    delivered: list[dict[str, Any]] = []
    for raw in delivered_files:
        entry = _object(raw, "deliveredFiles[]")
        _exact_fields(
            entry,
            {
                "path",
                "contentHash",
                "requiredMode",
                "deliveredMode",
                "lineCount",
                "deliveredLineCount",
            },
            "deliveredFiles[]",
        )
        required_mode = entry["requiredMode"]
        delivered_mode = entry["deliveredMode"]
        if required_mode not in {"full", "inspect"} or delivered_mode not in {
            "full",
            "inspect",
            "truncated",
        }:
            raise TaskContextError("delivery mode is invalid")
        line_count = entry["lineCount"]
        delivered_line_count = entry["deliveredLineCount"]
        if (
            not isinstance(line_count, int)
            or line_count < 0
            or not isinstance(delivered_line_count, int)
            or delivered_line_count < 0
            or delivered_line_count > line_count
        ):
            raise TaskContextError("delivery line counts are invalid")
        delivered.append(
            {
                "path": _path(entry["path"], "deliveredFiles[].path"),
                "contentHash": _hash(entry["contentHash"], "deliveredFiles[].contentHash"),
                "requiredMode": required_mode,
                "deliveredMode": delivered_mode,
                "lineCount": line_count,
                "deliveredLineCount": delivered_line_count,
            }
        )
    by_path = {entry["path"]: entry for entry in delivered}
    if len(by_path) != len(delivered):
        raise TaskContextError("delivered file paths must be unique")

    missing: list[str] = []
    truncated: list[str] = []
    for required in normalized_plan["mustReadFull"]:
        actual = by_path.get(required["path"])
        if actual is None:
            missing.append(required["path"])
            continue
        if actual["contentHash"] != required["contentHash"]:
            raise TaskContextError("context_stale: delivered file hash drifted")
        if (
            actual["requiredMode"] != "full"
            or actual["deliveredMode"] != "full"
            or actual["lineCount"] != required["lineCount"]
            or actual["deliveredLineCount"] != required["lineCount"]
        ):
            truncated.append(required["path"])
    if missing:
        raise TaskContextError("context_missing: " + ", ".join(sorted(missing)))
    if truncated:
        raise TaskContextError("context_truncated: " + ", ".join(sorted(truncated)))

    receipt = {
        "schemaVersion": 1,
        "taskId": normalized_plan["taskId"],
        "taskDefinitionHash": normalized_plan["taskDefinitionHash"],
        "expectedGitHead": normalized_plan["expectedGitHead"],
        "contextPlanHash": normalized_plan["contextPlanHash"],
        "contextId": context_id,
        "deliveredFiles": sorted(delivered, key=lambda entry: entry["path"]),
        "fullReadCoverage": 1.0,
        "missingFiles": [],
        "truncatedFiles": [],
        "gate": "context-ready",
    }
    receipt["deliveryReceiptHash"] = _canonical_hash(receipt)
    return receipt


def validate_delivery_receipt(
    plan: Mapping[str, Any], receipt: Mapping[str, Any]
) -> dict[str, Any]:
    """Rebuild a receipt so model-authored or drifted evidence cannot pass."""

    normalized_plan = validate_context_plan(plan)
    receipt = _object(receipt, "deliveryReceipt")
    expected_hash = _hash(
        receipt.get("deliveryReceiptHash"), "deliveryReceipt.deliveryReceiptHash"
    )
    rebuilt = build_delivery_receipt(
        normalized_plan,
        context_id=receipt.get("contextId"),
        delivered_files=receipt.get("deliveredFiles"),
    )
    if rebuilt != dict(receipt) or rebuilt["deliveryReceiptHash"] != expected_hash:
        raise TaskContextError("delivery receipt normalization or hash drifted")
    return rebuilt


def build_scope_gap(
    task: Mapping[str, Any],
    *,
    requested_write_paths: Sequence[str],
    reason: str,
    acceptance_refs: Sequence[str],
) -> dict[str, Any]:
    task = _object(task, "task")
    task_id = _identifier(task.get("id"), "task.id")
    definition_hash = _hash(task.get("definitionHash"), "task.definitionHash")
    scopes = _paths(task.get("scopeFiles"), "task.scopeFiles")
    requested = _paths(requested_write_paths, "requestedWritePaths")
    outside = [path for path in requested if not any(_is_within(path, scope) for scope in scopes)]
    if not isinstance(reason, str) or not reason.strip():
        raise TaskContextError("scope gap reason is required")
    if not isinstance(acceptance_refs, Sequence) or isinstance(acceptance_refs, (str, bytes)):
        raise TaskContextError("acceptance_refs must be an array")
    refs = sorted(set(acceptance_refs))
    if outside and not refs:
        raise TaskContextError("scope gap requires acceptance references")
    gap = {
        "schemaVersion": 1,
        "taskId": task_id,
        "taskDefinitionHash": definition_hash,
        "currentWriteScopes": scopes,
        "requestedWritePaths": requested,
        "outsideScopePaths": outside,
        "reason": reason.strip(),
        "acceptanceRefs": refs,
        "status": "scope-gap" if outside else "within-scope",
        "requiresCoordinatorReview": bool(outside),
    }
    gap["scopeGapHash"] = _canonical_hash(gap)
    return gap


def resolve_scope_gap_ownership(
    gap: Mapping[str, Any],
    canonical_tasks: Sequence[Mapping[str, Any]],
    task_statuses: Mapping[str, str],
    *,
    current_acceptance_requires_change: bool,
) -> dict[str, Any]:
    """Resolve a new write path against canonical DAG ownership before amendment."""

    gap = _object(gap, "scopeGap")
    gap_hash = _hash(gap.get("scopeGapHash"), "scopeGap.scopeGapHash")
    gap_body = dict(gap)
    gap_body.pop("scopeGapHash")
    if _canonical_hash(gap_body) != gap_hash:
        raise TaskContextError("scope gap hash does not match")
    if not isinstance(current_acceptance_requires_change, bool):
        raise TaskContextError("current_acceptance_requires_change must be boolean")
    current_task_id = _identifier(gap.get("taskId"), "scopeGap.taskId")
    outside_paths = _paths(gap.get("outsideScopePaths"), "scopeGap.outsideScopePaths")
    owners: list[dict[str, Any]] = []
    for raw_task in canonical_tasks:
        task = _object(raw_task, "canonicalTasks[]")
        task_id = _identifier(task.get("id"), "canonicalTasks[].id")
        if task_id == current_task_id:
            continue
        scopes = _paths(task.get("scopeFiles"), "canonicalTasks[].scopeFiles")
        owned_paths = sorted(
            path
            for path in outside_paths
            if any(_is_within(path, scope) or _is_within(scope, path) for scope in scopes)
        )
        if owned_paths:
            owners.append(
                {
                    "taskId": task_id,
                    "status": task_statuses.get(task_id, "unknown"),
                    "ownedPaths": owned_paths,
                }
            )
    incomplete = [
        owner for owner in owners if owner["status"] not in _COMPLETED_STATUSES
    ]
    completed = [
        owner for owner in owners if owner["status"] in _COMPLETED_STATUSES
    ]
    if incomplete:
        action = "defer-to-existing-task"
        reason = "canonical-incomplete-task-owns-write-path"
    elif completed:
        action = "reconcile-passed-owner"
        reason = "passed-owner-evidence-conflicts-with-observed-gap"
    elif current_acceptance_requires_change:
        action = "request-minimal-amendment"
        reason = "current-acceptance-requires-unowned-write-path"
    else:
        action = "leave-out-of-scope"
        reason = "current-acceptance-does-not-require-change"
    resolution = {
        "schemaVersion": 1,
        "taskId": current_task_id,
        "scopeGapHash": gap_hash,
        "action": action,
        "reason": reason,
        "owners": sorted(owners, key=lambda item: item["taskId"]),
        "currentAcceptanceRequiresChange": current_acceptance_requires_change,
        "mutatesCanonicalTask": False,
    }
    resolution["scopeOwnershipResolutionHash"] = _canonical_hash(resolution)
    return resolution


def build_occupancy_projection(
    task_ids: Sequence[str],
    *,
    claims: Sequence[Mapping[str, Any]],
    worktrees: Sequence[Mapping[str, Any]],
    candidates: Sequence[Mapping[str, Any]],
    observed_at: str,
) -> dict[str, Any]:
    """Project Provider-owned claims plus read-only Git observations."""

    ids = sorted({_identifier(value, "task_ids[]") for value in task_ids})
    try:
        now = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise TaskContextError("observed_at is invalid") from exc
    if now.tzinfo is None:
        raise TaskContextError("observed_at must include a timezone")
    now = now.astimezone(timezone.utc)
    entries = {
        task_id: {
            "taskId": task_id,
            "state": "free",
            "claim": None,
            "worktrees": [],
            "candidates": [],
        }
        for task_id in ids
    }

    for raw in worktrees:
        item = _object(raw, "worktrees[]")
        task_id = _identifier(item.get("taskId"), "worktrees[].taskId")
        if task_id not in entries:
            raise TaskContextError("worktree references an unknown Task")
        evidence = {
            "path": _path(item.get("path"), "worktrees[].path"),
            "head": _identifier(item.get("head"), "worktrees[].head", _GIT_HEAD),
            "branch": item.get("branch"),
            "evidenceType": "git-worktree-observation",
        }
        if evidence["branch"] is not None and not isinstance(evidence["branch"], str):
            raise TaskContextError("worktree branch is invalid")
        entries[task_id]["worktrees"].append(evidence)
        entries[task_id]["state"] = "observed-worktree"

    for raw in claims:
        item = _object(raw, "claims[]")
        task_id = _identifier(item.get("taskId"), "claims[].taskId")
        if task_id not in entries:
            raise TaskContextError("claim references an unknown Task")
        expires_at_raw = item.get("leaseExpiresAt")
        try:
            expires_at = datetime.fromisoformat(str(expires_at_raw).replace("Z", "+00:00"))
        except ValueError as exc:
            raise TaskContextError("claim lease is invalid") from exc
        if expires_at.tzinfo is None:
            raise TaskContextError("claim lease must include a timezone")
        if expires_at.astimezone(timezone.utc) <= now:
            continue
        claim = {
            "laneId": _identifier(item.get("laneId"), "claims[].laneId", _PROFILE_ID),
            "ownerContextId": _identifier(
                item.get("ownerContextId"), "claims[].ownerContextId", _PROFILE_ID
            ),
            "leaseExpiresAt": str(expires_at_raw),
        }
        if entries[task_id]["claim"] is not None:
            raise TaskContextError("a Task cannot have two active claims")
        entries[task_id]["claim"] = claim
        entries[task_id]["state"] = "claimed"

    for raw in candidates:
        item = _object(raw, "candidates[]")
        task_id = _identifier(item.get("taskId"), "candidates[].taskId")
        if task_id not in entries:
            raise TaskContextError("candidate references an unknown Task")
        status = item.get("status")
        if status not in {"prepared", "candidate"}:
            raise TaskContextError("candidate status is invalid")
        candidate = {
            "status": status,
            "baseHead": _identifier(item.get("baseHead"), "candidates[].baseHead", _GIT_HEAD),
            "candidateCommit": item.get("candidateCommit"),
            "worktree": _path(item.get("worktree"), "candidates[].worktree"),
        }
        if candidate["candidateCommit"] is not None:
            candidate["candidateCommit"] = _identifier(
                candidate["candidateCommit"], "candidates[].candidateCommit", _GIT_HEAD
            )
        entries[task_id]["candidates"].append(candidate)
        entries[task_id]["state"] = status

    for entry in entries.values():
        if entry["state"] not in _OCCUPANCY_STATES:
            raise TaskContextError("occupancy state is invalid")
        entry["worktrees"] = sorted(entry["worktrees"], key=lambda item: item["path"])
        entry["candidates"] = sorted(entry["candidates"], key=lambda item: item["worktree"])
    projection = {
        "schemaVersion": 1,
        "observedAt": observed_at,
        "entries": [entries[task_id] for task_id in ids],
    }
    projection["occupancyHash"] = _canonical_hash(projection)
    return projection


def assert_task_available(
    projection: Mapping[str, Any], task_id: str, *, requester_context_id: str
) -> None:
    task_id = _identifier(task_id, "task_id")
    requester = _identifier(requester_context_id, "requester_context_id", _PROFILE_ID)
    entries = projection.get("entries")
    if not isinstance(entries, list):
        raise TaskContextError("occupancy projection is invalid")
    entry = next((item for item in entries if item.get("taskId") == task_id), None)
    if entry is None:
        raise TaskContextError("Task is absent from the occupancy projection")
    claim = entry.get("claim")
    if claim and claim.get("ownerContextId") == requester:
        return
    if entry.get("state") != "free":
        raise TaskContextError(
            f"task_occupied: {task_id} is {entry.get('state')} and must be inspected or taken over"
        )


def select_no_idle_action(
    task_dependencies: Mapping[str, Sequence[str]],
    statuses: Mapping[str, str],
    projection: Mapping[str, Any],
    *,
    preferred_task_id: str,
    eligible_task_ids: Sequence[str],
    requester_context_id: str,
) -> dict[str, Any]:
    """Choose useful local work without bypassing the DAG or duplicating a lane."""

    preferred = _identifier(preferred_task_id, "preferred_task_id")
    requester = _identifier(requester_context_id, "requester_context_id", _PROFILE_ID)
    eligible = sorted({_identifier(value, "eligible_task_ids[]") for value in eligible_task_ids})
    dependencies: dict[str, list[str]] = {}
    for raw_task_id, raw_dependencies in task_dependencies.items():
        task_id = _identifier(raw_task_id, "task_dependencies key")
        if not isinstance(raw_dependencies, Sequence) or isinstance(
            raw_dependencies, (str, bytes)
        ):
            raise TaskContextError("task dependencies must be arrays")
        dependencies[task_id] = sorted(
            {_identifier(value, "task dependency") for value in raw_dependencies}
        )
    if preferred not in dependencies or any(task_id not in dependencies for task_id in eligible):
        raise TaskContextError("no-idle selection references an unknown Task")
    for task_id, dependency_ids in dependencies.items():
        if any(dependency_id not in dependencies for dependency_id in dependency_ids):
            raise TaskContextError(f"{task_id} has an unknown dependency")

    raw_entries = projection.get("entries")
    if not isinstance(raw_entries, list):
        raise TaskContextError("occupancy projection is invalid")
    entries = {item.get("taskId"): item for item in raw_entries if isinstance(item, Mapping)}
    if any(task_id not in entries for task_id in dependencies):
        raise TaskContextError("occupancy projection is missing a Task")

    occupied: list[dict[str, str]] = []

    def visit(
        task_id: str, trail: tuple[str, ...], blocked_target: str
    ) -> Optional[dict[str, Any]]:
        if task_id in trail:
            raise TaskContextError("Task dependency graph contains a cycle")
        if statuses.get(task_id) in _COMPLETED_STATUSES:
            return None
        unresolved = [
            dependency_id
            for dependency_id in dependencies[task_id]
            if statuses.get(dependency_id) not in _COMPLETED_STATUSES
        ]
        for dependency_id in unresolved:
            if dependency_id not in eligible:
                continue
            result = visit(dependency_id, trail + (task_id,), blocked_target)
            if result is not None:
                return result
        if unresolved:
            return None
        entry = entries[task_id]
        state = entry.get("state")
        if state == "free":
            return {
                "action": "build-ready-task" if task_id == blocked_target else "build-predecessor",
                "taskId": task_id,
                "blockedTargetTaskId": blocked_target,
                "reason": "dependencies-passed-and-task-free",
            }
        claim = entry.get("claim")
        if state == "claimed" and isinstance(claim, Mapping) and claim.get("ownerContextId") == requester:
            return {
                "action": "resume-owned-lane",
                "taskId": task_id,
                "blockedTargetTaskId": blocked_target,
                "reason": "existing-claim-owned-by-requester",
            }
        if state in {"prepared", "candidate"}:
            return {
                "action": "rebase-existing-candidate",
                "taskId": task_id,
                "blockedTargetTaskId": blocked_target,
                "reason": "existing-candidate-must-be-reused",
            }
        if state == "observed-worktree":
            return {
                "action": "inspect-existing-worktree",
                "taskId": task_id,
                "blockedTargetTaskId": blocked_target,
                "reason": "shared-worktree-requires-inspection-or-takeover",
            }
        occupied.append({"taskId": task_id, "state": str(state)})
        return None

    ordered_targets = [preferred] + [task_id for task_id in eligible if task_id != preferred]
    for target_task_id in ordered_targets:
        if statuses.get(target_task_id) in _COMPLETED_STATUSES:
            continue
        result = visit(target_task_id, (), target_task_id)
        if result is not None:
            return result
    return {
        "action": "resource-saturated",
        "taskId": None,
        "blockedTargetTaskId": preferred,
        "reason": "no-free-ready-predecessor-or-reusable-candidate",
        "occupied": sorted(occupied, key=lambda item: (item["taskId"], item["state"])),
    }


def build_handoff_pointer(
    plan: Mapping[str, Any],
    receipt: Mapping[str, Any],
    *,
    run_id: str,
    open_review_items: Sequence[str],
    next_safe_action: str,
) -> dict[str, Any]:
    normalized_plan = validate_context_plan(plan)
    receipt = validate_delivery_receipt(normalized_plan, receipt)
    if receipt.get("contextPlanHash") != normalized_plan["contextPlanHash"]:
        raise TaskContextError("handoff receipt does not bind the current context plan")
    receipt_hash = receipt["deliveryReceiptHash"]
    if next_safe_action not in _NEXT_ACTIONS:
        raise TaskContextError("next_safe_action is invalid")
    if not isinstance(open_review_items, Sequence) or isinstance(
        open_review_items, (str, bytes)
    ):
        raise TaskContextError("open_review_items must be an array")
    pointer = {
        "schemaVersion": 1,
        "runId": _identifier(run_id, "run_id", _PROFILE_ID),
        "taskId": normalized_plan["taskId"],
        "taskDefinitionHash": normalized_plan["taskDefinitionHash"],
        "expectedGitHead": normalized_plan["expectedGitHead"],
        "contextPlanHash": normalized_plan["contextPlanHash"],
        "deliveryReceiptHash": receipt_hash,
        "openReviewItems": list(open_review_items),
        "nextSafeAction": next_safe_action,
    }
    pointer["handoffHash"] = _canonical_hash(pointer)
    return pointer


__all__ = [
    "TaskContextError",
    "assert_task_available",
    "build_context_plan",
    "build_delivery_receipt",
    "build_handoff_pointer",
    "build_occupancy_projection",
    "build_semantic_compatibility_event",
    "build_semantic_compatibility_resolution",
    "build_scope_gap",
    "assert_semantic_compatibility_closed",
    "resolve_scope_gap_ownership",
    "route_semantic_compatibility_event",
    "select_no_idle_action",
    "validate_delivery_receipt",
    "validate_context_plan",
]
