#!/usr/bin/env python3
"""Pure, fail-closed contracts for one bounded Studio runner task.

This module deliberately does not persist run state or invoke a provider.  The
configured Provider owns RunStore, EventLog, ReviewQueue, process isolation and
execution.  These helpers validate the immutable hand-off surfaces around it.
"""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
from typing import Any, Mapping, Sequence


class MissionError(ValueError):
    """The frozen mission or task graph is unsafe or internally inconsistent."""


class EvidenceError(ValueError):
    """Evidence cannot support the requested review verdict."""


_TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_READY_RANK = {"retry": 0, "pending": 1, "deferred": 2}
_KNOWN_STATUSES = {
    "pending",
    "retry",
    "deferred",
    "building",
    "validating",
    "passed",
    "blocked",
    "paused",
    "external_only",
    "migration_authored",
    "validated",
    "awaiting_approval",
    "schema_applied",
    "schema_verified",
}
_DATABASE_CAPABILITIES = (
    "tables",
    "fields",
    "indexes",
    "constraints",
    "rls",
    "rpc",
    "triggers",
    "views",
    "storagePolicies",
)
_DATABASE_CAPABILITY_SET = set(_DATABASE_CAPABILITIES)
_DATABASE_POLICIES = {"denied", "approval-required"}
_EXECUTION_ROLES = {"code-executor", "database-schema-executor"}
_DEPENDENCY_COMPLETE = {"passed", "schema_verified"}
_REVIEW_STATUSES = {"PASS", "RETRY", "DEFERRED", "BLOCKED"}
_AC_STATUSES = {"pass", "fail", "skipped"}
_REVIEW_SEVERITIES = {"critical", "high", "medium", "low"}
_STOP_ON_REQUIRED = {"retry", "deferred", "blocked", "paused"}
_CONTRACT_CACHE_KEYS = ["artifactMapHash", "contractHash"]
_EVIDENCE_REUSE_FLAGS = {
    "requireSameDefinitionHash",
    "requireSameAcceptanceHash",
    "requireAncestorCommit",
    "requireUnchangedScopeHash",
    "requireReplayableChecks",
}
_CONTRACT_ARTIFACT_IDS = {"prd", "architecture", "permissions", "data", "tests"}
_CHECK_LEVELS = {"story": 0, "batch": 1, "phase": 2}
_ENVIRONMENT_REQUIREMENTS = {"disposable-database"}
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_SEMANTIC_CONFLICT_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_PAGE_ID_RE = re.compile(r"^PAGE-[A-Z0-9][A-Z0-9._-]{0,127}$")
_CAP_ID_RE = re.compile(r"^CAP-[A-Z0-9][A-Z0-9._-]{0,127}$")
_FLOW_ID_RE = re.compile(r"^FLOW-[A-Z0-9][A-Z0-9._-]{0,127}$")
_INV_ID_RE = re.compile(r"^INV-[A-Z0-9][A-Z0-9._-]{0,127}$")
_ARCHITECTURE_CONTRACT_APPLICABLE_KEYS = {
    "applicability",
    "reason",
    "sourceRefs",
    "technicalSearchAliases",
    "pageOwnership",
    "entrypoints",
    "businessFlowIds",
    "capabilitySets",
    "invariantChecks",
}
_ARCHITECTURE_CONTRACT_NOT_APPLICABLE_KEYS = {"applicability", "reason"}
_DATABASE_MANIFEST_PREFIXES = (
    ("db", "manifests"),
    ("database", "manifests"),
    (".studio", "database-manifests"),
)
_MAIN_SEAT_ACTIONS = {
    "request_clarification",
    "select_task",
    "propose_wave",
    "retry_current",
    "defer_affected",
    "pause_run",
    "stop_run",
    "escalate_approval",
    "request_planning_revision",
    "request_research",
    "finalize_phase",
}
_MAIN_SEAT_FORBIDDEN_CAPABILITIES = {
    "approve_database",
    "edit_product",
    "expand_mission",
    "install_global",
    "merge_git",
    "read_credentials",
    "validate_own_work",
    "weaken_checks",
}
_SAFE_RUNTIME_VERSION = "studio-safe-runtime-v1"
_MAIN_SEAT_PROMPT_PATH = (
    Path(__file__).resolve().parents[1] / "references" / "main-seat-protocol.md"
)


def _mapping(value: Any, label: str, error_type: type[ValueError]) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise error_type(f"{label} must be an object")
    return value


