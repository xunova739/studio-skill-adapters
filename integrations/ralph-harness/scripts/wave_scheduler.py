#!/usr/bin/env python3
"""Pure wave and merge-queue contracts for a blocked Ralph Provider.

The module selects bounded candidates and evolves detached plan objects.  It
does not create branches or worktrees, launch agents, merge commits, apply
database migrations, or persist run state.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any, Mapping, Sequence


class WaveSchedulerError(ValueError):
    """Raised when a wave or merge proposal violates the scheduler contract."""


INTEGRATION_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = INTEGRATION_ROOT / "wave-scheduler-contract.json"
PROVIDER_CONTRACT_PATH = INTEGRATION_ROOT / "provider-contract.json"

_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CONTEXT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,255}$")
_SEMANTIC_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,255}$")
_HASH = re.compile(r"^[0-9a-fA-F]{64}$")
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}$")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")

_POLICY_KEYS = frozenset(
    {
        "waveId",
        "executionRole",
        "stable",
        "implementationLanes",
        "readOnlyLanes",
        "databaseMigrationApplyConcurrency",
        "integrationBranch",
        "baseHeadHash",
        "integrationHeadHash",
    }
)
_POLICY_REQUIRED = frozenset(
    {
        "waveId",
        "executionRole",
        "integrationBranch",
        "baseHeadHash",
        "integrationHeadHash",
    }
)
_EXECUTION_ROLES = frozenset({"code-executor", "database-schema-executor"})
_DATABASE_CAPABILITIES = frozenset(
    {
        "tables",
        "fields",
        "indexes",
        "constraints",
        "rls",
        "rpc",
        "triggers",
        "views",
        "storagePolicies",
    }
)
_VERDICT_KEYS = frozenset(
    {
        "taskId",
        "branch",
        "executorContextId",
        "validatorContextId",
        "validatorFresh",
        "isolatedContext",
        "productSourceReadOnly",
        "committed",
        "validatorInvocationHash",
        "validatorContextPlanHash",
        "validatorDeliveryReceiptHash",
        "validatorHashGateReceiptHash",
        "verdict",
        "baseHeadHash",
        "integrationHeadHash",
        "productHash",
        "diffHash",
        "definitionHash",
        "scopeHash",
        "checksHash",
        "acceptanceHash",
        "semanticHash",
        "lanePlanHash",
        "waveHash",
        "focusedCheckHash",
        "focusedCheckEvidence",
        "acceptance",
        "reviewItems",
        "verdictHash",
    }
)
_LANE_KEYS = frozenset(
    {
        "laneId",
        "taskId",
        "tasksPerLane",
        "state",
        "branch",
        "worktree",
        "builderContext",
        "focusedChecks",
        "checksHash",
        "acceptanceCriteria",
        "acceptanceHash",
        "validatorContext",
        "lifecycleStates",
        "terminalCandidateStates",
        "candidatePassHasMergeAuthority",
        "scopeFiles",
        "scopeHash",
        "semanticConflictKeys",
        "semanticHash",
        "resourceLocks",
        "definitionHash",
        "databaseMigrationApply",
        "planHash",
    }
)
_QUEUE_KEYS = frozenset(
    {
        "schemaVersion",
        "queueId",
        "planningOnly",
        "runnable",
        "mergeAuthority",
        "integrationBranch",
        "baseHeadHash",
        "integrationHeadHash",
        "waveHash",
        "status",
        "stop",
        "stopReason",
        "entries",
        "revalidationRequired",
        "queueHash",
    }
)
_QUEUE_ENTRY_KEYS = frozenset(
    {
        "taskId",
        "branch",
        "validatorContextId",
        "validatorInvocationHash",
        "verdictHash",
        "verdictBaseHeadHash",
        "verdictIntegrationHeadHash",
        "definitionHash",
        "scopeHash",
        "checksHash",
        "acceptanceHash",
        "lanePlanHash",
        "waveHash",
        "state",
        "retryRequired",
        "invalidationReason",
        "candidatePassHasMergeAuthority",
        "coordinatorMergeOnly",
        "scopeFiles",
        "focusedChecks",
        "acceptanceCriteria",
        "semanticHash",
        "lanePlan",
        "candidateVerdict",
        "candidateHashes",
        "postMergeHashes",
        "focusedRevalidation",
    }
)
_CHECK_EVIDENCE_KEYS = frozenset({"id", "command", "exitCode", "outputHash"})
_ACCEPTANCE_EVIDENCE_KEYS = frozenset({"index", "status", "evidenceRefs"})
_MERGE_RECEIPT_KEYS = frozenset(
    {
        "taskId",
        "branch",
        "preIntegrationHeadHash",
        "postIntegrationHeadHash",
        "mergeCommitHash",
        "productHash",
        "diffHash",
        "semanticHash",
        "affectedScopeHash",
    }
)
_REVALIDATION_KEYS = frozenset(
    {
        "taskId",
        "integrationHeadHash",
        "affectedScopeHash",
        "focusedCheckHash",
        "checkExitCode",
    }
)
_INTEGRATION_HEAD_EVENT_KEYS = frozenset(
    {
        "schemaVersion",
        "eventType",
        "eventId",
        "runId",
        "source",
        "integrationBranch",
        "finalizedTaskId",
        "previousBaseHeadHash",
        "previousIntegrationHeadHash",
        "currentBaseHeadHash",
        "currentIntegrationHeadHash",
        "changedPaths",
        "semanticConflictKeys",
        "affectedTaskIds",
        "officialFinalizeReceiptHash",
        "reviewFinalized",
        "gitHookAuthority",
        "eventHash",
    }
)
_REFRESH_PLAN_KEYS = frozenset(
    {
        "schemaVersion",
        "planningOnly",
        "runnable",
        "queueId",
        "queueHash",
        "eventId",
        "eventHash",
        "integrationBranch",
        "currentBaseHeadHash",
        "currentIntegrationHeadHash",
        "status",
        "wakeups",
        "planHash",
    }
)
_REFRESH_WAKEUP_KEYS = frozenset(
    {
        "taskId",
        "branch",
        "impactLevel",
        "impactReasons",
        "matchingPaths",
        "matchingSemanticConflictKeys",
        "refreshAction",
        "requiredChecks",
        "preserveCandidateCode",
        "oldCandidateVerdictValid",
        "freshCandidateValidatorRequired",
        "providerWakeupRequired",
    }
)
_REFRESH_ACTIONS = {
    "green": "fast-refresh",
    "yellow": "full-story-refresh",
    "red": "merge-audit",
}
_REFRESH_REQUIRED_CHECKS = {
    "green": ["head-rebind", "focused-check-replay", "fresh-candidate-validator"],
    "yellow": [
        "head-rebind",
        "complete-acceptance-matrix",
        "affected-regression-checks",
        "fresh-candidate-validator",
    ],
    "red": [
        "head-rebind",
        "merge-audit",
        "complete-acceptance-matrix",
        "affected-regression-checks",
        "fresh-candidate-validator",
    ],
}


def _read_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WaveSchedulerError(f"{label} is unavailable or invalid") from exc
    if not isinstance(value, dict):
        raise WaveSchedulerError(f"{label} must be a JSON object")
    return value


def _load_contracts() -> tuple[dict[str, Any], dict[str, Any]]:
    contract = _read_object(CONTRACT_PATH, "wave scheduler contract")
    provider = _read_object(PROVIDER_CONTRACT_PATH, "Ralph provider contract")
    capabilities = provider.get("capabilities")
    if (
        contract.get("schemaVersion") != 1
        or contract.get("planningOnly") is not True
        or contract.get("runnable") is not False
        or contract.get("providerRunResume") != "blocked"
        or contract.get("sideEffects") != "none"
    ):
        raise WaveSchedulerError("wave scheduler must remain a planning-only contract")
    if not isinstance(capabilities, dict) or capabilities.get("runResume") != "blocked":
        raise WaveSchedulerError("Ralph run/resume must remain blocked")
    if provider.get("waveScheduler") != {
        "contract": "wave-scheduler-contract.json",
        "script": "scripts/wave_scheduler.py",
        "integrationHeadEventScript": "scripts/integration_head_event.py",
        "wavePlanSchema": "schemas/wave-plan.schema.json",
        "mergeQueueSchema": "schemas/merge-queue.schema.json",
        "integrationHeadEventSchema": "schemas/integration-head-event.schema.json",
        "candidateRefreshPlanSchema": "schemas/candidate-refresh-plan.schema.json",
        "planningOnly": True,
        "runnable": False,
    }:
        raise WaveSchedulerError("Ralph provider is not bound to this Wave Scheduler")
    lane_policy = contract.get("implementationLanes")
    read_policy = contract.get("readOnlyLanes")
    if not isinstance(lane_policy, dict) or not isinstance(read_policy, dict):
        raise WaveSchedulerError("wave lane policy is missing")
    if (
        lane_policy.get("default") != 2
        or lane_policy.get("hardMaximum") != 3
        or lane_policy.get("tasksPerLane") != 1
        or read_policy.get("default") != 3
        or read_policy.get("safeMaximum") != 8
        or contract.get("databaseMigrationApplyConcurrency") != 1
    ):
        raise WaveSchedulerError("wave concurrency redlines have drifted")
    if contract.get("rollingRefill") != {
        "enabled": True,
        "refillFromFreshReadinessProjection": True,
        "refillWhen": ["candidate_queued", "retry_handoff_recorded"],
        "waitForWholeWave": False,
        "readOnlyAuditQualifiesAsPreparedCandidate": False,
        "preparedCandidateRequires": [
            "task-revision",
            "base-head",
            "branch-worktree",
            "exact-changed-paths",
            "scope-semantic-resource-hashes",
            "acceptance-matrix",
            "focused-check-evidence",
            "builder-validator-contexts",
            "review-package",
        ],
        "staleWorktreePolicy": "preserve-and-report",
        "outOfScopeWorktreePolicy": "reject",
    }:
        raise WaveSchedulerError("rolling refill contract has drifted")
    if contract.get("integrationHeadEvents") != {
        "eventType": "integration_head_advanced",
        "authoritySource": "official-finalize",
        "reviewFinalizedRequired": True,
        "gitHookHasStateAuthority": False,
        "gitHookRole": "wake-only",
        "candidateCodePolicy": "preserve",
        "oldCandidateVerdictPolicy": "invalidate",
        "providerWakeupRequired": True,
        "impactLevels": {
            "green": {
                "when": "no-path-semantic-or-declared-downstream-impact",
                "action": "fast-refresh",
            },
            "yellow": {
                "when": "declared-downstream-impact-without-direct-conflict",
                "action": "full-story-refresh",
            },
            "red": {
                "when": "scope-or-semantic-conflict",
                "action": "merge-audit",
            },
        },
        "freshCandidateValidatorRequired": True,
        "formalIntegrationRemainsSequential": True,
    }:
        raise WaveSchedulerError("integration-head event policy has drifted")
    if contract.get("candidateTransport") != {
        "preReviewCommitAllowed": False,
        "postPassTransportCommitRequiresExplicitGitAuthority": True,
        "transportCommitMustMatchReviewedTree": True,
        "transportCommitHasPassOrMergeAuthority": False,
        "integrationApplyMode": "no-official-commit",
        "freshIntegrationValidatorRequired": True,
        "remoteRequired": False,
        "pushOrDraftPrPolicy": "separate-explicit-action",
    }:
        raise WaveSchedulerError("candidate transport contract has drifted")
    if contract.get("retryEscalation") != {
        "validatorReviewsAllAcceptanceCriteria": True,
        "earlyReturnAfterFirstIssue": False,
        "firstRetryRequiresPatternScan": True,
        "secondConsecutiveRetryRequiresRootCauseAudit": True,
        "secondConsecutiveRetryRequiresRebuiltAcceptanceMatrix": True,
        "secondConsecutiveRetryRequiresBusinessEntryTrace": True,
        "secondConsecutiveRetryRequiresRoleStateMatrix": True,
        "secondConsecutiveRetryRequiresReviewItemRepairs": True,
        "rejectedClosureConsumesValidatorAttempt": False,
        "literalReviewItemOnlyPatchEligibleForImmediateResubmission": False,
    }:
        raise WaveSchedulerError("retry escalation contract has drifted")
    required_semantics = {
        "db-object",
        "rpc-action",
        "shared-type",
        "provider",
        "state-transition",
        "workflow-task",
        "permission-role",
        "task-side-effect",
        "outbox-event",
    }
    if set(contract.get("semanticConflictTypes", [])) != required_semantics:
        raise WaveSchedulerError("semantic conflict categories are incomplete")
    if contract.get("schemaExecutorAllowedScopePrefixes") != [
        ".studio/database-manifests/",
        "database/manifests/",
        "db/manifests/",
    ] or contract.get("schemaExecutorArtifactSuffix") != ".json":
        raise WaveSchedulerError("Schema Executor artifact boundary has drifted")
    if contract.get("laneLifecycle", {}).get("states") != [
        "planned",
        "builder_running",
        "focused_checks",
        "validator_running",
        "retry",
        "candidate_pass",
        "queued",
        "invalidated",
    ]:
        raise WaveSchedulerError("lane lifecycle states are incomplete")
    if contract.get("laneLifecycle", {}).get("candidatePassEvidence") != {
        "isolatedContext": True,
        "productSourceReadOnly": True,
        "committed": False,
        "separateBuilderValidatorContexts": True,
        "validatorInvocationHashRequired": True,
        "validatorContextPlanHashRequired": True,
        "validatorDeliveryReceiptHashRequired": True,
        "validatorHashGateReceiptHashRequired": True,
        "focusedChecksRequireZeroExitAndOutputHash": True,
        "acceptanceRequiresEveryCriterionAndSuccessfulCheckRef": True,
        "reviewItemsMustBeEmpty": True,
    }:
        raise WaveSchedulerError("candidate PASS evidence redlines have drifted")
    if contract.get("mergeQueue", {}).get("verdictBindings") != [
        "taskId",
        "branch",
        "executorContextId",
        "validatorContextId",
        "validatorFresh",
        "isolatedContext",
        "productSourceReadOnly",
        "committed",
        "validatorInvocationHash",
        "validatorContextPlanHash",
        "validatorDeliveryReceiptHash",
        "validatorHashGateReceiptHash",
        "definitionHash",
        "scopeHash",
        "checksHash",
        "acceptanceHash",
        "semanticHash",
        "lanePlanHash",
        "waveHash",
        "baseHeadHash",
        "integrationHeadHash",
        "productHash",
        "diffHash",
        "focusedCheckHash",
        "focusedCheckEvidence",
        "acceptance",
        "reviewItems",
    ]:
        raise WaveSchedulerError("Merge Queue verdict bindings are incomplete")
    return contract, provider


CONTRACT, PROVIDER_CONTRACT = _load_contracts()
SEMANTIC_TYPES = frozenset(CONTRACT["semanticConflictTypes"])
STOP_STATES = frozenset(CONTRACT["stopOn"])
DEPENDENCY_PASS_STATES = frozenset(CONTRACT["dependencyPassStates"])
SCHEMA_SCOPE_PREFIXES = tuple(CONTRACT["schemaExecutorAllowedScopePrefixes"])
SCHEMA_ARTIFACT_SUFFIX = CONTRACT.get("schemaExecutorArtifactSuffix")


def load_wave_contract() -> dict[str, Any]:
    """Return a detached copy of the planning-only wave contract."""

    return copy.deepcopy(CONTRACT)


def _canonical_hash(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def canonical_hash(value: Any) -> str:
    """Return the scheduler's canonical SHA-256 for a JSON-compatible value."""

    return _canonical_hash(value)


