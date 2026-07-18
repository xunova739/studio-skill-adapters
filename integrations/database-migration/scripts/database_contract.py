#!/usr/bin/env python3
"""Pure contracts for approved, declarative database schema migrations.

This module never opens a connection, reads credentials, or executes SQL.  It
only validates immutable manifests, external approvals and hashed provider
receipts around an external migration provider.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
import re
from typing import Any, Mapping, Sequence


class DatabaseContractError(ValueError):
    """A declarative migration manifest is unsafe or internally inconsistent."""


class DatabaseApprovalError(DatabaseContractError):
    """External approval or connection authorization is missing or stale."""


class DatabaseEvidenceError(DatabaseContractError):
    """Provider apply or verification evidence cannot support completion."""


class DatabaseStateError(DatabaseContractError):
    """A database migration state transition is not allowed."""


CAPABILITY_NAMES = (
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

STATE_NAMES = (
    "migration_authored",
    "validated",
    "awaiting_approval",
    "schema_applied",
    "schema_verified",
)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_OPAQUE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SCOPE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$")
_RESOURCE_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?$"
)
_CAPABILITY_ACTIONS = {
    # The current environment-owner permission report authorizes create-table and
    # add-field manifests.  Every other category remains visible in the
    # nine-capability report, but has no executable manifest action.
    "tables": frozenset({"create"}),
    "fields": frozenset({"add"}),
    "indexes": frozenset(),
    "constraints": frozenset(),
    "rls": frozenset(),
    "rpc": frozenset(),
    "triggers": frozenset(),
    "views": frozenset(),
    "storagePolicies": frozenset(),
}
_ALLOWED_ACTIONS = frozenset(
    action for actions in _CAPABILITY_ACTIONS.values() for action in actions
)
_FORBIDDEN_ACTIONS = {
    "delete",
    "drop",
    "execute",
    "insert",
    "merge",
    "remove",
    "run",
    "truncate",
    "update",
    "upsert",
}
_ROLLBACK_STRATEGIES = {
    "provider-transaction",
    "provider-snapshot",
    "forward-only-with-approved-recovery",
}
_RAW_SQL_KEYS = {
    "command",
    "migrationquery",
    "migrationsql",
    "query",
    "rawquery",
    "rawsql",
    "sql",
    "sqlstatement",
    "sqltext",
    "statement",
}
_CREDENTIAL_KEY_FRAGMENTS = {
    "apikey",
    "authorization",
    "connectionstring",
    "credential",
    "databaseurl",
    "dsn",
    "password",
    "passwd",
    "secret",
    "token",
}
_CONNECTION_URI_RE = re.compile(
    r"(?i)\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|sqlserver)://"
)
_SECRET_VALUE_RES = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
)
_SQL_STATEMENT_RE = re.compile(
    r"(?is)(?:\bselect\s+.+?\s+from\b|\binsert\s+into\b|"
    r"\bupdate\s+\S+\s+set\b|\bdelete\s+from\b|\bmerge\s+into\b|"
    r"\b(?:drop|alter|create|truncate)\s+"
    r"(?:table|view|index|schema|function|policy|trigger)\b|"
    r"\b(?:grant|revoke)\s+.+?\s+on\b)"
)
_TRANSITIONS = {
    ("migration_authored", "manifest-validated"): "validated",
    ("validated", "approval-required"): "awaiting_approval",
    ("awaiting_approval", "apply-succeeded"): "schema_applied",
    ("schema_applied", "verify-succeeded"): "schema_verified",
}


def _mapping(value: Any, label: str, error_type: type[ValueError]) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise error_type(f"{label} must be an object")
    return value


def _exact_keys(
    value: Mapping[str, Any],
    required: set[str],
    label: str,
    error_type: type[ValueError],
) -> None:
    missing = sorted(required - set(value))
    if missing:
        raise error_type(f"{label} is missing required fields: {missing}")
    unknown = sorted(set(value) - required)
    if unknown:
        raise error_type(f"{label} contains unsupported fields")


def _string(value: Any, label: str, error_type: type[ValueError]) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise error_type(f"{label} must be a non-empty safe string")
    return value


def _sha256(value: Any, label: str, error_type: type[ValueError]) -> str:
    digest = _string(value, label, error_type)
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise error_type(f"{label} must be a lowercase SHA-256")
    return digest


def _string_list(
    value: Any,
    label: str,
    error_type: type[ValueError],
    *,
    allow_empty: bool = False,
) -> list[str]:
    if not isinstance(value, list) or (not allow_empty and not value):
        qualifier = "an array" if allow_empty else "a non-empty array"
        raise error_type(f"{label} must be {qualifier}")
    result = [_string(item, f"{label}[{index}]", error_type) for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise error_type(f"{label} must not contain duplicates")
    return result


def _schema_version(value: Any, label: str, error_type: type[ValueError]) -> None:
    if isinstance(value, bool) or value != 1:
        raise error_type(f"{label}.schemaVersion must be 1")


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
        raise error_type("contract value must be finite JSON data") from exc
    return encoded.encode("utf-8")


def _digest(value: Any, error_type: type[ValueError] = DatabaseContractError) -> str:
    return hashlib.sha256(_canonical_bytes(value, error_type)).hexdigest()


def _timestamp(value: Any, label: str, error_type: type[ValueError]) -> str:
    timestamp = _string(value, label, error_type)
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise error_type(f"{label} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise error_type(f"{label} must include an explicit timezone")
    return timestamp


def _identifier(value: Any, label: str, error_type: type[ValueError]) -> str:
    identifier = _string(value, label, error_type)
    if not _ID_RE.fullmatch(identifier):
        raise error_type(f"{label} is not a safe identifier")
    return identifier


def _opaque_ref(value: Any, label: str, error_type: type[ValueError]) -> str:
    reference = _string(value, label, error_type)
    if not _OPAQUE_REF_RE.fullmatch(reference):
        raise error_type(f"{label} must be an opaque non-credential reference")
    return reference


def _scope(value: Any, label: str, error_type: type[ValueError]) -> str:
    scope = _string(value, label, error_type)
    if not _SCOPE_RE.fullmatch(scope):
        raise error_type(f"{label} must be a declarative schema/resource prefix")
    return scope


def _scopes(value: Any, label: str, error_type: type[ValueError]) -> list[str]:
    items = _string_list(value, label, error_type)
    return [_scope(item, f"{label}[{index}]", error_type) for index, item in enumerate(items)]


def _resource_in_scope(resource: str, scopes: Sequence[str]) -> bool:
    for scope in scopes:
        if resource == scope or resource.startswith(f"{scope}."):
            return True
        if scope.endswith("_") and resource.startswith(scope):
            return True
    return False


def _normalized_key(key: Any) -> str:
    if not isinstance(key, str):
        raise DatabaseContractError("declarative definition keys must be strings")
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _reject_unsafe_definition(value: Any) -> None:
    """Reject SQL text and credential-bearing fields without echoing values."""

    if isinstance(value, Mapping):
        for key, child in value.items():
            normalized = _normalized_key(key)
            if normalized in _RAW_SQL_KEYS:
                raise DatabaseContractError("raw SQL/query/statement fields are forbidden")
            if any(fragment in normalized for fragment in _CREDENTIAL_KEY_FRAGMENTS):
                raise DatabaseContractError("credential fields are forbidden in manifests")
            if (
                normalized in {"action", "operation", "operationtype"}
                and isinstance(child, str)
                and child.lower() in _FORBIDDEN_ACTIONS
            ):
                raise DatabaseContractError("nested DML or destructive actions are forbidden")
            _reject_unsafe_definition(child)
        return
    if isinstance(value, list):
        for child in value:
            _reject_unsafe_definition(child)
        return
    if isinstance(value, str):
        if _CONNECTION_URI_RE.search(value):
            raise DatabaseContractError("connection strings are forbidden in manifests")
        if any(pattern.search(value) for pattern in _SECRET_VALUE_RES):
            raise DatabaseContractError("secret-like values are forbidden in manifests")
        if _SQL_STATEMENT_RE.search(value):
            raise DatabaseContractError("raw SQL statements are forbidden in manifests")
        if "\x00" in value:
            raise DatabaseContractError("manifest strings must not contain NUL bytes")
        return
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, float) and math.isfinite(value):
        return
    raise DatabaseContractError("declarative definitions must contain finite JSON data")


def compute_idempotency_key(manifest: Mapping[str, Any]) -> str:
    """Hash the intended migration semantics, excluding both derived hashes."""

    manifest_object = _mapping(manifest, "manifest", DatabaseContractError)
    payload = deepcopy(dict(manifest_object))
    payload.pop("idempotencyKey", None)
    payload.pop("manifestHash", None)
    if not payload:
        raise DatabaseContractError("manifest cannot be empty")
    return _digest(payload)


def compute_manifest_hash(manifest: Mapping[str, Any]) -> str:
    """Hash the frozen manifest including its idempotency key."""

    manifest_object = _mapping(manifest, "manifest", DatabaseContractError)
    payload = deepcopy(dict(manifest_object))
    payload.pop("manifestHash", None)
    if not payload:
        raise DatabaseContractError("manifest cannot be empty")
    return _digest(payload)


def compute_scope_hash(scopes: Sequence[str]) -> str:
    """Hash a canonical, order-independent set of declarative scopes."""

    normalized = _scopes(list(scopes), "scopes", DatabaseContractError)
    return _digest(sorted(normalized))


def compute_approval_hash(approval: Mapping[str, Any]) -> str:
    """Hash the complete external approval receipt without adding a self field."""

    approval_object = _mapping(approval, "approval", DatabaseApprovalError)
    if not approval_object:
        raise DatabaseApprovalError("approval cannot be empty")
    return _digest(dict(approval_object), DatabaseApprovalError)


def compute_database_validation_evidence_hash(
    evidence: Mapping[str, Any],
) -> str:
    """Hash a closed database validation envelope excluding evidenceHash."""

    evidence_object = _mapping(
        evidence, "databaseValidationEvidence", DatabaseEvidenceError
    )
    payload = deepcopy(dict(evidence_object))
    payload.pop("evidenceHash", None)
    if not payload:
        raise DatabaseEvidenceError("databaseValidationEvidence cannot be empty")
    return _digest(payload, DatabaseEvidenceError)


def compute_receipt_hash(receipt: Mapping[str, Any]) -> str:
    """Hash an apply or verification receipt, excluding only its self hash."""

    receipt_object = _mapping(receipt, "receipt", DatabaseEvidenceError)
    payload = deepcopy(dict(receipt_object))
    payload.pop("providerReceiptHash", None)
    payload.pop("verificationReceiptHash", None)
    if not payload:
        raise DatabaseEvidenceError("receipt cannot be empty")
    return _digest(payload, DatabaseEvidenceError)


def _validate_mission_database(mission: Mapping[str, Any]) -> tuple[dict[str, str], list[str]]:
    mission_object = _mapping(mission, "mission", DatabaseContractError)
    if mission_object.get("explicitAuthorization") is not True:
        raise DatabaseContractError("database migration requires explicit mission authorization")
    if mission_object.get("mode") != "full":
        raise DatabaseContractError("database migration requires a full mission")
    if mission_object.get("executionRole") != "database-schema-executor":
        raise DatabaseContractError("mission executionRole is not database-schema-executor")
    if mission_object.get("databaseMode") != "migration-provider":
        raise DatabaseContractError("mission databaseMode is not migration-provider")
    if mission_object.get("requiresApproval") is not True:
        raise DatabaseContractError("all database apply operations require external approval")

    capabilities = _mapping(
        mission_object.get("databaseCapabilities"),
        "mission.databaseCapabilities",
        DatabaseContractError,
    )
    if set(capabilities) != set(CAPABILITY_NAMES):
        raise DatabaseContractError("mission must declare every database capability")
    normalized_capabilities: dict[str, str] = {}
    for name in CAPABILITY_NAMES:
        permission = capabilities.get(name)
        if permission not in {"approval-required", "denied"}:
            raise DatabaseContractError("database capability permission is invalid")
        normalized_capabilities[name] = permission
    scopes = _scopes(
        mission_object.get("databaseScopes"),
        "mission.databaseScopes",
        DatabaseContractError,
    )
    return normalized_capabilities, scopes


def _validate_task_database(task: Mapping[str, Any]) -> tuple[list[str], list[str], str, str]:
    task_object = _mapping(task, "task", DatabaseContractError)
    task_id = _identifier(task_object.get("id"), "task.id", DatabaseContractError)
    definition_hash = _sha256(
        task_object.get("definitionHash"),
        "task.definitionHash",
        DatabaseContractError,
    )
    frozen = deepcopy(dict(task_object))
    frozen.pop("definitionHash", None)
    if definition_hash != _digest(frozen):
        raise DatabaseContractError("task.definitionHash does not match the frozen task")
    if task_object.get("executionRole") != "database-schema-executor":
        raise DatabaseContractError("task executionRole is not database-schema-executor")
    if task_object.get("databaseMode") != "migration-provider":
        raise DatabaseContractError("task databaseMode is not migration-provider")
    if task_object.get("requiresApproval") is not True:
        raise DatabaseContractError("database task must require external approval")
    capabilities = _string_list(
        task_object.get("databaseCapabilities"),
        "task.databaseCapabilities",
        DatabaseContractError,
    )
    if not set(capabilities) <= set(CAPABILITY_NAMES):
        raise DatabaseContractError("task requests an unknown database capability")
    scopes = _scopes(
        task_object.get("databaseScopes"),
        "task.databaseScopes",
        DatabaseContractError,
    )
    return capabilities, scopes, task_id, definition_hash


def _validate_manifest_shape(manifest: Mapping[str, Any]) -> dict[str, Any]:
    manifest_object = _mapping(manifest, "manifest", DatabaseContractError)
    required = {
        "schemaVersion",
        "manifestId",
        "taskId",
        "taskDefinitionHash",
        "providerId",
        "connectionRef",
        "baseSchemaHash",
        "allowedScopes",
        "operations",
        "rollbackStrategy",
        "idempotencyKey",
        "manifestHash",
    }
    _exact_keys(manifest_object, required, "manifest", DatabaseContractError)
    _schema_version(manifest_object["schemaVersion"], "manifest", DatabaseContractError)
    _identifier(manifest_object["manifestId"], "manifest.manifestId", DatabaseContractError)
    _identifier(manifest_object["taskId"], "manifest.taskId", DatabaseContractError)
    _sha256(
        manifest_object["taskDefinitionHash"],
        "manifest.taskDefinitionHash",
        DatabaseContractError,
    )
    if manifest_object["providerId"] != "database-migration-provider":
        raise DatabaseContractError("manifest providerId is not supported")
    _opaque_ref(
        manifest_object["connectionRef"],
        "manifest.connectionRef",
        DatabaseContractError,
    )
    _sha256(
        manifest_object["baseSchemaHash"],
        "manifest.baseSchemaHash",
        DatabaseContractError,
    )
    scopes = _scopes(
        manifest_object["allowedScopes"],
        "manifest.allowedScopes",
        DatabaseContractError,
    )
    if manifest_object["rollbackStrategy"] not in _ROLLBACK_STRATEGIES:
        raise DatabaseContractError("manifest rollbackStrategy is missing or unsafe")

    operations = manifest_object["operations"]
    if not isinstance(operations, list) or not operations:
        raise DatabaseContractError("manifest.operations must be a non-empty array")
    seen_operation_ids: set[str] = set()
    for index, operation in enumerate(operations):
        operation_object = _mapping(
            operation,
            f"manifest.operations[{index}]",
            DatabaseContractError,
        )
        _exact_keys(
            operation_object,
            {"id", "capability", "action", "resource", "definition"},
            f"manifest.operations[{index}]",
            DatabaseContractError,
        )
        operation_id = _identifier(
            operation_object["id"],
            f"manifest.operations[{index}].id",
            DatabaseContractError,
        )
        if operation_id in seen_operation_ids:
            raise DatabaseContractError("manifest operation ids must be unique")
        seen_operation_ids.add(operation_id)
        capability = operation_object["capability"]
        if capability not in CAPABILITY_NAMES:
            raise DatabaseContractError("manifest operation capability is invalid")
        action = operation_object["action"]
        if action in _FORBIDDEN_ACTIONS or action not in _ALLOWED_ACTIONS:
            raise DatabaseContractError("DML, destructive DDL and raw execution are forbidden")
        if action not in _CAPABILITY_ACTIONS[capability]:
            raise DatabaseContractError(
                "manifest action exceeds the environment capability permission"
            )
        resource = _string(
            operation_object["resource"],
            f"manifest.operations[{index}].resource",
            DatabaseContractError,
        )
        if not _RESOURCE_RE.fullmatch(resource) or not _resource_in_scope(resource, scopes):
            raise DatabaseContractError("manifest operation is outside approved declarative scopes")
        parts = resource.split(".")
        if capability == "tables" and len(parts) != 2:
            raise DatabaseContractError("table operations must target schema.table")
        if capability == "fields" and len(parts) != 3:
            raise DatabaseContractError("field operations must target schema.table.field")
        definition = _mapping(
            operation_object["definition"],
            f"manifest.operations[{index}].definition",
            DatabaseContractError,
        )
        _reject_unsafe_definition(definition)

    supplied_idempotency = _sha256(
        manifest_object["idempotencyKey"],
        "manifest.idempotencyKey",
        DatabaseContractError,
    )
    if supplied_idempotency != compute_idempotency_key(manifest_object):
        raise DatabaseContractError("manifest idempotencyKey does not match its declaration")
    supplied_hash = _sha256(
        manifest_object["manifestHash"],
        "manifest.manifestHash",
        DatabaseContractError,
    )
    if supplied_hash != compute_manifest_hash(manifest_object):
        raise DatabaseContractError("manifestHash does not match the frozen manifest")
    return deepcopy(dict(manifest_object))


def validate_manifest(
    manifest: Mapping[str, Any],
    task: Mapping[str, Any],
    mission: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate one strictly declarative, task-bound migration manifest."""

    normalized = _validate_manifest_shape(manifest)
    task_capabilities, task_scopes, task_id, task_hash = _validate_task_database(task)
    mission_capabilities, mission_scopes = _validate_mission_database(mission)

    if normalized["taskId"] != task_id or normalized["taskDefinitionHash"] != task_hash:
        raise DatabaseContractError("manifest is bound to a different frozen task")
    if not set(normalized["allowedScopes"]) <= set(task_scopes):
        raise DatabaseContractError("manifest scopes exceed the task authorization")
    if not set(normalized["allowedScopes"]) <= set(mission_scopes):
        raise DatabaseContractError("manifest scopes exceed the mission authorization")
    used_capabilities = {operation["capability"] for operation in normalized["operations"]}
    if not used_capabilities <= set(task_capabilities):
        raise DatabaseContractError("manifest capabilities exceed the task authorization")
    if any(mission_capabilities[name] != "approval-required" for name in used_capabilities):
        raise DatabaseContractError("manifest uses a capability denied by the mission")
    return normalized


