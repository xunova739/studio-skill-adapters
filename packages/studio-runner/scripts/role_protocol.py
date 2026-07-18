"""Pure, fail-closed role protocol for Full Studio Runner missions.

The module does not launch agents, create a run store, write a runtime ledger,
or perform Git operations.  It only builds an immutable permission contract,
validates hash-bound role events, and projects a deterministic next state.
Provider runtime code remains the sole owner of event persistence and effects.
"""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import PurePosixPath
import re
from typing import Any, Mapping, Sequence


class RoleProtocolError(ValueError):
    """Raised when a role contract, event, action, or transition is unsafe."""


_WORKFLOW_WEIGHTS = frozenset({"lite", "standard", "full"})
_HASH = re.compile(r"^[0-9a-f]{64}$")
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
_SCHEMA_AUTHORING_CAPABILITIES = frozenset({"tables", "fields"})
_DATABASE_SCOPE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,127}$")
_SCHEMA_MANIFEST_PREFIXES = (
    ("db", "manifests"),
    ("database", "manifests"),
    (".studio", "database-manifests"),
)
_SCHEMA_FORBIDDEN_CHECK = re.compile(
    r"(?i)(?:^|\s)(?:psql|mysql|sqlcmd)(?:\s|$)|"
    r"\b(?:apply|execute-sql|database-migration-apply)\b|"
    r"\b(?:database|schema|migration|db)\s+(?:push|execute)\b"
)
_ROLE_FOR_ACTION = {
    "specify": "planner",
    "research": "researcher",
    "freeze": "planner",
    "prepare-change": "coordinator",
    "execute-one": "executor",
    "verify": "validator",
    "commit-product": "coordinator",
    "commit-metadata": "coordinator",
    "finalize": "coordinator",
}
_STATUSES_FOR_ACTION = {
    "specify": frozenset({"completed"}),
    "research": frozenset({"completed"}),
    "freeze": frozenset({"completed"}),
    "prepare-change": frozenset({"completed"}),
    # The Executor may offer a candidate, defer, or report a real blocker.  It
    # deliberately has no PASS status and no finalization action.
    "execute-one": frozenset({"candidate_ready", "DEFERRED", "BLOCKED"}),
    "verify": frozenset({"PASS", "RETRY", "DEFERRED", "BLOCKED"}),
    "commit-product": frozenset({"completed"}),
    "commit-metadata": frozenset({"completed"}),
    "finalize": frozenset({"completed"}),
}
_BASE_EVENT_KEYS = frozenset(
    {
        "schemaVersion",
        "eventId",
        "workflowWeight",
        "taskId",
        "role",
        "action",
        "status",
        "contextId",
        "inputArtifactHash",
        "paths",
        "researchQuestionIds",
        "machineChecks",
        "isolatedContext",
        "productSourceReadOnly",
        "executorContextId",
        "trackedProductBeforeHash",
        "trackedProductAfterHash",
        "executionRole",
        "databaseMode",
        "databaseCapabilities",
        "databaseScopes",
        "requiresApproval",
    }
)
_FULL_CONTRACT_KEYS = frozenset(
    {
        "schemaVersion",
        "workflowWeight",
        "taskId",
        "taskScopeFiles",
        "plannerArtifactPaths",
        "researchArtifactPaths",
        "validatorSandboxRoots",
        "validatorVerdictPaths",
        "coordinatorMetadataPaths",
        "researchQuestionIds",
        "requiredMachineChecks",
        "contextIds",
        "inputArtifactHashes",
        "roleEvents",
        "executionRole",
        "databaseMode",
        "databaseCapabilities",
        "databaseScopes",
        "requiresApproval",
    }
)


def compute_artifact_hash(payload: Any) -> str:
    """Return a canonical SHA-256 for a JSON-compatible handoff artifact."""

    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise RoleProtocolError("artifact must be canonical JSON data") from exc
    return hashlib.sha256(encoded).hexdigest()


