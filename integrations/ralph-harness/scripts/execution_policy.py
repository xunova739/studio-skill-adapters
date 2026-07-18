#!/usr/bin/env python3
"""Pure Provider policy for bounded long-chain execution.

This module plans and validates only.  It never starts Ralph, mutates Git,
writes run state, applies a database migration, or stores source material.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path, PurePosixPath
import re
from typing import Any, Iterable, Mapping, Sequence


class ExecutionPolicyError(ValueError):
    """Raised when a proposed execution plan violates Provider policy."""


INTEGRATION_ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = INTEGRATION_ROOT / "execution-policy.json"
PROVIDER_CONTRACT_PATH = INTEGRATION_ROOT / "provider-contract.json"

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HEX_HASH = re.compile(r"^[0-9a-fA-F]{64}$")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")
_METRIC_KEYS = frozenset(
    {
        "runId",
        "builderDurationMs",
        "validatorDurationMs",
        "testDurationMs",
        "retryCount",
        "contractCacheHits",
        "contractCacheMisses",
        "slowestCheck",
        "remainingTaskCount",
        "remainingTaskIds",
        "environmentBlockers",
        "artifactMapHash",
    }
)
_METRIC_INTEGER_KEYS = (
    "retryCount",
    "contractCacheHits",
    "contractCacheMisses",
    "remainingTaskCount",
)
_METRIC_DURATION_KEYS = (
    "builderDurationMs",
    "validatorDurationMs",
    "testDurationMs",
)
_LANE_KEYS = frozenset(
    {"laneId", "role", "access", "scopeFiles", "operation", "resourceLocks"}
)


def _read_json_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExecutionPolicyError(f"{label} is unavailable or invalid") from exc
    if not isinstance(value, dict):
        raise ExecutionPolicyError(f"{label} must be a JSON object")
    return value


def _load_and_validate_policy() -> dict[str, Any]:
    policy = _read_json_object(POLICY_PATH, "execution policy")
    provider = _read_json_object(PROVIDER_CONTRACT_PATH, "provider contract")
    if provider.get("executionPolicy") != POLICY_PATH.name:
        raise ExecutionPolicyError("provider contract does not bind the execution policy")
    if policy.get("schemaVersion") != 1:
        raise ExecutionPolicyError("unsupported execution policy version")

    parallelism = policy.get("parallelism")
    batch = policy.get("batch")
    metrics = policy.get("metrics")
    writes = policy.get("writes")
    if not all(isinstance(item, dict) for item in (parallelism, batch, metrics, writes)):
        raise ExecutionPolicyError("execution policy sections are missing")
    if parallelism.get("implementationLanes") != {
        "default": 2,
        "hardMaximum": 3,
        "stableRequiredForThree": True,
        "tasksPerLane": 1,
    }:
        raise ExecutionPolicyError("implementation lane contract has drifted")
    if parallelism.get("readOnlyLanes") != {
        "default": 3,
        "safeMaximum": 8,
        "freshValidatorPerImplementationLane": True,
    }:
        raise ExecutionPolicyError("read-only lane contract has drifted")
    if set(parallelism.get("accessModes", [])) != {"read-only", "write"}:
        raise ExecutionPolicyError("execution access modes are invalid")
    if set(parallelism.get("exclusiveOperations", [])) != {
        "git-stage",
        "git-commit",
        "database-migration-apply",
    }:
        raise ExecutionPolicyError("exclusive operation policy is incomplete")
    if batch.get("minStoriesPerBatch") != 1 or batch.get("maxStoriesPerBatch") != 5:
        raise ExecutionPolicyError("batch bounds must remain one through five")
    if set(batch.get("stopOn", [])) != {"retry", "deferred", "blocked", "paused"}:
        raise ExecutionPolicyError("mandatory batch stop states are incomplete")
    if any(
        metrics.get(key) is not False
        for key in (
            "retainContractBody",
            "retainRawOutput",
            "retainCredentials",
            "retainPersonalPaths",
        )
    ):
        raise ExecutionPolicyError("metric retention redlines must remain disabled")
    if policy.get("sideEffects") != "none" or writes != {
        "git": False,
        "global": False,
        "runState": False,
    }:
        raise ExecutionPolicyError("execution policy module must remain side-effect free")
    return policy


POLICY = _load_and_validate_policy()


def _load_provider_contract_snapshot() -> dict[str, Any]:
    contract = _read_json_object(PROVIDER_CONTRACT_PATH, "provider contract")
    capabilities = contract.get("capabilities")
    if not isinstance(capabilities, dict) or (
        capabilities.get("runResume") != "blocked"
        or capabilities.get("unsafePermissionFlags") is not True
        or capabilities.get("autoGitSideEffects") is not True
    ):
        raise ExecutionPolicyError(
            "this policy is pinned to the blocked high-risk Ralph run surface"
        )
    return contract


PROVIDER_CONTRACT = _load_provider_contract_snapshot()


def load_execution_policy() -> dict[str, Any]:
    """Return a detached copy of the long-chain Provider policy."""

    return copy.deepcopy(POLICY)


def load_provider_contract() -> dict[str, Any]:
    """Return the current provider gate without mutating or weakening it."""

    return copy.deepcopy(PROVIDER_CONTRACT)


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ExecutionPolicyError(f"{label} must be a bounded identifier")
    return value


def _scope_parts(value: Any) -> tuple[str, ...]:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ExecutionPolicyError("scopeFiles entries must be non-empty strings")
    if len(value) > 512 or _WINDOWS_DRIVE.match(value) or value.startswith(("/", "\\")):
        raise ExecutionPolicyError("scopeFiles entries must be project-relative")

    normalized = value.replace("\\", "/").rstrip("/")
    raw_parts = normalized.split("/")
    if not normalized or any(part in {"", ".", ".."} for part in raw_parts):
        raise ExecutionPolicyError("scopeFiles entries contain unsafe path segments")
    path = PurePosixPath(normalized)
    if path.is_absolute():
        raise ExecutionPolicyError("scopeFiles entries must be project-relative")
    return path.parts


def _validated_scopes(values: Any) -> tuple[tuple[str, ...], ...]:
    if not isinstance(values, list) or not values or len(values) > 256:
        raise ExecutionPolicyError("scopeFiles must be a non-empty bounded list")
    scopes = tuple(_scope_parts(value) for value in values)
    if len(set(scopes)) != len(scopes):
        raise ExecutionPolicyError("scopeFiles must not contain duplicates")
    return scopes


def _paths_intersect(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    shared = min(len(left), len(right))
    return left[:shared] == right[:shared]


def scopes_overlap(left_scopes: Sequence[str], right_scopes: Sequence[str]) -> bool:
    """Return whether any file/directory scopes share a path-segment ancestor."""

    left = _validated_scopes(list(left_scopes))
    right = _validated_scopes(list(right_scopes))
    return any(_paths_intersect(a, b) for a in left for b in right)


def _validate_locks(values: Any) -> frozenset[str]:
    if not isinstance(values, list) or len(values) > 64:
        raise ExecutionPolicyError("resourceLocks must be a bounded list")
    allowed_prefixes = set(POLICY["parallelism"]["resourceLockPrefixes"])
    locks: set[str] = set()
    for value in values:
        lock = _identifier(value, "resource lock")
        prefix, separator, resource_id = lock.partition(":")
        if separator != ":" or prefix not in allowed_prefixes or not resource_id:
            raise ExecutionPolicyError("resource lock has an unsupported category")
        locks.add(lock)
    if len(locks) != len(values):
        raise ExecutionPolicyError("resourceLocks must not contain duplicates")
    return frozenset(locks)


def _validate_lane(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != _LANE_KEYS:
        raise ExecutionPolicyError("each lane must use the exact execution lane contract")
    lane_id = _identifier(value["laneId"], "laneId")
    role = _identifier(value["role"], "role")
    access = value["access"]
    if access not in POLICY["parallelism"]["accessModes"]:
        raise ExecutionPolicyError("lane access must be read-only or write")
    if (
        role.lower() in POLICY["parallelism"]["productReadOnlyRoles"]
        and access != "read-only"
    ):
        raise ExecutionPolicyError(f"{role} must remain product read-only")
    operation = _identifier(value["operation"], "operation")
    return {
        "laneId": lane_id,
        "role": role,
        "access": access,
        "scopes": _validated_scopes(value["scopeFiles"]),
        "operation": operation,
        "locks": _validate_locks(value["resourceLocks"]),
    }


def validate_parallelism_budget(
    *,
    implementation_lane_count: int | None = None,
    read_only_lane_limit: int | None = None,
    stable: bool = False,
) -> dict[str, Any]:
    """Validate implementation and read-only lane budgets as one contract."""

    implementation_policy = POLICY["parallelism"]["implementationLanes"]
    read_only_policy = POLICY["parallelism"]["readOnlyLanes"]
    implementation_count = (
        implementation_policy["default"]
        if implementation_lane_count is None
        else implementation_lane_count
    )
    read_only_limit = (
        read_only_policy["default"]
        if read_only_lane_limit is None
        else read_only_lane_limit
    )
    if not isinstance(stable, bool):
        raise ExecutionPolicyError("stable must be boolean")
    if (
        isinstance(implementation_count, bool)
        or not isinstance(implementation_count, int)
        or not 1 <= implementation_count <= implementation_policy["hardMaximum"]
    ):
        raise ExecutionPolicyError("implementation lane count must be from one to three")
    if implementation_count == 3 and not stable:
        raise ExecutionPolicyError("three implementation lanes require stable=true")
    if (
        isinstance(read_only_limit, bool)
        or not isinstance(read_only_limit, int)
        or not 1 <= read_only_limit <= read_only_policy["safeMaximum"]
    ):
        raise ExecutionPolicyError("read-only lane limit must be from one to eight")
    if read_only_limit < implementation_count:
        raise ExecutionPolicyError(
            "each implementation lane requires one fresh Validator budget"
        )
    return {
        "implementationLaneCount": implementation_count,
        "readOnlyLaneLimit": read_only_limit,
        "stable": stable,
        "tasksPerImplementationLane": 1,
    }


def plan_parallel_lanes(
    lanes: Sequence[Mapping[str, Any]],
    *,
    implementation_lane_count: int | None = None,
    read_only_lane_limit: int | None = None,
    stable: bool = False,
) -> dict[str, Any]:
    """Validate lanes and report whether they may execute concurrently.

    The report contains identifiers and conflict categories only.  It is a plan,
    not a scheduler, and performs no filesystem, Git, database, or state writes.
    """

    if not isinstance(lanes, (list, tuple)) or not lanes or len(lanes) > 64:
        raise ExecutionPolicyError("parallel lane plan must be a non-empty bounded list")
    budget = validate_parallelism_budget(
        implementation_lane_count=implementation_lane_count,
        read_only_lane_limit=read_only_lane_limit,
        stable=stable,
    )
    normalized = [_validate_lane(dict(lane)) for lane in lanes]
    lane_ids = [lane["laneId"] for lane in normalized]
    if len(set(lane_ids)) != len(lane_ids):
        raise ExecutionPolicyError("laneId values must be unique")

    read_only_count = sum(lane["access"] == "read-only" for lane in normalized)
    write_count = sum(lane["access"] == "write" for lane in normalized)
    ceiling = budget["readOnlyLaneLimit"]
    if read_only_count > ceiling:
        raise ExecutionPolicyError("read-only lane count exceeds the configured safe limit")
    if write_count > budget["implementationLaneCount"]:
        raise ExecutionPolicyError("write lanes exceed the implementation lane budget")

    conflicts: list[dict[str, str]] = []
    exclusive = set(POLICY["parallelism"]["exclusiveOperations"])
    if len(normalized) > 1:
        for lane in normalized:
            if lane["operation"] in exclusive:
                conflicts.append(
                    {
                        "type": "exclusive-operation",
                        "laneId": lane["laneId"],
                        "operation": lane["operation"],
                    }
                )

    for index, left in enumerate(normalized):
        for right in normalized[index + 1 :]:
            if left["access"] == right["access"] == "read-only":
                continue
            if any(
                _paths_intersect(left_scope, right_scope)
                for left_scope in left["scopes"]
                for right_scope in right["scopes"]
            ):
                conflicts.append(
                    {
                        "type": "scope-overlap",
                        "leftLaneId": left["laneId"],
                        "rightLaneId": right["laneId"],
                    }
                )
            if left["locks"] & right["locks"]:
                conflicts.append(
                    {
                        "type": "resource-lock-overlap",
                        "leftLaneId": left["laneId"],
                        "rightLaneId": right["laneId"],
                    }
                )

    reasons = sorted({conflict["type"] for conflict in conflicts})
    return {
        "parallelAllowed": not conflicts,
        "laneIds": lane_ids,
        "readOnlyLaneCount": read_only_count,
        "maxReadOnlyLanes": ceiling,
        "implementationLaneCount": write_count,
        "implementationLaneBudget": budget["implementationLaneCount"],
        "stable": budget["stable"],
        "reasons": reasons,
        "conflicts": conflicts,
    }


def validate_batch_policy(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate controlled-batch bounds and non-removable stop states."""

    if not isinstance(value, Mapping) or set(value) != {"maxStoriesPerBatch", "stopOn"}:
        raise ExecutionPolicyError("batch policy must use the exact policy contract")
    maximum = value["maxStoriesPerBatch"]
    if isinstance(maximum, bool) or not isinstance(maximum, int) or not 1 <= maximum <= 5:
        raise ExecutionPolicyError("maxStoriesPerBatch must be an integer from one to five")
    stop_on = value["stopOn"]
    required = POLICY["batch"]["stopOn"]
    if not isinstance(stop_on, list) or len(stop_on) != len(set(stop_on)):
        raise ExecutionPolicyError("stopOn must be a unique list")
    if set(stop_on) != set(required):
        raise ExecutionPolicyError("retry, deferred, blocked, and paused are mandatory stops")
    return {"maxStoriesPerBatch": maximum, "stopOn": list(required)}