def _nonempty_string(
    value: Any,
    label: str,
    error_type: type[ValueError],
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise error_type(f"{label} must be a non-empty string")
    if "\x00" in value:
        raise error_type(f"{label} contains a NUL byte")
    return value


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise MissionError(f"{label} must be a positive integer")
    return value


def _safe_relative_path(
    value: Any,
    label: str,
    error_type: type[ValueError],
) -> str:
    path = _nonempty_string(value, label, error_type)
    if path.startswith("/") or "\\" in path or any(char in path for char in "*?[]{}"):
        raise error_type(f"{label} must be a repository-relative POSIX path")
    parts = path.split("/")
    if parts[-1] == "":
        parts = parts[:-1]
    if (
        not parts
        or parts[0] in {".git", "~"}
        or parts[0].startswith("~")
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise error_type(f"{label} contains an unsafe path segment")
    normalized = PurePosixPath(*parts)
    if normalized.is_absolute():
        raise error_type(f"{label} must be relative")
    return path


def _string_list(
    value: Any,
    label: str,
    error_type: type[ValueError],
    *,
    allow_empty: bool = False,
    paths: bool = False,
) -> list[str]:
    if not isinstance(value, list) or (not allow_empty and not value):
        qualifier = "an array" if allow_empty else "a non-empty array"
        raise error_type(f"{label} must be {qualifier}")
    result: list[str] = []
    for index, item in enumerate(value):
        if paths:
            result.append(_safe_relative_path(item, f"{label}[{index}]", error_type))
        else:
            result.append(_nonempty_string(item, f"{label}[{index}]", error_type))
    if len(result) != len(set(result)):
        raise error_type(f"{label} must not contain duplicates")
    return result


def _canonical_bytes(value: Any, error_type: type[ValueError]) -> bytes:
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise error_type("value must be finite JSON data") from exc
    return encoded.encode("utf-8")


def _digest(value: Any, error_type: type[ValueError]) -> str:
    return hashlib.sha256(_canonical_bytes(value, error_type)).hexdigest()


def compute_definition_hash(task: Mapping[str, Any]) -> str:
    """Hash every declared task-definition field except the hash itself."""

    task_object = _mapping(task, "task", MissionError)
    definition = deepcopy(dict(task_object))
    definition.pop("definitionHash", None)
    if not definition:
        raise MissionError("task definition must not be empty")
    return _digest(definition, MissionError)


def compute_acceptance_hash(task: Mapping[str, Any]) -> str:
    """Hash only the ordered acceptance contract for inheritance checks."""

    task_object = _mapping(task, "task", EvidenceError)
    criteria = _string_list(
        task_object.get("acceptanceCriteria"),
        "task.acceptanceCriteria",
        EvidenceError,
    )
    return _digest(criteria, EvidenceError)


def _sha256(value: Any, label: str, error_type: type[ValueError]) -> str:
    digest = _nonempty_string(value, label, error_type)
    if not _SHA256_RE.fullmatch(digest):
        raise error_type(f"{label} must be a lowercase SHA-256 digest")
    return digest


def _nonnegative_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise MissionError(f"{label} must be a non-negative integer")
    return value


def _exact_fields(
    value: Any,
    label: str,
    fields: set[str],
    error_type: type[ValueError],
) -> Mapping[str, Any]:
    result = _mapping(value, label, error_type)
    if set(result) != fields:
        raise error_type(f"{label} must contain exactly {sorted(fields)}")
    return result


def _validate_execution_policy(value: Any) -> dict[str, Any]:
    policy_fields = {
        "maxStoriesPerBatch",
        "stopOn",
        "checks",
        "contractCache",
        "parallelism",
        "evidenceReuse",
        "environmentPolicy",
    }
    policy = _exact_fields(value, "mission.executionPolicy", policy_fields, MissionError)
    batch_size = policy["maxStoriesPerBatch"]
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 5:
        raise MissionError("mission.executionPolicy.maxStoriesPerBatch must be between 1 and 5")

    stop_on = _string_list(policy["stopOn"], "mission.executionPolicy.stopOn", MissionError)
    if not _STOP_ON_REQUIRED <= set(stop_on) or not set(stop_on) <= _KNOWN_STATUSES:
        raise MissionError(
            "mission.executionPolicy.stopOn must include retry, deferred, blocked, and paused"
        )

    checks = _exact_fields(
        policy["checks"],
        "mission.executionPolicy.checks",
        {"story", "batch", "phase"},
        MissionError,
    )
    if checks["story"] != "focused":
        raise MissionError("mission.executionPolicy.checks.story must be focused")
    _string_list(checks["batch"], "mission.executionPolicy.checks.batch", MissionError)
    _string_list(checks["phase"], "mission.executionPolicy.checks.phase", MissionError)

    cache = _exact_fields(
        policy["contractCache"],
        "mission.executionPolicy.contractCache",
        {"keyBy"},
        MissionError,
    )
    if cache["keyBy"] != _CONTRACT_CACHE_KEYS:
        raise MissionError(
            "mission.executionPolicy.contractCache.keyBy must be artifactMapHash then contractHash"
        )

    parallelism = _exact_fields(
        policy["parallelism"],
        "mission.executionPolicy.parallelism",
        {"maxImplementationLanes", "maxReadOnlyLanes", "overlappingWrites"},
        MissionError,
    )
    implementation_lanes = parallelism["maxImplementationLanes"]
    if (
        isinstance(implementation_lanes, bool)
        or not isinstance(implementation_lanes, int)
        or not 1 <= implementation_lanes <= 3
    ):
        raise MissionError(
            "mission.executionPolicy.parallelism.maxImplementationLanes must be between 1 and 3"
        )
    read_lanes = parallelism["maxReadOnlyLanes"]
    if isinstance(read_lanes, bool) or not isinstance(read_lanes, int) or not 1 <= read_lanes <= 8:
        raise MissionError(
            "mission.executionPolicy.parallelism.maxReadOnlyLanes must be between 1 and 8"
        )
    if parallelism["overlappingWrites"] != "deny":
        raise MissionError("mission.executionPolicy.parallelism.overlappingWrites must be deny")

    evidence = _exact_fields(
        policy["evidenceReuse"],
        "mission.executionPolicy.evidenceReuse",
        _EVIDENCE_REUSE_FLAGS,
        MissionError,
    )
    if any(evidence[field] is not True for field in _EVIDENCE_REUSE_FLAGS):
        raise MissionError("every mission.executionPolicy.evidenceReuse gate must be true")

    environment = _exact_fields(
        policy["environmentPolicy"],
        "mission.executionPolicy.environmentPolicy",
        {"missingDisposableDatabase"},
        MissionError,
    )
    if environment["missingDisposableDatabase"] != "deferAffectedTasks":
        raise MissionError(
            "missing disposable database must defer only affected tasks"
        )
    return deepcopy(dict(policy))


def _validate_autonomy_policy(value: Any) -> dict[str, Any]:
    policy = _exact_fields(
        value,
        "mission.autonomyPolicy",
        {
            "schemaVersion",
            "mainSeatPromptHash",
            "providerRuntimeVersion",
            "decisionAuthority",
            "heartbeatPolicy",
            "maxConsecutiveRetries",
            "notificationPolicy",
            "skillRouting",
        },
        MissionError,
    )
    if policy["schemaVersion"] != 1 or isinstance(policy["schemaVersion"], bool):
        raise MissionError("mission.autonomyPolicy.schemaVersion must be 1")
    supplied_prompt_hash = _sha256(
        policy["mainSeatPromptHash"],
        "mission.autonomyPolicy.mainSeatPromptHash",
        MissionError,
    )
    try:
        current_prompt_hash = hashlib.sha256(_MAIN_SEAT_PROMPT_PATH.read_bytes()).hexdigest()
    except OSError as exc:
        raise MissionError("Main Seat prompt is unavailable") from exc
    if supplied_prompt_hash != current_prompt_hash:
        raise MissionError("mission.autonomyPolicy main-seat prompt hash has drifted")
    if policy["providerRuntimeVersion"] != _SAFE_RUNTIME_VERSION:
        raise MissionError("mission.autonomyPolicy Provider version is unsupported")

    authority = _exact_fields(
        policy["decisionAuthority"],
        "mission.autonomyPolicy.decisionAuthority",
        {
            "autoActions",
            "notifyActions",
            "approvalRequiredActions",
            "forbiddenCapabilities",
        },
        MissionError,
    )
    partitions: list[set[str]] = []
    for field in ("autoActions", "notifyActions", "approvalRequiredActions"):
        actions = set(
            _string_list(
                authority[field],
                f"mission.autonomyPolicy.decisionAuthority.{field}",
                MissionError,
            )
        )
        if not actions <= _MAIN_SEAT_ACTIONS:
            raise MissionError(
                f"mission.autonomyPolicy.decisionAuthority.{field} contains an unknown action"
            )
        partitions.append(actions)
    if any(
        partitions[index] & partitions[other]
        for index in range(3)
        for other in range(index + 1, 3)
    ):
        raise MissionError("Main Seat decision authority classes must be disjoint")
    if set().union(*partitions) != _MAIN_SEAT_ACTIONS:
        raise MissionError("Main Seat decision authority must classify every action")
    forbidden = set(
        _string_list(
            authority["forbiddenCapabilities"],
            "mission.autonomyPolicy.decisionAuthority.forbiddenCapabilities",
            MissionError,
        )
    )
    if forbidden != _MAIN_SEAT_FORBIDDEN_CAPABILITIES:
        raise MissionError("Main Seat forbidden capabilities are incomplete")

    heartbeat = _exact_fields(
        policy["heartbeatPolicy"],
        "mission.autonomyPolicy.heartbeatPolicy",
        {"intervalSeconds", "leaseSeconds", "idleTickSeconds", "maxIdleTicks"},
        MissionError,
    )
    for field, minimum, maximum in (
        ("intervalSeconds", 1, 3600),
        ("leaseSeconds", 2, 86400),
        ("idleTickSeconds", 1, 86400),
        ("maxIdleTicks", 1, 100),
    ):
        item = heartbeat[field]
        if (
            isinstance(item, bool)
            or not isinstance(item, int)
            or not minimum <= item <= maximum
        ):
            raise MissionError(
                f"mission.autonomyPolicy.heartbeatPolicy.{field} is out of bounds"
            )
    if heartbeat["leaseSeconds"] < heartbeat["intervalSeconds"] * 2:
        raise MissionError("Main Seat lease must cover at least two heartbeat intervals")
    if heartbeat["idleTickSeconds"] < heartbeat["intervalSeconds"]:
        raise MissionError("Main Seat idle tick cannot be faster than heartbeat")

    retries = policy["maxConsecutiveRetries"]
    if isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= 10:
        raise MissionError("mission.autonomyPolicy.maxConsecutiveRetries is out of bounds")
    if policy["notificationPolicy"] not in {"on-change", "on-risk", "always"}:
        raise MissionError("mission.autonomyPolicy.notificationPolicy is invalid")
    routing = _exact_fields(
        policy["skillRouting"],
        "mission.autonomyPolicy.skillRouting",
        {"governance", "creator", "refinement", "installer", "installation"},
        MissionError,
    )
    if dict(routing) != {
        "governance": "skill-governance-router",
        "creator": "skill-creator",
        "refinement": "luban",
        "installer": "skill-installer",
        "installation": "explicit-only",
    }:
        raise MissionError("mission.autonomyPolicy Skill routing has drifted")
    return deepcopy(dict(policy))


def _database_scopes(value: Any, label: str, *, allow_empty: bool) -> list[str]:
    scopes = _string_list(value, label, MissionError, allow_empty=allow_empty)
    for scope in scopes:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]{0,127}", scope):
            raise MissionError(f"{label} contains an unsafe database scope")
    return scopes


def _validate_database_execution_contract(
    payload: Mapping[str, Any],
    *,
    mission: bool,
) -> None:
    prefix = "mission" if mission else "task"
    role = payload.get("executionRole")
    if role not in _EXECUTION_ROLES:
        raise MissionError(f"{prefix}.executionRole is invalid")
    mode = payload.get("databaseMode")
    requires_approval = payload.get("requiresApproval")
    if not isinstance(requires_approval, bool):
        raise MissionError(f"{prefix}.requiresApproval must be boolean")

    if mission:
        capabilities = _mapping(
            payload.get("databaseCapabilities"),
            f"{prefix}.databaseCapabilities",
            MissionError,
        )
        if set(capabilities) != _DATABASE_CAPABILITY_SET:
            raise MissionError(
                f"{prefix}.databaseCapabilities must contain the exact nine-capability matrix"
            )
        invalid_values = sorted(
            value for value in capabilities.values() if value not in _DATABASE_POLICIES
        )
        if invalid_values:
            raise MissionError(
                f"{prefix}.databaseCapabilities values must be denied or approval-required"
            )
    else:
        capabilities = _string_list(
            payload.get("databaseCapabilities"),
            f"{prefix}.databaseCapabilities",
            MissionError,
            allow_empty=True,
        )
        if not set(capabilities) <= _DATABASE_CAPABILITY_SET:
            raise MissionError(f"{prefix}.databaseCapabilities contains an unknown capability")

    scopes = _database_scopes(
        payload.get("databaseScopes"),
        f"{prefix}.databaseScopes",
        allow_empty=True,
    )
    if role == "code-executor":
        if mode != "none":
            raise MissionError(f"{prefix} code-executor requires databaseMode=none")
        if capabilities and not mission:
            raise MissionError(f"{prefix} code-executor cannot request database capabilities")
        if mission and any(value != "denied" for value in capabilities.values()):
            raise MissionError(f"{prefix} code-executor requires all database capabilities denied")
        if scopes:
            raise MissionError(f"{prefix} code-executor cannot declare database scopes")
        if requires_approval:
            raise MissionError(f"{prefix} code-executor must not request database approval")
        return

    if mode != "migration-provider":
        raise MissionError(
            f"{prefix} database-schema-executor requires databaseMode=migration-provider"
        )
    if mission:
        if not any(value == "approval-required" for value in capabilities.values()):
            raise MissionError(
                f"{prefix} database-schema-executor requires at least one approval-required capability"
            )
    elif not capabilities:
        raise MissionError(
            f"{prefix} database-schema-executor requires non-empty databaseCapabilities"
        )
    if not scopes:
        raise MissionError(f"{prefix} database-schema-executor requires databaseScopes")
    if not requires_approval:
        raise MissionError(f"{prefix} database-schema-executor requires explicit approval")


def _validate_scope_files_for_role(
    role: Any,
    scope_files: Sequence[str],
    error_type: type[ValueError],
) -> None:
    if role != "database-schema-executor":
        return
    for scope_file in scope_files:
        parts = PurePosixPath(scope_file).parts
        if (
            not scope_file.endswith(".json")
            or not any(parts[: len(prefix)] == prefix for prefix in _DATABASE_MANIFEST_PREFIXES)
        ):
            raise error_type(
                "database-schema-executor scopeFiles must contain only structured manifest JSON paths"
            )


def _stable_architecture_id(
    value: Any,
    label: str,
    pattern: re.Pattern[str],
) -> str:
    stable_id = _nonempty_string(value, label, MissionError)
    if not pattern.fullmatch(stable_id):
        raise MissionError(f"{label} must be a stable PAGE/CAP/FLOW/INV architecture ID")
    return stable_id


def _validate_architecture_source_refs(value: Any, label: str) -> list[str]:
    refs = _string_list(value, label, MissionError)
    for index, ref in enumerate(refs):
        source_ref = _nonempty_string(ref, f"{label}[{index}]", MissionError)
        if "#" not in source_ref:
            raise MissionError(f"{label}[{index}] must use source#PAGE/CAP/FLOW/INV")
    return refs


def _validate_page_ownership(value: Any, label: str) -> tuple[set[str], set[str]]:
    ownership = _exact_fields(
        value,
        label,
        {"ownerPageId", "ownedPageIds", "independentEntrypoints"},
        MissionError,
    )
    owner = _stable_architecture_id(
        ownership["ownerPageId"], f"{label}.ownerPageId", _PAGE_ID_RE
    )
    owned = {
        _stable_architecture_id(item, f"{label}.ownedPageIds[{index}]", _PAGE_ID_RE)
        for index, item in enumerate(
            _string_list(ownership["ownedPageIds"], f"{label}.ownedPageIds", MissionError)
        )
    }
    independent = {
        _stable_architecture_id(
            item, f"{label}.independentEntrypoints[{index}]", _PAGE_ID_RE
        )
        for index, item in enumerate(
            _string_list(
                ownership["independentEntrypoints"],
                f"{label}.independentEntrypoints",
                MissionError,
            )
        )
    }
    if owner not in owned:
        raise MissionError(f"{label} page owner conflict: ownerPageId must be owned")
    if not independent <= owned:
        raise MissionError(
            f"{label} page owner conflict: independent entrypoints must be owned pages"
        )
    if len(independent) < 2:
        raise MissionError(
            f"{label} must preserve two independent entrypoints; page merge/alias-only acceptance is rejected"
        )
    return owned, independent


def _validate_architecture_entrypoints(
    value: Any,
    label: str,
    owned_pages: set[str],
    independent_pages: set[str],
) -> None:
    if not isinstance(value, list) or not value:
        raise MissionError(f"{label} must be a non-empty array")
    seen: set[str] = set()
    for index, entry in enumerate(value):
        item_label = f"{label}[{index}]"
        item = _exact_fields(
            entry, item_label, {"pageId", "route", "sourceRefs"}, MissionError
        )
        page_id = _stable_architecture_id(
            item["pageId"], f"{item_label}.pageId", _PAGE_ID_RE
        )
        if page_id in seen:
            raise MissionError(f"{label} must not contain duplicate PAGE IDs")
        seen.add(page_id)
        _nonempty_string(item["route"], f"{item_label}.route", MissionError)
        _validate_architecture_source_refs(
            item["sourceRefs"], f"{item_label}.sourceRefs"
        )
    if not owned_pages <= seen:
        raise MissionError(f"{label} must include every page ownership PAGE ID")
    if not independent_pages <= seen:
        raise MissionError(
            f"{label} must preserve separate independent entrypoints before implementation"
        )


def _validate_architecture_capability_sets(value: Any, label: str) -> None:
    capabilities = _exact_fields(
        value,
        label,
        {
            "requiredCapabilities",
            "allowedAuxiliaryCapabilities",
            "forbiddenCapabilities",
        },
        MissionError,
    )
    required = {
        _stable_architecture_id(
            item, f"{label}.requiredCapabilities[{index}]", _CAP_ID_RE
        )
        for index, item in enumerate(
            _string_list(
                capabilities["requiredCapabilities"],
                f"{label}.requiredCapabilities",
                MissionError,
            )
        )
    }
    auxiliary = {
        _stable_architecture_id(
            item, f"{label}.allowedAuxiliaryCapabilities[{index}]", _CAP_ID_RE
        )
        for index, item in enumerate(
            _string_list(
                capabilities["allowedAuxiliaryCapabilities"],
                f"{label}.allowedAuxiliaryCapabilities",
                MissionError,
                allow_empty=True,
            )
        )
    }
    forbidden = {
        _stable_architecture_id(
            item, f"{label}.forbiddenCapabilities[{index}]", _CAP_ID_RE
        )
        for index, item in enumerate(
            _string_list(
                capabilities["forbiddenCapabilities"],
                f"{label}.forbiddenCapabilities",
                MissionError,
                allow_empty=True,
            )
        )
    }
    if required & forbidden:
        raise MissionError(
            f"{label} forbidden capability conflicts with a required primary capability"
        )
    if auxiliary & forbidden:
        raise MissionError(
            f"{label} auxiliary capability cannot become a primary merge excuse"
        )


def _validate_architecture_invariant_checks(value: Any, label: str) -> None:
    if not isinstance(value, list) or not value:
        raise MissionError(f"{label} must be a non-empty array")
    seen: set[str] = set()
    for index, check in enumerate(value):
        item_label = f"{label}[{index}]"
        item = _exact_fields(
            check,
            item_label,
            {"id", "sourceRefs", "positiveChecks", "negativeChecks"},
            MissionError,
        )
        invariant_id = _stable_architecture_id(item["id"], f"{item_label}.id", _INV_ID_RE)
        if invariant_id in seen:
            raise MissionError(f"{label} must not contain duplicate INV IDs")
        seen.add(invariant_id)
        _validate_architecture_source_refs(
            item["sourceRefs"], f"{item_label}.sourceRefs"
        )
        _string_list(item["positiveChecks"], f"{item_label}.positiveChecks", MissionError)
        _string_list(item["negativeChecks"], f"{item_label}.negativeChecks", MissionError)


def _validate_architecture_contract(value: Any, label: str) -> None:
    contract = _mapping(value, label, MissionError)
    applicability = contract.get("applicability")
    if applicability == "not-applicable":
        ownership_keys = set(contract) - _ARCHITECTURE_CONTRACT_NOT_APPLICABLE_KEYS
        if ownership_keys:
            raise MissionError(
                f"{label} not-applicable must not contain ownership data: {sorted(ownership_keys)}"
            )
        _exact_fields(
            contract,
            label,
            _ARCHITECTURE_CONTRACT_NOT_APPLICABLE_KEYS,
            MissionError,
        )
        _nonempty_string(contract["reason"], f"{label}.reason", MissionError)
        return
    if applicability != "applicable":
        raise MissionError(f"{label}.applicability is invalid")
    _exact_fields(
        contract,
        label,
        _ARCHITECTURE_CONTRACT_APPLICABLE_KEYS,
        MissionError,
    )
    if contract["reason"] is not None:
        raise MissionError(f"{label}.reason must be null when applicable")
    _validate_architecture_source_refs(contract["sourceRefs"], f"{label}.sourceRefs")
    _string_list(
        contract["technicalSearchAliases"],
        f"{label}.technicalSearchAliases",
        MissionError,
    )
    owned_pages, independent_pages = _validate_page_ownership(
        contract["pageOwnership"], f"{label}.pageOwnership"
    )
    _validate_architecture_entrypoints(
        contract["entrypoints"],
        f"{label}.entrypoints",
        owned_pages,
        independent_pages,
    )
    for index, item in enumerate(
        _string_list(contract["businessFlowIds"], f"{label}.businessFlowIds", MissionError)
    ):
        _stable_architecture_id(item, f"{label}.businessFlowIds[{index}]", _FLOW_ID_RE)
    _validate_architecture_capability_sets(
        contract["capabilitySets"], f"{label}.capabilitySets"
    )
    _validate_architecture_invariant_checks(
        contract["invariantChecks"], f"{label}.invariantChecks"
    )


def _validate_task(task: Mapping[str, Any], *, require_hash: bool = True) -> dict[str, Any]:
    task_object = _mapping(task, "task", MissionError)
    required = {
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
    }
    missing = sorted(required - set(task_object))
    if missing:
        raise MissionError(f"task is missing required fields: {missing}")
    allowed = required | {
        "definitionHash",
        "priority",
        "environmentRequirements",
        "minimumCheckLevel",
        "semanticConflictKeys",
        "architectureContract",
    }
    unknown = sorted(set(task_object) - allowed)
    if unknown:
        raise MissionError(f"task contains unsupported fields: {unknown}")

    task_id = _nonempty_string(task_object["id"], "task.id", MissionError)
    if not _TASK_ID_RE.fullmatch(task_id):
        raise MissionError("task.id contains unsupported characters")
    dependencies = _string_list(
        task_object["dependsOn"],
        "task.dependsOn",
        MissionError,
        allow_empty=True,
    )
    if task_id in dependencies:
        raise MissionError("task cannot depend on itself")
    for dependency in dependencies:
        if not _TASK_ID_RE.fullmatch(dependency):
            raise MissionError("task.dependsOn contains an invalid task id")
    scope_files = _string_list(
        task_object["scopeFiles"], "task.scopeFiles", MissionError, paths=True
    )
    _string_list(task_object["acceptanceCriteria"], "task.acceptanceCriteria", MissionError)
    _string_list(task_object["checks"], "task.checks", MissionError)
    if not isinstance(task_object["externalOnly"], bool):
        raise MissionError("task.externalOnly must be boolean")
    _validate_database_execution_contract(task_object, mission=False)
    _validate_scope_files_for_role(task_object["executionRole"], scope_files, MissionError)
    if "priority" in task_object:
        _positive_int(task_object["priority"], "task.priority")
    if "environmentRequirements" in task_object:
        requirements = _string_list(
            task_object["environmentRequirements"],
            "task.environmentRequirements",
            MissionError,
            allow_empty=True,
        )
        if not set(requirements) <= _ENVIRONMENT_REQUIREMENTS:
            raise MissionError("task.environmentRequirements contains an unknown environment")
    if "minimumCheckLevel" in task_object and task_object["minimumCheckLevel"] not in _CHECK_LEVELS:
        raise MissionError("task.minimumCheckLevel must be story, batch, or phase")
    if "semanticConflictKeys" in task_object:
        conflict_keys = _string_list(
            task_object["semanticConflictKeys"],
            "task.semanticConflictKeys",
            MissionError,
            allow_empty=True,
        )
        if len(conflict_keys) > 16 or any(
            not _SEMANTIC_CONFLICT_KEY_RE.fullmatch(key) for key in conflict_keys
        ):
            raise MissionError(
                "task.semanticConflictKeys must contain at most 16 bounded classification keys"
            )
    if "architectureContract" in task_object:
        _validate_architecture_contract(
            task_object["architectureContract"],
            "task.architectureContract",
        )

    if require_hash:
        supplied = _nonempty_string(
            task_object.get("definitionHash"),
            "task.definitionHash",
            MissionError,
        )
        expected = compute_definition_hash(task_object)
        if supplied != expected:
            raise MissionError("task.definitionHash does not match the frozen definition")
    return deepcopy(dict(task_object))


def validate_mission(mission: Mapping[str, Any]) -> dict[str, Any]:
    """Validate explicit authorization, immutable bindings and finite limits."""

    mission_object = _mapping(mission, "mission", MissionError)
    required = {
        "schemaVersion",
        "explicitAuthorization",
        "mode",
        "provider",
        "artifactMapHash",
        "contractHash",
        "engineHash",
        "expectedGitHead",
        "executionRole",
        "databaseMode",
        "databaseCapabilities",
        "databaseScopes",
        "requiresApproval",
        "executionPolicy",
        "limits",
    }
    missing = sorted(required - set(mission_object))
    if missing:
        raise MissionError(f"mission is missing required fields: {missing}")
    allowed = required | {"controlMode", "productHash", "taskIds", "taskDefinitionHashes", "autonomyPolicy"}
    unknown = sorted(set(mission_object) - allowed)
    if unknown:
        raise MissionError(f"mission contains unsupported fields: {unknown}")
    if isinstance(mission_object["schemaVersion"], bool) or mission_object["schemaVersion"] != 1:
        raise MissionError("mission.schemaVersion must be 1")
    if mission_object["explicitAuthorization"] is not True:
        raise MissionError("studio-runner requires explicit authorization")
    if mission_object["mode"] != "full":
        raise MissionError("studio-runner only accepts a frozen full mission")
    _nonempty_string(mission_object["provider"], "mission.provider", MissionError)
    for field in ("artifactMapHash", "contractHash", "engineHash"):
        _sha256(mission_object[field], f"mission.{field}", MissionError)
    expected_head = _nonempty_string(
        mission_object["expectedGitHead"], "mission.expectedGitHead", MissionError
    )
    if not _GIT_SHA_RE.fullmatch(expected_head):
        raise MissionError("mission.expectedGitHead must be a full Git object ID")
    _validate_database_execution_contract(mission_object, mission=True)
    _validate_execution_policy(mission_object["executionPolicy"])

    limits = _mapping(mission_object["limits"], "mission.limits", MissionError)
    limit_fields = {
        "maxRounds",
        "maxSeconds",
        "maxCostUsd",
        "allowedPaths",
        "network",
        "externalWrites",
    }
    missing_limits = sorted(limit_fields - set(limits))
    if missing_limits:
        raise MissionError(f"mission.limits is missing required fields: {missing_limits}")
    unknown_limits = sorted(set(limits) - limit_fields)
    if unknown_limits:
        raise MissionError(f"mission.limits contains unsupported fields: {unknown_limits}")
    _positive_int(limits["maxRounds"], "mission.limits.maxRounds")
    _positive_int(limits["maxSeconds"], "mission.limits.maxSeconds")
    cost = limits["maxCostUsd"]
    if (
        isinstance(cost, bool)
        or not isinstance(cost, (int, float))
        or not math.isfinite(float(cost))
        or float(cost) <= 0
    ):
        raise MissionError("mission.limits.maxCostUsd must be a positive finite number")
    _string_list(limits["allowedPaths"], "mission.limits.allowedPaths", MissionError, paths=True)
    if limits["network"] != "deny":
        raise MissionError("mission.limits.network must be deny")
    if limits["externalWrites"] != "deny":
        raise MissionError("mission.limits.externalWrites must be deny")
    control_mode = mission_object.get("controlMode", "manual")
    if control_mode not in {"manual", "autonomous"}:
        raise MissionError("mission.controlMode must be manual or autonomous")
    normalized = deepcopy(dict(mission_object))
    normalized["controlMode"] = control_mode
    if control_mode == "manual":
        if any(field in mission_object for field in ("autonomyPolicy", "productHash", "taskIds", "taskDefinitionHashes")):
            raise MissionError("manual Mission cannot include autonomous runtime fields")
        return normalized
    if mission_object["provider"] != "studio-safe-runtime":
        raise MissionError("autonomous Mission requires provider=studio-safe-runtime")
    if not {"productHash", "taskIds", "taskDefinitionHashes", "autonomyPolicy"} <= set(mission_object):
        raise MissionError("autonomous Mission requires productHash, taskIds, taskDefinitionHashes, and autonomyPolicy")
    _sha256(mission_object["productHash"], "mission.productHash", MissionError)
    normalized["taskIds"] = _string_list(
        mission_object["taskIds"], "mission.taskIds", MissionError
    )
    if len(normalized["taskIds"]) > 1000 or any(
        not _TASK_ID_RE.fullmatch(item) for item in normalized["taskIds"]
    ):
        raise MissionError("mission.taskIds must contain at most 1000 bounded Task IDs")
    hashes = mission_object["taskDefinitionHashes"]
    if not isinstance(hashes, Mapping) or set(hashes) != set(normalized["taskIds"]):
        raise MissionError("mission.taskDefinitionHashes must cover exactly taskIds")
    normalized["taskDefinitionHashes"] = {
        task_id: _sha256(value, f"mission.taskDefinitionHashes.{task_id}", MissionError)
        for task_id, value in hashes.items()
    }
    normalized["autonomyPolicy"] = _validate_autonomy_policy(
        mission_object["autonomyPolicy"]
    )
    return normalized


def next_ready_task(
    tasks: Sequence[Mapping[str, Any]],
    statuses: Mapping[str, Mapping[str, Any]],
    mission: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Return one task authorized for the frozen Mission, preferring retry work."""

    if not isinstance(tasks, list):
        raise MissionError("tasks must be an array")
    statuses_object = _mapping(statuses, "statuses", MissionError)
    normalized_mission = validate_mission(mission)
    mission_role = normalized_mission["executionRole"]
    mission_capabilities = normalized_mission["databaseCapabilities"]
    mission_scopes = set(normalized_mission["databaseScopes"])
    allowed_paths = [
        PurePosixPath(path.rstrip("/")).parts
        for path in normalized_mission["limits"]["allowedPaths"]
    ]

    validated: list[tuple[int, dict[str, Any]]] = []
    seen_ids: set[str] = set()
    for index, task in enumerate(tasks):
        normalized = _validate_task(task)
        task_id = normalized["id"]
        if task_id in seen_ids:
            raise MissionError(f"duplicate task id: {task_id}")
        seen_ids.add(task_id)
        validated.append((index, normalized))

    candidates: list[tuple[int, int, int, dict[str, Any]]] = []
    for index, task in validated:
        if task["executionRole"] != mission_role:
            continue
        if task["databaseMode"] != normalized_mission["databaseMode"]:
            raise MissionError("task databaseMode does not match the frozen mission")
        if task["requiresApproval"] != normalized_mission["requiresApproval"]:
            raise MissionError("task approval requirement does not match the frozen mission")
        if mission_role == "database-schema-executor":
            if any(
                mission_capabilities[capability] != "approval-required"
                for capability in task["databaseCapabilities"]
            ):
                raise MissionError("task requests a database capability denied by the mission")
            if not set(task["databaseScopes"]) <= mission_scopes:
                raise MissionError("task database scopes exceed the frozen mission")
        for scope_path in task["scopeFiles"]:
            scope_parts = PurePosixPath(scope_path.rstrip("/")).parts
            if not any(
                scope_parts[: len(allowed)] == allowed for allowed in allowed_paths
            ):
                raise MissionError("task scope exceeds mission.limits.allowedPaths")
        task_id = task["id"]
        runtime = statuses_object.get(task_id)
        if runtime is None:
            continue
        runtime_object = _mapping(runtime, f"statuses.{task_id}", MissionError)
        status = runtime_object.get("status")
        if status not in _KNOWN_STATUSES:
            raise MissionError(f"statuses.{task_id}.status is invalid")
        runtime_hash = runtime_object.get("definitionHash")
        if runtime_hash is not None and runtime_hash != task["definitionHash"]:
            raise MissionError(f"statuses.{task_id} is bound to a different task definition")
        environment_blocked = runtime_object.get("environmentBlocked", False)
        if not isinstance(environment_blocked, bool):
            raise MissionError(f"statuses.{task_id}.environmentBlocked must be boolean")
        if environment_blocked:
            continue
        if task["externalOnly"] or status not in _READY_RANK:
            continue
        dependency_ready = True
        for dependency in task["dependsOn"]:
            dependency_state = statuses_object.get(dependency)
            if (
                not isinstance(dependency_state, Mapping)
                or dependency_state.get("status") not in _DEPENDENCY_COMPLETE
            ):
                dependency_ready = False
                break
        if not dependency_ready:
            continue
        priority = task.get("priority", index + 1)
        candidates.append((_READY_RANK[status], priority, index, task))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[:3])
    return deepcopy(candidates[0][3])


def _validated_contract_index(contracts: Any) -> list[dict[str, Any]]:
    if not isinstance(contracts, list) or not contracts:
        raise MissionError("contract index must be a non-empty array")
    normalized: list[dict[str, Any]] = []
    seen_artifacts: set[str] = set()
    for index, artifact in enumerate(contracts):
        artifact_object = _exact_fields(
            artifact,
            f"contracts[{index}]",
            {"artifactId", "artifactHash", "sections"},
            MissionError,
        )
        artifact_id = _nonempty_string(
            artifact_object["artifactId"],
            f"contracts[{index}].artifactId",
            MissionError,
        )
        if artifact_id not in _CONTRACT_ARTIFACT_IDS or artifact_id in seen_artifacts:
            raise MissionError("contract index requires unique canonical artifact identifiers")
        seen_artifacts.add(artifact_id)
        artifact_hash = _sha256(
            artifact_object["artifactHash"],
            f"contracts[{index}].artifactHash",
            MissionError,
        )
        sections = artifact_object["sections"]
        if not isinstance(sections, list) or not sections:
            raise MissionError(f"contracts[{index}].sections must be a non-empty array")
        normalized_sections: list[dict[str, str]] = []
        seen_sections: set[str] = set()
        for section_index, section in enumerate(sections):
            section_object = _exact_fields(
                section,
                f"contracts[{index}].sections[{section_index}]",
                {"sectionId", "sectionHash"},
                MissionError,
            )
            section_id = _nonempty_string(
                section_object["sectionId"],
                f"contracts[{index}].sections[{section_index}].sectionId",
                MissionError,
            )
            if not _TASK_ID_RE.fullmatch(section_id) or section_id in seen_sections:
                raise MissionError("contract section identifiers must be unique and safe")
            seen_sections.add(section_id)
            normalized_sections.append(
                {
                    "sectionId": section_id,
                    "sectionHash": _sha256(
                        section_object["sectionHash"],
                        f"contracts[{index}].sections[{section_index}].sectionHash",
                        MissionError,
                    ),
                }
            )
        normalized.append(
            {
                "artifactId": artifact_id,
                "artifactHash": artifact_hash,
                "sections": sorted(normalized_sections, key=lambda item: item["sectionId"]),
            }
        )
    if seen_artifacts != _CONTRACT_ARTIFACT_IDS:
        raise MissionError(
            "contract index must contain prd, architecture, permissions, data, and tests"
        )
    return sorted(normalized, key=lambda item: item["artifactId"])


def compute_contract_index_hash(contracts: Sequence[Mapping[str, Any]]) -> str:
    """Return the canonical hash of a body-free contract section index."""

    return _digest(_validated_contract_index(contracts), MissionError)


def _validated_story_section_refs(
    refs: Any,
    contracts: Sequence[Mapping[str, Any]],
) -> dict[str, list[dict[str, str]]]:
    refs_object = _mapping(refs, "storySectionRefs", MissionError)
    if not refs_object:
        raise MissionError("storySectionRefs must not be empty")
    known = {
        (artifact["artifactId"], section["sectionId"])
        for artifact in contracts
        for section in artifact["sections"]
    }
    normalized: dict[str, list[dict[str, str]]] = {}
    for story_id, values in refs_object.items():
        if not isinstance(story_id, str) or not _TASK_ID_RE.fullmatch(story_id):
            raise MissionError("storySectionRefs contains an invalid story id")
        if not isinstance(values, list) or not values:
            raise MissionError(f"storySectionRefs.{story_id} must be a non-empty array")
        story_refs: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for index, ref in enumerate(values):
            ref_object = _exact_fields(
                ref,
                f"storySectionRefs.{story_id}[{index}]",
                {"artifactId", "sectionId"},
                MissionError,
            )
            key = (
                _nonempty_string(ref_object["artifactId"], "artifactId", MissionError),
                _nonempty_string(ref_object["sectionId"], "sectionId", MissionError),
            )
            if key not in known or key in seen:
                raise MissionError("storySectionRefs contains an unknown or duplicate reference")
            seen.add(key)
            story_refs.append({"artifactId": key[0], "sectionId": key[1]})
        normalized[story_id] = sorted(
            story_refs,
            key=lambda item: (item["artifactId"], item["sectionId"]),
        )
    return dict(sorted(normalized.items()))


def _build_run_contract_bundle(
    run_id: str,
    mission: Mapping[str, Any],
    contracts: Sequence[Mapping[str, Any]],
    refs: Mapping[str, Sequence[Mapping[str, str]]],
) -> dict[str, Any]:
    normalized_mission = validate_mission(mission)
    normalized_contracts = _validated_contract_index(contracts)
    artifact_map_hash = _sha256(
        normalized_mission["artifactMapHash"], "mission.artifactMapHash", MissionError
    )
    contract_hash = compute_contract_index_hash(normalized_contracts)
    if normalized_mission["contractHash"] != contract_hash:
        raise MissionError("mission.contractHash does not match the contract section index")
    normalized_refs = _validated_story_section_refs(refs, normalized_contracts)
    bundle: dict[str, Any] = {
        "schemaVersion": 1,
        "runId": _nonempty_string(run_id, "run_id", MissionError),
        "artifactMapHash": artifact_map_hash,
        "contractHash": contract_hash,
        "cacheKey": _digest(
            {
                "artifactMapHash": artifact_map_hash,
                "contractHash": contract_hash,
            },
            MissionError,
        ),
        "contracts": normalized_contracts,
        "storySectionRefs": normalized_refs,
    }
    bundle["bundleHash"] = _digest(bundle, MissionError)
    return bundle


def _validate_run_contract_bundle(bundle: Mapping[str, Any]) -> dict[str, Any]:
    bundle_object = _exact_fields(
        bundle,
        "run contract bundle",
        {
            "schemaVersion",
            "runId",
            "artifactMapHash",
            "contractHash",
            "cacheKey",
            "contracts",
            "storySectionRefs",
            "bundleHash",
        },
        MissionError,
    )
    if bundle_object["schemaVersion"] != 1:
        raise MissionError("run contract bundle schemaVersion must be 1")
    normalized_contracts = _validated_contract_index(bundle_object["contracts"])
    contract_hash = compute_contract_index_hash(normalized_contracts)
    if bundle_object["contractHash"] != contract_hash:
        raise MissionError("run contract bundle contractHash is invalid")
    artifact_hash = _sha256(
        bundle_object["artifactMapHash"], "bundle.artifactMapHash", MissionError
    )
    expected_cache_key = _digest(
        {"artifactMapHash": artifact_hash, "contractHash": contract_hash},
        MissionError,
    )
    if bundle_object["cacheKey"] != expected_cache_key:
        raise MissionError("run contract bundle cacheKey is invalid")
    normalized_refs = _validated_story_section_refs(
        bundle_object["storySectionRefs"], normalized_contracts
    )
    normalized = {
        **deepcopy(dict(bundle_object)),
        "runId": _nonempty_string(bundle_object["runId"], "bundle.runId", MissionError),
        "contracts": normalized_contracts,
        "storySectionRefs": normalized_refs,
    }
    supplied_hash = _sha256(normalized["bundleHash"], "bundle.bundleHash", MissionError)
    hash_input = deepcopy(normalized)
    hash_input.pop("bundleHash")
    if supplied_hash != _digest(hash_input, MissionError):
        raise MissionError("run contract bundle hash is invalid")
    return normalized


def contract_bundle_cache_status(
    bundle: Mapping[str, Any],
    run_id: str,
    mission: Mapping[str, Any],
) -> dict[str, Any]:
    """Report a cache hit or deterministic invalidation without replacing the bundle."""

    normalized_bundle = _validate_run_contract_bundle(bundle)
    normalized_mission = validate_mission(mission)
    reasons: list[str] = []
    if normalized_bundle["runId"] != _nonempty_string(run_id, "run_id", MissionError):
        reasons.append("run-id-drift")
    if normalized_bundle["artifactMapHash"] != normalized_mission["artifactMapHash"]:
        reasons.append("artifact-map-drift")
    if normalized_bundle["contractHash"] != normalized_mission["contractHash"]:
        reasons.append("contract-drift")
    return {"status": "invalidated" if reasons else "hit", "reasons": reasons}


def initialize_run_contract_bundle(
    run_id: str,
    mission: Mapping[str, Any],
    contracts: Sequence[Mapping[str, Any]],
    story_section_refs: Mapping[str, Sequence[Mapping[str, str]]],
    *,
    existing_bundle: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Initialize the read-only bundle once per run, or return the exact cache hit."""

    candidate = _build_run_contract_bundle(run_id, mission, contracts, story_section_refs)
    if existing_bundle is None:
        return {"cacheStatus": "initialized", "bundle": candidate}
    normalized_existing = _validate_run_contract_bundle(existing_bundle)
    status = contract_bundle_cache_status(normalized_existing, run_id, mission)
    if status["status"] != "hit" or normalized_existing["bundleHash"] != candidate["bundleHash"]:
        raise MissionError("run contract bundle drifted after its one allowed initialization")
    return {"cacheStatus": "hit", "bundle": normalized_existing}


def story_contract_refs_hash(bundle: Mapping[str, Any], task_id: str) -> str:
    """Hash the resolved section identifiers and hashes needed by one Story."""

    normalized = _validate_run_contract_bundle(bundle)
    story = _nonempty_string(task_id, "task_id", EvidenceError)
    refs = normalized["storySectionRefs"].get(story)
    if not refs:
        raise EvidenceError("run contract bundle has no section mapping for the task")
    section_hashes = {
        (artifact["artifactId"], section["sectionId"]): section["sectionHash"]
        for artifact in normalized["contracts"]
        for section in artifact["sections"]
    }
    resolved = [
        {**ref, "sectionHash": section_hashes[(ref["artifactId"], ref["sectionId"])]}
        for ref in refs
    ]
    return _digest(resolved, EvidenceError)


def build_check_plan(
    task: Mapping[str, Any],
    mission: Mapping[str, Any],
    *,
    stable_story_count: int,
    phase_complete: bool,
    changed_files: Sequence[str],
    high_risk_shared_paths: Sequence[str],
) -> dict[str, Any]:
    """Produce a layered check plan; never execute any command."""

    normalized_task = _validate_task(task)
    normalized_mission = validate_mission(mission)
    stable_count = _nonnegative_int(stable_story_count, "stable_story_count")
    if not isinstance(phase_complete, bool):
        raise MissionError("phase_complete must be boolean")
    changed = _string_list(list(changed_files), "changed_files", MissionError, paths=True)
    high_risk = _string_list(
        list(high_risk_shared_paths),
        "high_risk_shared_paths",
        MissionError,
        paths=True,
        allow_empty=True,
    )
    policy = normalized_mission["executionPolicy"]
    effective = normalized_task.get("minimumCheckLevel", "story")
    reasons = [f"task-minimum-{effective}"]
    if stable_count >= policy["maxStoriesPerBatch"]:
        effective = max(effective, "batch", key=lambda value: _CHECK_LEVELS[value])
        reasons.append("stable-batch-boundary")
    if any(_paths_overlap(path, risk) for path in changed for risk in high_risk):
        effective = max(effective, "batch", key=lambda value: _CHECK_LEVELS[value])
        reasons.append("high-risk-shared-path")
    if phase_complete:
        effective = "phase"
        reasons.append("phase-complete")

    layers = [
        {
            "name": "story",
            "mode": "focused",
            "checks": deepcopy(normalized_task["checks"]),
        }
    ]
    if _CHECK_LEVELS[effective] >= _CHECK_LEVELS["batch"]:
        layers.append(
            {"name": "batch", "checks": deepcopy(policy["checks"]["batch"])}
        )
    if _CHECK_LEVELS[effective] >= _CHECK_LEVELS["phase"]:
        layers.append(
            {"name": "phase", "checks": deepcopy(policy["checks"]["phase"])}
        )
    plan: dict[str, Any] = {
        "schemaVersion": 1,
        "taskId": normalized_task["id"],
        "definitionHash": normalized_task["definitionHash"],
        "effectiveLevel": effective,
        "reasons": reasons,
        "layers": layers,
        "executesCommands": False,
    }
    plan["planHash"] = _digest(plan, EvidenceError)
    return plan


def batch_continuation(
    mission: Mapping[str, Any],
    completed_stories: int,
    latest_status: str,
) -> dict[str, Any]:
    """Decide whether a controlled batch may select another Story."""

    normalized_mission = validate_mission(mission)
    completed = _nonnegative_int(completed_stories, "completed_stories")
    if latest_status not in _KNOWN_STATUSES:
        raise MissionError("latest_status is invalid")
    policy = normalized_mission["executionPolicy"]
    limit = policy["maxStoriesPerBatch"]
    if latest_status in policy["stopOn"]:
        return {"continue": False, "reason": f"stop-on-{latest_status}", "remainingSlots": 0}
    if completed >= limit:
        return {"continue": False, "reason": "batch-limit-reached", "remainingSlots": 0}
    if latest_status not in _DEPENDENCY_COMPLETE:
        return {"continue": False, "reason": "latest-story-not-complete", "remainingSlots": 0}
    return {"continue": True, "reason": "stable", "remainingSlots": limit - completed}


def apply_environment_policy(
    tasks: Sequence[Mapping[str, Any]],
    statuses: Mapping[str, Mapping[str, Any]],
    mission: Mapping[str, Any],
    availability: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Project local deferrals without mutating Provider-owned state."""

    validate_mission(mission)
    availability_object = _exact_fields(
        availability,
        "availability",
        {"disposableDatabase"},
        MissionError,
    )
    disposable_available = availability_object["disposableDatabase"]
    if not isinstance(disposable_available, bool):
        raise MissionError("availability.disposableDatabase must be boolean")
    statuses_object = _mapping(statuses, "statuses", MissionError)
    projected = {key: deepcopy(dict(_mapping(value, f"statuses.{key}", MissionError))) for key, value in statuses_object.items()}
    for raw_task in tasks:
        normalized_task = _validate_task(raw_task)
        runtime = projected.get(normalized_task["id"])
        if runtime is None:
            continue
        requirements = normalized_task.get("environmentRequirements", [])
        if "disposable-database" not in requirements:
            continue
        if disposable_available:
            runtime.pop("environmentBlocked", None)
            runtime.pop("environmentRequirement", None)
            runtime.pop("deferredReason", None)
        elif runtime.get("status") not in _DEPENDENCY_COMPLETE:
            runtime.update(
                {
                    "status": "deferred",
                    "environmentBlocked": True,
                    "environmentRequirement": "disposable-database",
                    "deferredReason": "missing-disposable-database",
                }
            )
    return projected


def _validated_prior_evidence(value: Any) -> dict[str, Any]:
    fields = {
        "sourceRunId",
        "verdict",
        "definitionHash",
        "acceptanceHash",
        "commitSha",
        "scopeProductHash",
        "storyContractRefsHash",
        "checkCommands",
    }
    evidence = _exact_fields(value, "prior evidence", fields, EvidenceError)
    for field in (
        "sourceRunId",
        "definitionHash",
        "acceptanceHash",
        "commitSha",
        "scopeProductHash",
        "storyContractRefsHash",
    ):
        _nonempty_string(evidence[field], f"prior evidence.{field}", EvidenceError)
    if evidence["verdict"] != "PASS":
        raise EvidenceError("only prior PASS evidence can be inherited")
    _string_list(evidence["checkCommands"], "prior evidence.checkCommands", EvidenceError)
    return deepcopy(dict(evidence))


def reconcile_inherited_evidence(
    task: Mapping[str, Any],
    mission: Mapping[str, Any],
    *,
    prior_status: str,
    prior_evidence: Mapping[str, Any],
    current_run_id: str,
    current_scope_hash: str,
    current_story_contract_refs_hash: str,
    ancestor_commit: bool,
    replayed_checks: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Inherit only replayed, ancestor-bound PASS/schema_verified evidence."""

    normalized_task = _validate_task(task)
    validate_mission(mission)
    if prior_status not in _KNOWN_STATUSES:
        raise EvidenceError("prior status is unknown")
    prior = _validated_prior_evidence(prior_evidence)
    run_id = _nonempty_string(current_run_id, "current_run_id", EvidenceError)
    scope_hash = _nonempty_string(current_scope_hash, "current_scope_hash", EvidenceError)
    refs_hash = _nonempty_string(
        current_story_contract_refs_hash,
        "current_story_contract_refs_hash",
        EvidenceError,
    )
    if not isinstance(ancestor_commit, bool):
        raise EvidenceError("ancestor_commit must be boolean")
    replay = _validated_checks(replayed_checks)

    expected_prior_status = (
        "schema_verified"
        if normalized_task["executionRole"] == "database-schema-executor"
        else "passed"
    )
    reasons: list[str] = []
    if prior_status != expected_prior_status:
        reasons.append("prior-status-not-complete")
    if prior["definitionHash"] != normalized_task["definitionHash"]:
        reasons.append("definition-drift")
    if prior["acceptanceHash"] != compute_acceptance_hash(normalized_task):
        reasons.append("acceptance-drift")
    if not ancestor_commit:
        reasons.append("commit-not-ancestor")
    if prior["scopeProductHash"] != scope_hash:
        reasons.append("scope-product-drift")
    if prior["storyContractRefsHash"] != refs_hash:
        reasons.append("story-contract-drift")
    replay_commands = [check["command"] for check in replay]
    if prior["checkCommands"] != normalized_task["checks"] or replay_commands != normalized_task["checks"]:
        reasons.append("checks-not-replayable")
    if any(check["exitCode"] != 0 for check in replay):
        reasons.append("replay-check-failed")

    result: dict[str, Any] = {
        "schemaVersion": 1,
        "taskId": normalized_task["id"],
        "definitionHash": normalized_task["definitionHash"],
        "decision": "invalidated" if reasons else "inherited",
        "status": "pending" if reasons else prior_status,
        "reasons": reasons,
        "sourceRunId": prior["sourceRunId"],
        "targetRunId": run_id,
        "crossRun": prior["sourceRunId"] != run_id,
        "evidenceHash": _digest(prior, EvidenceError),
        "replayHash": _digest(replay, EvidenceError),
    }
    result["inheritanceHash"] = _digest(result, EvidenceError)
    return result


def _validated_checks(checks: Any) -> list[dict[str, Any]]:
    if not isinstance(checks, list) or not checks:
        raise EvidenceError("checks must be a non-empty array")
    normalized: list[dict[str, Any]] = []
    for index, check in enumerate(checks):
        check_object = _mapping(check, f"checks[{index}]", EvidenceError)
        for forbidden in ("output", "stdout", "stderr"):
            if forbidden in check_object:
                raise EvidenceError("raw check output is not review evidence; provide outputHash")
        unknown = sorted(
            set(check_object) - {"id", "command", "exitCode", "outputHash", "checkedAt"}
        )
        if unknown:
            raise EvidenceError(f"checks[{index}] contains unsupported fields: {unknown}")
        command = _nonempty_string(check_object.get("command"), f"checks[{index}].command", EvidenceError)
        exit_code = check_object.get("exitCode")
        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
            raise EvidenceError(f"checks[{index}].exitCode must be an integer")
        output_hash = _sha256(
            check_object.get("outputHash"),
            f"checks[{index}].outputHash",
            EvidenceError,
        )
        checked_at = _nonempty_string(
            check_object.get("checkedAt"),
            f"checks[{index}].checkedAt",
            EvidenceError,
        )
        item = deepcopy(dict(check_object))
        item.update(
            {
                "id": f"check-{index}",
                "command": command,
                "exitCode": exit_code,
                "outputHash": output_hash,
                "checkedAt": checked_at,
            }
        )
        normalized.append(item)
    return normalized


def _stable_architecture_ids(contract: Mapping[str, Any]) -> dict[str, list[str]]:
    pages: set[str] = set()
    capabilities: set[str] = set()
    flows: set[str] = set()
    invariants: set[str] = set()
    ownership = contract["pageOwnership"]
    pages.add(ownership["ownerPageId"])
    pages.update(ownership["ownedPageIds"])
    pages.update(ownership["independentEntrypoints"])
    pages.update(entry["pageId"] for entry in contract["entrypoints"])
    flows.update(contract["businessFlowIds"])
    capability_sets = contract["capabilitySets"]
    capabilities.update(capability_sets["requiredCapabilities"])
    capabilities.update(capability_sets["allowedAuxiliaryCapabilities"])
    capabilities.update(capability_sets["forbiddenCapabilities"])
    invariants.update(check["id"] for check in contract["invariantChecks"])
    return {
        "PAGE": sorted(pages),
        "CAP": sorted(capabilities),
        "FLOW": sorted(flows),
        "INV": sorted(invariants),
    }


def _architecture_review_binding(
    task: Mapping[str, Any],
    checks: Sequence[Mapping[str, Any]],
    *,
    consecutive_retry_count: int,
) -> dict[str, Any]:
    if isinstance(consecutive_retry_count, bool) or not isinstance(
        consecutive_retry_count, int
    ) or consecutive_retry_count < 0:
        raise EvidenceError("consecutiveRetryCount must be a non-negative integer")
    review_attempt = {
        "index": consecutive_retry_count + 1,
        "kind": "first" if consecutive_retry_count == 0 else "retry",
    }
    empty_binding = {
        "architectureContractHash": None,
        "stableArchitectureIds": {"PAGE": [], "CAP": [], "FLOW": [], "INV": []},
        "pageOwnershipHash": None,
        "entrypointHash": None,
        "capabilityBoundaryHash": None,
        "invariantCheckIds": [],
        "positiveCheckIds": [],
        "negativeCheckIds": [],
        "invariantCheckReceipts": [],
        "reviewAttempt": review_attempt,
    }
    if "architectureContract" not in task:
        return {
            "applicability": "legacy-omitted",
            "reason": "Task omits architectureContract; legacy and non-UI tasks remain compatible.",
            **empty_binding,
        }

    contract = _mapping(
        task["architectureContract"],
        "task.architectureContract",
        EvidenceError,
    )
    contract_hash = _digest(contract, EvidenceError)
    if contract.get("applicability") == "not-applicable":
        return {
            "applicability": "not-applicable",
            "reason": _nonempty_string(
                contract.get("reason"),
                "task.architectureContract.reason",
                EvidenceError,
            ),
            **{**empty_binding, "architectureContractHash": contract_hash},
        }
    if contract.get("applicability") != "applicable":
        raise EvidenceError("architectureContract.applicability is invalid")

    by_command: dict[str, str] = {}
    duplicate_commands: set[str] = set()
    for check in checks:
        command = check["command"]
        if command in by_command:
            duplicate_commands.add(command)
        by_command[command] = check["id"]
    if duplicate_commands:
        raise EvidenceError("architecture invariant check commands must be unique")

    receipts: list[dict[str, Any]] = []
    positive_ids: list[str] = []
    negative_ids: list[str] = []
    for invariant in contract["invariantChecks"]:
        invariant_id = invariant["id"]
        current_positive: list[str] = []
        current_negative: list[str] = []
        for command in invariant["positiveChecks"]:
            check_id = by_command.get(command)
            if check_id is None:
                raise EvidenceError(
                    "architecture invariant positive check is missing from review checks"
                )
            current_positive.append(check_id)
        for command in invariant["negativeChecks"]:
            check_id = by_command.get(command)
            if check_id is None:
                raise EvidenceError(
                    "architecture invariant negative check is missing from review checks"
                )
            current_negative.append(check_id)
        positive_ids.extend(current_positive)
        negative_ids.extend(current_negative)
        receipts.append(
            {
                "invariantId": invariant_id,
                "positiveCheckIds": current_positive,
                "negativeCheckIds": current_negative,
            }
        )

    return {
        "applicability": "applicable",
        "reason": None,
        "architectureContractHash": contract_hash,
        "stableArchitectureIds": _stable_architecture_ids(contract),
        "pageOwnershipHash": _digest(contract["pageOwnership"], EvidenceError),
        "entrypointHash": _digest(contract["entrypoints"], EvidenceError),
        "capabilityBoundaryHash": _digest(contract["capabilitySets"], EvidenceError),
        "invariantCheckIds": sorted(
            check["id"] for check in contract["invariantChecks"]
        ),
        "positiveCheckIds": sorted(positive_ids),
        "negativeCheckIds": sorted(negative_ids),
        "invariantCheckReceipts": sorted(
            receipts, key=lambda item: item["invariantId"]
        ),
        "reviewAttempt": review_attempt,
    }


def _validate_architecture_review_binding(
    value: Any,
    *,
    checks: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    binding = _exact_fields(
        value,
        "architectureReviewBinding",
        {
            "applicability",
            "reason",
            "architectureContractHash",
            "stableArchitectureIds",
            "pageOwnershipHash",
            "entrypointHash",
            "capabilityBoundaryHash",
            "invariantCheckIds",
            "positiveCheckIds",
            "negativeCheckIds",
            "invariantCheckReceipts",
            "reviewAttempt",
        },
        EvidenceError,
    )
    applicability = binding["applicability"]
    if applicability not in {"legacy-omitted", "not-applicable", "applicable"}:
        raise EvidenceError("architectureReviewBinding.applicability is invalid")
    reason = binding["reason"]
    if applicability == "applicable":
        if reason is not None:
            raise EvidenceError("applicable architectureReviewBinding.reason must be null")
    else:
        _nonempty_string(reason, "architectureReviewBinding.reason", EvidenceError)

    contract_hash = binding["architectureContractHash"]
    if applicability == "legacy-omitted":
        if contract_hash is not None:
            raise EvidenceError("legacy architectureReviewBinding cannot bind a contract hash")
    else:
        contract_hash = _sha256(
            contract_hash,
            "architectureReviewBinding.architectureContractHash",
            EvidenceError,
        )

    stable_ids = _exact_fields(
        binding["stableArchitectureIds"],
        "architectureReviewBinding.stableArchitectureIds",
        {"PAGE", "CAP", "FLOW", "INV"},
        EvidenceError,
    )
    patterns = {"PAGE": _PAGE_ID_RE, "CAP": _CAP_ID_RE, "FLOW": _FLOW_ID_RE, "INV": _INV_ID_RE}
    normalized_ids: dict[str, list[str]] = {}
    for prefix, pattern in patterns.items():
        values = _string_list(
            stable_ids[prefix],
            f"architectureReviewBinding.stableArchitectureIds.{prefix}",
            EvidenceError,
            allow_empty=applicability != "applicable",
        )
        for index, item in enumerate(values):
            if not pattern.fullmatch(item):
                raise EvidenceError(
                    f"architectureReviewBinding.stableArchitectureIds.{prefix}[{index}] is invalid"
                )
        normalized_ids[prefix] = sorted(values)
        if values != normalized_ids[prefix]:
            raise EvidenceError("architectureReviewBinding stable IDs must be sorted")

    nullable_hash_fields = (
        "pageOwnershipHash",
        "entrypointHash",
        "capabilityBoundaryHash",
    )
    normalized_hashes: dict[str, str | None] = {}
    for field in nullable_hash_fields:
        value_hash = binding[field]
        if applicability == "applicable":
            normalized_hashes[field] = _sha256(
                value_hash, f"architectureReviewBinding.{field}", EvidenceError
            )
        elif value_hash is not None:
            raise EvidenceError(f"{field} must be null when architecture is not applicable")
        else:
            normalized_hashes[field] = None

    known_check_ids = {check["id"] for check in checks}
    invariant_ids = _string_list(
        binding["invariantCheckIds"],
        "architectureReviewBinding.invariantCheckIds",
        EvidenceError,
        allow_empty=applicability != "applicable",
    )
    for invariant_id in invariant_ids:
        if not _INV_ID_RE.fullmatch(invariant_id):
            raise EvidenceError("architectureReviewBinding invariantCheckIds are invalid")
    positive_ids = _string_list(
        binding["positiveCheckIds"],
        "architectureReviewBinding.positiveCheckIds",
        EvidenceError,
        allow_empty=applicability != "applicable",
    )
    negative_ids = _string_list(
        binding["negativeCheckIds"],
        "architectureReviewBinding.negativeCheckIds",
        EvidenceError,
        allow_empty=applicability != "applicable",
    )
    for check_id in positive_ids + negative_ids:
        if check_id not in known_check_ids:
            raise EvidenceError("architectureReviewBinding references unknown check IDs")
    if invariant_ids != sorted(invariant_ids) or positive_ids != sorted(positive_ids) or negative_ids != sorted(negative_ids):
        raise EvidenceError("architectureReviewBinding check IDs must be sorted")

    receipts = binding["invariantCheckReceipts"]
    if not isinstance(receipts, list):
        raise EvidenceError("architectureReviewBinding.invariantCheckReceipts must be an array")
    if applicability == "applicable" and not receipts:
        raise EvidenceError("applicable architectureReviewBinding requires invariant receipts")
    normalized_receipts: list[dict[str, Any]] = []
    receipt_invariants: list[str] = []
    receipt_positive: list[str] = []
    receipt_negative: list[str] = []
    for index, receipt in enumerate(receipts):
        item = _exact_fields(
            receipt,
            f"architectureReviewBinding.invariantCheckReceipts[{index}]",
            {"invariantId", "positiveCheckIds", "negativeCheckIds"},
            EvidenceError,
        )
        invariant_id = _nonempty_string(
            item["invariantId"],
            "architectureReviewBinding.invariantCheckReceipts.invariantId",
            EvidenceError,
        )
        if not _INV_ID_RE.fullmatch(invariant_id):
            raise EvidenceError("architectureReviewBinding receipt invariantId is invalid")
        current_positive = _string_list(
            item["positiveCheckIds"],
            "architectureReviewBinding.invariantCheckReceipts.positiveCheckIds",
            EvidenceError,
            allow_empty=False,
        )
        current_negative = _string_list(
            item["negativeCheckIds"],
            "architectureReviewBinding.invariantCheckReceipts.negativeCheckIds",
            EvidenceError,
            allow_empty=False,
        )
        if not set(current_positive + current_negative) <= known_check_ids:
            raise EvidenceError("architectureReviewBinding receipt references unknown check IDs")
        if current_positive != sorted(current_positive) or current_negative != sorted(current_negative):
            raise EvidenceError("architectureReviewBinding receipt check IDs must be sorted")
        receipt_invariants.append(invariant_id)
        receipt_positive.extend(current_positive)
        receipt_negative.extend(current_negative)
        normalized_receipts.append(
            {
                "invariantId": invariant_id,
                "positiveCheckIds": current_positive,
                "negativeCheckIds": current_negative,
            }
        )
    if normalized_receipts != sorted(normalized_receipts, key=lambda item: item["invariantId"]):
        raise EvidenceError("architectureReviewBinding invariant receipts must be sorted")
    if sorted(receipt_invariants) != invariant_ids:
        raise EvidenceError("architectureReviewBinding invariant receipts do not cover invariant IDs")
    if sorted(receipt_positive) != positive_ids or sorted(receipt_negative) != negative_ids:
        raise EvidenceError("architectureReviewBinding invariant receipts do not match check IDs")

    attempt = _exact_fields(
        binding["reviewAttempt"],
        "architectureReviewBinding.reviewAttempt",
        {"index", "kind"},
        EvidenceError,
    )
    attempt_index = attempt["index"]
    if isinstance(attempt_index, bool) or not isinstance(attempt_index, int) or attempt_index <= 0:
        raise EvidenceError("architectureReviewBinding.reviewAttempt.index must be positive")
    if attempt["kind"] not in {"first", "retry"}:
        raise EvidenceError("architectureReviewBinding.reviewAttempt.kind is invalid")
    if (attempt_index == 1) != (attempt["kind"] == "first"):
        raise EvidenceError("architectureReviewBinding.reviewAttempt kind does not match index")

    return {
        "applicability": applicability,
        "reason": reason,
        "architectureContractHash": contract_hash,
        "stableArchitectureIds": normalized_ids,
        **normalized_hashes,
        "invariantCheckIds": invariant_ids,
        "positiveCheckIds": positive_ids,
        "negativeCheckIds": negative_ids,
        "invariantCheckReceipts": normalized_receipts,
        "reviewAttempt": {"index": attempt_index, "kind": attempt["kind"]},
    }


def _validate_database_validation_evidence(
    value: Any,
    *,
    execution_role: str,
    task_id: str,
    definition_hash: str,
    database_mode: str,
    database_capabilities: Sequence[str],
    database_scopes: Sequence[str],
    requires_approval: bool,
) -> dict[str, Any] | None:
    """Validate the closed final database authority/evidence envelope.

    Code tasks must carry JSON null.  A Schema task can reach the generic
    Validator only after the independent Database Migration Provider has
    supplied one complete ``schema_verified`` envelope.
    """

    if execution_role == "code-executor":
        if value is not None:
            raise EvidenceError("code-executor review evidence must not contain database evidence")
        return None
    if execution_role != "database-schema-executor":
        raise EvidenceError("review evidence uses an unsupported execution role")

    envelope = _exact_fields(
        value,
        "databaseValidationEvidence",
        {
            "schemaVersion",
            "evidenceType",
            "taskBinding",
            "manifestBinding",
            "approvalBinding",
            "providerAuthorization",
            "applyBinding",
            "verificationBinding",
            "operationEvidence",
            "capabilityReport",
            "state",
            "evidenceHash",
        },
        EvidenceError,
    )
    if envelope["schemaVersion"] != 1 or isinstance(envelope["schemaVersion"], bool):
        raise EvidenceError("databaseValidationEvidence.schemaVersion must be 1")
    if envelope["evidenceType"] != "database-schema-verification":
        raise EvidenceError("databaseValidationEvidence.evidenceType is invalid")
    if envelope["state"] != "schema_verified":
        raise EvidenceError("databaseValidationEvidence must prove schema_verified")

    task_binding = _exact_fields(
        envelope["taskBinding"],
        "databaseValidationEvidence.taskBinding",
        {
            "taskId",
            "definitionHash",
            "executionRole",
            "databaseMode",
            "databaseCapabilities",
            "databaseScopes",
            "requiresApproval",
        },
        EvidenceError,
    )
    expected_task_binding = {
        "taskId": task_id,
        "definitionHash": definition_hash,
        "executionRole": execution_role,
        "databaseMode": database_mode,
        "databaseCapabilities": list(database_capabilities),
        "databaseScopes": list(database_scopes),
        "requiresApproval": requires_approval,
    }
    if task_binding != expected_task_binding:
        raise EvidenceError("databaseValidationEvidence task binding drifted")
    _sha256(task_binding["definitionHash"], "database task definitionHash", EvidenceError)

    manifest = _exact_fields(
        envelope["manifestBinding"],
        "databaseValidationEvidence.manifestBinding",
        {
            "manifestId",
            "manifestHash",
            "scopeHash",
            "idempotencyKey",
            "connectionRef",
        },
        EvidenceError,
    )
    for field in ("manifestId", "connectionRef"):
        _nonempty_string(manifest[field], f"manifestBinding.{field}", EvidenceError)
    for field in ("manifestHash", "scopeHash", "idempotencyKey"):
        _sha256(manifest[field], f"manifestBinding.{field}", EvidenceError)

    approval = _exact_fields(
        envelope["approvalBinding"],
        "databaseValidationEvidence.approvalBinding",
        {
            "approvalId",
            "approvalHash",
            "manifestHash",
            "scopeHash",
            "capabilities",
            "connectionRef",
        },
        EvidenceError,
    )
    _nonempty_string(approval["approvalId"], "approvalBinding.approvalId", EvidenceError)
    for field in ("approvalHash", "manifestHash", "scopeHash"):
        _sha256(approval[field], f"approvalBinding.{field}", EvidenceError)
    approval_capabilities = _string_list(
        approval["capabilities"], "approvalBinding.capabilities", EvidenceError
    )
    if not set(approval_capabilities) <= _DATABASE_CAPABILITY_SET:
        raise EvidenceError("approvalBinding contains an unknown capability")
    if approval["connectionRef"] != manifest["connectionRef"]:
        raise EvidenceError("approval and manifest connection references differ")
    if approval["manifestHash"] != manifest["manifestHash"] or approval["scopeHash"] != manifest["scopeHash"]:
        raise EvidenceError("approval does not bind the current manifest and scope")

    provider = _exact_fields(
        envelope["providerAuthorization"],
        "databaseValidationEvidence.providerAuthorization",
        {
            "providerId",
            "providerConfigurationHash",
            "approvalId",
            "approvalHash",
            "manifestHash",
            "connectionRef",
            "credentialAccess",
            "arbitrarySql",
            "authorized",
            "authorizationHash",
        },
        EvidenceError,
    )
    _nonempty_string(provider["providerId"], "providerAuthorization.providerId", EvidenceError)
    for field in (
        "providerConfigurationHash",
        "approvalHash",
        "manifestHash",
        "authorizationHash",
    ):
        _sha256(provider[field], f"providerAuthorization.{field}", EvidenceError)
    if (
        provider["approvalId"] != approval["approvalId"]
        or provider["approvalHash"] != approval["approvalHash"]
        or provider["manifestHash"] != manifest["manifestHash"]
        or provider["connectionRef"] != manifest["connectionRef"]
        or provider["credentialAccess"] != "provider-only"
        or provider["arbitrarySql"] is not False
        or provider["authorized"] is not True
    ):
        raise EvidenceError("database provider authorization is missing or stale")
    provider_hash_input = deepcopy(dict(provider))
    provider_hash_input.pop("authorizationHash")
    if provider["authorizationHash"] != _digest(provider_hash_input, EvidenceError):
        raise EvidenceError("provider authorization hash is invalid")

    apply_binding = _exact_fields(
        envelope["applyBinding"],
        "databaseValidationEvidence.applyBinding",
        {
            "providerId",
            "manifestHash",
            "approvalId",
            "receiptHash",
            "idempotencyKey",
            "connectionRef",
            "rolledBack",
        },
        EvidenceError,
    )
    for field in ("manifestHash", "receiptHash", "idempotencyKey"):
        _sha256(apply_binding[field], f"applyBinding.{field}", EvidenceError)
    if (
        apply_binding["providerId"] != provider["providerId"]
        or apply_binding["manifestHash"] != manifest["manifestHash"]
        or apply_binding["approvalId"] != approval["approvalId"]
        or apply_binding["idempotencyKey"] != manifest["idempotencyKey"]
        or apply_binding["connectionRef"] != manifest["connectionRef"]
        or apply_binding["rolledBack"] is not False
    ):
        raise EvidenceError("database apply binding is incomplete, stale, or rolled back")

    verification = _exact_fields(
        envelope["verificationBinding"],
        "databaseValidationEvidence.verificationBinding",
        {"manifestHash", "applyReceiptHash", "receiptHash"},
        EvidenceError,
    )
    for field in ("manifestHash", "applyReceiptHash", "receiptHash"):
        _sha256(verification[field], f"verificationBinding.{field}", EvidenceError)
    if (
        verification["manifestHash"] != manifest["manifestHash"]
        or verification["applyReceiptHash"] != apply_binding["receiptHash"]
    ):
        raise EvidenceError("database verification does not bind the current apply receipt")

    operations = envelope["operationEvidence"]
    if not isinstance(operations, list) or not operations:
        raise EvidenceError("databaseValidationEvidence.operationEvidence must not be empty")
    operation_ids: set[str] = set()
    operation_capabilities: dict[str, str] = {}
    for index, item in enumerate(operations):
        operation = _exact_fields(
            item,
            f"databaseValidationEvidence.operationEvidence[{index}]",
            {
                "operationId",
                "capability",
                "applyStatus",
                "applyEvidenceHash",
                "verificationStatus",
                "verificationEvidenceHash",
            },
            EvidenceError,
        )
        operation_id = _nonempty_string(
            operation["operationId"], f"operationEvidence[{index}].operationId", EvidenceError
        )
        if operation_id in operation_ids:
            raise EvidenceError("database operation evidence contains duplicate IDs")
        operation_ids.add(operation_id)
        capability = operation["capability"]
        if capability not in _DATABASE_CAPABILITY_SET or capability not in database_capabilities:
            raise EvidenceError("database operation evidence exceeds the Task capabilities")
        operation_capabilities[operation_id] = capability
        if operation["applyStatus"] not in {"applied", "unchanged"}:
            raise EvidenceError("database operation was not completely applied")
        if operation["verificationStatus"] != "verified":
            raise EvidenceError("database operation was not independently verified")
        _sha256(operation["applyEvidenceHash"], "operation applyEvidenceHash", EvidenceError)
        _sha256(
            operation["verificationEvidenceHash"],
            "operation verificationEvidenceHash",
            EvidenceError,
        )

    capability_report = _mapping(
        envelope["capabilityReport"], "databaseValidationEvidence.capabilityReport", EvidenceError
    )
    if set(capability_report) != _DATABASE_CAPABILITY_SET:
        raise EvidenceError("database capability report must contain exactly all nine categories")
    report_operation_ids: set[str] = set()
    for capability in _DATABASE_CAPABILITIES:
        item = _exact_fields(
            capability_report[capability],
            f"capabilityReport.{capability}",
            {
                "permission",
                "status",
                "operationIds",
                "appliedOperationIds",
                "verifiedOperationIds",
                "applied",
                "verified",
                "partial",
            },
            EvidenceError,
        )
        permission = item["permission"]
        if permission not in _DATABASE_POLICIES:
            raise EvidenceError("capability report permission is invalid")
        operation_list = _string_list(
            item["operationIds"],
            f"capabilityReport.{capability}.operationIds",
            EvidenceError,
            allow_empty=True,
        )
        applied_list = _string_list(
            item["appliedOperationIds"],
            f"capabilityReport.{capability}.appliedOperationIds",
            EvidenceError,
            allow_empty=True,
        )
        verified_list = _string_list(
            item["verifiedOperationIds"],
            f"capabilityReport.{capability}.verifiedOperationIds",
            EvidenceError,
            allow_empty=True,
        )
        if any(operation_capabilities.get(operation_id) != capability for operation_id in operation_list):
            raise EvidenceError("capability report operation IDs do not match operation evidence")
        report_operation_ids.update(operation_list)
        expected_permission = (
            "approval-required" if capability in database_capabilities else "denied"
        )
        if permission != expected_permission:
            raise EvidenceError("capability report permission differs from the Task")
        if permission == "denied":
            expected = ("denied", [], [], [], False, False, False)
        elif operation_list:
            expected = (
                "verified",
                operation_list,
                operation_list,
                operation_list,
                True,
                True,
                False,
            )
        else:
            expected = ("not_requested", [], [], [], False, False, False)
        actual = (
            item["status"],
            operation_list,
            applied_list,
            verified_list,
            item["applied"],
            item["verified"],
            item["partial"],
        )
        if actual != expected:
            raise EvidenceError("capability report contains partial or inconsistent completion")
    if report_operation_ids != operation_ids:
        raise EvidenceError("capability report does not cover every database operation")

    supplied_hash = _sha256(
        envelope["evidenceHash"], "databaseValidationEvidence.evidenceHash", EvidenceError
    )
    hash_input = deepcopy(dict(envelope))
    hash_input.pop("evidenceHash")
    if supplied_hash != _digest(hash_input, EvidenceError):
        raise EvidenceError("databaseValidationEvidence evidenceHash is invalid")
    return deepcopy(dict(envelope))


def _review_invocation_payload(package: Mapping[str, Any]) -> dict[str, Any]:
    fields = (
        "schemaVersion",
        "taskId",
        "definitionHash",
        "baseSha",
        "productHash",
        "diffHash",
        "executorContextId",
        "validatorContextId",
        "trackedProductBeforeHash",
        "executionRole",
        "databaseMode",
        "databaseCapabilities",
        "databaseScopes",
        "requiresApproval",
        "databaseValidationEvidence",
        "frozenTask",
        "scopeFiles",
        "acceptanceCriteria",
        "checks",
        "architectureReviewBinding",
        "consecutiveRetryCount",
        "retryClosure",
        "validatorPolicy",
    )
    return {field: deepcopy(package[field]) for field in fields}


def _validate_retry_dimension(
    value: Any,
    *,
    name: str,
    required_entry_fields: set[str],
) -> dict[str, Any]:
    dimension = _mapping(value, name, EvidenceError)
    if set(dimension) != {"applicability", "reason", "entries"}:
        raise EvidenceError(f"{name} contains unsupported fields")
    applicability = dimension.get("applicability")
    if applicability not in {"applicable", "not-applicable"}:
        raise EvidenceError(f"{name}.applicability is invalid")
    entries = dimension.get("entries")
    if not isinstance(entries, list):
        raise EvidenceError(f"{name}.entries must be an array")
    reason = dimension.get("reason")
    if applicability == "not-applicable":
        _nonempty_string(reason, f"{name}.reason", EvidenceError)
        if entries:
            raise EvidenceError(f"{name} not-applicable entries must be empty")
    else:
        if reason is not None:
            raise EvidenceError(f"{name}.reason must be null when applicable")
        if not entries:
            raise EvidenceError(f"{name}.entries must be non-empty when applicable")
    normalized_entries: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        entry_object = _mapping(entry, f"{name}.entries[{index}]", EvidenceError)
        expected_fields = required_entry_fields | {"evidenceRefs"}
        if set(entry_object) != expected_fields:
            raise EvidenceError(f"{name}.entries[{index}] contains unsupported fields")
        for field in required_entry_fields:
            _nonempty_string(
                entry_object.get(field),
                f"{name}.entries[{index}].{field}",
                EvidenceError,
            )
        _string_list(
            entry_object.get("evidenceRefs"),
            f"{name}.entries[{index}].evidenceRefs",
            EvidenceError,
        )
        normalized_entries.append(deepcopy(dict(entry_object)))
    return {
        "applicability": applicability,
        "reason": reason,
        "entries": normalized_entries,
    }


def _validate_retry_closure(
    value: Any,
    *,
    consecutive_retry_count: int,
    acceptance_count: int,
    check_ids: set[str],
) -> dict[str, Any] | None:
    if isinstance(consecutive_retry_count, bool) or not isinstance(
        consecutive_retry_count, int
    ) or consecutive_retry_count < 0:
        raise EvidenceError("consecutiveRetryCount must be a non-negative integer")
    if consecutive_retry_count < 2:
        if value is not None:
            raise EvidenceError(
                "retryClosure is allowed only after the second consecutive RETRY"
            )
        return None
    if value is None:
        raise EvidenceError(
            "second consecutive RETRY requires a root-cause closure before resubmission"
        )

    closure = _mapping(value, "retryClosure", EvidenceError)
    required = {
        "rootCauseAudit",
        "acceptanceMatrix",
        "businessEntryTrace",
        "roleStateMatrix",
        "samePatternScan",
        "reviewItemRepairs",
        "remainingRisks",
    }
    if set(closure) != required:
        raise EvidenceError("retryClosure contains unsupported or missing fields")

    audit = _mapping(closure["rootCauseAudit"], "rootCauseAudit", EvidenceError)
    if set(audit) != {
        "failurePattern",
        "rootCauses",
        "whyPriorReviewMissed",
        "systemicFix",
    }:
        raise EvidenceError("rootCauseAudit contains unsupported or missing fields")
    _nonempty_string(audit.get("failurePattern"), "rootCauseAudit.failurePattern", EvidenceError)
    _string_list(audit.get("rootCauses"), "rootCauseAudit.rootCauses", EvidenceError)
    _nonempty_string(
        audit.get("whyPriorReviewMissed"),
        "rootCauseAudit.whyPriorReviewMissed",
        EvidenceError,
    )
    _nonempty_string(audit.get("systemicFix"), "rootCauseAudit.systemicFix", EvidenceError)

    matrix = closure["acceptanceMatrix"]
    if not isinstance(matrix, list) or not matrix:
        raise EvidenceError("retryClosure.acceptanceMatrix must be a non-empty array")
    covered: set[int] = set()
    normalized_matrix: list[dict[str, Any]] = []
    for position, item in enumerate(matrix):
        item_object = _mapping(
            item, f"retryClosure.acceptanceMatrix[{position}]", EvidenceError
        )
        if set(item_object) != {"index", "implementationRefs", "verificationRefs"}:
            raise EvidenceError("retryClosure acceptance item contains unsupported fields")
        criterion_index = item_object.get("index")
        if isinstance(criterion_index, bool) or not isinstance(criterion_index, int):
            raise EvidenceError("retryClosure acceptance index must be an integer")
        if criterion_index < 0 or criterion_index >= acceptance_count or criterion_index in covered:
            raise EvidenceError("retryClosure acceptance index is duplicate or out of range")
        implementation_refs = _string_list(
            item_object.get("implementationRefs"),
            "retryClosure.acceptanceMatrix.implementationRefs",
            EvidenceError,
        )
        verification_refs = _string_list(
            item_object.get("verificationRefs"),
            "retryClosure.acceptanceMatrix.verificationRefs",
            EvidenceError,
        )
        if not set(verification_refs) <= check_ids:
            raise EvidenceError("retryClosure acceptance item references unknown checks")
        covered.add(criterion_index)
        normalized_matrix.append(
            {
                "index": criterion_index,
                "implementationRefs": implementation_refs,
                "verificationRefs": verification_refs,
            }
        )
    if covered != set(range(acceptance_count)):
        raise EvidenceError("retryClosure must rebuild the complete acceptance matrix")

    business_trace = _validate_retry_dimension(
        closure["businessEntryTrace"],
        name="retryClosure.businessEntryTrace",
        required_entry_fields={"actor", "action", "inputState", "outputState"},
    )
    role_matrix = _validate_retry_dimension(
        closure["roleStateMatrix"],
        name="retryClosure.roleStateMatrix",
        required_entry_fields={"role", "state", "action", "expectedOutcome"},
    )

    same_pattern_scan = closure["samePatternScan"]
    if not isinstance(same_pattern_scan, list) or not same_pattern_scan:
        raise EvidenceError("retryClosure.samePatternScan must be a non-empty array")
    normalized_scan: list[dict[str, Any]] = []
    for index, item in enumerate(same_pattern_scan):
        item_object = _mapping(item, f"samePatternScan[{index}]", EvidenceError)
        if set(item_object) != {"surface", "result", "evidenceRefs"}:
            raise EvidenceError("samePatternScan item contains unsupported fields")
        _nonempty_string(item_object.get("surface"), "samePatternScan.surface", EvidenceError)
        if item_object.get("result") not in {"clear", "repaired"}:
            raise EvidenceError("samePatternScan.result must be clear or repaired")
        _string_list(item_object.get("evidenceRefs"), "samePatternScan.evidenceRefs", EvidenceError)
        normalized_scan.append(deepcopy(dict(item_object)))

    repairs = closure["reviewItemRepairs"]
    if not isinstance(repairs, list) or not repairs:
        raise EvidenceError("retryClosure.reviewItemRepairs must be a non-empty array")
    normalized_repairs: list[dict[str, Any]] = []
    for index, item in enumerate(repairs):
        item_object = _mapping(item, f"reviewItemRepairs[{index}]", EvidenceError)
        if set(item_object) != {"reviewItemRef", "repairEvidenceRefs"}:
            raise EvidenceError("reviewItemRepairs item contains unsupported fields")
        _nonempty_string(item_object.get("reviewItemRef"), "reviewItemRepairs.reviewItemRef", EvidenceError)
        _string_list(
            item_object.get("repairEvidenceRefs"),
            "reviewItemRepairs.repairEvidenceRefs",
            EvidenceError,
        )
        normalized_repairs.append(deepcopy(dict(item_object)))

    remaining_risks = _string_list(
        closure["remainingRisks"],
        "retryClosure.remainingRisks",
        EvidenceError,
        allow_empty=True,
    )
    return {
        "rootCauseAudit": deepcopy(dict(audit)),
        "acceptanceMatrix": sorted(normalized_matrix, key=lambda item: item["index"]),
        "businessEntryTrace": business_trace,
        "roleStateMatrix": role_matrix,
        "samePatternScan": normalized_scan,
        "reviewItemRepairs": normalized_repairs,
        "remainingRisks": remaining_risks,
    }


def build_review_package(
    task: Mapping[str, Any],
    base_sha: str,
    product_hash: str,
    diff_hash: str,
    checks: Sequence[Mapping[str, Any]],
    *,
    executor_context_id: str,
    validator_context_id: str,
    database_validation_evidence: Mapping[str, Any] | None = None,
    consecutive_retry_count: int = 0,
    retry_closure: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an immutable package for a new-context read-only Validator."""

    normalized_task = _validate_task(task)
    base = _nonempty_string(base_sha, "base_sha", EvidenceError)
    if not _GIT_SHA_RE.fullmatch(base):
        raise EvidenceError("base_sha must be a full Git object ID")
    product = _sha256(product_hash, "product_hash", EvidenceError)
    diff = _sha256(diff_hash, "diff_hash", EvidenceError)
    executor_context = _nonempty_string(
        executor_context_id, "executor_context_id", EvidenceError
    )
    validator_context = _nonempty_string(
        validator_context_id, "validator_context_id", EvidenceError
    )
    if executor_context == validator_context:
        raise EvidenceError("Validator context must differ from Executor context")
    normalized_checks = _validated_checks(checks)
    normalized_retry_closure = _validate_retry_closure(
        retry_closure,
        consecutive_retry_count=consecutive_retry_count,
        acceptance_count=len(normalized_task["acceptanceCriteria"]),
        check_ids={check["id"] for check in normalized_checks},
    )
    database_evidence = _validate_database_validation_evidence(
        database_validation_evidence,
        execution_role=normalized_task["executionRole"],
        task_id=normalized_task["id"],
        definition_hash=normalized_task["definitionHash"],
        database_mode=normalized_task["databaseMode"],
        database_capabilities=normalized_task["databaseCapabilities"],
        database_scopes=normalized_task["databaseScopes"],
        requires_approval=normalized_task["requiresApproval"],
    )
    architecture_binding = _architecture_review_binding(
        normalized_task,
        normalized_checks,
        consecutive_retry_count=consecutive_retry_count,
    )
    package: dict[str, Any] = {
        "schemaVersion": 1,
        "taskId": normalized_task["id"],
        "definitionHash": normalized_task["definitionHash"],
        "baseSha": base,
        "productHash": product,
        "diffHash": diff,
        "executorContextId": executor_context,
        "validatorContextId": validator_context,
        "trackedProductBeforeHash": product,
        "executionRole": normalized_task["executionRole"],
        "databaseMode": normalized_task["databaseMode"],
        "databaseCapabilities": deepcopy(normalized_task["databaseCapabilities"]),
        "databaseScopes": deepcopy(normalized_task["databaseScopes"]),
        "requiresApproval": normalized_task["requiresApproval"],
        "databaseValidationEvidence": database_evidence,
        "frozenTask": deepcopy(normalized_task),
        "scopeFiles": deepcopy(normalized_task["scopeFiles"]),
        "acceptanceCriteria": [
            {"index": index, "criterion": criterion}
            for index, criterion in enumerate(normalized_task["acceptanceCriteria"])
        ],
        "checks": normalized_checks,
        "architectureReviewBinding": architecture_binding,
        "consecutiveRetryCount": consecutive_retry_count,
        "retryClosure": normalized_retry_closure,
        "validatorPolicy": {
            "isolatedContext": True,
            "productSourceReadOnly": True,
            "committed": False,
            "reviewMode": "evidence-led-adversarial",
            "fullAcceptanceSweep": True,
            "architectureLogicSweep": True,
            "confirmationBiasGuard": True,
            "findingEvidenceRequired": True,
            "businessEntrySweep": True,
            "roleStatePermissionSweep": True,
            "retryClosureGate": True,
        },
    }
    package["validatorInvocationHash"] = _digest(
        _review_invocation_payload(package), EvidenceError
    )
    package["packageHash"] = _digest(package, EvidenceError)
    return package


def _validate_review_package(package: Mapping[str, Any]) -> dict[str, Any]:
    package_object = _mapping(package, "review package", EvidenceError)
    required = {
        "schemaVersion",
        "taskId",
        "definitionHash",
        "baseSha",
        "productHash",
        "diffHash",
        "executorContextId",
        "validatorContextId",
        "trackedProductBeforeHash",
        "validatorInvocationHash",
        "executionRole",
        "databaseMode",
        "databaseCapabilities",
        "databaseScopes",
        "requiresApproval",
        "databaseValidationEvidence",
        "frozenTask",
        "scopeFiles",
        "acceptanceCriteria",
        "checks",
        "architectureReviewBinding",
        "consecutiveRetryCount",
        "retryClosure",
        "validatorPolicy",
        "packageHash",
    }
    missing = sorted(required - set(package_object))
    if missing:
        raise EvidenceError(f"review package is missing required fields: {missing}")
    unknown = sorted(set(package_object) - required)
    if unknown:
        raise EvidenceError(f"review package contains unsupported fields: {unknown}")
    if package_object["schemaVersion"] != 1:
        raise EvidenceError("review package schemaVersion must be 1")
    supplied_hash = _sha256(package_object["packageHash"], "packageHash", EvidenceError)
    hash_input = deepcopy(dict(package_object))
    hash_input.pop("packageHash", None)
    if supplied_hash != _digest(hash_input, EvidenceError):
        raise EvidenceError("review package hash is invalid")
    _nonempty_string(package_object["taskId"], "taskId", EvidenceError)
    _sha256(package_object["definitionHash"], "definitionHash", EvidenceError)
    if not isinstance(package_object["baseSha"], str) or not _GIT_SHA_RE.fullmatch(
        package_object["baseSha"]
    ):
        raise EvidenceError("baseSha must be a full Git object ID")
    for field in (
        "productHash",
        "diffHash",
        "trackedProductBeforeHash",
        "validatorInvocationHash",
    ):
        _sha256(package_object[field], field, EvidenceError)
    for field in ("executorContextId", "validatorContextId"):
        _nonempty_string(package_object[field], field, EvidenceError)
    if package_object["executorContextId"] == package_object["validatorContextId"]:
        raise EvidenceError("review package reuses the Executor context for validation")
    if package_object["trackedProductBeforeHash"] != package_object["productHash"]:
        raise EvidenceError("tracked product before validation must equal productHash")
    expected_invocation = _digest(_review_invocation_payload(package_object), EvidenceError)
    if package_object["validatorInvocationHash"] != expected_invocation:
        raise EvidenceError("review package validatorInvocationHash is invalid")
    try:
        _validate_database_execution_contract(package_object, mission=False)
    except MissionError as exc:
        raise EvidenceError(f"invalid review package database contract: {exc}") from exc
    normalized_database_evidence = _validate_database_validation_evidence(
        package_object["databaseValidationEvidence"],
        execution_role=package_object["executionRole"],
        task_id=package_object["taskId"],
        definition_hash=package_object["definitionHash"],
        database_mode=package_object["databaseMode"],
        database_capabilities=package_object["databaseCapabilities"],
        database_scopes=package_object["databaseScopes"],
        requires_approval=package_object["requiresApproval"],
    )
    if normalized_database_evidence != package_object["databaseValidationEvidence"]:
        raise EvidenceError("databaseValidationEvidence is not canonical")
    try:
        frozen_task = _validate_task(package_object["frozenTask"])
    except MissionError as exc:
        raise EvidenceError(f"frozenTask is not a valid frozen task: {exc}") from exc
    expected_task_projection = {
        "taskId": frozen_task["id"],
        "definitionHash": frozen_task["definitionHash"],
        "executionRole": frozen_task["executionRole"],
        "databaseMode": frozen_task["databaseMode"],
        "databaseCapabilities": frozen_task["databaseCapabilities"],
        "databaseScopes": frozen_task["databaseScopes"],
        "requiresApproval": frozen_task["requiresApproval"],
        "scopeFiles": frozen_task["scopeFiles"],
        "acceptanceCriteria": [
            {"index": index, "criterion": criterion}
            for index, criterion in enumerate(frozen_task["acceptanceCriteria"])
        ],
    }
    actual_task_projection = {
        "taskId": package_object["taskId"],
        "definitionHash": package_object["definitionHash"],
        "executionRole": package_object["executionRole"],
        "databaseMode": package_object["databaseMode"],
        "databaseCapabilities": package_object["databaseCapabilities"],
        "databaseScopes": package_object["databaseScopes"],
        "requiresApproval": package_object["requiresApproval"],
        "scopeFiles": package_object["scopeFiles"],
        "acceptanceCriteria": package_object["acceptanceCriteria"],
    }
    if actual_task_projection != expected_task_projection:
        raise EvidenceError("review package task projection drifted from frozenTask")
    package_scope_files = _string_list(
        package_object["scopeFiles"], "scopeFiles", EvidenceError, paths=True
    )
    _validate_scope_files_for_role(
        package_object["executionRole"], package_scope_files, EvidenceError
    )
    normalized_checks = _validated_checks(package_object["checks"])
    if normalized_checks != package_object["checks"]:
        raise EvidenceError("review package check identifiers are not canonical")
    expected_architecture_binding = _architecture_review_binding(
        frozen_task,
        normalized_checks,
        consecutive_retry_count=package_object["consecutiveRetryCount"],
    )
    normalized_architecture_binding = _validate_architecture_review_binding(
        package_object["architectureReviewBinding"],
        checks=normalized_checks,
    )
    if normalized_architecture_binding != package_object["architectureReviewBinding"]:
        raise EvidenceError("architectureReviewBinding is not canonical")
    if normalized_architecture_binding != expected_architecture_binding:
        raise EvidenceError("architectureReviewBinding drifted from frozenTask")
    normalized_retry_closure = _validate_retry_closure(
        package_object["retryClosure"],
        consecutive_retry_count=package_object["consecutiveRetryCount"],
        acceptance_count=len(package_object["acceptanceCriteria"]),
        check_ids={check["id"] for check in normalized_checks},
    )
    if normalized_retry_closure != package_object["retryClosure"]:
        raise EvidenceError("retryClosure is not canonical")
    criteria = package_object["acceptanceCriteria"]
    if not isinstance(criteria, list) or not criteria:
        raise EvidenceError("acceptanceCriteria must be a non-empty array")
    for expected_index, criterion in enumerate(criteria):
        criterion_object = _mapping(criterion, "acceptance criterion", EvidenceError)
        if set(criterion_object) != {"index", "criterion"}:
            raise EvidenceError("acceptance criterion contains unsupported fields")
        if criterion_object.get("index") != expected_index:
            raise EvidenceError("acceptance criterion indexes must be contiguous from zero")
        _nonempty_string(criterion_object.get("criterion"), "acceptance criterion", EvidenceError)
    policy = _mapping(package_object["validatorPolicy"], "validatorPolicy", EvidenceError)
    if policy != {
        "isolatedContext": True,
        "productSourceReadOnly": True,
        "committed": False,
        "reviewMode": "evidence-led-adversarial",
        "fullAcceptanceSweep": True,
        "architectureLogicSweep": True,
        "confirmationBiasGuard": True,
        "findingEvidenceRequired": True,
        "businessEntrySweep": True,
        "roleStatePermissionSweep": True,
        "retryClosureGate": True,
    }:
        raise EvidenceError(
            "validatorPolicy must require isolated evidence-led adversarial review"
        )
    return deepcopy(dict(package_object))


def validate_review_package(package: Mapping[str, Any]) -> dict[str, Any]:
    """Public closed validator for serialized review packages."""

    return _validate_review_package(package)


def _validate_acceptance(
    acceptance: Any,
    package: Mapping[str, Any],
) -> dict[int, dict[str, Any]]:
    if not isinstance(acceptance, list) or not acceptance:
        raise EvidenceError("verdict.acceptance must be a non-empty array")
    known_evidence = {check["id"] for check in package["checks"]}
    by_index: dict[int, dict[str, Any]] = {}
    for item in acceptance:
        item_object = _mapping(item, "verdict acceptance item", EvidenceError)
        if set(item_object) != {"index", "status", "evidenceRefs"}:
            raise EvidenceError("verdict acceptance item contains unsupported fields")
        index = item_object.get("index")
        if isinstance(index, bool) or not isinstance(index, int):
            raise EvidenceError("acceptance index must be an integer")
        if index < 0 or index >= len(package["acceptanceCriteria"]) or index in by_index:
            raise EvidenceError("acceptance index is duplicate or out of range")
        status = item_object.get("status")
        if status not in _AC_STATUSES:
            raise EvidenceError("acceptance status is invalid")
        refs = _string_list(
            item_object.get("evidenceRefs"),
            "acceptance.evidenceRefs",
            EvidenceError,
        )
        if not set(refs) <= known_evidence:
            raise EvidenceError("acceptance item references unknown evidence")
        by_index[index] = deepcopy(dict(item_object))
    return by_index


def _validate_review_items(items: Any, package: Mapping[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        raise EvidenceError("verdict.reviewItems must be an array")
    known_evidence = {check["id"] for check in package["checks"]}
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        item_object = _mapping(item, f"reviewItems[{index}]", EvidenceError)
        allowed = {
            "severity",
            "file",
            "line",
            "problem",
            "codeEvidence",
            "reproductionOrReasoning",
            "evidenceRefs",
            "fixDirection",
            "acceptanceCheck",
        }
        unknown = sorted(set(item_object) - allowed)
        if unknown:
            raise EvidenceError(f"reviewItems[{index}] contains unsupported fields: {unknown}")
        for field in (
            "problem",
            "codeEvidence",
            "reproductionOrReasoning",
            "fixDirection",
            "acceptanceCheck",
        ):
            _nonempty_string(item_object.get(field), f"reviewItems[{index}].{field}", EvidenceError)
        refs = _string_list(
            item_object.get("evidenceRefs"),
            f"reviewItems[{index}].evidenceRefs",
            EvidenceError,
        )
        if not set(refs) <= known_evidence:
            raise EvidenceError("review item references unknown evidence")
        severity = item_object.get("severity")
        if severity is not None and severity not in _REVIEW_SEVERITIES:
            raise EvidenceError("review item severity is invalid")
        normalized.append(deepcopy(dict(item_object)))
    return normalized


def validate_verdict(
    package: Mapping[str, Any],
    verdict: Mapping[str, Any],
    current_product_hash: str,
) -> dict[str, Any]:
    """Validate a structured verdict; any missing or drifting evidence fails closed."""

    normalized_package = _validate_review_package(package)
    verdict_object = dict(_mapping(verdict, "verdict", EvidenceError))
    required = {
        "verdict",
        "isolatedContext",
        "productSourceReadOnly",
        "committed",
        "taskId",
        "definitionHash",
        "baseSha",
        "productHash",
        "diffHash",
        "executorContextId",
        "validatorContextId",
        "trackedProductBeforeHash",
        "trackedProductAfterHash",
        "validatorInvocationHash",
        "executionRole",
        "databaseValidationEvidence",
        "architectureReviewBinding",
        "acceptance",
        "reviewItems",
    }
    missing = sorted(required - set(verdict_object))
    if missing == ["architectureReviewBinding"] and normalized_package[
        "architectureReviewBinding"
    ]["applicability"] == "legacy-omitted":
        verdict_object["architectureReviewBinding"] = deepcopy(
            normalized_package["architectureReviewBinding"]
        )
        missing = []
    if missing:
        raise EvidenceError(f"verdict is missing required fields: {missing}")
    optional = {"deferredReason", "hardBlocker", "blockingCategory", "blockingReason"}
    unknown = sorted(set(verdict_object) - required - optional)
    if unknown:
        raise EvidenceError(f"verdict contains unsupported fields: {unknown}")
    decision = verdict_object["verdict"]
    if decision not in _REVIEW_STATUSES:
        raise EvidenceError("verdict value is invalid")
    if verdict_object["isolatedContext"] is not True:
        raise EvidenceError("Validator must run in a new isolated context")
    if verdict_object["productSourceReadOnly"] is not True:
        raise EvidenceError("Validator product access must be read-only")
    if verdict_object["committed"] is not False:
        raise EvidenceError("review must occur before the product commit")

    bindings = {
        "taskId": normalized_package["taskId"],
        "definitionHash": normalized_package["definitionHash"],
        "baseSha": normalized_package["baseSha"],
        "productHash": normalized_package["productHash"],
        "diffHash": normalized_package["diffHash"],
        "executorContextId": normalized_package["executorContextId"],
        "validatorContextId": normalized_package["validatorContextId"],
        "trackedProductBeforeHash": normalized_package["trackedProductBeforeHash"],
        "validatorInvocationHash": normalized_package["validatorInvocationHash"],
        "executionRole": normalized_package["executionRole"],
        "databaseValidationEvidence": normalized_package[
            "databaseValidationEvidence"
        ],
        "architectureReviewBinding": normalized_package["architectureReviewBinding"],
    }
    for field, expected in bindings.items():
        if verdict_object.get(field) != expected:
            raise EvidenceError(f"verdict {field} does not match the review package")
    current = _sha256(current_product_hash, "current_product_hash", EvidenceError)
    if current != normalized_package["productHash"]:
        raise EvidenceError("product source changed after the review package was built")
    if verdict_object["executorContextId"] == verdict_object["validatorContextId"]:
        raise EvidenceError("Validator and Executor context IDs must differ")
    if verdict_object["trackedProductAfterHash"] != normalized_package["productHash"]:
        raise EvidenceError("tracked product changed during Validator execution")
    if verdict_object["trackedProductBeforeHash"] != verdict_object["trackedProductAfterHash"]:
        raise EvidenceError("Validator must observe an unchanged tracked product")

    acceptance = _validate_acceptance(verdict_object["acceptance"], normalized_package)
    review_items = _validate_review_items(verdict_object["reviewItems"], normalized_package)
    all_criteria = set(range(len(normalized_package["acceptanceCriteria"])))

    if decision == "PASS":
        if set(acceptance) != all_criteria:
            raise EvidenceError("PASS must cover every acceptance criterion exactly once")
        if any(item["status"] != "pass" for item in acceptance.values()):
            raise EvidenceError("PASS cannot contain a failed or skipped acceptance criterion")
        if review_items:
            raise EvidenceError("PASS cannot contain review items")
        if any(check["exitCode"] != 0 for check in normalized_package["checks"]):
            raise EvidenceError("non-zero checks cannot be overridden by a PASS verdict")
        architecture_binding = normalized_package["architectureReviewBinding"]
        if architecture_binding["applicability"] == "applicable":
            required_architecture_check_ids = set(architecture_binding["positiveCheckIds"]) | set(
                architecture_binding["negativeCheckIds"]
            )
            checks_by_id = {check["id"]: check for check in normalized_package["checks"]}
            if not required_architecture_check_ids:
                raise EvidenceError("PASS requires architecture invariant check receipts")
            if any(
                checks_by_id[check_id]["exitCode"] != 0
                for check_id in required_architecture_check_ids
            ):
                raise EvidenceError(
                    "non-zero architecture invariant checks cannot be overridden by PASS"
                )
    elif decision == "RETRY":
        if not review_items:
            raise EvidenceError("RETRY requires at least one actionable review item")
        if not any(item["status"] == "fail" for item in acceptance.values()):
            raise EvidenceError("RETRY requires at least one failed acceptance criterion")
    elif decision == "DEFERRED":
        reason = verdict_object.get("deferredReason") or verdict_object.get("blockingReason")
        _nonempty_string(reason, "DEFERRED reason", EvidenceError)
        if verdict_object.get("hardBlocker") is True:
            raise EvidenceError("DEFERRED cannot claim a hard blocker")
    elif decision == "BLOCKED":
        if verdict_object.get("hardBlocker") is not True:
            raise EvidenceError("BLOCKED requires hardBlocker=true")
        _nonempty_string(verdict_object.get("blockingCategory"), "blockingCategory", EvidenceError)
        _nonempty_string(verdict_object.get("blockingReason"), "blockingReason", EvidenceError)

    return deepcopy(dict(verdict_object))


def _review_gate_decision(
    gate: str,
    *,
    allowed: bool,
    reason: str,
    review_package_hash: str | None = None,
    verdict_hash: str | None = None,
    verdict_value: str | None = None,
) -> dict[str, Any]:
    core = {
        "schemaVersion": 1,
        "allowed": allowed,
        "reason": reason,
        "reviewPackageHash": review_package_hash,
        "verdictHash": verdict_hash,
        "verdict": verdict_value,
    }
    decision = {"gate": gate, **core}
    decision["decisionHash"] = _digest(core, EvidenceError)
    return decision


def review_gate_decision(
    review_package: Mapping[str, Any] | None,
    verdict: Mapping[str, Any] | None,
    current_product_hash: str,
    *,
    gate: str = "complete",
    reviewer_available: bool = True,
) -> dict[str, Any]:
    """Return the pure fail-closed gate shared by completion, commit, and finalize.

    The function deliberately performs no persistence, dispatch, or Git action.
    Every denial is represented as a structured decision so callers cannot turn
    missing or malformed review evidence into implicit approval.
    """

    gate_name = _nonempty_string(gate, "gate", EvidenceError)
    if gate_name not in {"complete", "commit", "finalize"}:
        raise EvidenceError("review gate is unsupported")
    if reviewer_available is not True:
        return _review_gate_decision(
            gate_name,
            allowed=False,
            reason="reviewer-unavailable",
        )
    if review_package is None:
        return _review_gate_decision(
            gate_name,
            allowed=False,
            reason="missing-review-package",
        )
    if verdict is None:
        return _review_gate_decision(
            gate_name,
            allowed=False,
            reason="missing-verdict",
        )

    try:
        package_object = validate_review_package(review_package)
        verdict_object = validate_verdict(package_object, verdict, current_product_hash)
        verdict_hash = compute_verdict_hash(verdict_object)
    except EvidenceError as exc:
        return _review_gate_decision(
            gate_name,
            allowed=False,
            reason=f"invalid-evidence: {exc}",
        )

    if verdict_object["verdict"] != "PASS":
        return _review_gate_decision(
            gate_name,
            allowed=False,
            reason=f"verdict-{verdict_object['verdict'].lower()}",
            review_package_hash=package_object["packageHash"],
            verdict_hash=verdict_hash,
            verdict_value=verdict_object["verdict"],
        )
    return _review_gate_decision(
        gate_name,
        allowed=True,
        reason="validated-pass",
        review_package_hash=package_object["packageHash"],
        verdict_hash=verdict_hash,
        verdict_value="PASS",
    )


def can_complete(
    review_package: Mapping[str, Any] | None,
    verdict: Mapping[str, Any] | None,
    current_product_hash: str,
    *,
    reviewer_available: bool = True,
) -> dict[str, Any]:
    """Project the shared review gate for Task completion authority."""

    return review_gate_decision(
        review_package,
        verdict,
        current_product_hash,
        gate="complete",
        reviewer_available=reviewer_available,
    )


def can_commit(
    review_package: Mapping[str, Any] | None,
    verdict: Mapping[str, Any] | None,
    current_product_hash: str,
    *,
    reviewer_available: bool = True,
) -> dict[str, Any]:
    """Project the shared review gate for pre-Git commit authority."""

    return review_gate_decision(
        review_package,
        verdict,
        current_product_hash,
        gate="commit",
        reviewer_available=reviewer_available,
    )


def can_finalize(
    review_package: Mapping[str, Any] | None,
    verdict: Mapping[str, Any] | None,
    current_product_hash: str,
    *,
    reviewer_available: bool = True,
) -> dict[str, Any]:
    """Project the shared review gate for finalize authority."""

    return review_gate_decision(
        review_package,
        verdict,
        current_product_hash,
        gate="finalize",
        reviewer_available=reviewer_available,
    )


def recover_interrupted(status: str, head_matches: bool, scope_matches: bool) -> str:
    """Recover interrupted work without guessing across Git or scope drift."""

    if status not in _KNOWN_STATUSES:
        raise MissionError("unknown task status")
    if not isinstance(head_matches, bool) or not isinstance(scope_matches, bool):
        raise MissionError("recovery boundary checks must be boolean")
    if status not in {"building", "validating"}:
        return status
    return "deferred" if head_matches and scope_matches else "paused"


def build_recovery_envelope(
    task: Mapping[str, Any],
    *,
    interrupted_status: str,
    expected_git_head: str,
    current_git_head: str,
    expected_scope_hash: str,
    current_scope_hash: str,
    changed_paths: Sequence[str],
    review_items: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Preserve interrupted work while binding the recovery decision to drift checks."""

    normalized_task = _validate_task(task)
    expected_head = _nonempty_string(expected_git_head, "expected_git_head", EvidenceError)
    current_head = _nonempty_string(current_git_head, "current_git_head", EvidenceError)
    expected_scope = _nonempty_string(
        expected_scope_hash, "expected_scope_hash", EvidenceError
    )
    current_scope = _nonempty_string(
        current_scope_hash, "current_scope_hash", EvidenceError
    )
    paths = _string_list(
        list(changed_paths),
        "changed_paths",
        EvidenceError,
        allow_empty=True,
        paths=True,
    )
    for path in paths:
        if not any(_paths_overlap(path, scope) for scope in normalized_task["scopeFiles"]):
            raise EvidenceError("recovery changed paths exceed the frozen task scope")
    if not isinstance(review_items, list):
        raise EvidenceError("review_items must be an array")
    preserved_items: list[dict[str, Any]] = []
    for index, item in enumerate(review_items):
        item_object = _mapping(item, f"review_items[{index}]", EvidenceError)
        _canonical_bytes(item_object, EvidenceError)
        preserved_items.append(deepcopy(dict(item_object)))
    head_matches = expected_head == current_head
    scope_matches = expected_scope == current_scope
    envelope: dict[str, Any] = {
        "schemaVersion": 1,
        "taskId": normalized_task["id"],
        "definitionHash": normalized_task["definitionHash"],
        "interruptedStatus": interrupted_status,
        "recoveryStatus": recover_interrupted(
            interrupted_status, head_matches, scope_matches
        ),
        "bindings": {
            "expectedGitHead": expected_head,
            "currentGitHead": current_head,
            "headMatches": head_matches,
            "expectedScopeHash": expected_scope,
            "currentScopeHash": current_scope,
            "scopeMatches": scope_matches,
        },
        "changedPaths": paths,
        "reviewItems": preserved_items,
    }
    envelope["envelopeHash"] = _digest(envelope, EvidenceError)
    return envelope


def _paths_overlap(left: str, right: str) -> bool:
    left_parts = PurePosixPath(left).parts
    right_parts = PurePosixPath(right).parts
    shortest = min(len(left_parts), len(right_parts))
    return left_parts[:shortest] == right_parts[:shortest]


def _path_within_scope(path: str, scope: str) -> bool:
    """Return whether one exact candidate file is authorized by a Task scope."""

    if scope.endswith("/"):
        return path.startswith(scope) and path != scope
    return path == scope


def _require_sha256(value: Any, label: str) -> str:
    digest = _nonempty_string(value, label, EvidenceError)
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise EvidenceError(f"{label} must be a lowercase SHA-256")
    return digest


def _require_git_sha(value: Any, label: str) -> str:
    digest = _nonempty_string(value, label, EvidenceError)
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", digest):
        raise EvidenceError(f"{label} must be a full Git object ID")
    return digest


def _parsed_trailers(message: Any, label: str) -> dict[str, list[str]]:
    """Parse the final contiguous Git-style trailer paragraph."""

    text = _nonempty_string(message, label, EvidenceError)
    lines = text.rstrip().splitlines()
    try:
        separator = max(index for index, line in enumerate(lines) if not line.strip())
    except ValueError as exc:
        raise EvidenceError(f"{label} must have a separate trailer paragraph") from exc
    block = lines[separator + 1 :]
    if not block:
        raise EvidenceError(f"{label} trailer paragraph is empty")
    trailers: dict[str, list[str]] = {}
    for line in block:
        match = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9-]*):\s+(.+)", line)
        if match is None:
            raise EvidenceError(f"{label} contains a non-canonical trailer line")
        trailers.setdefault(match.group(1), []).append(match.group(2).strip())
    return trailers


def _require_message_bindings(
    message: Any, bindings: Sequence[str], label: str
) -> None:
    trailers = _parsed_trailers(message, label)
    for binding in bindings:
        key, expected = binding.split(": ", 1)
        if trailers.get(key) != [expected]:
            raise EvidenceError(f"{label} requires exactly one matching {key} trailer")


def compute_verdict_hash(verdict: Mapping[str, Any]) -> str:
    """Hash a validated verdict payload for commit and receipt bindings."""

    return _digest(_mapping(verdict, "verdict", EvidenceError), EvidenceError)


def build_commit_plan(
    task: Mapping[str, Any],
    change_id: str,
    receipt_id: str,
    review_package: Mapping[str, Any],
    verdict: Mapping[str, Any],
    candidate_paths: Sequence[str],
    metadata_paths: Sequence[str],
    *,
    base_sha: str,
    candidate_product_hash: str,
    candidate_diff_hash: str,
) -> dict[str, Any]:
    """Plan two disjoint commits without performing any Git operation."""

    normalized_task = _validate_task(task)
    change = _nonempty_string(change_id, "change_id", EvidenceError)
    receipt = _nonempty_string(receipt_id, "receipt_id", EvidenceError)
    base = _require_git_sha(base_sha, "base_sha")
    product = _require_sha256(candidate_product_hash, "candidate_product_hash")
    diff = _require_sha256(candidate_diff_hash, "candidate_diff_hash")
    gate_decision = _mapping(
        can_commit(review_package, verdict, product),
        "can_commit decision",
        EvidenceError,
    )
    if gate_decision.get("allowed") is not True:
        reason = _nonempty_string(
            gate_decision.get("reason"),
            "can_commit decision.reason",
            EvidenceError,
        )
        raise EvidenceError(f"commit gate denied: {reason}")
    package_object = _validate_review_package(review_package)
    verdict_object = validate_verdict(package_object, verdict, product)
    if verdict_object["verdict"] != "PASS":
        raise EvidenceError("only a validated PASS verdict can produce a commit plan")
    task_bindings = {
        "taskId": normalized_task["id"],
        "definitionHash": normalized_task["definitionHash"],
        "executionRole": normalized_task["executionRole"],
        "databaseMode": normalized_task["databaseMode"],
        "databaseCapabilities": normalized_task["databaseCapabilities"],
        "databaseScopes": normalized_task["databaseScopes"],
        "requiresApproval": normalized_task["requiresApproval"],
        "scopeFiles": normalized_task["scopeFiles"],
    }
    if any(package_object[field] != expected for field, expected in task_bindings.items()):
        raise EvidenceError("review package does not bind the frozen Task")
    if (
        package_object["baseSha"] != base
        or package_object["productHash"] != product
        or package_object["diffHash"] != diff
    ):
        raise EvidenceError("review package does not bind the commit candidate")
    verdict_hash = compute_verdict_hash(verdict_object)
    metadata = _string_list(metadata_paths, "metadata_paths", EvidenceError, paths=True)
    product_paths = _string_list(
        candidate_paths, "candidate_paths", EvidenceError, paths=True
    )
    if product_paths != sorted(product_paths) or len(product_paths) != len(set(product_paths)):
        raise EvidenceError("candidate_paths must be sorted and unique")
    authorized_scopes = deepcopy(normalized_task["scopeFiles"])
    for product_path in product_paths:
        if not any(_path_within_scope(product_path, scope) for scope in authorized_scopes):
            raise EvidenceError("candidate path is outside the Task scope")
    for product_path in product_paths:
        for metadata_path in metadata:
            if _paths_overlap(product_path, metadata_path):
                raise EvidenceError("product and control-metadata commit paths must be disjoint")

    plan: dict[str, Any] = {
        "schemaVersion": 1,
        "taskId": normalized_task["id"],
        "changeId": change,
        "definitionHash": normalized_task["definitionHash"],
        "taskScopeFiles": authorized_scopes,
        "executionRole": normalized_task["executionRole"],
        "databaseMode": normalized_task["databaseMode"],
        "requiresApproval": normalized_task["requiresApproval"],
        "receiptId": receipt,
        "reviewPackageHash": package_object["packageHash"],
        "verdictHash": verdict_hash,
        "baseSha": base,
        "candidateProductHash": product,
        "candidateDiffHash": diff,
        "commitA": {
            "kind": (
                "migration-artifact"
                if normalized_task["executionRole"] == "database-schema-executor"
                else "product"
            ),
            "paths": product_paths,
            "requiresVerdict": "PASS",
            "verdictHash": verdict_hash,
            "parentSha": base,
            "productHash": product,
            "diffHash": diff,
            "messageBindings": [
                f"Task-ID: {normalized_task['id']}",
                f"Change-ID: {change}",
                f"Receipt-ID: {receipt}",
                f"Verdict-Hash: {verdict_hash}",
            ],
        },
        "commitB": {
            "kind": "control-metadata",
            "paths": metadata,
            "dependsOn": "commitA",
            "receiptId": receipt,
            "verdictHash": verdict_hash,
            "expectedProductHash": product,
            "messageBindings": [
                f"Change-ID: {change}",
                f"Receipt-ID: {receipt}",
                f"Verdict-Hash: {verdict_hash}",
            ],
        },
    }
    plan["planHash"] = _digest(plan, EvidenceError)
    return plan


def validate_commit_evidence(
    plan: Mapping[str, Any],
    review_package: Mapping[str, Any],
    verdict: Mapping[str, Any],
    evidence: Mapping[str, Any],
    *,
    current_product_hash: str,
) -> dict[str, Any]:
    """Validate A/B commit facts without invoking or modifying Git."""

    plan_object = _mapping(plan, "commit plan", EvidenceError)
    required_plan = {
        "schemaVersion",
        "taskId",
        "changeId",
        "definitionHash",
        "taskScopeFiles",
        "executionRole",
        "databaseMode",
        "requiresApproval",
        "receiptId",
        "reviewPackageHash",
        "verdictHash",
        "baseSha",
        "candidateProductHash",
        "candidateDiffHash",
        "commitA",
        "commitB",
        "planHash",
    }
    if set(plan_object) != required_plan:
        raise EvidenceError("commit plan fields are incomplete or unsupported")
    hash_input = deepcopy(dict(plan_object))
    supplied_plan_hash = _nonempty_string(
        hash_input.pop("planHash"), "commit plan.planHash", EvidenceError
    )
    if supplied_plan_hash != _digest(hash_input, EvidenceError):
        raise EvidenceError("commit plan hash is invalid")
    package_object = _validate_review_package(review_package)
    current = _require_sha256(current_product_hash, "current_product_hash")
    gate_decision = _mapping(
        can_finalize(package_object, verdict, current),
        "can_finalize decision",
        EvidenceError,
    )
    if gate_decision.get("allowed") is not True:
        reason = _nonempty_string(
            gate_decision.get("reason"),
            "can_finalize decision.reason",
            EvidenceError,
        )
        raise EvidenceError(f"finalize gate denied: {reason}")
    verdict_object = validate_verdict(package_object, verdict, current)
    if verdict_object["verdict"] != "PASS":
        raise EvidenceError("Commit A/B evidence requires a validated PASS verdict")
    if plan_object["reviewPackageHash"] != package_object["packageHash"]:
        raise EvidenceError("commit plan reviewPackageHash does not match the package")
    if plan_object["verdictHash"] != compute_verdict_hash(verdict_object):
        raise EvidenceError("commit plan verdictHash does not match the verdict")
    package_plan_bindings = {
        "taskId": package_object["taskId"],
        "definitionHash": package_object["definitionHash"],
        "taskScopeFiles": package_object["scopeFiles"],
        "executionRole": package_object["executionRole"],
        "databaseMode": package_object["databaseMode"],
        "requiresApproval": package_object["requiresApproval"],
        "baseSha": package_object["baseSha"],
        "candidateProductHash": package_object["productHash"],
        "candidateDiffHash": package_object["diffHash"],
    }
    if any(plan_object[field] != expected for field, expected in package_plan_bindings.items()):
        raise EvidenceError("commit plan does not bind the validated review package")

    evidence_object = _exact_fields(
        evidence,
        "commit evidence",
        {"verdictHash", "commitA", "commitB"},
        EvidenceError,
    )
    if evidence_object["verdictHash"] != plan_object["verdictHash"]:
        raise EvidenceError("commit evidence verdictHash does not match the plan")
    commit_a = _exact_fields(
        evidence_object["commitA"],
        "commit evidence.commitA",
        {"sha", "parentSha", "productHash", "diffHash", "paths", "message"},
        EvidenceError,
    )
    commit_b = _exact_fields(
        evidence_object["commitB"],
        "commit evidence.commitB",
        {"sha", "parentSha", "productHash", "paths", "message", "receipt"},
        EvidenceError,
    )
    for label, commit in (("commitA", commit_a), ("commitB", commit_b)):
        _require_git_sha(commit["sha"], f"{label}.sha")
        _require_git_sha(commit["parentSha"], f"{label}.parentSha")
        _require_sha256(commit["productHash"], f"{label}.productHash")
    _require_sha256(commit_a["diffHash"], "commitA.diffHash")
    a_paths = _string_list(commit_a["paths"], "commitA.paths", EvidenceError, paths=True)
    b_paths = _string_list(commit_b["paths"], "commitB.paths", EvidenceError, paths=True)
    if a_paths != plan_object["commitA"]["paths"]:
        raise EvidenceError("Commit A paths do not match the product candidate plan")
    if b_paths != plan_object["commitB"]["paths"]:
        raise EvidenceError("Commit B must contain only the planned control metadata paths")
    if commit_a["parentSha"] != plan_object["baseSha"]:
        raise EvidenceError("Commit A parent does not match the frozen base SHA")
    if commit_a["productHash"] != plan_object["candidateProductHash"]:
        raise EvidenceError("Commit A product hash does not match the candidate")
    if commit_a["diffHash"] != plan_object["candidateDiffHash"]:
        raise EvidenceError("Commit A diff hash does not match the candidate")
    if commit_b["parentSha"] != commit_a["sha"]:
        raise EvidenceError("Commit B must be the direct child of Commit A")
    commit_a_message = _nonempty_string(
        commit_a["message"], "commitA.message", EvidenceError
    )
    commit_b_message = _nonempty_string(
        commit_b["message"], "commitB.message", EvidenceError
    )
    _require_message_bindings(
        commit_a_message, plan_object["commitA"]["messageBindings"], "Commit A message"
    )
    required_b_bindings = [
        *plan_object["commitB"]["messageBindings"],
        f"Commit-A: {commit_a['sha']}",
    ]
    _require_message_bindings(commit_b_message, required_b_bindings, "Commit B message")
    receipt = _exact_fields(
        commit_b["receipt"],
        "commit evidence.commitB.receipt",
        {
            "schemaVersion",
            "receiptId",
            "taskId",
            "changeId",
            "verdictHash",
            "productCommitSha",
            "candidateProductHash",
            "candidateDiffHash",
        },
        EvidenceError,
    )
    expected_receipt = {
        "schemaVersion": 1,
        "receiptId": plan_object["receiptId"],
        "taskId": plan_object["taskId"],
        "changeId": plan_object["changeId"],
        "verdictHash": plan_object["verdictHash"],
        "productCommitSha": commit_a["sha"],
        "candidateProductHash": plan_object["candidateProductHash"],
        "candidateDiffHash": plan_object["candidateDiffHash"],
    }
    if receipt != expected_receipt:
        raise EvidenceError("final receipt bindings do not match Commit A and the frozen plan")
    if commit_b["productHash"] != commit_a["productHash"] or current != commit_a["productHash"]:
        raise EvidenceError("product source changed between Commit A and Commit B")
    return deepcopy(dict(evidence_object))


__all__ = [
    "EvidenceError",
    "MissionError",
    "apply_environment_policy",
    "batch_continuation",
    "build_check_plan",
    "build_commit_plan",
    "build_recovery_envelope",
    "build_review_package",
    "can_commit",
    "can_complete",
    "can_finalize",
    "compute_acceptance_hash",
    "compute_contract_index_hash",
    "compute_definition_hash",
    "compute_verdict_hash",
    "contract_bundle_cache_status",
    "initialize_run_contract_bundle",
    "next_ready_task",
    "reconcile_inherited_evidence",
    "recover_interrupted",
    "review_gate_decision",
    "story_contract_refs_hash",
    "validate_commit_evidence",
    "validate_review_package",
    "validate_mission",
    "validate_verdict",
]