def _hash_value(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _HASH.fullmatch(value):
        raise WaveSchedulerError(f"{label} must be a SHA-256 hash")
    return value.lower()


def _task_id(value: Any, label: str = "taskId") -> str:
    if not isinstance(value, str) or not _TASK_ID.fullmatch(value):
        raise WaveSchedulerError(f"{label} must be a bounded task identifier")
    return value


def _context_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _CONTEXT_ID.fullmatch(value):
        raise WaveSchedulerError(f"{label} must be a bounded context identifier")
    return value


def _bounded_int(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise WaveSchedulerError(f"{label} must be between {minimum} and {maximum}")
    return value


def _branch(value: Any) -> str:
    if (
        not isinstance(value, str)
        or not _BRANCH.fullmatch(value)
        or ".." in value.split("/")
        or value.endswith(("/", "."))
    ):
        raise WaveSchedulerError("integrationBranch must be a safe relative Git branch")
    return value


def validate_wave_policy(value: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize bounded lane budgets without authorizing execution."""

    if not isinstance(value, Mapping):
        raise WaveSchedulerError("wave policy must be an object")
    keys = set(value)
    if not _POLICY_REQUIRED <= keys or not keys <= _POLICY_KEYS:
        raise WaveSchedulerError("wave policy contains missing or unsupported fields")
    wave_id = _task_id(value["waveId"], "waveId")
    role = value["executionRole"]
    if role not in _EXECUTION_ROLES:
        raise WaveSchedulerError("wave executionRole is unsupported")
    stable = value.get("stable", False)
    if not isinstance(stable, bool):
        raise WaveSchedulerError("stable must be boolean")
    implementation_lanes = _bounded_int(
        value.get("implementationLanes", CONTRACT["implementationLanes"]["default"]),
        "implementationLanes",
        1,
        CONTRACT["implementationLanes"]["hardMaximum"],
    )
    if implementation_lanes == 3 and not stable:
        raise WaveSchedulerError("three implementation lanes require stable=true")
    read_only_lanes = _bounded_int(
        value.get("readOnlyLanes", CONTRACT["readOnlyLanes"]["default"]),
        "readOnlyLanes",
        1,
        CONTRACT["readOnlyLanes"]["safeMaximum"],
    )
    if read_only_lanes < implementation_lanes:
        raise WaveSchedulerError("each implementation lane requires a fresh Validator budget")
    apply_concurrency = value.get(
        "databaseMigrationApplyConcurrency",
        CONTRACT["databaseMigrationApplyConcurrency"],
    )
    if apply_concurrency != 1 or isinstance(apply_concurrency, bool):
        raise WaveSchedulerError("Database Migration apply concurrency must remain one")
    return {
        "waveId": wave_id,
        "executionRole": role,
        "stable": stable,
        "implementationLanes": implementation_lanes,
        "readOnlyLanes": read_only_lanes,
        "databaseMigrationApplyConcurrency": 1,
        "integrationBranch": _branch(value["integrationBranch"]),
        "baseHeadHash": _hash_value(value["baseHeadHash"], "baseHeadHash"),
        "integrationHeadHash": _hash_value(
            value["integrationHeadHash"], "integrationHeadHash"
        ),
    }


def _scope(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 512 or "\x00" in value:
        raise WaveSchedulerError("scopeFiles entries must be bounded strings")
    if _WINDOWS_DRIVE.match(value) or value.startswith(("/", "\\")):
        raise WaveSchedulerError("scopeFiles entries must be project-relative")
    normalized = value.replace("\\", "/").rstrip("/")
    parts = normalized.split("/")
    if not normalized or any(part in {"", ".", ".."} for part in parts):
        raise WaveSchedulerError("scopeFiles entries contain unsafe path segments")
    return PurePosixPath(normalized).as_posix()


def _string_list(
    value: Any,
    label: str,
    *,
    minimum: int = 0,
    maximum: int = 256,
    max_length: int = 512,
) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise WaveSchedulerError(f"{label} must be a bounded list")
    result: list[str] = []
    for item in value:
        if (
            not isinstance(item, str)
            or not item
            or len(item) > max_length
            or "\x00" in item
            or "\n" in item
            or "\r" in item
        ):
            raise WaveSchedulerError(f"{label} contains an invalid value")
        result.append(item)
    if len(set(result)) != len(result):
        raise WaveSchedulerError(f"{label} must not contain duplicates")
    return result


def _scope_parts(value: str) -> tuple[str, ...]:
    return PurePosixPath(value).parts


def _scopes_overlap(left: Sequence[str], right: Sequence[str]) -> bool:
    for left_scope in left:
        left_parts = _scope_parts(left_scope)
        for right_scope in right:
            right_parts = _scope_parts(right_scope)
            shared = min(len(left_parts), len(right_parts))
            if left_parts[:shared] == right_parts[:shared]:
                return True
    return False


def _semantic_key(value: Any) -> str:
    if not isinstance(value, str) or ":" not in value:
        raise WaveSchedulerError("semantic conflict keys require category:value")
    category, semantic_value = value.split(":", 1)
    if category not in SEMANTIC_TYPES:
        raise WaveSchedulerError("semantic conflict key category is unsupported")
    if not _SEMANTIC_VALUE.fullmatch(semantic_value):
        raise WaveSchedulerError("semantic conflict key value is invalid")
    return f"{category}:{semantic_value}"


def _semantic_value(value: str, label: str) -> str:
    if not _SEMANTIC_VALUE.fullmatch(value):
        raise WaveSchedulerError(f"{label} must be a bounded semantic identifier")
    return value


def _normalize_task(value: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise WaveSchedulerError("wave tasks must be objects")
    raw_id = value.get("id", value.get("taskId"))
    if value.get("id") is not None and value.get("taskId") not in {None, value.get("id")}:
        raise WaveSchedulerError("task id and taskId disagree")
    task_id = _task_id(raw_id)
    raw_dependencies = value.get("dependsOn", [])
    if not isinstance(raw_dependencies, list):
        raise WaveSchedulerError("dependsOn must be a list")
    dependencies = [
        _task_id(item, "dependsOn taskId") for item in raw_dependencies
    ]
    if len(set(dependencies)) != len(dependencies) or task_id in dependencies:
        raise WaveSchedulerError("dependsOn must be unique and non-self")
    raw_scopes = value.get("scopeFiles", [])
    if not isinstance(raw_scopes, list):
        raise WaveSchedulerError("scopeFiles must be a list")
    scopes = [_scope(item) for item in raw_scopes]
    if not scopes or len(set(scopes)) != len(scopes):
        raise WaveSchedulerError("scopeFiles must be a non-empty unique list")
    checks = _string_list(value.get("checks", []), "checks", minimum=1)
    acceptance_criteria = _string_list(
        value.get("acceptanceCriteria", []), "acceptanceCriteria", minimum=1
    )
    external_only = value.get("externalOnly")
    environment_only = value.get("environmentOnly", False)
    if not isinstance(external_only, bool) or not isinstance(environment_only, bool):
        raise WaveSchedulerError("externalOnly and environmentOnly must be boolean")
    role = value.get("executionRole")
    if role not in _EXECUTION_ROLES:
        raise WaveSchedulerError("task executionRole is unsupported")
    definition_hash = _hash_value(value.get("definitionHash"), "definitionHash")
    database_scopes = _string_list(
        value.get("databaseScopes", []), "databaseScopes", max_length=256
    )
    for database_scope in database_scopes:
        _semantic_value(database_scope, "databaseScopes entry")
    database_capabilities = _string_list(
        value.get("databaseCapabilities", []), "databaseCapabilities", max_length=64
    )
    if any(capability not in _DATABASE_CAPABILITIES for capability in database_capabilities):
        raise WaveSchedulerError("databaseCapabilities contains an unknown capability")
    semantic_keys = _string_list(
        value.get("semanticConflictKeys", []),
        "semanticConflictKeys",
        max_length=320,
    )
    side_effects = _string_list(
        value.get("sideEffects", []), "sideEffects", max_length=320
    )
    shared_resources = _string_list(
        value.get("sharedResources", []), "sharedResources", max_length=320
    )
    resource_locks = _string_list(
        value.get("resourceLocks", []), "resourceLocks", max_length=320
    )
    for resource_lock in resource_locks:
        _semantic_value(resource_lock, "resource lock")
    if role == "database-schema-executor":
        if SCHEMA_ARTIFACT_SUFFIX != ".json" or any(
            not any(scope.startswith(prefix) for prefix in SCHEMA_SCOPE_PREFIXES)
            or not scope.endswith(SCHEMA_ARTIFACT_SUFFIX)
            for scope in scopes
        ):
            raise WaveSchedulerError(
                "database-schema-executor scopeFiles must contain structured manifest JSON only"
            )
    normalized = {
        "taskId": task_id,
        "dependsOn": dependencies,
        "scopeFiles": scopes,
        "checks": checks,
        "acceptanceCriteria": acceptance_criteria,
        "externalOnly": external_only,
        "environmentOnly": environment_only,
        "executionRole": role,
        "definitionHash": definition_hash,
        "databaseScopes": database_scopes,
        "databaseCapabilities": database_capabilities,
        "explicitSemanticKeys": semantic_keys,
        "sideEffects": side_effects,
        "sharedResources": shared_resources,
        "resourceLocks": sorted(resource_locks),
    }
    normalized["semanticConflictKeys"] = _derive_semantic_keys(normalized)
    return normalized


def _derive_semantic_keys(task: Mapping[str, Any]) -> list[str]:
    keys = {_semantic_key(value) for value in task["explicitSemanticKeys"]}
    database_scopes = task["databaseScopes"]
    capabilities = set(task["databaseCapabilities"])
    semantic_scopes = database_scopes or ["global"]
    keys.update(f"db-object:{scope}" for scope in database_scopes)
    if "rpc" in capabilities:
        keys.update(f"rpc-action:{scope}" for scope in semantic_scopes)
    if capabilities.intersection({"rls", "storagePolicies"}):
        keys.update(f"permission-role:{scope}" for scope in semantic_scopes)
    if "triggers" in capabilities:
        keys.update(f"state-transition:{scope}" for scope in semantic_scopes)

    for value in task["sideEffects"]:
        if ":" in value and value.split(":", 1)[0] in SEMANTIC_TYPES:
            keys.add(_semantic_key(value))
        elif value.startswith("outbox:"):
            keys.add(_semantic_key(f"outbox-event:{value.split(':', 1)[1]}"))
        elif value.startswith("transition:"):
            keys.add(_semantic_key(f"state-transition:{value.split(':', 1)[1]}"))
        else:
            keys.add(_semantic_key(f"task-side-effect:{value}"))

    for value in task["sharedResources"]:
        if ":" in value and value.split(":", 1)[0] in SEMANTIC_TYPES:
            keys.add(_semantic_key(value))
        elif value.startswith("type:"):
            keys.add(_semantic_key(f"shared-type:{value.split(':', 1)[1]}"))
        else:
            keys.add(_semantic_key(f"provider:{value}"))
    return sorted(keys)


def derive_semantic_conflict_keys(task: Mapping[str, Any]) -> list[str]:
    """Return strict explicit and derived semantic conflict keys for a Task."""

    return list(_normalize_task(task)["semanticConflictKeys"])


def _normalize_statuses(value: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(value, Mapping) or len(value) > 10000:
        raise WaveSchedulerError("statuses must be a bounded object")
    result: dict[str, str] = {}
    for raw_task_id, raw_status in value.items():
        task_id = _task_id(raw_task_id, "status taskId")
        if not isinstance(raw_status, str) or not _TASK_ID.fullmatch(raw_status):
            raise WaveSchedulerError("task status must be a bounded state identifier")
        result[task_id] = raw_status
    return result


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", value.lower()).strip("-.")


def _lane_plan(task: Mapping[str, Any], policy: Mapping[str, Any], lane_number: int) -> dict[str, Any]:
    wave_slug = _slug(policy["waveId"])[:48]
    task_discriminator = _canonical_hash(task["taskId"])[:8]
    task_slug = f"{_slug(task['taskId'])[:64]}-{task_discriminator}"
    branch = f"studio/{wave_slug}/{task_slug}"
    worktree = f".studio/worktrees/{wave_slug}/{task_slug}"
    context_suffix = task["definitionHash"][:12]
    builder_context_id = f"builder:{policy['waveId']}:{task['taskId']}:{context_suffix}"
    validator_context_id = f"validator:{policy['waveId']}:{task['taskId']}:{context_suffix}"
    lane = {
        "laneId": f"lane:{policy['waveId']}:{lane_number}",
        "taskId": task["taskId"],
        "tasksPerLane": 1,
        "state": "planned",
        "branch": branch,
        "worktree": worktree,
        "builderContext": {
            "contextId": builder_context_id,
            "taskId": task["taskId"],
            "fresh": True,
            "productAccess": "write",
            "branch": branch,
            "worktree": worktree,
        },
        "focusedChecks": list(task["checks"]),
        "checksHash": _canonical_hash(task["checks"]),
        "acceptanceCriteria": list(task["acceptanceCriteria"]),
        "acceptanceHash": _canonical_hash(task["acceptanceCriteria"]),
        "validatorContext": {
            "contextId": validator_context_id,
            "taskId": task["taskId"],
            "fresh": True,
            "productAccess": "read-only",
            "separateFromBuilder": True,
            "branch": branch,
            "worktree": worktree,
        },
        "lifecycleStates": list(CONTRACT["laneLifecycle"]["states"]),
        "terminalCandidateStates": ["retry", "candidate_pass"],
        "candidatePassHasMergeAuthority": False,
        "scopeFiles": list(task["scopeFiles"]),
        "scopeHash": _canonical_hash(task["scopeFiles"]),
        "semanticConflictKeys": list(task["semanticConflictKeys"]),
        "semanticHash": _canonical_hash(task["semanticConflictKeys"]),
        "resourceLocks": list(task["resourceLocks"]),
        "definitionHash": task["definitionHash"],
        "databaseMigrationApply": "database-migration-apply" in task["sideEffects"],
    }
    lane["planHash"] = _canonical_hash(lane)
    return lane


def _wave_core(policy: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "waveId": policy["waveId"],
        "executionRole": policy["executionRole"],
        "planningOnly": True,
        "runnable": False,
        "providerRunResume": "blocked",
        "integrationBranch": policy["integrationBranch"],
        "baseHeadHash": policy["baseHeadHash"],
        "integrationHeadHash": policy["integrationHeadHash"],
        "stable": policy["stable"],
        "implementationLaneBudget": policy["implementationLanes"],
        "readOnlyLaneBudget": policy["readOnlyLanes"],
        "databaseMigrationApplyConcurrency": 1,
        "rollingRefill": copy.deepcopy(CONTRACT["rollingRefill"]),
        "candidateTransport": copy.deepcopy(CONTRACT["candidateTransport"]),
        "retryEscalation": copy.deepcopy(CONTRACT["retryEscalation"]),
    }


def select_wave(
    tasks: Sequence[Mapping[str, Any]],
    statuses: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    """Select a conflict-free planning wave without starting any lane."""

    normalized_policy = validate_wave_policy(policy)
    if not isinstance(tasks, (list, tuple)) or len(tasks) > 10000:
        raise WaveSchedulerError("tasks must be a bounded sequence")
    normalized_tasks = [_normalize_task(task) for task in tasks]
    task_ids = [task["taskId"] for task in normalized_tasks]
    if len(set(task_ids)) != len(task_ids):
        raise WaveSchedulerError("wave task IDs must be unique")
    normalized_statuses = _normalize_statuses(statuses)

    for task in normalized_tasks:
        state = normalized_statuses.get(task["taskId"])
        if state in STOP_STATES:
            wave = {
                **_wave_core(normalized_policy),
                "stop": True,
                "stopTaskId": task["taskId"],
                "stopReason": state,
                "laneCount": 0,
                "lanes": [],
                "rejectedTasks": [],
            }
            wave["waveHash"] = _canonical_hash(wave)
            return wave

    selected_tasks: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    selected_keys: set[str] = set()
    selected_locks: set[str] = set()
    database_apply_count = 0
    for task in normalized_tasks:
        task_id = task["taskId"]
        state = normalized_statuses.get(task_id)
        reason: str | None = None
        if state != "ready":
            reason = "status-not-ready"
        elif task["externalOnly"]:
            reason = "external-task"
        elif task["environmentOnly"]:
            reason = "external-environment-only-task"
        elif task["executionRole"] != normalized_policy["executionRole"]:
            reason = "execution-role-mismatch"
        elif any(
            normalized_statuses.get(dependency) not in DEPENDENCY_PASS_STATES
            for dependency in task["dependsOn"]
        ):
            reason = "dependency-not-passed"
        else:
            is_database_apply = "database-migration-apply" in task["sideEffects"]
            if is_database_apply and database_apply_count >= 1:
                reason = "database-apply-concurrency"
            elif any(
                _scopes_overlap(task["scopeFiles"], selected["scopeFiles"])
                for selected in selected_tasks
            ):
                reason = "scope-overlap"
            elif selected_keys.intersection(task["semanticConflictKeys"]):
                reason = "semantic-conflict"
            elif selected_locks.intersection(task["resourceLocks"]):
                reason = "resource-lock-conflict"
            elif len(selected_tasks) >= normalized_policy["implementationLanes"]:
                reason = "wave-capacity"
            else:
                selected_tasks.append(task)
                selected_keys.update(task["semanticConflictKeys"])
                selected_locks.update(task["resourceLocks"])
                if is_database_apply:
                    database_apply_count += 1
        if reason is not None:
            rejected.append({"taskId": task_id, "reason": reason})

    lanes = [
        _lane_plan(task, normalized_policy, index)
        for index, task in enumerate(selected_tasks, start=1)
    ]
    wave = {
        **_wave_core(normalized_policy),
        "stop": False,
        "stopTaskId": None,
        "stopReason": None,
        "laneCount": len(lanes),
        "lanes": lanes,
        "rejectedTasks": rejected,
    }
    wave["waveHash"] = _canonical_hash(wave)
    return wave


def compute_verdict_hash(verdict: Mapping[str, Any]) -> str:
    """Hash every verdict field except the self-referential verdictHash."""

    if not isinstance(verdict, Mapping):
        raise WaveSchedulerError("candidate verdict must be an object")
    return _canonical_hash({key: value for key, value in verdict.items() if key != "verdictHash"})


def _focused_check_evidence(
    value: Any, lane: Mapping[str, Any]
) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) != len(lane["focusedChecks"]):
        raise WaveSchedulerError(
            "candidate PASS requires one evidence record for every focused check"
        )
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, Mapping) or set(item) != _CHECK_EVIDENCE_KEYS:
            raise WaveSchedulerError("focused check evidence uses an invalid contract")
        expected_id = f"check-{index}"
        if item.get("id") != expected_id or item.get("command") != lane["focusedChecks"][index]:
            raise WaveSchedulerError("focused check evidence does not bind the lane check")
        exit_code = item.get("exitCode")
        if isinstance(exit_code, bool) or not isinstance(exit_code, int) or exit_code != 0:
            raise WaveSchedulerError("candidate PASS requires every focused check to exit zero")
        normalized.append(
            {
                "id": expected_id,
                "command": lane["focusedChecks"][index],
                "exitCode": 0,
                "outputHash": _hash_value(
                    item.get("outputHash"), f"focused check {expected_id} outputHash"
                ),
            }
        )
    return normalized


def _acceptance_evidence(
    value: Any, lane: Mapping[str, Any], check_ids: set[str]
) -> list[dict[str, Any]]:
    criteria = lane["acceptanceCriteria"]
    if not isinstance(value, list) or len(value) != len(criteria):
        raise WaveSchedulerError(
            "candidate PASS must cover every acceptance criterion exactly once"
        )
    normalized: list[dict[str, Any]] = []
    for expected_index, item in enumerate(value):
        if not isinstance(item, Mapping) or set(item) != _ACCEPTANCE_EVIDENCE_KEYS:
            raise WaveSchedulerError("acceptance evidence uses an invalid contract")
        if item.get("index") != expected_index or item.get("status") != "pass":
            raise WaveSchedulerError(
                "candidate PASS requires ordered passing acceptance evidence"
            )
        refs = _string_list(
            item.get("evidenceRefs"),
            f"acceptance[{expected_index}].evidenceRefs",
            minimum=1,
            maximum=len(check_ids),
            max_length=64,
        )
        if not set(refs) <= check_ids:
            raise WaveSchedulerError(
                "acceptance evidence must reference successful focused checks"
            )
        normalized.append(
            {"index": expected_index, "status": "pass", "evidenceRefs": refs}
        )
    return normalized


def _validator_invocation_hash(
    lane: Mapping[str, Any], wave: Mapping[str, Any], verdict: Mapping[str, Any]
) -> str:
    return _canonical_hash(
        {
            "taskId": lane["taskId"],
            "branch": lane["branch"],
            "executorContextId": lane["builderContext"]["contextId"],
            "validatorContextId": lane["validatorContext"]["contextId"],
            "baseHeadHash": wave["baseHeadHash"],
            "integrationHeadHash": wave["integrationHeadHash"],
            "productHash": verdict["productHash"],
            "diffHash": verdict["diffHash"],
            "validatorContextPlanHash": verdict["validatorContextPlanHash"],
            "validatorDeliveryReceiptHash": verdict["validatorDeliveryReceiptHash"],
            "validatorHashGateReceiptHash": verdict["validatorHashGateReceiptHash"],
            "definitionHash": lane["definitionHash"],
            "scopeHash": lane["scopeHash"],
            "checksHash": lane["checksHash"],
            "acceptanceHash": lane["acceptanceHash"],
            "semanticHash": lane["semanticHash"],
            "lanePlanHash": lane["planHash"],
            "waveHash": wave["waveHash"],
        }
    )


def _validate_candidate_evidence(
    verdict: Mapping[str, Any], lane: Mapping[str, Any], wave: Mapping[str, Any]
) -> None:
    builder_id = _context_id(
        lane["builderContext"].get("contextId"), "lane builder contextId"
    )
    validator_id = _context_id(
        lane["validatorContext"].get("contextId"), "lane validator contextId"
    )
    if builder_id == validator_id:
        raise WaveSchedulerError("Builder and Validator contexts must be different")
    if (
        verdict.get("executorContextId") != builder_id
        or verdict.get("validatorContextId") != validator_id
        or verdict.get("validatorFresh") is not True
        or verdict.get("isolatedContext") is not True
        or verdict.get("productSourceReadOnly") is not True
        or verdict.get("committed") is not False
    ):
        raise WaveSchedulerError(
            "candidate PASS requires a fresh isolated read-only pre-commit Validator"
        )
    checks = _focused_check_evidence(verdict.get("focusedCheckEvidence"), lane)
    if verdict.get("focusedCheckHash") != _canonical_hash(checks):
        raise WaveSchedulerError("focusedCheckHash does not bind focused check evidence")
    acceptance = _acceptance_evidence(
        verdict.get("acceptance"), lane, {item["id"] for item in checks}
    )
    if verdict.get("acceptanceHash") != lane["acceptanceHash"]:
        raise WaveSchedulerError("candidate acceptanceHash does not bind lane criteria")
    if verdict.get("reviewItems") != []:
        raise WaveSchedulerError("candidate PASS cannot contain unresolved review items")
    if verdict.get("validatorInvocationHash") != _validator_invocation_hash(
        lane, wave, verdict
    ):
        raise WaveSchedulerError(
            "validatorInvocationHash does not bind the fresh Validator invocation"
        )
    if checks != verdict.get("focusedCheckEvidence") or acceptance != verdict.get(
        "acceptance"
    ):
        raise WaveSchedulerError("candidate evidence is not in canonical form")


def make_candidate_verdict(
    lane: Mapping[str, Any],
    *,
    verdict: str,
    baseHeadHash: str,
    integrationHeadHash: str,
    productHash: str,
    diffHash: str,
    validatorContextPlanHash: str,
    validatorDeliveryReceiptHash: str,
    validatorHashGateReceiptHash: str,
    focusedCheckEvidence: Sequence[Mapping[str, Any]],
    acceptance: Sequence[Mapping[str, Any]],
    reviewItems: Sequence[Mapping[str, Any]],
    waveHash: str,
) -> dict[str, Any]:
    """Build a detached branch-bound Validator verdict fixture/contract."""

    if not isinstance(lane, Mapping):
        raise WaveSchedulerError("lane must be an object")
    validator = lane.get("validatorContext")
    if not isinstance(validator, Mapping):
        raise WaveSchedulerError("lane Validator context is missing")
    builder = lane.get("builderContext")
    if not isinstance(builder, Mapping):
        raise WaveSchedulerError("lane Builder context is missing")
    pseudo_wave = {
        "baseHeadHash": _hash_value(baseHeadHash, "baseHeadHash"),
        "integrationHeadHash": _hash_value(
            integrationHeadHash, "integrationHeadHash"
        ),
        "waveHash": _hash_value(waveHash, "waveHash"),
    }
    payload: dict[str, Any] = {
        "taskId": _task_id(lane.get("taskId")),
        "branch": _branch(lane.get("branch")),
        "executorContextId": _context_id(
            builder.get("contextId"), "executorContextId"
        ),
        "validatorContextId": _context_id(
            validator.get("contextId"), "validatorContextId"
        ),
        "validatorFresh": True,
        "isolatedContext": True,
        "productSourceReadOnly": True,
        "committed": False,
        "verdict": verdict,
        "baseHeadHash": pseudo_wave["baseHeadHash"],
        "integrationHeadHash": pseudo_wave["integrationHeadHash"],
        "productHash": _hash_value(productHash, "productHash"),
        "diffHash": _hash_value(diffHash, "diffHash"),
        "validatorContextPlanHash": _hash_value(
            validatorContextPlanHash, "validatorContextPlanHash"
        ),
        "validatorDeliveryReceiptHash": _hash_value(
            validatorDeliveryReceiptHash, "validatorDeliveryReceiptHash"
        ),
        "validatorHashGateReceiptHash": _hash_value(
            validatorHashGateReceiptHash, "validatorHashGateReceiptHash"
        ),
        "definitionHash": _hash_value(
            lane.get("definitionHash"), "definitionHash"
        ),
        "scopeHash": _hash_value(lane.get("scopeHash"), "scopeHash"),
        "checksHash": _hash_value(lane.get("checksHash"), "checksHash"),
        "acceptanceHash": _hash_value(
            lane.get("acceptanceHash"), "acceptanceHash"
        ),
        "semanticHash": _hash_value(lane.get("semanticHash"), "semanticHash"),
        "lanePlanHash": _hash_value(lane.get("planHash"), "lanePlanHash"),
        "waveHash": pseudo_wave["waveHash"],
        "focusedCheckEvidence": copy.deepcopy(list(focusedCheckEvidence)),
        "acceptance": copy.deepcopy(list(acceptance)),
        "reviewItems": copy.deepcopy(list(reviewItems)),
    }
    normalized_checks = _focused_check_evidence(payload["focusedCheckEvidence"], lane)
    payload["focusedCheckHash"] = _canonical_hash(normalized_checks)
    payload["validatorInvocationHash"] = _validator_invocation_hash(
        lane, pseudo_wave, payload
    )
    payload["verdictHash"] = compute_verdict_hash(payload)
    _validate_candidate_evidence(payload, lane, pseudo_wave)
    return payload


def _validated_verdict(
    value: Mapping[str, Any], lane: Mapping[str, Any], wave: Mapping[str, Any]
) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != _VERDICT_KEYS:
        raise WaveSchedulerError("candidate verdict uses an invalid contract")
    verdict = dict(value)
    if verdict["verdict"] != "PASS":
        raise WaveSchedulerError("Merge Queue accepts PASS verdicts only")
    if compute_verdict_hash(verdict) != verdict["verdictHash"]:
        raise WaveSchedulerError("candidate verdict hash does not bind its payload")
    if (
        verdict["taskId"] != lane["taskId"]
        or verdict["branch"] != lane["branch"]
        or verdict["executorContextId"] != lane["builderContext"]["contextId"]
        or verdict["validatorContextId"] != lane["validatorContext"]["contextId"]
        or verdict["definitionHash"] != lane["definitionHash"]
        or verdict["scopeHash"] != lane["scopeHash"]
        or verdict["checksHash"] != lane["checksHash"]
        or verdict["acceptanceHash"] != lane["acceptanceHash"]
        or verdict["semanticHash"] != lane["semanticHash"]
        or verdict["lanePlanHash"] != lane["planHash"]
        or verdict["waveHash"] != wave["waveHash"]
        or verdict["baseHeadHash"] != wave["baseHeadHash"]
        or verdict["integrationHeadHash"] != wave["integrationHeadHash"]
    ):
        raise WaveSchedulerError(
            "candidate verdict is not bound to its frozen lane, wave, and heads"
        )
    _validate_candidate_evidence(verdict, lane, wave)
    for key in (
        "baseHeadHash",
        "integrationHeadHash",
        "productHash",
        "diffHash",
        "definitionHash",
        "scopeHash",
        "checksHash",
        "acceptanceHash",
        "semanticHash",
        "lanePlanHash",
        "waveHash",
        "focusedCheckHash",
        "validatorInvocationHash",
        "validatorContextPlanHash",
        "validatorDeliveryReceiptHash",
        "validatorHashGateReceiptHash",
        "verdictHash",
    ):
        verdict[key] = _hash_value(verdict[key], key)
    return verdict


def _validate_lane_plan(lane: Mapping[str, Any]) -> None:
    if not isinstance(lane, Mapping) or set(lane) != _LANE_KEYS:
        raise WaveSchedulerError("wave lane is invalid")
    task_id = _task_id(lane.get("taskId"))
    branch = _branch(lane.get("branch"))
    worktree = _scope(lane.get("worktree"))
    if (
        lane.get("tasksPerLane") != 1
        or lane.get("state") != "planned"
        or lane.get("candidatePassHasMergeAuthority") is not False
        or lane.get("terminalCandidateStates") != ["retry", "candidate_pass"]
        or lane.get("lifecycleStates") != CONTRACT["laneLifecycle"]["states"]
        or not isinstance(lane.get("databaseMigrationApply"), bool)
    ):
        raise WaveSchedulerError("lane lifecycle or authority contract has drifted")
    builder = lane.get("builderContext")
    validator = lane.get("validatorContext")
    builder_keys = {"contextId", "taskId", "fresh", "productAccess", "branch", "worktree"}
    validator_keys = builder_keys | {"separateFromBuilder"}
    if (
        not isinstance(builder, Mapping)
        or set(builder) != builder_keys
        or not isinstance(validator, Mapping)
        or set(validator) != validator_keys
    ):
        raise WaveSchedulerError("lane Builder/Validator context contract is invalid")
    builder_id = _context_id(builder.get("contextId"), "builder contextId")
    validator_id = _context_id(validator.get("contextId"), "validator contextId")
    if (
        builder_id == validator_id
        or builder.get("taskId") != task_id
        or validator.get("taskId") != task_id
        or builder.get("fresh") is not True
        or validator.get("fresh") is not True
        or builder.get("productAccess") != "write"
        or validator.get("productAccess") != "read-only"
        or validator.get("separateFromBuilder") is not True
        or builder.get("branch") != branch
        or validator.get("branch") != branch
        or builder.get("worktree") != worktree
        or validator.get("worktree") != worktree
    ):
        raise WaveSchedulerError("lane does not isolate Builder and fresh Validator")
    focused_checks = _string_list(
        lane.get("focusedChecks"), "lane focusedChecks", minimum=1
    )
    acceptance_criteria = _string_list(
        lane.get("acceptanceCriteria"), "lane acceptanceCriteria", minimum=1
    )
    scopes = [_scope(item) for item in lane.get("scopeFiles", [])]
    if not scopes or len(scopes) != len(set(scopes)):
        raise WaveSchedulerError("lane scopeFiles are invalid")
    semantic_keys = [
        _semantic_key(item)
        for item in _string_list(
            lane.get("semanticConflictKeys"), "lane semanticConflictKeys"
        )
    ]
    _string_list(lane.get("resourceLocks"), "lane resourceLocks")
    for key in (
        "definitionHash",
        "scopeHash",
        "checksHash",
        "acceptanceHash",
        "semanticHash",
        "planHash",
    ):
        _hash_value(lane.get(key), key)
    if lane["scopeHash"] != _canonical_hash(scopes):
        raise WaveSchedulerError("lane scopeHash does not bind scopeFiles")
    if lane["checksHash"] != _canonical_hash(focused_checks):
        raise WaveSchedulerError("lane checksHash does not bind focusedChecks")
    if lane["acceptanceHash"] != _canonical_hash(acceptance_criteria):
        raise WaveSchedulerError(
            "lane acceptanceHash does not bind acceptanceCriteria"
        )
    if lane["semanticHash"] != _canonical_hash(semantic_keys):
        raise WaveSchedulerError("lane semanticHash does not bind semanticConflictKeys")
    expected_plan_hash = _canonical_hash(
        {key: value for key, value in lane.items() if key != "planHash"}
    )
    if lane["planHash"] != expected_plan_hash:
        raise WaveSchedulerError("lane plan changed without a new planHash")


def _validate_wave_hash(wave: Mapping[str, Any]) -> None:
    wave_hash = wave.get("waveHash")
    if not isinstance(wave_hash, str) or not _HASH.fullmatch(wave_hash):
        raise WaveSchedulerError("waveHash is missing or invalid")
    expected_wave_hash = _canonical_hash(
        {key: value for key, value in wave.items() if key != "waveHash"}
    )
    if wave_hash != expected_wave_hash:
        raise WaveSchedulerError("wave plan changed without a new waveHash")
    lanes = wave.get("lanes")
    if not isinstance(lanes, list):
        raise WaveSchedulerError("wave lanes are invalid")
    for lane in lanes:
        _validate_lane_plan(lane)


def compute_queue_hash(queue: Mapping[str, Any]) -> str:
    """Return the canonical queue hash without validating its bindings."""

    if not isinstance(queue, Mapping):
        raise WaveSchedulerError("merge queue must be an object")
    return _canonical_hash(
        {key: value for key, value in queue.items() if key != "queueHash"}
    )


def _validate_queue_bindings(queue: Mapping[str, Any]) -> None:
    entries = queue.get("entries")
    if not isinstance(entries, list) or not entries:
        raise WaveSchedulerError("merge queue entries are missing")
    queue_wave_hash = _hash_value(queue.get("waveHash"), "queue.waveHash")
    task_ids: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Mapping) or set(entry) != _QUEUE_ENTRY_KEYS:
            raise WaveSchedulerError("merge queue entry must be an object")
        task_id = _task_id(entry.get("taskId"))
        if task_id in task_ids:
            raise WaveSchedulerError("merge queue task IDs must be unique")
        task_ids.add(task_id)
        lane = entry.get("lanePlan")
        candidate = entry.get("candidateVerdict")
        if not isinstance(lane, Mapping) or not isinstance(candidate, Mapping):
            raise WaveSchedulerError("queue entry is missing lane/verdict evidence")
        _validate_lane_plan(lane)
        for key in (
            "definitionHash",
            "scopeHash",
            "checksHash",
            "acceptanceHash",
            "lanePlanHash",
            "waveHash",
        ):
            _hash_value(entry.get(key), f"queue entry {key}")
        if (
            entry["taskId"] != lane["taskId"]
            or entry.get("branch") != lane["branch"]
            or entry.get("validatorContextId")
            != lane["validatorContext"]["contextId"]
            or entry["definitionHash"] != lane["definitionHash"]
            or entry["scopeHash"] != lane["scopeHash"]
            or entry["checksHash"] != lane["checksHash"]
            or entry["acceptanceHash"] != lane["acceptanceHash"]
            or entry["lanePlanHash"] != lane["planHash"]
            or entry["waveHash"] != queue_wave_hash
            or entry.get("scopeFiles") != lane["scopeFiles"]
            or entry.get("focusedChecks") != lane["focusedChecks"]
            or entry.get("acceptanceCriteria") != lane["acceptanceCriteria"]
            or entry.get("semanticHash") != lane["semanticHash"]
        ):
            raise WaveSchedulerError("queue entry frozen lane bindings have drifted")
        pseudo_wave = {
            "baseHeadHash": entry.get("verdictBaseHeadHash"),
            "integrationHeadHash": entry.get("verdictIntegrationHeadHash"),
            "waveHash": queue_wave_hash,
        }
        normalized_candidate = _validated_verdict(candidate, lane, pseudo_wave)
        candidate_hashes = entry.get("candidateHashes")
        if (
            not isinstance(candidate_hashes, Mapping)
            or set(candidate_hashes)
            != {
                "productHash",
                "diffHash",
                "semanticHash",
                "focusedCheckHash",
                "acceptanceHash",
                "validatorInvocationHash",
                "validatorContextPlanHash",
                "validatorDeliveryReceiptHash",
                "validatorHashGateReceiptHash",
            }
            or (
            entry.get("verdictHash") != normalized_candidate["verdictHash"]
            or entry.get("validatorInvocationHash")
            != normalized_candidate["validatorInvocationHash"]
            or candidate_hashes.get("productHash")
            != normalized_candidate["productHash"]
            or candidate_hashes.get("diffHash") != normalized_candidate["diffHash"]
            or candidate_hashes.get("semanticHash")
            != normalized_candidate["semanticHash"]
            or candidate_hashes.get("focusedCheckHash")
            != normalized_candidate["focusedCheckHash"]
            or candidate_hashes.get("acceptanceHash")
            != normalized_candidate["acceptanceHash"]
            or candidate_hashes.get("validatorInvocationHash")
            != normalized_candidate["validatorInvocationHash"]
            or candidate_hashes.get("validatorContextPlanHash")
            != normalized_candidate["validatorContextPlanHash"]
            or candidate_hashes.get("validatorDeliveryReceiptHash")
            != normalized_candidate["validatorDeliveryReceiptHash"]
            or candidate_hashes.get("validatorHashGateReceiptHash")
            != normalized_candidate["validatorHashGateReceiptHash"]
            )
        ):
            raise WaveSchedulerError("queue entry candidate verdict bindings have drifted")


def _rehash_queue(queue: dict[str, Any]) -> dict[str, Any]:
    _validate_queue_bindings(queue)
    queue["queueHash"] = compute_queue_hash(queue)
    return queue


def _validate_queue_hash(queue: Mapping[str, Any]) -> None:
    if (
        not isinstance(queue, Mapping)
        or set(queue) != _QUEUE_KEYS
        or not isinstance(queue.get("queueHash"), str)
    ):
        raise WaveSchedulerError("merge queue is invalid")
    if queue["queueHash"] != compute_queue_hash(queue):
        raise WaveSchedulerError("merge queue changed without a new queue hash")
    _validate_queue_bindings(queue)


def validate_merge_queue(queue: Mapping[str, Any]) -> dict[str, Any]:
    """Validate queue hash plus frozen lane/verdict bindings."""

    _validate_queue_hash(queue)
    return copy.deepcopy(dict(queue))


def create_merge_queue(
    wave: Mapping[str, Any], verdicts: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Create a sequential integration plan from branch-bound PASS verdicts."""

    if (
        not isinstance(wave, Mapping)
        or wave.get("planningOnly") is not True
        or wave.get("runnable") is not False
        or wave.get("providerRunResume") != "blocked"
        or wave.get("stop") is not False
    ):
        raise WaveSchedulerError("only a non-running selected wave can enter Merge Queue")
    _validate_wave_hash(wave)
    lanes = wave.get("lanes")
    if not isinstance(lanes, list) or not lanes:
        raise WaveSchedulerError("Merge Queue requires at least one lane")
    if not isinstance(verdicts, (list, tuple)) or len(verdicts) != len(lanes):
        raise WaveSchedulerError("every selected lane requires one PASS verdict")
    verdict_by_task: dict[str, Mapping[str, Any]] = {}
    for verdict in verdicts:
        if not isinstance(verdict, Mapping):
            raise WaveSchedulerError("candidate verdict must be an object")
        task_id = _task_id(verdict.get("taskId"))
        if task_id in verdict_by_task:
            raise WaveSchedulerError("candidate verdict task IDs must be unique")
        verdict_by_task[task_id] = verdict

    entries: list[dict[str, Any]] = []
    for lane in lanes:
        task_id = lane["taskId"]
        if task_id not in verdict_by_task:
            raise WaveSchedulerError("every lane must have a task-bound PASS verdict")
        verdict = _validated_verdict(verdict_by_task[task_id], lane, wave)
        entries.append(
            {
                "taskId": task_id,
                "branch": lane["branch"],
                "validatorContextId": lane["validatorContext"]["contextId"],
                "validatorInvocationHash": verdict["validatorInvocationHash"],
                "verdictHash": verdict["verdictHash"],
                "verdictBaseHeadHash": verdict["baseHeadHash"],
                "verdictIntegrationHeadHash": verdict["integrationHeadHash"],
                "definitionHash": lane["definitionHash"],
                "scopeHash": lane["scopeHash"],
                "checksHash": lane["checksHash"],
                "acceptanceHash": lane["acceptanceHash"],
                "lanePlanHash": lane["planHash"],
                "waveHash": wave["waveHash"],
                "state": "queued",
                "retryRequired": False,
                "invalidationReason": None,
                "candidatePassHasMergeAuthority": False,
                "coordinatorMergeOnly": True,
                "scopeFiles": list(lane["scopeFiles"]),
                "focusedChecks": list(lane["focusedChecks"]),
                "acceptanceCriteria": list(lane["acceptanceCriteria"]),
                "semanticHash": lane["semanticHash"],
                "lanePlan": copy.deepcopy(dict(lane)),
                "candidateVerdict": copy.deepcopy(dict(verdict)),
                "candidateHashes": {
                    "productHash": verdict["productHash"],
                    "diffHash": verdict["diffHash"],
                    "semanticHash": verdict["semanticHash"],
                    "focusedCheckHash": verdict["focusedCheckHash"],
                    "acceptanceHash": verdict["acceptanceHash"],
                    "validatorInvocationHash": verdict[
                        "validatorInvocationHash"
                    ],
                    "validatorContextPlanHash": verdict[
                        "validatorContextPlanHash"
                    ],
                    "validatorDeliveryReceiptHash": verdict[
                        "validatorDeliveryReceiptHash"
                    ],
                    "validatorHashGateReceiptHash": verdict[
                        "validatorHashGateReceiptHash"
                    ],
                },
                "postMergeHashes": None,
                "focusedRevalidation": None,
            }
        )
    queue = {
        "schemaVersion": 1,
        "queueId": f"merge-queue:{wave['waveId']}",
        "planningOnly": True,
        "runnable": False,
        "mergeAuthority": "coordinator-only",
        "integrationBranch": wave["integrationBranch"],
        "baseHeadHash": wave["baseHeadHash"],
        "integrationHeadHash": wave["integrationHeadHash"],
        "waveHash": wave["waveHash"],
        "status": "ready",
        "stop": False,
        "stopReason": None,
        "entries": entries,
        "revalidationRequired": None,
    }
    return _rehash_queue(queue)


def record_merge(
    queue: Mapping[str, Any], receipt: Mapping[str, Any]
) -> dict[str, Any]:
    """Record a hypothetical coordinator merge and invalidate stale verdicts."""

    _validate_queue_hash(queue)
    if not isinstance(receipt, Mapping) or set(receipt) != _MERGE_RECEIPT_KEYS:
        raise WaveSchedulerError("merge receipt uses an invalid contract")
    result = copy.deepcopy(dict(queue))
    normalized = dict(receipt)
    task_id = _task_id(normalized["taskId"])
    branch = _branch(normalized["branch"])
    for key in (
        "preIntegrationHeadHash",
        "postIntegrationHeadHash",
        "mergeCommitHash",
        "productHash",
        "diffHash",
        "semanticHash",
        "affectedScopeHash",
    ):
        normalized[key] = _hash_value(normalized[key], key)
    if normalized["preIntegrationHeadHash"] != result["integrationHeadHash"]:
        raise WaveSchedulerError("merge receipt is bound to a stale integration head")
    if normalized["postIntegrationHeadHash"] == normalized["preIntegrationHeadHash"]:
        raise WaveSchedulerError("a merge must produce a new integration head")
    queued_entries = [entry for entry in result["entries"] if entry["state"] == "queued"]
    if not queued_entries or queued_entries[0]["taskId"] != task_id:
        raise WaveSchedulerError("Merge Queue must merge queued branches sequentially")
    current = queued_entries[0]
    if current["branch"] != branch:
        raise WaveSchedulerError("merge receipt branch does not match the queued Task")

    current["state"] = "focused-revalidation-required"
    current["postMergeHashes"] = {
        "mergeCommitHash": normalized["mergeCommitHash"],
        "productHash": normalized["productHash"],
        "diffHash": normalized["diffHash"],
        "semanticHash": normalized["semanticHash"],
        "affectedScopeHash": normalized["affectedScopeHash"],
    }
    for entry in result["entries"]:
        if entry is current or entry["state"] != "queued":
            continue
        entry["state"] = "invalidated"
        entry["retryRequired"] = True
        entry["invalidationReason"] = "integration-head-changed"
    result["integrationHeadHash"] = normalized["postIntegrationHeadHash"]
    result["status"] = "revalidation-required"
    result["stop"] = False
    result["stopReason"] = None
    result["revalidationRequired"] = {
        "taskId": task_id,
        "scopeFiles": list(current["scopeFiles"]),
        "focusedChecks": list(current["focusedChecks"]),
        "affectedScopeHash": normalized["affectedScopeHash"],
        "integrationHeadHash": normalized["postIntegrationHeadHash"],
    }
    return _rehash_queue(result)


def record_focused_revalidation(
    queue: Mapping[str, Any], receipt: Mapping[str, Any]
) -> dict[str, Any]:
    """Record focused integration checks; nonzero results stop and retry."""

    _validate_queue_hash(queue)
    if not isinstance(receipt, Mapping) or set(receipt) != _REVALIDATION_KEYS:
        raise WaveSchedulerError("focused revalidation receipt uses an invalid contract")
    result = copy.deepcopy(dict(queue))
    task_id = _task_id(receipt["taskId"])
    integration_head = _hash_value(
        receipt["integrationHeadHash"], "integrationHeadHash"
    )
    affected_scope_hash = _hash_value(
        receipt["affectedScopeHash"], "affectedScopeHash"
    )
    focused_check_hash = _hash_value(
        receipt["focusedCheckHash"], "focusedCheckHash"
    )
    exit_code = receipt["checkExitCode"]
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise WaveSchedulerError("checkExitCode must be an integer")
    if integration_head != result["integrationHeadHash"]:
        raise WaveSchedulerError("focused checks are bound to a stale integration head")
    entry = next(
        (
            item
            for item in result["entries"]
            if item["taskId"] == task_id
            and item["state"] == "focused-revalidation-required"
        ),
        None,
    )
    if entry is None:
        raise WaveSchedulerError("Task is not awaiting focused revalidation")
    if entry["postMergeHashes"]["affectedScopeHash"] != affected_scope_hash:
        raise WaveSchedulerError("focused checks are not bound to affected scopes")
    entry["focusedRevalidation"] = {
        "integrationHeadHash": integration_head,
        "affectedScopeHash": affected_scope_hash,
        "focusedCheckHash": focused_check_hash,
        "checkExitCode": exit_code,
    }
    result["revalidationRequired"] = None
    if exit_code != 0:
        entry["state"] = "retry"
        entry["retryRequired"] = True
        entry["invalidationReason"] = "integration-check-failed"
        result["status"] = "retry"
        result["stop"] = True
        result["stopReason"] = "integration-check-failed"
    else:
        entry["state"] = "integrated"
        if any(item["retryRequired"] for item in result["entries"]):
            result["status"] = "retry-required"
        else:
            result["status"] = "integrated"
        result["stop"] = False
        result["stopReason"] = None
    return _rehash_queue(result)


def invalidate_queue_on_head_change(
    queue: Mapping[str, Any], *, new_base_head_hash: str, new_integration_head_hash: str
) -> dict[str, Any]:
    """Invalidate non-integrated verdicts after an external base/head change."""

    _validate_queue_hash(queue)
    result = copy.deepcopy(dict(queue))
    new_base = _hash_value(new_base_head_hash, "newBaseHeadHash")
    new_head = _hash_value(new_integration_head_hash, "newIntegrationHeadHash")
    base_changed = new_base != result["baseHeadHash"]
    head_changed = new_head != result["integrationHeadHash"]
    if not base_changed and not head_changed:
        return result
    reason = "integration-base-changed" if base_changed else "integration-head-changed"
    for entry in result["entries"]:
        if entry["state"] == "integrated":
            continue
        entry["state"] = "invalidated"
        entry["retryRequired"] = True
        entry["invalidationReason"] = reason
    result["baseHeadHash"] = new_base
    result["integrationHeadHash"] = new_head
    result["status"] = "retry"
    result["stop"] = True
    result["stopReason"] = reason
    result["revalidationRequired"] = None
    return _rehash_queue(result)


def compute_integration_head_event_hash(event: Mapping[str, Any]) -> str:
    """Hash every integration-head event field except the self hash."""

    if not isinstance(event, Mapping):
        raise WaveSchedulerError("integration-head event must be an object")
    return _canonical_hash(
        {key: value for key, value in event.items() if key != "eventHash"}
    )


def build_integration_head_advanced_event(
    *,
    event_id: str,
    run_id: str,
    integration_branch: str,
    finalized_task_id: str,
    previous_base_head_hash: str,
    previous_integration_head_hash: str,
    current_base_head_hash: str,
    current_integration_head_hash: str,
    changed_paths: Sequence[str],
    semantic_conflict_keys: Sequence[str],
    affected_task_ids: Sequence[str],
    official_finalize_receipt_hash: str,
) -> dict[str, Any]:
    """Build the only authoritative event that may refresh candidate bindings.

    The event is emitted from an official finalize receipt. Git hooks may wake a
    Provider process, but they never have authority to construct or apply it.
    """

    payload: dict[str, Any] = {
        "schemaVersion": 1,
        "eventType": "integration_head_advanced",
        "eventId": _context_id(event_id, "eventId"),
        "runId": _context_id(run_id, "runId"),
        "source": "official-finalize",
        "integrationBranch": _branch(integration_branch),
        "finalizedTaskId": _task_id(finalized_task_id, "finalizedTaskId"),
        "previousBaseHeadHash": _hash_value(
            previous_base_head_hash, "previousBaseHeadHash"
        ),
        "previousIntegrationHeadHash": _hash_value(
            previous_integration_head_hash, "previousIntegrationHeadHash"
        ),
        "currentBaseHeadHash": _hash_value(
            current_base_head_hash, "currentBaseHeadHash"
        ),
        "currentIntegrationHeadHash": _hash_value(
            current_integration_head_hash, "currentIntegrationHeadHash"
        ),
        "changedPaths": sorted(
            _scope(item)
            for item in _string_list(list(changed_paths), "changedPaths", maximum=4096)
        ),
        "semanticConflictKeys": sorted(
            _semantic_key(item)
            for item in _string_list(
                list(semantic_conflict_keys),
                "semanticConflictKeys",
                maximum=4096,
            )
        ),
        "affectedTaskIds": sorted(
            _task_id(item, "affectedTaskId")
            for item in _string_list(
                list(affected_task_ids), "affectedTaskIds", maximum=10000
            )
        ),
        "officialFinalizeReceiptHash": _hash_value(
            official_finalize_receipt_hash, "officialFinalizeReceiptHash"
        ),
        "reviewFinalized": True,
        "gitHookAuthority": False,
    }
    if (
        payload["previousBaseHeadHash"] == payload["currentBaseHeadHash"]
        and payload["previousIntegrationHeadHash"]
        == payload["currentIntegrationHeadHash"]
    ):
        raise WaveSchedulerError("integration-head event must advance a bound head")
    payload["eventHash"] = compute_integration_head_event_hash(payload)
    return validate_integration_head_advanced_event(payload)


def validate_integration_head_advanced_event(
    event: Mapping[str, Any]
) -> dict[str, Any]:
    """Validate a hash-bound official-finalize head-advance event."""

    if not isinstance(event, Mapping) or set(event) != _INTEGRATION_HEAD_EVENT_KEYS:
        raise WaveSchedulerError("integration-head event uses an invalid contract")
    normalized = copy.deepcopy(dict(event))
    if (
        normalized.get("schemaVersion") != 1
        or normalized.get("eventType") != "integration_head_advanced"
        or normalized.get("source") != "official-finalize"
        or normalized.get("reviewFinalized") is not True
        or normalized.get("gitHookAuthority") is not False
    ):
        raise WaveSchedulerError(
            "only an official finalized review may advance integration HEAD"
        )
    normalized["eventId"] = _context_id(normalized.get("eventId"), "eventId")
    normalized["runId"] = _context_id(normalized.get("runId"), "runId")
    normalized["integrationBranch"] = _branch(normalized.get("integrationBranch"))
    normalized["finalizedTaskId"] = _task_id(
        normalized.get("finalizedTaskId"), "finalizedTaskId"
    )
    for field in (
        "previousBaseHeadHash",
        "previousIntegrationHeadHash",
        "currentBaseHeadHash",
        "currentIntegrationHeadHash",
        "officialFinalizeReceiptHash",
    ):
        normalized[field] = _hash_value(normalized.get(field), field)
    normalized_paths = sorted(
        _scope(item)
        for item in _string_list(
            normalized.get("changedPaths"), "changedPaths", maximum=4096
        )
    )
    normalized_keys = sorted(
        _semantic_key(item)
        for item in _string_list(
            normalized.get("semanticConflictKeys"),
            "semanticConflictKeys",
            maximum=4096,
        )
    )
    normalized_tasks = sorted(
        _task_id(item, "affectedTaskId")
        for item in _string_list(
            normalized.get("affectedTaskIds"), "affectedTaskIds", maximum=10000
        )
    )
    if (
        normalized_paths != normalized["changedPaths"]
        or normalized_keys != normalized["semanticConflictKeys"]
        or normalized_tasks != normalized["affectedTaskIds"]
    ):
        raise WaveSchedulerError("integration-head event lists must be canonical")
    if (
        normalized["previousBaseHeadHash"] == normalized["currentBaseHeadHash"]
        and normalized["previousIntegrationHeadHash"]
        == normalized["currentIntegrationHeadHash"]
    ):
        raise WaveSchedulerError("integration-head event must advance a bound head")
    if compute_integration_head_event_hash(normalized) != normalized.get("eventHash"):
        raise WaveSchedulerError("integration-head event hash does not bind its payload")
    return normalized


def compute_candidate_refresh_plan_hash(plan: Mapping[str, Any]) -> str:
    """Hash every candidate refresh plan field except the self hash."""

    if not isinstance(plan, Mapping):
        raise WaveSchedulerError("candidate refresh plan must be an object")
    return _canonical_hash(
        {key: value for key, value in plan.items() if key != "planHash"}
    )


def _matching_paths(changed_paths: Sequence[str], scopes: Sequence[str]) -> list[str]:
    return sorted(
        path for path in changed_paths if _scopes_overlap([path], scopes)
    )


def _candidate_refresh_wakeup(
    entry: Mapping[str, Any], event: Mapping[str, Any]
) -> dict[str, Any]:
    lane = entry["lanePlan"]
    matching_paths = _matching_paths(event["changedPaths"], lane["scopeFiles"])
    matching_keys = sorted(
        set(event["semanticConflictKeys"]).intersection(
            lane["semanticConflictKeys"]
        )
    )
    reasons: list[str] = []
    if matching_paths:
        reasons.append("scope-overlap")
    if matching_keys:
        reasons.append("semantic-conflict")
    if matching_paths or matching_keys:
        level = "red"
    elif entry["taskId"] in event["affectedTaskIds"]:
        level = "yellow"
        reasons.append("declared-downstream-impact")
    else:
        level = "green"
        reasons.append("no-declared-impact")
    return {
        "taskId": entry["taskId"],
        "branch": entry["branch"],
        "impactLevel": level,
        "impactReasons": reasons,
        "matchingPaths": matching_paths,
        "matchingSemanticConflictKeys": matching_keys,
        "refreshAction": _REFRESH_ACTIONS[level],
        "requiredChecks": list(_REFRESH_REQUIRED_CHECKS[level]),
        "preserveCandidateCode": True,
        "oldCandidateVerdictValid": False,
        "freshCandidateValidatorRequired": True,
        "providerWakeupRequired": True,
    }


def plan_candidate_refreshes(
    queue: Mapping[str, Any], event: Mapping[str, Any]
) -> dict[str, Any]:
    """Classify queued candidates after an official integration HEAD advance."""

    _validate_queue_hash(queue)
    normalized_event = validate_integration_head_advanced_event(event)
    if queue["integrationBranch"] != normalized_event["integrationBranch"]:
        raise WaveSchedulerError("integration-head event targets another branch")
    base_pair = (
        normalized_event["previousBaseHeadHash"],
        normalized_event["currentBaseHeadHash"],
    )
    head_pair = (
        normalized_event["previousIntegrationHeadHash"],
        normalized_event["currentIntegrationHeadHash"],
    )
    if queue["baseHeadHash"] not in base_pair or queue["integrationHeadHash"] not in head_pair:
        raise WaveSchedulerError("integration-head event is unrelated to this queue")
    wakeups = [
        _candidate_refresh_wakeup(entry, normalized_event)
        for entry in queue["entries"]
        if entry["taskId"] != normalized_event["finalizedTaskId"]
        and entry["state"] != "integrated"
    ]
    plan: dict[str, Any] = {
        "schemaVersion": 1,
        "planningOnly": True,
        "runnable": False,
        "queueId": queue["queueId"],
        "queueHash": queue["queueHash"],
        "eventId": normalized_event["eventId"],
        "eventHash": normalized_event["eventHash"],
        "integrationBranch": queue["integrationBranch"],
        "currentBaseHeadHash": normalized_event["currentBaseHeadHash"],
        "currentIntegrationHeadHash": normalized_event[
            "currentIntegrationHeadHash"
        ],
        "status": "refresh-required" if wakeups else "no-candidates",
        "wakeups": wakeups,
    }
    plan["planHash"] = compute_candidate_refresh_plan_hash(plan)
    return validate_candidate_refresh_plan(plan)


def validate_candidate_refresh_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a detached Provider wakeup plan."""

    if not isinstance(plan, Mapping) or set(plan) != _REFRESH_PLAN_KEYS:
        raise WaveSchedulerError("candidate refresh plan uses an invalid contract")
    normalized = copy.deepcopy(dict(plan))
    if (
        normalized.get("schemaVersion") != 1
        or normalized.get("planningOnly") is not True
        or normalized.get("runnable") is not False
        or normalized.get("status") not in {"refresh-required", "no-candidates"}
    ):
        raise WaveSchedulerError("candidate refresh plan violates planning boundaries")
    _context_id(normalized.get("queueId"), "queueId")
    _context_id(normalized.get("eventId"), "eventId")
    _branch(normalized.get("integrationBranch"))
    for field in (
        "queueHash",
        "eventHash",
        "currentBaseHeadHash",
        "currentIntegrationHeadHash",
        "planHash",
    ):
        _hash_value(normalized.get(field), field)
    wakeups = normalized.get("wakeups")
    if not isinstance(wakeups, list) or len(wakeups) > 3:
        raise WaveSchedulerError("candidate refresh wakeups must be bounded")
    task_ids: set[str] = set()
    for wakeup in wakeups:
        if not isinstance(wakeup, Mapping) or set(wakeup) != _REFRESH_WAKEUP_KEYS:
            raise WaveSchedulerError("candidate refresh wakeup uses an invalid contract")
        task_id = _task_id(wakeup.get("taskId"))
        if task_id in task_ids:
            raise WaveSchedulerError("candidate refresh task IDs must be unique")
        task_ids.add(task_id)
        level = wakeup.get("impactLevel")
        if (
            level not in _REFRESH_ACTIONS
            or wakeup.get("refreshAction") != _REFRESH_ACTIONS[level]
            or wakeup.get("requiredChecks") != _REFRESH_REQUIRED_CHECKS[level]
            or wakeup.get("preserveCandidateCode") is not True
            or wakeup.get("oldCandidateVerdictValid") is not False
            or wakeup.get("freshCandidateValidatorRequired") is not True
            or wakeup.get("providerWakeupRequired") is not True
        ):
            raise WaveSchedulerError("candidate refresh wakeup policy has drifted")
        _branch(wakeup.get("branch"))
        _string_list(wakeup.get("impactReasons"), "impactReasons", minimum=1)
        for path in _string_list(wakeup.get("matchingPaths"), "matchingPaths"):
            _scope(path)
        for key in _string_list(
            wakeup.get("matchingSemanticConflictKeys"),
            "matchingSemanticConflictKeys",
        ):
            _semantic_key(key)
    if (normalized["status"] == "no-candidates") != (not wakeups):
        raise WaveSchedulerError("candidate refresh status does not match wakeups")
    if compute_candidate_refresh_plan_hash(normalized) != normalized["planHash"]:
        raise WaveSchedulerError("candidate refresh plan hash does not bind its payload")
    return normalized


def apply_integration_head_advanced_event(
    queue: Mapping[str, Any], event: Mapping[str, Any]
) -> dict[str, Any]:
    """Apply an authoritative head event and return queue plus wakeup plan.

    This pure function does not persist state or launch agents. It invalidates
    only old review evidence; candidate code and its frozen evidence remain in
    the queue so the Provider can refresh rather than restart development.
    """

    _validate_queue_hash(queue)
    normalized_event = validate_integration_head_advanced_event(event)
    if queue["integrationBranch"] != normalized_event["integrationBranch"]:
        raise WaveSchedulerError("integration-head event targets another branch")
    if queue["baseHeadHash"] not in {
        normalized_event["previousBaseHeadHash"],
        normalized_event["currentBaseHeadHash"],
    } or queue["integrationHeadHash"] not in {
        normalized_event["previousIntegrationHeadHash"],
        normalized_event["currentIntegrationHeadHash"],
    }:
        raise WaveSchedulerError("integration-head event is unrelated to this queue")

    result = copy.deepcopy(dict(queue))
    for entry in result["entries"]:
        if entry["taskId"] == normalized_event["finalizedTaskId"]:
            entry["state"] = "integrated"
            entry["retryRequired"] = False
            entry["invalidationReason"] = None
            continue
        if entry["state"] == "integrated":
            continue
        entry["state"] = "invalidated"
        entry["retryRequired"] = True
        entry["invalidationReason"] = "integration-head-changed"
        entry["postMergeHashes"] = None
        entry["focusedRevalidation"] = None
    result["baseHeadHash"] = normalized_event["currentBaseHeadHash"]
    result["integrationHeadHash"] = normalized_event["currentIntegrationHeadHash"]
    result["revalidationRequired"] = None
    invalidated = any(entry["state"] == "invalidated" for entry in result["entries"])
    result["status"] = "refresh-required" if invalidated else "integrated"
    result["stop"] = False
    result["stopReason"] = None
    result = _rehash_queue(result)
    return {
        "queue": result,
        "refreshPlan": plan_candidate_refreshes(result, normalized_event),
    }


def record_refreshed_candidate(
    queue: Mapping[str, Any],
    refresh_plan: Mapping[str, Any],
    verdict: Mapping[str, Any],
) -> dict[str, Any]:
    """Return one refreshed, freshly validated candidate to the queue."""

    _validate_queue_hash(queue)
    plan = validate_candidate_refresh_plan(refresh_plan)
    if (
        plan["queueId"] != queue["queueId"]
        or plan["queueHash"] != queue["queueHash"]
        or plan["integrationBranch"] != queue["integrationBranch"]
        or plan["currentBaseHeadHash"] != queue["baseHeadHash"]
        or plan["currentIntegrationHeadHash"] != queue["integrationHeadHash"]
    ):
        raise WaveSchedulerError("candidate refresh plan is stale for this queue")
    if not isinstance(verdict, Mapping):
        raise WaveSchedulerError("refreshed candidate verdict must be an object")
    task_id = _task_id(verdict.get("taskId"))
    wakeup = next((item for item in plan["wakeups"] if item["taskId"] == task_id), None)
    if wakeup is None:
        raise WaveSchedulerError("candidate was not authorized by the refresh plan")
    result = copy.deepcopy(dict(queue))
    entry = next((item for item in result["entries"] if item["taskId"] == task_id), None)
    if entry is None or entry["state"] != "invalidated":
        raise WaveSchedulerError("candidate is not awaiting a HEAD refresh")
    pseudo_wave = {
        "baseHeadHash": result["baseHeadHash"],
        "integrationHeadHash": result["integrationHeadHash"],
        "waveHash": result["waveHash"],
    }
    normalized = _validated_verdict(verdict, entry["lanePlan"], pseudo_wave)
    entry["validatorInvocationHash"] = normalized["validatorInvocationHash"]
    entry["verdictHash"] = normalized["verdictHash"]
    entry["verdictBaseHeadHash"] = normalized["baseHeadHash"]
    entry["verdictIntegrationHeadHash"] = normalized["integrationHeadHash"]
    entry["candidateVerdict"] = copy.deepcopy(normalized)
    entry["candidateHashes"] = {
        "productHash": normalized["productHash"],
        "diffHash": normalized["diffHash"],
        "semanticHash": normalized["semanticHash"],
        "focusedCheckHash": normalized["focusedCheckHash"],
        "acceptanceHash": normalized["acceptanceHash"],
        "validatorInvocationHash": normalized["validatorInvocationHash"],
        "validatorContextPlanHash": normalized["validatorContextPlanHash"],
        "validatorDeliveryReceiptHash": normalized[
            "validatorDeliveryReceiptHash"
        ],
        "validatorHashGateReceiptHash": normalized[
            "validatorHashGateReceiptHash"
        ],
    }
    entry["state"] = "queued"
    entry["retryRequired"] = False
    entry["invalidationReason"] = None
    if any(item["state"] == "invalidated" for item in result["entries"]):
        result["status"] = "refresh-required"
    else:
        result["status"] = "ready"
    result["stop"] = False
    result["stopReason"] = None
    return _rehash_queue(result)