def _default_batch_policy() -> dict[str, Any]:
    return {
        "maxStoriesPerBatch": POLICY["batch"]["maxStoriesPerBatch"],
        "stopOn": list(POLICY["batch"]["stopOn"]),
    }


def validate_batch_task_ids(
    task_ids: Sequence[str], *, policy: Mapping[str, Any] | None = None
) -> list[str]:
    """Validate a proposed batch before any Story is enqueued or executed."""

    normalized_policy = validate_batch_policy(policy or _default_batch_policy())
    if not isinstance(task_ids, (list, tuple)) or not task_ids:
        raise ExecutionPolicyError("a controlled batch must contain at least one taskId")
    if len(task_ids) > normalized_policy["maxStoriesPerBatch"]:
        raise ExecutionPolicyError("proposed batch exceeds maxStoriesPerBatch")
    normalized = [_identifier(task_id, "taskId") for task_id in task_ids]
    if len(set(normalized)) != len(normalized):
        raise ExecutionPolicyError("batch taskId values must be unique")
    return normalized


def _validate_dependency_map(value: Any) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, Mapping) or len(value) > 10000:
        raise ExecutionPolicyError("dependency_map must be a bounded object")
    result: dict[str, tuple[str, ...]] = {}
    for raw_task_id, raw_dependencies in value.items():
        task_id = _identifier(raw_task_id, "dependency taskId")
        if not isinstance(raw_dependencies, list) or len(raw_dependencies) > 1000:
            raise ExecutionPolicyError("task dependencies must be a bounded list")
        dependencies = tuple(
            _identifier(dependency, "dependency taskId") for dependency in raw_dependencies
        )
        if len(set(dependencies)) != len(dependencies) or task_id in dependencies:
            raise ExecutionPolicyError("task dependencies must be unique and non-self")
        result[task_id] = dependencies
    return result