def _require_hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _HASH.fullmatch(value):
        raise RoleProtocolError(f"{label} must be a lowercase SHA-256")
    return value


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RoleProtocolError(f"{label} must be a non-empty string")
    if value != value.strip():
        raise RoleProtocolError(f"{label} must not contain surrounding whitespace")
    return value


def _string_list(
    values: Any,
    label: str,
    *,
    required: bool = False,
) -> list[str]:
    if values is None:
        values = []
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise RoleProtocolError(f"{label} must be an array")
    normalized = [_require_text(value, f"{label} item") for value in values]
    if len(normalized) != len(set(normalized)):
        raise RoleProtocolError(f"{label} must not contain duplicates")
    if required and not normalized:
        raise RoleProtocolError(f"{label} must not be empty")
    return normalized


def _normalize_project_path(value: Any, label: str, *, root: bool = False) -> str:
    path = _require_text(value, label)
    if "\\" in path or path.startswith("/"):
        raise RoleProtocolError(f"{label} must be a project-relative POSIX path")
    stripped = path.rstrip("/") if root else path
    if not stripped or any(part in ("", ".", "..") for part in stripped.split("/")):
        raise RoleProtocolError(f"{label} contains an unsafe path segment")
    normalized = str(PurePosixPath(stripped))
    if normalized != stripped:
        raise RoleProtocolError(f"{label} must already be normalized")
    return normalized + "/" if root else normalized


def _path_list(
    values: Any,
    label: str,
    *,
    required: bool = False,
    root: bool = False,
) -> list[str]:
    raw = _string_list(values, label, required=required)
    paths = [
        _normalize_project_path(value, f"{label} item", root=root) for value in raw
    ]
    if len(paths) != len(set(paths)):
        raise RoleProtocolError(f"{label} must not contain normalized duplicates")
    return paths


def _is_under_root(path: str, root: str) -> bool:
    return path.startswith(root)


def _database_scope_list(values: Any, label: str) -> list[str]:
    scopes = _string_list(values, label)
    if any(not _DATABASE_SCOPE.fullmatch(scope) for scope in scopes):
        raise RoleProtocolError(f"{label} contains an unsafe database scope")
    return scopes