def _validate_approval_shape(
    approval: Mapping[str, Any],
    manifest: Mapping[str, Any],
) -> dict[str, Any]:
    manifest_object = _validate_manifest_shape(manifest)
    approval_object = _mapping(approval, "approval", DatabaseApprovalError)
    required = {
        "schemaVersion",
        "approvalId",
        "changeTicket",
        "approvedByRef",
        "approvedAt",
        "manifestHash",
        "scopeHash",
        "capabilities",
        "connectionRef",
    }
    _exact_keys(approval_object, required, "approval", DatabaseApprovalError)
    _schema_version(approval_object["schemaVersion"], "approval", DatabaseApprovalError)
    _identifier(approval_object["approvalId"], "approval.approvalId", DatabaseApprovalError)
    _opaque_ref(approval_object["changeTicket"], "approval.changeTicket", DatabaseApprovalError)
    _opaque_ref(approval_object["approvedByRef"], "approval.approvedByRef", DatabaseApprovalError)
    _timestamp(approval_object["approvedAt"], "approval.approvedAt", DatabaseApprovalError)
    _sha256(
        approval_object["manifestHash"],
        "approval.manifestHash",
        DatabaseApprovalError,
    )
    if approval_object["manifestHash"] != manifest_object["manifestHash"]:
        raise DatabaseApprovalError("approval is bound to a different manifest")
    _sha256(
        approval_object["scopeHash"],
        "approval.scopeHash",
        DatabaseApprovalError,
    )
    if approval_object["scopeHash"] != compute_scope_hash(manifest_object["allowedScopes"]):
        raise DatabaseApprovalError("approval is bound to different database scopes")
    capabilities = _string_list(
        approval_object["capabilities"],
        "approval.capabilities",
        DatabaseApprovalError,
    )
    used = {operation["capability"] for operation in manifest_object["operations"]}
    if set(capabilities) != used:
        raise DatabaseApprovalError("approval capabilities do not match the manifest")
    connection_ref = _opaque_ref(
        approval_object["connectionRef"],
        "approval.connectionRef",
        DatabaseApprovalError,
    )
    if connection_ref != manifest_object["connectionRef"]:
        raise DatabaseApprovalError("approval is bound to a different connection reference")
    return deepcopy(dict(approval_object))