def _transitive_dependents(
    stopped_task_id: str, dependency_map: Mapping[str, Sequence[str]]
) -> list[str]:
    suspended: set[str] = set()
    changed = True
    while changed:
        changed = False
        for task_id, dependencies in dependency_map.items():
            if task_id in suspended:
                continue
            if stopped_task_id in dependencies or suspended.intersection(dependencies):
                suspended.add(task_id)
                changed = True
    return sorted(suspended)


def evaluate_batch_progress(
    results: Sequence[Mapping[str, Any]],
    *,
    dependency_map: Mapping[str, Sequence[str]],
    policy: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate sequential results and stop at the first mandatory state."""

    normalized_policy = validate_batch_policy(policy or _default_batch_policy())
    if not isinstance(results, (list, tuple)) or not results:
        raise ExecutionPolicyError("batch progress must contain at least one result")
    if len(results) > normalized_policy["maxStoriesPerBatch"]:
        raise ExecutionPolicyError("batch result count exceeds maxStoriesPerBatch")
    dependencies = _validate_dependency_map(dependency_map)

    normalized_results: list[tuple[str, str]] = []
    for result in results:
        if not isinstance(result, Mapping) or set(result) != {"taskId", "status"}:
            raise ExecutionPolicyError("batch results must contain taskId and status only")
        task_id = _identifier(result["taskId"], "taskId")
        status = _identifier(result["status"], "status")
        normalized_results.append((task_id, status))
    task_ids = [task_id for task_id, _ in normalized_results]
    if len(set(task_ids)) != len(task_ids):
        raise ExecutionPolicyError("batch taskId values must be unique")

    stop_on = set(normalized_policy["stopOn"])
    for index, (task_id, status) in enumerate(normalized_results):
        if status not in stop_on:
            continue
        if index != len(normalized_results) - 1:
            raise ExecutionPolicyError("batch contains execution results after a mandatory stop")
        return {
            "stop": True,
            "reason": status,
            "stoppedTaskId": task_id,
            "completedResultTaskIds": task_ids[:index],
            "suspendedDependentTaskIds": _transitive_dependents(task_id, dependencies),
        }

    return {
        "stop": False,
        "reason": None,
        "stoppedTaskId": None,
        "completedResultTaskIds": task_ids,
        "suspendedDependentTaskIds": [],
    }


def _non_negative_number(value: Any, label: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExecutionPolicyError(f"{label} must be numeric")
    if not math.isfinite(value) or value < 0:
        raise ExecutionPolicyError(f"{label} must be finite and non-negative")
    return value


def _non_negative_integer(value: Any, label: str) -> int:
    number = _non_negative_number(value, label)
    if not isinstance(number, int):
        raise ExecutionPolicyError(f"{label} must be an integer")
    return number


def validate_metric_sample(value: Mapping[str, Any]) -> dict[str, Any]:
    """Accept only numeric, identifier, hash, and categorical metric data."""

    if not isinstance(value, Mapping) or set(value) != _METRIC_KEYS:
        raise ExecutionPolicyError("metric sample contains missing or forbidden fields")
    run_id = _identifier(value["runId"], "runId")
    artifact_hash = value["artifactMapHash"]
    if not isinstance(artifact_hash, str) or not _HEX_HASH.fullmatch(artifact_hash):
        raise ExecutionPolicyError("artifactMapHash must be a SHA-256 hash")

    durations = {
        key: _non_negative_number(value[key], key) for key in _METRIC_DURATION_KEYS
    }
    integers = {
        key: _non_negative_integer(value[key], key) for key in _METRIC_INTEGER_KEYS
    }

    slowest = value["slowestCheck"]
    if not isinstance(slowest, Mapping) or set(slowest) != {"checkId", "durationMs"}:
        raise ExecutionPolicyError("slowestCheck must contain an identifier and duration")
    normalized_slowest = {
        "checkId": _identifier(slowest["checkId"], "slowestCheck.checkId"),
        "durationMs": _non_negative_number(
            slowest["durationMs"], "slowestCheck.durationMs"
        ),
    }

    remaining_ids = value["remainingTaskIds"]
    if not isinstance(remaining_ids, list) or len(remaining_ids) > 10000:
        raise ExecutionPolicyError("remainingTaskIds must be a bounded Task ID list")
    normalized_remaining_ids = [
        _identifier(task_id, "remainingTaskId") for task_id in remaining_ids
    ]
    if len(set(normalized_remaining_ids)) != len(normalized_remaining_ids):
        raise ExecutionPolicyError("remainingTaskIds must not contain duplicates")
    if integers["remainingTaskCount"] != len(normalized_remaining_ids):
        raise ExecutionPolicyError("remainingTaskCount must equal remainingTaskIds length")

    blockers = value["environmentBlockers"]
    allowed_blockers = set(POLICY["metrics"]["environmentBlockerCategories"])
    if not isinstance(blockers, list) or len(blockers) > len(allowed_blockers):
        raise ExecutionPolicyError("environmentBlockers must be a bounded category list")
    if len(set(blockers)) != len(blockers) or any(
        not isinstance(blocker, str) or blocker not in allowed_blockers
        for blocker in blockers
    ):
        raise ExecutionPolicyError("environmentBlockers contain an unknown category")

    return {
        "runId": run_id,
        **durations,
        **integers,
        "slowestCheck": normalized_slowest,
        "remainingTaskIds": normalized_remaining_ids,
        "environmentBlockers": sorted(blockers),
        "artifactMapHash": artifact_hash.lower(),
    }


def aggregate_metrics(samples: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate validated samples without retaining contract bodies or raw output."""

    if isinstance(samples, (str, bytes, Mapping)):
        raise ExecutionPolicyError("metric samples must be an iterable of objects")
    normalized = [validate_metric_sample(sample) for sample in samples]
    if not normalized or len(normalized) > 10000:
        raise ExecutionPolicyError("metric aggregation requires a bounded non-empty sample set")
    run_ids = {sample["runId"] for sample in normalized}
    artifact_hashes = {sample["artifactMapHash"] for sample in normalized}
    if len(run_ids) != 1 or len(artifact_hashes) != 1:
        raise ExecutionPolicyError("metric samples must belong to one hash-bound run")

    hits = sum(sample["contractCacheHits"] for sample in normalized)
    misses = sum(sample["contractCacheMisses"] for sample in normalized)
    lookups = hits + misses
    slowest = max(
        (sample["slowestCheck"] for sample in normalized),
        key=lambda check: (check["durationMs"], check["checkId"]),
    )
    return {
        "runId": normalized[0]["runId"],
        "artifactMapHash": normalized[0]["artifactMapHash"],
        "builderDurationMs": sum(sample["builderDurationMs"] for sample in normalized),
        "validatorDurationMs": sum(
            sample["validatorDurationMs"] for sample in normalized
        ),
        "testDurationMs": sum(sample["testDurationMs"] for sample in normalized),
        "retryCount": sum(sample["retryCount"] for sample in normalized),
        "contractCacheHits": hits,
        "contractCacheMisses": misses,
        "contractCacheHitRate": round(hits / lookups, 6) if lookups else 0.0,
        "slowestCheck": dict(slowest),
        "remainingTaskCount": normalized[-1]["remainingTaskCount"],
        "remainingTaskIds": list(normalized[-1]["remainingTaskIds"]),
        "environmentBlockers": sorted(
            {
                blocker
                for sample in normalized
                for blocker in sample["environmentBlockers"]
            }
        ),
        "sampleCount": len(normalized),
    }