def _is_schema_manifest_path(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return path.endswith(".json") and any(
        parts[: len(prefix)] == prefix for prefix in _SCHEMA_MANIFEST_PREFIXES
    )


def _normalize_execution_contract(
    *,
    execution_role: Any,
    database_mode: Any,
    database_capabilities: Any,
    database_scopes: Any,
    requires_approval: Any,
    task_scope_files: Sequence[str],
    required_machine_checks: Sequence[str],
) -> dict[str, Any]:
    if execution_role not in _EXECUTION_ROLES:
        raise RoleProtocolError("executionRole is invalid")
    if not isinstance(requires_approval, bool):
        raise RoleProtocolError("requiresApproval must be boolean")
    capabilities = _string_list(
        database_capabilities, "databaseCapabilities"
    )
    if not set(capabilities) <= _DATABASE_CAPABILITIES:
        raise RoleProtocolError("databaseCapabilities contains an unknown capability")
    scopes = _database_scope_list(database_scopes, "databaseScopes")
    if execution_role == "code-executor":
        if (
            database_mode != "none"
            or capabilities
            or scopes
            or requires_approval
        ):
            raise RoleProtocolError(
                "code-executor must have no database capability or approval"
            )
    else:
        if database_mode != "migration-provider":
            raise RoleProtocolError(
                "database-schema-executor requires databaseMode=migration-provider"
            )
        if (
            not capabilities
            or not set(capabilities) <= _SCHEMA_AUTHORING_CAPABILITIES
            or not scopes
            or requires_approval is not True
        ):
            raise RoleProtocolError(
                "database-schema-executor exceeds the approved create-table/add-field contract"
            )
        if any(not _is_schema_manifest_path(path) for path in task_scope_files):
            raise RoleProtocolError(
                "database-schema-executor may write structured manifest JSON only"
            )
        if any(_SCHEMA_FORBIDDEN_CHECK.search(command) for command in required_machine_checks):
            raise RoleProtocolError(
                "database-schema-executor cannot execute SQL or apply a migration"
            )
    return {
        "executionRole": execution_role,
        "databaseMode": database_mode,
        "databaseCapabilities": sorted(capabilities),
        "databaseScopes": sorted(scopes),
        "requiresApproval": requires_approval,
    }


def _assert_product_disjoint(contract: Mapping[str, Any]) -> None:
    product = set(contract["taskScopeFiles"])
    exact_control_paths: set[str] = set()
    for key in (
        "plannerArtifactPaths",
        "researchArtifactPaths",
        "validatorVerdictPaths",
        "coordinatorMetadataPaths",
    ):
        exact_control_paths.update(contract[key])
    overlap = product.intersection(exact_control_paths)
    if overlap:
        raise RoleProtocolError(
            "Task product scope must be disjoint from role control outputs"
        )
    for path in product:
        if any(_is_under_root(path, root) for root in contract["validatorSandboxRoots"]):
            raise RoleProtocolError(
                "Task product scope must not be inside a Validator sandbox"
            )


def _expected_actions(research_question_ids: Sequence[str]) -> list[str]:
    actions = ["specify"]
    if research_question_ids:
        actions.append("research")
    actions.extend(
        [
            "freeze",
            "prepare-change",
            "execute-one",
            "verify",
            "commit-product",
            "commit-metadata",
            "finalize",
        ]
    )
    return actions


def _derive_role_events(contract: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "taskId": contract["taskId"],
            "role": _ROLE_FOR_ACTION[action],
            "action": action,
            "status": "planned",
            "contextId": contract["contextIds"][_ROLE_FOR_ACTION[action]],
            "inputArtifactHash": contract["inputArtifactHashes"][action],
            "executionRole": contract["executionRole"],
            "databaseMode": contract["databaseMode"],
            "databaseCapabilities": list(contract["databaseCapabilities"]),
            "databaseScopes": list(contract["databaseScopes"]),
            "requiresApproval": contract["requiresApproval"],
        }
        for action in _expected_actions(contract["researchQuestionIds"])
    ]