def validate_approval(
    approval: Mapping[str, Any],
    manifest: Mapping[str, Any],
    mission: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate external approval bound to manifest, scope, capabilities and connection."""

    normalized = _validate_approval_shape(approval, manifest)
    mission_capabilities, mission_scopes = _validate_mission_database(mission)
    manifest_object = _validate_manifest_shape(manifest)
    if not set(manifest_object["allowedScopes"]) <= set(mission_scopes):
        raise DatabaseApprovalError("approval scopes exceed the current mission")
    if any(mission_capabilities[name] != "approval-required" for name in normalized["capabilities"]):
        raise DatabaseApprovalError("approval includes a capability denied by the mission")
    return normalized


def build_capability_report(
    manifest: Mapping[str, Any],
    mission: Mapping[str, Any],
    applied_operation_ids: Sequence[str],
    verified_operation_ids: Sequence[str],
) -> dict[str, dict[str, Any]]:
    """Report permission, applied, verified and partial status for all nine categories."""

    manifest_object = _validate_manifest_shape(manifest)
    permissions, _ = _validate_mission_database(mission)
    applied = set(
        _string_list(
            list(applied_operation_ids),
            "applied_operation_ids",
            DatabaseEvidenceError,
            allow_empty=True,
        )
    )
    verified = set(
        _string_list(
            list(verified_operation_ids),
            "verified_operation_ids",
            DatabaseEvidenceError,
            allow_empty=True,
        )
    )
    operation_ids = {operation["id"] for operation in manifest_object["operations"]}
    if not applied <= operation_ids or not verified <= operation_ids:
        raise DatabaseEvidenceError("capability report references unknown operation ids")
    if not verified <= applied:
        raise DatabaseEvidenceError("verified operations must already be applied")

    report: dict[str, dict[str, Any]] = {}
    for capability in CAPABILITY_NAMES:
        requested_ids = [
            operation["id"]
            for operation in manifest_object["operations"]
            if operation["capability"] == capability
        ]
        applied_ids = [operation_id for operation_id in requested_ids if operation_id in applied]
        verified_ids = [operation_id for operation_id in requested_ids if operation_id in verified]
        permission = permissions[capability]
        all_applied = bool(requested_ids) and len(applied_ids) == len(requested_ids)
        all_verified = bool(requested_ids) and len(verified_ids) == len(requested_ids)
        partial = (
            0 < len(applied_ids) < len(requested_ids)
            or 0 < len(verified_ids) < len(requested_ids)
        )
        if permission == "denied":
            status = "denied"
        elif not requested_ids:
            status = "not_requested"
        elif partial:
            status = "partial"
        elif all_verified:
            status = "verified"
        elif all_applied:
            status = "applied"
        else:
            status = "awaiting_approval"
        report[capability] = {
            "permission": permission,
            "status": status,
            "operationIds": requested_ids,
            "appliedOperationIds": applied_ids,
            "verifiedOperationIds": verified_ids,
            "applied": all_applied,
            "verified": all_verified,
            "partial": partial,
        }
    return report


def build_database_check_plan(
    manifest: Mapping[str, Any],
    paired_operation_ids: Sequence[str],
    *,
    batch_boundary: bool,
    phase_boundary: bool,
    disposable_database_available: bool,
) -> dict[str, Any]:
    """Build layered checks without executing SQL or opening a database.

    Story and batch checks are deterministic contract checks.  Dynamic phase
    checks are scheduled only when an explicitly disposable database exists;
    otherwise they remain visible as deferred evidence obligations.
    """

    manifest_object = _validate_manifest_shape(manifest)
    for label, value in (
        ("batch_boundary", batch_boundary),
        ("phase_boundary", phase_boundary),
        ("disposable_database_available", disposable_database_available),
    ):
        if not isinstance(value, bool):
            raise DatabaseEvidenceError(f"{label} must be boolean")
    if phase_boundary and not batch_boundary:
        raise DatabaseEvidenceError("a database phase gate includes its batch gate")

    paired = set(
        _string_list(
            list(paired_operation_ids),
            "paired_operation_ids",
            DatabaseEvidenceError,
        )
    )
    expected = {operation["id"] for operation in manifest_object["operations"]}
    if paired != expected:
        raise DatabaseEvidenceError(
            "every manifest operation requires an explicit focused test pair"
        )

    batch_checks = [
        "manifest-order",
        "object-dependencies",
        "function-signatures",
    ]
    dynamic_phase_checks = [
        "empty-database-replay",
        "rls-runtime-verification",
        "concurrency-verification",
        "rollback-drill",
    ]
    return {
        "schemaVersion": 1,
        "manifestHash": manifest_object["manifestHash"],
        "story": [
            "manifest-contract",
            "forbidden-operation-scan",
            "operation-test-pairing",
        ],
        "batch": batch_checks if batch_boundary else [],
        "phase": (
            dynamic_phase_checks
            if phase_boundary and disposable_database_available
            else []
        ),
        "deferred": (
            dynamic_phase_checks
            if phase_boundary and not disposable_database_available
            else []
        ),
    }


def _validate_result_items(
    items: Any,
    label: str,
    expected_ids: set[str],
    allowed_statuses: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(items, list) or not items:
        raise DatabaseEvidenceError(f"{label} must be a non-empty array")
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        item_object = _mapping(item, f"{label}[{index}]", DatabaseEvidenceError)
        _exact_keys(
            item_object,
            {"operationId", "status", "evidenceHash"},
            f"{label}[{index}]",
            DatabaseEvidenceError,
        )
        operation_id = _identifier(
            item_object["operationId"],
            f"{label}[{index}].operationId",
            DatabaseEvidenceError,
        )
        if operation_id in seen:
            raise DatabaseEvidenceError(f"{label} contains duplicate operation ids")
        seen.add(operation_id)
        if item_object["status"] not in allowed_statuses:
            raise DatabaseEvidenceError(f"{label} contains a non-completing status")
        _sha256(
            item_object["evidenceHash"],
            f"{label}[{index}].evidenceHash",
            DatabaseEvidenceError,
        )
        normalized.append(deepcopy(dict(item_object)))
    if seen != expected_ids:
        raise DatabaseEvidenceError(f"{label} does not cover every manifest operation")
    return normalized


def _validate_apply_shape(
    receipt: Mapping[str, Any],
    manifest: Mapping[str, Any],
    mission: Mapping[str, Any],
) -> dict[str, Any]:
    manifest_object = _validate_manifest_shape(manifest)
    _validate_mission_database(mission)
    receipt_object = _mapping(receipt, "apply receipt", DatabaseEvidenceError)
    required = {
        "schemaVersion",
        "providerId",
        "manifestHash",
        "approvalId",
        "idempotencyKey",
        "connectionRef",
        "operationResults",
        "capabilityReport",
        "rolledBack",
        "appliedAt",
        "providerReceiptHash",
    }
    _exact_keys(receipt_object, required, "apply receipt", DatabaseEvidenceError)
    _schema_version(receipt_object["schemaVersion"], "apply receipt", DatabaseEvidenceError)
    if receipt_object["providerId"] != manifest_object["providerId"]:
        raise DatabaseEvidenceError("apply receipt provider does not match the manifest")
    if receipt_object["manifestHash"] != manifest_object["manifestHash"]:
        raise DatabaseEvidenceError("apply receipt is bound to a different manifest")
    if receipt_object["idempotencyKey"] != manifest_object["idempotencyKey"]:
        raise DatabaseEvidenceError("apply receipt idempotency key does not match")
    if receipt_object["connectionRef"] != manifest_object["connectionRef"]:
        raise DatabaseEvidenceError("apply receipt connection reference does not match")
    _identifier(receipt_object["approvalId"], "apply receipt.approvalId", DatabaseEvidenceError)
    if receipt_object["rolledBack"] is not False:
        raise DatabaseEvidenceError("rolled back or partial apply cannot become schema_applied")
    _timestamp(receipt_object["appliedAt"], "apply receipt.appliedAt", DatabaseEvidenceError)
    expected_ids = {operation["id"] for operation in manifest_object["operations"]}
    results = _validate_result_items(
        receipt_object["operationResults"],
        "operationResults",
        expected_ids,
        {"applied", "unchanged"},
    )
    applied_ids = [item["operationId"] for item in results]
    expected_report = build_capability_report(
        manifest_object,
        mission,
        applied_operation_ids=applied_ids,
        verified_operation_ids=[],
    )
    if receipt_object["capabilityReport"] != expected_report:
        raise DatabaseEvidenceError("apply capability report is inconsistent")
    supplied_hash = _sha256(
        receipt_object["providerReceiptHash"],
        "apply receipt.providerReceiptHash",
        DatabaseEvidenceError,
    )
    if supplied_hash != compute_receipt_hash(receipt_object):
        raise DatabaseEvidenceError("providerReceiptHash does not match the apply receipt")
    return deepcopy(dict(receipt_object))


def validate_apply_receipt(
    receipt: Mapping[str, Any],
    manifest: Mapping[str, Any],
    approval: Mapping[str, Any],
    mission: Mapping[str, Any],
    provider: Mapping[str, Any],
) -> str:
    """Return schema_applied only after approval and connection authorization."""

    approval_object = validate_approval(approval, manifest, mission)
    authorize_connection(provider, manifest, approval_object)
    receipt_object = _validate_apply_shape(receipt, manifest, mission)
    if receipt_object["approvalId"] != approval_object["approvalId"]:
        raise DatabaseEvidenceError("apply receipt is bound to a different approval")
    return "schema_applied"


def _validate_verification_shape(
    verification: Mapping[str, Any],
    apply_object: Mapping[str, Any],
    manifest_object: Mapping[str, Any],
    mission: Mapping[str, Any],
) -> dict[str, Any]:
    verification_object = _mapping(
        verification,
        "verification receipt",
        DatabaseEvidenceError,
    )
    required = {
        "schemaVersion",
        "manifestHash",
        "applyReceiptHash",
        "verifiedAt",
        "operationEvidence",
        "capabilityReport",
        "verificationReceiptHash",
    }
    _exact_keys(
        verification_object,
        required,
        "verification receipt",
        DatabaseEvidenceError,
    )
    _schema_version(
        verification_object["schemaVersion"],
        "verification receipt",
        DatabaseEvidenceError,
    )
    if verification_object["manifestHash"] != manifest_object["manifestHash"]:
        raise DatabaseEvidenceError("verification receipt is bound to a different manifest")
    if verification_object["applyReceiptHash"] != apply_object["providerReceiptHash"]:
        raise DatabaseEvidenceError("verification receipt is bound to a different apply receipt")
    _timestamp(
        verification_object["verifiedAt"],
        "verification receipt.verifiedAt",
        DatabaseEvidenceError,
    )
    expected_ids = {operation["id"] for operation in manifest_object["operations"]}
    evidence = _validate_result_items(
        verification_object["operationEvidence"],
        "operationEvidence",
        expected_ids,
        {"verified"},
    )
    applied_ids = [item["operationId"] for item in apply_object["operationResults"]]
    verified_ids = [item["operationId"] for item in evidence]
    expected_report = build_capability_report(
        manifest_object,
        mission,
        applied_operation_ids=applied_ids,
        verified_operation_ids=verified_ids,
    )
    if verification_object["capabilityReport"] != expected_report:
        raise DatabaseEvidenceError("verification capability report is inconsistent")
    supplied_hash = _sha256(
        verification_object["verificationReceiptHash"],
        "verification receipt.verificationReceiptHash",
        DatabaseEvidenceError,
    )
    if supplied_hash != compute_receipt_hash(verification_object):
        raise DatabaseEvidenceError("verificationReceiptHash does not match the receipt")
    return deepcopy(dict(verification_object))


def validate_verification_receipt(
    verification: Mapping[str, Any],
    apply_receipt: Mapping[str, Any],
    manifest: Mapping[str, Any],
    approval: Mapping[str, Any],
    mission: Mapping[str, Any],
    provider: Mapping[str, Any],
) -> str:
    """Return schema_verified only after the current approved/authorized apply."""

    manifest_object = _validate_manifest_shape(manifest)
    validate_apply_receipt(
        apply_receipt,
        manifest_object,
        approval,
        mission,
        provider,
    )
    apply_object = _validate_apply_shape(apply_receipt, manifest_object, mission)
    _validate_verification_shape(
        verification,
        apply_object,
        manifest_object,
        mission,
    )
    return "schema_verified"


def authorize_connection(
    provider: Mapping[str, Any],
    manifest: Mapping[str, Any],
    approval: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a hash-bound authorization receipt without reading credentials."""

    manifest_object = _validate_manifest_shape(manifest)
    approval_object = _validate_approval_shape(approval, manifest_object)
    provider_object = _mapping(provider, "database provider", DatabaseApprovalError)
    required = {"configured", "connectionRefs", "credentialAccess", "arbitrarySql"}
    _exact_keys(provider_object, required, "database provider", DatabaseApprovalError)
    if provider_object["configured"] is not True:
        raise DatabaseApprovalError("database provider is not configured")
    if provider_object["credentialAccess"] != "provider-only":
        raise DatabaseApprovalError("credentials must remain provider-only")
    if provider_object["arbitrarySql"] is not False:
        raise DatabaseApprovalError("database provider must disable arbitrary SQL")
    references = _string_list(
        provider_object["connectionRefs"],
        "database provider.connectionRefs",
        DatabaseApprovalError,
    )
    normalized_refs = [
        _opaque_ref(reference, "database provider.connectionRef", DatabaseApprovalError)
        for reference in references
    ]
    connection_ref = manifest_object["connectionRef"]
    if connection_ref not in normalized_refs:
        raise DatabaseApprovalError("approved connection reference is not configured")
    if approval_object["connectionRef"] != connection_ref:
        raise DatabaseApprovalError("approval and manifest connection references differ")
    normalized_provider = {
        "configured": True,
        "connectionRefs": sorted(normalized_refs),
        "credentialAccess": "provider-only",
        "arbitrarySql": False,
    }
    authorization: dict[str, Any] = {
        "providerId": manifest_object["providerId"],
        "providerConfigurationHash": _digest(
            normalized_provider, DatabaseApprovalError
        ),
        "approvalId": approval_object["approvalId"],
        "approvalHash": compute_approval_hash(approval_object),
        "manifestHash": manifest_object["manifestHash"],
        "connectionRef": connection_ref,
        "credentialAccess": "provider-only",
        "arbitrarySql": False,
        "authorized": True,
    }
    authorization["authorizationHash"] = _digest(
        authorization, DatabaseApprovalError
    )
    return authorization


def _validate_provider_authorization_receipt(
    value: Mapping[str, Any],
) -> dict[str, Any]:
    receipt = _mapping(
        value, "providerAuthorization", DatabaseEvidenceError
    )
    fields = {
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
    }
    _exact_keys(
        receipt, fields, "providerAuthorization", DatabaseEvidenceError
    )
    if receipt["providerId"] != "database-migration-provider":
        raise DatabaseEvidenceError("provider authorization identity is invalid")
    _identifier(
        receipt["approvalId"],
        "providerAuthorization.approvalId",
        DatabaseEvidenceError,
    )
    _opaque_ref(
        receipt["connectionRef"],
        "providerAuthorization.connectionRef",
        DatabaseEvidenceError,
    )
    for field in (
        "providerConfigurationHash",
        "approvalHash",
        "manifestHash",
        "authorizationHash",
    ):
        _sha256(
            receipt[field],
            f"providerAuthorization.{field}",
            DatabaseEvidenceError,
        )
    if (
        receipt["credentialAccess"] != "provider-only"
        or receipt["arbitrarySql"] is not False
        or receipt["authorized"] is not True
    ):
        raise DatabaseEvidenceError("provider authorization is not fail-closed")
    hash_input = deepcopy(dict(receipt))
    supplied_hash = hash_input.pop("authorizationHash")
    if supplied_hash != _digest(hash_input, DatabaseEvidenceError):
        raise DatabaseEvidenceError("provider authorization hash is invalid")
    return deepcopy(dict(receipt))


def _validate_final_capability_report(
    value: Mapping[str, Any],
    operation_evidence: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    report = _mapping(value, "capabilityReport", DatabaseEvidenceError)
    if set(report) != set(CAPABILITY_NAMES):
        raise DatabaseEvidenceError(
            "databaseValidationEvidence requires all nine capability categories"
        )
    evidence_by_capability: dict[str, set[str]] = {
        name: set() for name in CAPABILITY_NAMES
    }
    for item in operation_evidence:
        evidence_by_capability[item["capability"]].add(item["operationId"])
    normalized: dict[str, Any] = {}
    item_fields = {
        "permission",
        "status",
        "operationIds",
        "appliedOperationIds",
        "verifiedOperationIds",
        "applied",
        "verified",
        "partial",
    }
    for capability in CAPABILITY_NAMES:
        item = _mapping(
            report[capability],
            f"capabilityReport.{capability}",
            DatabaseEvidenceError,
        )
        _exact_keys(
            item,
            item_fields,
            f"capabilityReport.{capability}",
            DatabaseEvidenceError,
        )
        operation_ids = set(
            _string_list(
                item["operationIds"],
                f"capabilityReport.{capability}.operationIds",
                DatabaseEvidenceError,
                allow_empty=True,
            )
        )
        applied_ids = set(
            _string_list(
                item["appliedOperationIds"],
                f"capabilityReport.{capability}.appliedOperationIds",
                DatabaseEvidenceError,
                allow_empty=True,
            )
        )
        verified_ids = set(
            _string_list(
                item["verifiedOperationIds"],
                f"capabilityReport.{capability}.verifiedOperationIds",
                DatabaseEvidenceError,
                allow_empty=True,
            )
        )
        expected_ids = evidence_by_capability[capability]
        if operation_ids != expected_ids or applied_ids != expected_ids or verified_ids != expected_ids:
            raise DatabaseEvidenceError(
                "capability report operation coverage does not match final evidence"
            )
        if expected_ids:
            if (
                item["permission"] != "approval-required"
                or item["status"] != "verified"
                or item["applied"] is not True
                or item["verified"] is not True
                or item["partial"] is not False
            ):
                raise DatabaseEvidenceError(
                    "requested capability is not completely applied and verified"
                )
        else:
            expected_status = (
                "denied"
                if item["permission"] == "denied"
                else "not_requested"
            )
            if (
                item["permission"] not in {"denied", "approval-required"}
                or item["status"] != expected_status
                or item["applied"] is not False
                or item["verified"] is not False
                or item["partial"] is not False
            ):
                raise DatabaseEvidenceError(
                    "unrequested capability permission/status is inconsistent"
                )
        normalized[capability] = deepcopy(dict(item))
    return normalized


def validate_database_validation_evidence(
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate the closed Provider evidence envelope consumed by the Runner."""

    envelope = _mapping(
        evidence, "databaseValidationEvidence", DatabaseEvidenceError
    )
    fields = {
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
    }
    _exact_keys(
        envelope, fields, "databaseValidationEvidence", DatabaseEvidenceError
    )
    _schema_version(
        envelope["schemaVersion"],
        "databaseValidationEvidence",
        DatabaseEvidenceError,
    )
    if envelope["evidenceType"] != "database-schema-verification":
        raise DatabaseEvidenceError("databaseValidationEvidence type is invalid")
    if envelope["state"] != "schema_verified":
        raise DatabaseEvidenceError("databaseValidationEvidence is not terminal")

    task = _mapping(envelope["taskBinding"], "taskBinding", DatabaseEvidenceError)
    _exact_keys(
        task,
        {
            "taskId",
            "definitionHash",
            "executionRole",
            "databaseMode",
            "databaseCapabilities",
            "databaseScopes",
            "requiresApproval",
        },
        "taskBinding",
        DatabaseEvidenceError,
    )
    _identifier(task["taskId"], "taskBinding.taskId", DatabaseEvidenceError)
    _sha256(
        task["definitionHash"], "taskBinding.definitionHash", DatabaseEvidenceError
    )
    capabilities = _string_list(
        task["databaseCapabilities"],
        "taskBinding.databaseCapabilities",
        DatabaseEvidenceError,
    )
    if not set(capabilities) <= set(CAPABILITY_NAMES):
        raise DatabaseEvidenceError("taskBinding has unknown database capabilities")
    scopes = _scopes(
        task["databaseScopes"], "taskBinding.databaseScopes", DatabaseEvidenceError
    )
    if (
        task["executionRole"] != "database-schema-executor"
        or task["databaseMode"] != "migration-provider"
        or task["requiresApproval"] is not True
        or not scopes
    ):
        raise DatabaseEvidenceError("taskBinding is not a Schema Executor contract")

    manifest = _mapping(
        envelope["manifestBinding"], "manifestBinding", DatabaseEvidenceError
    )
    _exact_keys(
        manifest,
        {
            "manifestId",
            "manifestHash",
            "scopeHash",
            "idempotencyKey",
            "connectionRef",
        },
        "manifestBinding",
        DatabaseEvidenceError,
    )
    _identifier(
        manifest["manifestId"], "manifestBinding.manifestId", DatabaseEvidenceError
    )
    _opaque_ref(
        manifest["connectionRef"],
        "manifestBinding.connectionRef",
        DatabaseEvidenceError,
    )
    for field in ("manifestHash", "scopeHash", "idempotencyKey"):
        _sha256(
            manifest[field], f"manifestBinding.{field}", DatabaseEvidenceError
        )

    approval = _mapping(
        envelope["approvalBinding"], "approvalBinding", DatabaseEvidenceError
    )
    _exact_keys(
        approval,
        {
            "approvalId",
            "approvalHash",
            "manifestHash",
            "scopeHash",
            "capabilities",
            "connectionRef",
        },
        "approvalBinding",
        DatabaseEvidenceError,
    )
    _identifier(
        approval["approvalId"], "approvalBinding.approvalId", DatabaseEvidenceError
    )
    _opaque_ref(
        approval["connectionRef"],
        "approvalBinding.connectionRef",
        DatabaseEvidenceError,
    )
    approved_capabilities = _string_list(
        approval["capabilities"],
        "approvalBinding.capabilities",
        DatabaseEvidenceError,
    )
    if set(approved_capabilities) != set(capabilities):
        raise DatabaseEvidenceError("approval capabilities do not match the Task")
    for field in ("approvalHash", "manifestHash", "scopeHash"):
        _sha256(
            approval[field], f"approvalBinding.{field}", DatabaseEvidenceError
        )

    authorization = _validate_provider_authorization_receipt(
        envelope["providerAuthorization"]
    )
    apply_binding = _mapping(
        envelope["applyBinding"], "applyBinding", DatabaseEvidenceError
    )
    _exact_keys(
        apply_binding,
        {
            "providerId",
            "manifestHash",
            "approvalId",
            "receiptHash",
            "idempotencyKey",
            "connectionRef",
            "rolledBack",
        },
        "applyBinding",
        DatabaseEvidenceError,
    )
    if apply_binding["providerId"] != "database-migration-provider":
        raise DatabaseEvidenceError("applyBinding provider is invalid")
    _identifier(
        apply_binding["approvalId"], "applyBinding.approvalId", DatabaseEvidenceError
    )
    _opaque_ref(
        apply_binding["connectionRef"],
        "applyBinding.connectionRef",
        DatabaseEvidenceError,
    )
    for field in ("manifestHash", "receiptHash", "idempotencyKey"):
        _sha256(
            apply_binding[field], f"applyBinding.{field}", DatabaseEvidenceError
        )
    if apply_binding["rolledBack"] is not False:
        raise DatabaseEvidenceError("rolled-back apply cannot be final evidence")

    verification = _mapping(
        envelope["verificationBinding"],
        "verificationBinding",
        DatabaseEvidenceError,
    )
    _exact_keys(
        verification,
        {"manifestHash", "applyReceiptHash", "receiptHash"},
        "verificationBinding",
        DatabaseEvidenceError,
    )
    for field in ("manifestHash", "applyReceiptHash", "receiptHash"):
        _sha256(
            verification[field],
            f"verificationBinding.{field}",
            DatabaseEvidenceError,
        )

    if not isinstance(envelope["operationEvidence"], list) or not envelope[
        "operationEvidence"
    ]:
        raise DatabaseEvidenceError("operationEvidence must be non-empty")
    operation_fields = {
        "operationId",
        "capability",
        "applyStatus",
        "applyEvidenceHash",
        "verificationStatus",
        "verificationEvidenceHash",
    }
    operation_evidence: list[dict[str, Any]] = []
    seen_operations: set[str] = set()
    for index, raw_item in enumerate(envelope["operationEvidence"]):
        item = _mapping(
            raw_item, f"operationEvidence[{index}]", DatabaseEvidenceError
        )
        _exact_keys(
            item,
            operation_fields,
            f"operationEvidence[{index}]",
            DatabaseEvidenceError,
        )
        operation_id = _identifier(
            item["operationId"],
            f"operationEvidence[{index}].operationId",
            DatabaseEvidenceError,
        )
        if operation_id in seen_operations:
            raise DatabaseEvidenceError("operationEvidence contains duplicate operations")
        seen_operations.add(operation_id)
        if item["capability"] not in CAPABILITY_NAMES:
            raise DatabaseEvidenceError("operationEvidence capability is invalid")
        if item["applyStatus"] not in {"applied", "unchanged"}:
            raise DatabaseEvidenceError("operationEvidence apply is incomplete")
        if item["verificationStatus"] != "verified":
            raise DatabaseEvidenceError("operationEvidence verification is incomplete")
        _sha256(
            item["applyEvidenceHash"],
            f"operationEvidence[{index}].applyEvidenceHash",
            DatabaseEvidenceError,
        )
        _sha256(
            item["verificationEvidenceHash"],
            f"operationEvidence[{index}].verificationEvidenceHash",
            DatabaseEvidenceError,
        )
        operation_evidence.append(deepcopy(dict(item)))

    capability_report = _validate_final_capability_report(
        envelope["capabilityReport"], operation_evidence
    )
    manifest_hash = manifest["manifestHash"]
    if not (
        approval["manifestHash"]
        == authorization["manifestHash"]
        == apply_binding["manifestHash"]
        == verification["manifestHash"]
        == manifest_hash
    ):
        raise DatabaseEvidenceError("manifest binding drifted across database evidence")
    if approval["scopeHash"] != manifest["scopeHash"]:
        raise DatabaseEvidenceError("scope binding drifted across database evidence")
    if not (
        approval["approvalId"]
        == authorization["approvalId"]
        == apply_binding["approvalId"]
    ) or approval["approvalHash"] != authorization["approvalHash"]:
        raise DatabaseEvidenceError("approval binding drifted across database evidence")
    if not (
        manifest["connectionRef"]
        == approval["connectionRef"]
        == authorization["connectionRef"]
        == apply_binding["connectionRef"]
    ):
        raise DatabaseEvidenceError("connection binding drifted across database evidence")
    if manifest["idempotencyKey"] != apply_binding["idempotencyKey"]:
        raise DatabaseEvidenceError("idempotency binding drifted across database evidence")
    if verification["applyReceiptHash"] != apply_binding["receiptHash"]:
        raise DatabaseEvidenceError("verification is not bound to the apply receipt")
    supplied_hash = _sha256(
        envelope["evidenceHash"],
        "databaseValidationEvidence.evidenceHash",
        DatabaseEvidenceError,
    )
    if supplied_hash != compute_database_validation_evidence_hash(envelope):
        raise DatabaseEvidenceError("databaseValidationEvidence hash is invalid")
    normalized = deepcopy(dict(envelope))
    normalized["operationEvidence"] = operation_evidence
    normalized["capabilityReport"] = capability_report
    return normalized


def build_database_validation_evidence(
    task: Mapping[str, Any],
    mission: Mapping[str, Any],
    manifest: Mapping[str, Any],
    approval: Mapping[str, Any],
    provider: Mapping[str, Any],
    apply_receipt: Mapping[str, Any],
    verification_receipt: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the closed, hash-bound terminal database evidence envelope."""

    task_capabilities, task_scopes, task_id, task_hash = _validate_task_database(task)
    manifest_object = validate_manifest(manifest, task, mission)
    approval_object = validate_approval(approval, manifest_object, mission)
    authorization = authorize_connection(provider, manifest_object, approval_object)
    validate_apply_receipt(
        apply_receipt,
        manifest_object,
        approval_object,
        mission,
        provider,
    )
    apply_object = _validate_apply_shape(apply_receipt, manifest_object, mission)
    validate_verification_receipt(
        verification_receipt,
        apply_object,
        manifest_object,
        approval_object,
        mission,
        provider,
    )
    verification_object = _validate_verification_shape(
        verification_receipt, apply_object, manifest_object, mission
    )
    operations = {
        operation["id"]: operation for operation in manifest_object["operations"]
    }
    apply_results = {
        result["operationId"]: result for result in apply_object["operationResults"]
    }
    verify_results = {
        result["operationId"]: result
        for result in verification_object["operationEvidence"]
    }
    operation_evidence = [
        {
            "operationId": operation_id,
            "capability": operation["capability"],
            "applyStatus": apply_results[operation_id]["status"],
            "applyEvidenceHash": apply_results[operation_id]["evidenceHash"],
            "verificationStatus": verify_results[operation_id]["status"],
            "verificationEvidenceHash": verify_results[operation_id]["evidenceHash"],
        }
        for operation_id, operation in operations.items()
    ]
    envelope: dict[str, Any] = {
        "schemaVersion": 1,
        "evidenceType": "database-schema-verification",
        "taskBinding": {
            "taskId": task_id,
            "definitionHash": task_hash,
            "executionRole": "database-schema-executor",
            "databaseMode": "migration-provider",
            "databaseCapabilities": list(task_capabilities),
            "databaseScopes": list(task_scopes),
            "requiresApproval": True,
        },
        "manifestBinding": {
            "manifestId": manifest_object["manifestId"],
            "manifestHash": manifest_object["manifestHash"],
            "scopeHash": compute_scope_hash(manifest_object["allowedScopes"]),
            "idempotencyKey": manifest_object["idempotencyKey"],
            "connectionRef": manifest_object["connectionRef"],
        },
        "approvalBinding": {
            "approvalId": approval_object["approvalId"],
            "approvalHash": compute_approval_hash(approval_object),
            "manifestHash": approval_object["manifestHash"],
            "scopeHash": approval_object["scopeHash"],
            "capabilities": sorted(approval_object["capabilities"]),
            "connectionRef": approval_object["connectionRef"],
        },
        "providerAuthorization": authorization,
        "applyBinding": {
            "providerId": apply_object["providerId"],
            "manifestHash": apply_object["manifestHash"],
            "approvalId": apply_object["approvalId"],
            "receiptHash": apply_object["providerReceiptHash"],
            "idempotencyKey": apply_object["idempotencyKey"],
            "connectionRef": apply_object["connectionRef"],
            "rolledBack": apply_object["rolledBack"],
        },
        "verificationBinding": {
            "manifestHash": verification_object["manifestHash"],
            "applyReceiptHash": verification_object["applyReceiptHash"],
            "receiptHash": verification_object["verificationReceiptHash"],
        },
        "operationEvidence": operation_evidence,
        "capabilityReport": deepcopy(verification_object["capabilityReport"]),
        "state": "schema_verified",
    }
    envelope["evidenceHash"] = compute_database_validation_evidence_hash(envelope)
    return validate_database_validation_evidence(envelope)


def transition_state(state: str, event: str) -> str:
    """Apply one of the four legal edges across the five migration states."""

    if state not in STATE_NAMES:
        raise DatabaseStateError("unknown database migration state")
    if not isinstance(event, str) or not event:
        raise DatabaseStateError("database migration event must be non-empty")
    next_state = _TRANSITIONS.get((state, event))
    if next_state is None:
        raise DatabaseStateError("illegal database migration state transition")
    return next_state