def build_role_contract(
    workflow_weight: str,
    *,
    task_id: str | None = None,
    task_scope_files: Sequence[str] | None = None,
    planner_artifact_paths: Sequence[str] | None = None,
    research_artifact_paths: Sequence[str] | None = None,
    validator_sandbox_roots: Sequence[str] | None = None,
    validator_verdict_paths: Sequence[str] | None = None,
    coordinator_metadata_paths: Sequence[str] | None = None,
    research_question_ids: Sequence[str] | None = None,
    required_machine_checks: Sequence[str] | None = None,
    context_ids: Mapping[str, str] | None = None,
    input_artifact_hashes: Mapping[str, str] | None = None,
    execution_role: str | None = None,
    database_mode: str | None = None,
    database_capabilities: Sequence[str] | None = None,
    database_scopes: Sequence[str] | None = None,
    requires_approval: bool | None = None,
) -> dict[str, Any]:
    """Build the immutable role contract for one workflow-weight decision.

    Lite and Standard deliberately return only an empty role projection.  They
    neither validate nor retain Full-only arguments, so classifying a request
    never creates a latent role event or a second runtime ledger.
    """

    if workflow_weight not in _WORKFLOW_WEIGHTS:
        raise RoleProtocolError("workflow weight must be lite, standard, or full")
    if workflow_weight != "full":
        return {
            "schemaVersion": 1,
            "workflowWeight": workflow_weight,
            "roleEvents": [],
        }

    normalized_questions = _string_list(
        research_question_ids, "researchQuestionIds"
    )
    normalized_task_scope = _path_list(
        task_scope_files, "taskScopeFiles", required=True
    )
    normalized_checks = _string_list(
        required_machine_checks, "requiredMachineChecks", required=True
    )
    execution_contract = _normalize_execution_contract(
        execution_role=execution_role,
        database_mode=database_mode,
        database_capabilities=database_capabilities,
        database_scopes=database_scopes,
        requires_approval=requires_approval,
        task_scope_files=normalized_task_scope,
        required_machine_checks=normalized_checks,
    )
    normalized = {
        "schemaVersion": 1,
        "workflowWeight": "full",
        "taskId": _require_text(task_id, "taskId"),
        "taskScopeFiles": normalized_task_scope,
        "plannerArtifactPaths": _path_list(
            planner_artifact_paths, "plannerArtifactPaths", required=True
        ),
        "researchArtifactPaths": _path_list(
            research_artifact_paths, "researchArtifactPaths"
        ),
        "validatorSandboxRoots": _path_list(
            validator_sandbox_roots,
            "validatorSandboxRoots",
            required=True,
            root=True,
        ),
        "validatorVerdictPaths": _path_list(
            validator_verdict_paths, "validatorVerdictPaths", required=True
        ),
        "coordinatorMetadataPaths": _path_list(
            coordinator_metadata_paths,
            "coordinatorMetadataPaths",
            required=True,
        ),
        "researchQuestionIds": normalized_questions,
        "requiredMachineChecks": normalized_checks,
        **execution_contract,
    }

    if not isinstance(context_ids, Mapping):
        raise RoleProtocolError("contextIds must be an object")
    expected_roles = {"planner", "executor", "validator", "coordinator"}
    if normalized_questions:
        expected_roles.add("researcher")
    if set(context_ids) != expected_roles:
        raise RoleProtocolError(
            "contextIds must contain exactly the roles active for this Full task"
        )
    normalized_contexts = {
        role: _require_text(context_ids[role], f"contextIds.{role}")
        for role in sorted(expected_roles)
    }
    if normalized_contexts["executor"] == normalized_contexts["validator"]:
        raise RoleProtocolError(
            "Validator context must be fresh and differ from Executor context"
        )
    normalized["contextIds"] = normalized_contexts

    expected_actions = set(_expected_actions(normalized_questions))
    if not isinstance(input_artifact_hashes, Mapping):
        raise RoleProtocolError("inputArtifactHashes must be an object")
    if set(input_artifact_hashes) != expected_actions:
        raise RoleProtocolError(
            "inputArtifactHashes must bind exactly the active Full role actions"
        )
    normalized["inputArtifactHashes"] = {
        action: _require_hash(
            input_artifact_hashes[action], f"inputArtifactHashes.{action}"
        )
        for action in sorted(expected_actions)
    }

    if normalized_questions and not normalized["researchArtifactPaths"]:
        raise RoleProtocolError(
            "Researcher requires an approved research artifact output"
        )
    if not normalized_questions and normalized["researchArtifactPaths"]:
        raise RoleProtocolError(
            "Researcher outputs are forbidden without researchQuestionIds"
        )
    _assert_product_disjoint(normalized)
    normalized["roleEvents"] = _derive_role_events(normalized)
    return _validate_contract_without_rebuild_loop(normalized)


def validate_role_contract(contract: Mapping[str, Any]) -> dict[str, Any]:
    """Validate an already serialized contract without trusting its builder."""

    return _validate_contract_without_rebuild_loop(contract)


def plan_role_events(contract: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return a pure role/action handoff plan; never create runtime storage."""

    validated = _validate_contract_without_rebuild_loop(contract)
    if validated["workflowWeight"] != "full":
        return []
    return deepcopy(validated["roleEvents"])


def _validate_contract_without_rebuild_loop(
    contract: Mapping[str, Any],
) -> dict[str, Any]:
    """Internal structural validator used by event APIs.

    It intentionally performs the same fail-closed checks as the public
    builder without recursively invoking ``validate_role_contract``.
    """

    if not isinstance(contract, Mapping) or contract.get("schemaVersion") != 1:
        raise RoleProtocolError("invalid role contract")
    weight = contract.get("workflowWeight")
    if weight not in _WORKFLOW_WEIGHTS:
        raise RoleProtocolError("invalid workflowWeight")
    if weight != "full":
        if set(contract) != {"schemaVersion", "workflowWeight", "roleEvents"}:
            raise RoleProtocolError("Lite/Standard contains Full runtime fields")
        if contract.get("roleEvents") != []:
            raise RoleProtocolError("Lite/Standard must not create role events")
        return deepcopy(dict(contract))
    if set(contract) != _FULL_CONTRACT_KEYS:
        raise RoleProtocolError("Full role contract fields are missing or unknown")
    # The builder is the canonical parser.  Validate a deep copy by duplicating
    # its invariants here before using a potentially deserialized contract.
    _require_text(contract["taskId"], "taskId")
    task_scope_files = _path_list(
        contract["taskScopeFiles"], "taskScopeFiles", required=True
    )
    _path_list(
        contract["plannerArtifactPaths"], "plannerArtifactPaths", required=True
    )
    _path_list(contract["researchArtifactPaths"], "researchArtifactPaths")
    _path_list(
        contract["validatorSandboxRoots"],
        "validatorSandboxRoots",
        required=True,
        root=True,
    )
    _path_list(
        contract["validatorVerdictPaths"], "validatorVerdictPaths", required=True
    )
    _path_list(
        contract["coordinatorMetadataPaths"],
        "coordinatorMetadataPaths",
        required=True,
    )
    questions = _string_list(contract["researchQuestionIds"], "researchQuestionIds")
    required_machine_checks = _string_list(
        contract["requiredMachineChecks"], "requiredMachineChecks", required=True
    )
    execution_contract = _normalize_execution_contract(
        execution_role=contract["executionRole"],
        database_mode=contract["databaseMode"],
        database_capabilities=contract["databaseCapabilities"],
        database_scopes=contract["databaseScopes"],
        requires_approval=contract["requiresApproval"],
        task_scope_files=task_scope_files,
        required_machine_checks=required_machine_checks,
    )
    if any(contract[key] != value for key, value in execution_contract.items()):
        raise RoleProtocolError("Full execution-role contract is not canonical")
    expected_roles = {"planner", "executor", "validator", "coordinator"}
    if questions:
        expected_roles.add("researcher")
    if not isinstance(contract["contextIds"], Mapping) or set(
        contract["contextIds"]
    ) != expected_roles:
        raise RoleProtocolError("contextIds do not match active roles")
    for role in expected_roles:
        _require_text(contract["contextIds"][role], f"contextIds.{role}")
    if contract["contextIds"]["executor"] == contract["contextIds"]["validator"]:
        raise RoleProtocolError("Validator context must differ from Executor context")
    expected_actions = set(_expected_actions(questions))
    if not isinstance(contract["inputArtifactHashes"], Mapping) or set(
        contract["inputArtifactHashes"]
    ) != expected_actions:
        raise RoleProtocolError("inputArtifactHashes do not match active actions")
    for action in expected_actions:
        _require_hash(
            contract["inputArtifactHashes"][action],
            f"inputArtifactHashes.{action}",
        )
    if bool(questions) != bool(contract["researchArtifactPaths"]):
        raise RoleProtocolError(
            "Researcher and research artifact require researchQuestionIds"
        )
    _assert_product_disjoint(contract)
    if contract["roleEvents"] != _derive_role_events(contract):
        raise RoleProtocolError("roleEvents do not match the Full action plan")
    return deepcopy(dict(contract))


def _allowed_paths(contract: Mapping[str, Any], action: str) -> list[str]:
    if action in ("specify", "freeze"):
        return list(contract["plannerArtifactPaths"])
    if action == "research":
        return list(contract["researchArtifactPaths"])
    if action in ("execute-one", "commit-product"):
        return list(contract["taskScopeFiles"])
    if action in ("prepare-change", "commit-metadata", "finalize"):
        return list(contract["coordinatorMetadataPaths"])
    if action == "verify":
        return list(contract["validatorVerdictPaths"])
    raise RoleProtocolError("unknown role action")


def validate_role_action(
    contract: Mapping[str, Any],
    *,
    role: str,
    action: str,
    context_id: str,
    paths: Sequence[str],
    research_question_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Authorize one role/action/path request without performing the action."""

    validated = _validate_contract_without_rebuild_loop(contract)
    if validated["workflowWeight"] != "full":
        raise RoleProtocolError("Lite/Standard do not use Full role actions")
    if action not in _ROLE_FOR_ACTION:
        raise RoleProtocolError("role action is not allowed")
    expected_role = _ROLE_FOR_ACTION[action]
    if role != expected_role:
        raise RoleProtocolError(f"{action} is reserved for {expected_role}")
    if role not in validated["contextIds"]:
        raise RoleProtocolError(f"{role} is not active for this Full task")
    if context_id != validated["contextIds"][role]:
        raise RoleProtocolError("role action context does not match the contract")
    normalized_paths = _path_list(paths, "paths", required=True)
    exact_allowed = set(_allowed_paths(validated, action))
    for path in normalized_paths:
        if action == "verify" and any(
            _is_under_root(path, root)
            for root in validated["validatorSandboxRoots"]
        ):
            continue
        if path not in exact_allowed:
            raise RoleProtocolError(f"{role} path is outside its write/commit scope")
    questions = _string_list(research_question_ids, "researchQuestionIds")
    if action == "research":
        if not validated["researchQuestionIds"]:
            raise RoleProtocolError(
                "Researcher cannot appear without researchQuestionIds"
            )
        if questions != validated["researchQuestionIds"]:
            raise RoleProtocolError(
                "Researcher must bind the exact approved researchQuestionIds"
            )
    elif questions:
        raise RoleProtocolError("researchQuestionIds belong only to Researcher")
    return {
        "role": role,
        "executionRole": validated["executionRole"],
        "action": action,
        "contextId": context_id,
        "paths": normalized_paths,
    }


def _normalize_machine_checks(checks: Any) -> list[dict[str, Any]]:
    if checks is None:
        checks = []
    if isinstance(checks, (str, bytes)) or not isinstance(checks, Sequence):
        raise RoleProtocolError("machineChecks must be an array")
    normalized: list[dict[str, Any]] = []
    for check in checks:
        if not isinstance(check, Mapping) or set(check) != {
            "command",
            "exitCode",
            "outputHash",
        }:
            raise RoleProtocolError("machine check fields are missing or unknown")
        command = _require_text(check["command"], "machineChecks.command")
        exit_code = check["exitCode"]
        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
            raise RoleProtocolError("machineChecks.exitCode must be an integer")
        normalized.append(
            {
                "command": command,
                "exitCode": exit_code,
                "outputHash": _require_hash(
                    check["outputHash"], "machineChecks.outputHash"
                ),
            }
        )
    commands = [check["command"] for check in normalized]
    if len(commands) != len(set(commands)):
        raise RoleProtocolError("machineChecks commands must be unique")
    return normalized


def build_role_event(
    contract: Mapping[str, Any],
    *,
    event_id: str,
    role: str,
    action: str,
    status: str,
    context_id: str,
    input_artifact_hash: str,
    paths: Sequence[str],
    research_question_ids: Sequence[str] | None = None,
    machine_checks: Sequence[Mapping[str, Any]] | None = None,
    isolated_context: bool | None = None,
    product_source_read_only: bool | None = None,
    executor_context_id: str | None = None,
    tracked_product_before_hash: str | None = None,
    tracked_product_after_hash: str | None = None,
) -> dict[str, Any]:
    """Build and immediately validate one immutable Full role event."""

    event = {
        "schemaVersion": 1,
        "eventId": event_id,
        "workflowWeight": "full",
        "taskId": contract.get("taskId") if isinstance(contract, Mapping) else None,
        "role": role,
        "action": action,
        "status": status,
        "contextId": context_id,
        "inputArtifactHash": input_artifact_hash,
        "paths": paths,
        "researchQuestionIds": (
            [] if research_question_ids is None else research_question_ids
        ),
        "machineChecks": [] if machine_checks is None else machine_checks,
        "isolatedContext": isolated_context,
        "productSourceReadOnly": product_source_read_only,
        "executorContextId": executor_context_id,
        "trackedProductBeforeHash": tracked_product_before_hash,
        "trackedProductAfterHash": tracked_product_after_hash,
        "executionRole": contract.get("executionRole"),
        "databaseMode": contract.get("databaseMode"),
        "databaseCapabilities": contract.get("databaseCapabilities"),
        "databaseScopes": contract.get("databaseScopes"),
        "requiresApproval": contract.get("requiresApproval"),
    }
    return validate_role_event(contract, event)


def validate_role_event(
    contract: Mapping[str, Any], event: Mapping[str, Any]
) -> dict[str, Any]:
    """Validate authority, status, artifact binding, and Validator evidence."""

    validated_contract = _validate_contract_without_rebuild_loop(contract)
    if validated_contract["workflowWeight"] != "full":
        raise RoleProtocolError("Lite/Standard must not emit role events")
    if not isinstance(event, Mapping) or set(event) != _BASE_EVENT_KEYS:
        raise RoleProtocolError("role event fields are missing or unknown")
    if event.get("schemaVersion") != 1 or event.get("workflowWeight") != "full":
        raise RoleProtocolError("invalid Full role event version or weight")
    _require_text(event.get("eventId"), "eventId")
    if event.get("taskId") != validated_contract["taskId"]:
        raise RoleProtocolError("role event taskId drifted")
    for field in (
        "executionRole",
        "databaseMode",
        "databaseCapabilities",
        "databaseScopes",
        "requiresApproval",
    ):
        if event.get(field) != validated_contract[field]:
            raise RoleProtocolError(f"role event {field} drifted")
    action = event.get("action")
    role = event.get("role")
    if action not in _ROLE_FOR_ACTION:
        raise RoleProtocolError("role action is not allowed")
    if action not in validated_contract["inputArtifactHashes"]:
        raise RoleProtocolError("role action is not active for this Full task")
    if event.get("status") not in _STATUSES_FOR_ACTION[action]:
        raise RoleProtocolError("role event status is illegal for its action")
    if event.get("inputArtifactHash") != validated_contract[
        "inputArtifactHashes"
    ][action]:
        raise RoleProtocolError("role event input artifact hash drifted")

    authorized = validate_role_action(
        validated_contract,
        role=role,
        action=action,
        context_id=event.get("contextId"),
        paths=event.get("paths"),
        research_question_ids=event.get("researchQuestionIds"),
    )
    normalized_checks = _normalize_machine_checks(event.get("machineChecks"))
    if action != "verify":
        if normalized_checks:
            raise RoleProtocolError("only Validator events carry machine checks")
        for key in (
            "isolatedContext",
            "productSourceReadOnly",
            "executorContextId",
            "trackedProductBeforeHash",
            "trackedProductAfterHash",
        ):
            if event.get(key) is not None:
                raise RoleProtocolError(f"{key} belongs only to Validator events")
    else:
        if event.get("isolatedContext") is not True:
            raise RoleProtocolError("Validator must use an isolated fresh context")
        if event.get("productSourceReadOnly") is not True:
            raise RoleProtocolError("Validator product source must be read-only")
        if event.get("executorContextId") != validated_contract["contextIds"][
            "executor"
        ]:
            raise RoleProtocolError("Validator must bind the Executor context")
        if event.get("contextId") == event.get("executorContextId"):
            raise RoleProtocolError("Validator and Executor contexts must differ")
        before_hash = _require_hash(
            event.get("trackedProductBeforeHash"), "trackedProductBeforeHash"
        )
        after_hash = _require_hash(
            event.get("trackedProductAfterHash"), "trackedProductAfterHash"
        )
        if before_hash != after_hash:
            raise RoleProtocolError("Validator changed tracked product sources")
        required_commands = validated_contract["requiredMachineChecks"]
        observed_commands = [check["command"] for check in normalized_checks]
        if event.get("status") == "PASS":
            if observed_commands != required_commands:
                raise RoleProtocolError(
                    "Validator PASS requires every machine check in contract order"
                )
            if any(check["exitCode"] != 0 for check in normalized_checks):
                raise RoleProtocolError(
                    "Validator cannot override a non-zero machine check"
                )
        elif observed_commands and any(
            command not in required_commands for command in observed_commands
        ):
            raise RoleProtocolError("Validator reported an unknown machine check")

    result = deepcopy(dict(event))
    result["paths"] = authorized["paths"]
    result["researchQuestionIds"] = _string_list(
        event.get("researchQuestionIds"), "researchQuestionIds"
    )
    result["machineChecks"] = normalized_checks
    return result


def initial_role_state(contract: Mapping[str, Any]) -> str | None:
    """Return a pure initial state; Lite/Standard have no role runtime state."""

    validated = _validate_contract_without_rebuild_loop(contract)
    return "initialized" if validated["workflowWeight"] == "full" else None


def transition_role_state(
    contract: Mapping[str, Any], current_state: str, event: Mapping[str, Any]
) -> str:
    """Project one deterministic transition and reject every unlisted edge."""

    validated_contract = _validate_contract_without_rebuild_loop(contract)
    validated_event = validate_role_event(validated_contract, event)
    action = validated_event["action"]
    status = validated_event["status"]
    has_research = bool(validated_contract["researchQuestionIds"])

    if current_state == "initialized" and action == "specify":
        return "specified"
    if current_state == "specified":
        if has_research and action == "research":
            return "researched"
        if not has_research and action == "freeze":
            return "frozen"
    if current_state == "researched" and action == "freeze":
        return "frozen"
    if current_state == "frozen" and action == "prepare-change":
        return "prepared"
    if current_state in ("prepared", "retry", "deferred") and action == "execute-one":
        return {
            "candidate_ready": "candidate_ready",
            "DEFERRED": "deferred",
            "BLOCKED": "blocked",
        }[status]
    if current_state == "candidate_ready" and action == "verify":
        return {
            "PASS": "validated",
            "RETRY": "retry",
            "DEFERRED": "deferred",
            "BLOCKED": "blocked",
        }[status]
    if current_state == "validated" and action == "commit-product":
        return "product_committed"
    if current_state == "product_committed" and action == "commit-metadata":
        return "metadata_committed"
    if current_state == "metadata_committed" and action == "finalize":
        return "completed"
    raise RoleProtocolError(
        f"illegal role transition: {current_state} -> {action}/{status}"
    )


def validate_role_stream(
    contract: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    *,
    require_complete: bool = False,
) -> str | None:
    """Validate an ordered event stream without persisting a second ledger."""

    validated = _validate_contract_without_rebuild_loop(contract)
    if isinstance(events, (str, bytes)) or not isinstance(events, Sequence):
        raise RoleProtocolError("role event stream must be an array")
    if validated["workflowWeight"] != "full":
        if events:
            raise RoleProtocolError("Lite/Standard must not emit role events")
        return None
    state = "initialized"
    seen_event_ids: set[str] = set()
    for event in events:
        if not isinstance(event, Mapping):
            raise RoleProtocolError("role event stream item must be an object")
        event_id = event.get("eventId")
        if event_id in seen_event_ids:
            raise RoleProtocolError("role event IDs must be unique")
        seen_event_ids.add(event_id)
        state = transition_role_state(validated, state, event)
    if require_complete and state != "completed":
        raise RoleProtocolError("Full role stream is not complete")
    return state
