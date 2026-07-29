#!/usr/bin/env python3
"""Pure Studio action submission/result contracts.

The module validates the neutral pull protocol boundary between Studio and a
provider.  It writes no runtime state, starts no operation, and does not keep a
second ledger; callers receive normalized, hash-bound envelopes only.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import PurePosixPath
import re
from typing import Any, Mapping, Sequence


class ActionResultContractError(ValueError):
    """Raised when a Studio action contract is incomplete or unsafe."""


STATUS_VALUES = frozenset(
    {
        "next_action_ready",
        "user_gate",
        "active_operation",
        "repair_required",
        "deferred",
        "done",
        "blocked",
        "failed",
    }
)
ACTION_VALUES = frozenset({"continue", "submit"})
SOURCE_KINDS = frozenset({"structured_contract", "code", "test", "dependency"})
FULL_READ_SOURCE_KINDS = frozenset({"code", "test", "dependency"})
REPAIR_RESUBMIT_ACTIONS = frozenset({"continue", "submit"})
USER_GATE_KINDS = frozenset(
    {"pre_response_read", "approval_required", "clarification_required"}
)
LOW_SIGNAL_BLOCKER_CODES = frozenset(
    {"low_signal", "insufficient_signal", "unclear", "unknown", "not_enough_context"}
)
TARGET_MODES = frozenset({"field_patch", "scoped_patch", "response"})

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_HEAD_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_FIELD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _canonical_hash(value: Mapping[str, Any]) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _object(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ActionResultContractError(f"{label} must be an object")
    return value


def _exact_fields(value: Mapping[str, Any], fields: set[str], label: str) -> None:
    if set(value) != fields:
        raise ActionResultContractError(f"{label} fields are invalid")


def _string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ActionResultContractError(f"{label} must be a non-empty string")
    return value


def _identifier(value: Any, label: str) -> str:
    text = _string(value, label)
    if not _ID_RE.fullmatch(text):
        raise ActionResultContractError(f"{label} is invalid")
    return text


def _hash(value: Any, label: str) -> str:
    text = _string(value, label)
    if not _HASH_RE.fullmatch(text):
        raise ActionResultContractError(f"{label} must be a lowercase sha256")
    return text


def _git_head(value: Any, label: str) -> str:
    text = _string(value, label)
    if not _GIT_HEAD_RE.fullmatch(text):
        raise ActionResultContractError(f"{label} must be a git object id")
    return text


def _path(value: Any, label: str) -> str:
    text = _string(value, label)
    path = PurePosixPath(text)
    if path.is_absolute() or "\\" in text or text != path.as_posix():
        raise ActionResultContractError(f"{label} must be a repository-relative POSIX path")
    if not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise ActionResultContractError(f"{label} escapes the repository")
    return text


def _string_list(
    values: Any,
    label: str,
    *,
    allow_empty: bool = False,
    field_names: bool = False,
    paths: bool = False,
) -> list[str]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise ActionResultContractError(f"{label} must be an array")
    if not allow_empty and not values:
        raise ActionResultContractError(f"{label} must not be empty")
    result: list[str] = []
    for index, value in enumerate(values):
        item_label = f"{label}[{index}]"
        if paths:
            result.append(_path(value, item_label))
        else:
            text = _string(value, item_label)
            if field_names and not _FIELD_RE.fullmatch(text):
                raise ActionResultContractError(f"{item_label} is not a field identifier")
            result.append(text)
    if len(result) != len(set(result)):
        raise ActionResultContractError(f"{label} must be unique")
    return result


def _validate_read_group(group: Any, label: str) -> dict[str, Any]:
    group_object = _object(group, label)
    _exact_fields(group_object, {"groupId", "fields"}, label)
    return {
        "groupId": _identifier(group_object.get("groupId"), f"{label}.groupId"),
        "fields": _string_list(
            group_object.get("fields"),
            f"{label}.fields",
            field_names=True,
        ),
    }


def _validate_source_requirement(item: Any, label: str) -> dict[str, Any]:
    item_object = _object(item, label)
    _exact_fields(
        item_object,
        {"path", "sourceKind", "contentHash", "mustReadFull", "readGroups"},
        label,
    )
    source_kind = _string(item_object.get("sourceKind"), f"{label}.sourceKind")
    if source_kind not in SOURCE_KINDS:
        raise ActionResultContractError(f"{label}.sourceKind is invalid")
    must_read_full = item_object.get("mustReadFull")
    if not isinstance(must_read_full, bool):
        raise ActionResultContractError(f"{label}.mustReadFull must be boolean")
    raw_groups = item_object.get("readGroups")
    if not isinstance(raw_groups, Sequence) or isinstance(raw_groups, (str, bytes)):
        raise ActionResultContractError(f"{label}.readGroups must be an array")
    read_groups = [
        _validate_read_group(group, f"{label}.readGroups[{index}]")
        for index, group in enumerate(raw_groups)
    ]
    group_ids = [group["groupId"] for group in read_groups]
    if len(group_ids) != len(set(group_ids)):
        raise ActionResultContractError(f"{label}.readGroups groupId must be unique")
    if source_kind in FULL_READ_SOURCE_KINDS:
        if not must_read_full:
            raise ActionResultContractError(
                f"{label} {source_kind} source must require mustReadFull"
            )
        if read_groups:
            raise ActionResultContractError(
                f"{label} {source_kind} source cannot use field-level readGroups"
            )
    elif must_read_full and read_groups:
        raise ActionResultContractError(
            f"{label} structured contract full-read source cannot use readGroups"
        )
    elif not must_read_full and not read_groups:
        raise ActionResultContractError(
            f"{label} structured contract field-read source requires readGroups"
        )
    return {
        "path": _path(item_object.get("path"), f"{label}.path"),
        "sourceKind": source_kind,
        "contentHash": _hash(item_object.get("contentHash"), f"{label}.contentHash"),
        "mustReadFull": must_read_full,
        "readGroups": read_groups,
    }


def _validate_sources(values: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)) or not values:
        raise ActionResultContractError(f"{label} must be a non-empty array")
    sources = [
        _validate_source_requirement(item, f"{label}[{index}]")
        for index, item in enumerate(values)
    ]
    paths = [item["path"] for item in sources]
    if len(paths) != len(set(paths)):
        raise ActionResultContractError(f"{label}.path must be unique")
    return sources


def _source_identity(source: Mapping[str, Any]) -> tuple[str, str, str]:
    return (source["path"], source["sourceKind"], source["contentHash"])


def _source_groups(source: Mapping[str, Any]) -> set[str]:
    return {group["groupId"] for group in source["readGroups"]}


def _validate_read_receipt(item: Any, label: str) -> dict[str, Any]:
    receipt = _object(item, label)
    _exact_fields(
        receipt,
        {"path", "sourceKind", "contentHash", "fullRead", "deliveredGroupIds"},
        label,
    )
    source_kind = _string(receipt.get("sourceKind"), f"{label}.sourceKind")
    if source_kind not in SOURCE_KINDS:
        raise ActionResultContractError(f"{label}.sourceKind is invalid")
    full_read = receipt.get("fullRead")
    if not isinstance(full_read, bool):
        raise ActionResultContractError(f"{label}.fullRead must be boolean")
    groups = _string_list(
        receipt.get("deliveredGroupIds"),
        f"{label}.deliveredGroupIds",
        allow_empty=True,
    )
    if source_kind in FULL_READ_SOURCE_KINDS:
        if full_read is not True:
            raise ActionResultContractError(f"{label} {source_kind} receipt must be full-read")
        if groups:
            raise ActionResultContractError(
                f"{label} {source_kind} receipt cannot use deliveredGroupIds"
            )
    elif full_read and groups:
        raise ActionResultContractError(
            f"{label} structured full-read receipt cannot use deliveredGroupIds"
        )
    elif not full_read and not groups:
        raise ActionResultContractError(
            f"{label} structured receipt requires deliveredGroupIds"
        )
    return {
        "path": _path(receipt.get("path"), f"{label}.path"),
        "sourceKind": source_kind,
        "contentHash": _hash(receipt.get("contentHash"), f"{label}.contentHash"),
        "fullRead": full_read,
        "deliveredGroupIds": groups,
    }


def _validate_read_receipts(values: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise ActionResultContractError(f"{label} must be an array")
    receipts = [
        _validate_read_receipt(item, f"{label}[{index}]")
        for index, item in enumerate(values)
    ]
    identities = [_source_identity(receipt) for receipt in receipts]
    if len(identities) != len(set(identities)):
        raise ActionResultContractError(f"{label} source receipts must be unique")
    return receipts


def _validate_write_target(item: Any, label: str) -> dict[str, Any]:
    target = _object(item, label)
    _exact_fields(target, {"targetId", "path", "mode", "required"}, label)
    mode = _string(target.get("mode"), f"{label}.mode")
    if mode not in TARGET_MODES:
        raise ActionResultContractError(f"{label}.mode is invalid")
    required = target.get("required")
    if not isinstance(required, bool):
        raise ActionResultContractError(f"{label}.required must be boolean")
    return {
        "targetId": _identifier(target.get("targetId"), f"{label}.targetId"),
        "path": _path(target.get("path"), f"{label}.path"),
        "mode": mode,
        "required": required,
    }


def _validate_write_targets(values: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)) or not values:
        raise ActionResultContractError(f"{label} must be a non-empty array")
    targets = [
        _validate_write_target(item, f"{label}[{index}]")
        for index, item in enumerate(values)
    ]
    target_ids = [target["targetId"] for target in targets]
    if len(target_ids) != len(set(target_ids)):
        raise ActionResultContractError(f"{label}.targetId must be unique")
    paths = [target["path"] for target in targets]
    if len(paths) != len(set(paths)):
        raise ActionResultContractError(f"{label}.path must be unique")
    return targets


def _validate_submission_contract(value: Any, targets: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    contract = _object(value, "nextAction.submissionContract")
    _exact_fields(contract, {"action", "requiredTargetIds"}, "nextAction.submissionContract")
    action = _string(contract.get("action"), "nextAction.submissionContract.action")
    if action not in ACTION_VALUES:
        raise ActionResultContractError("nextAction.submissionContract.action must be continue or submit")
    required_ids = _string_list(
        contract.get("requiredTargetIds"),
        "nextAction.submissionContract.requiredTargetIds",
        allow_empty=True,
    )
    expected = sorted(target["targetId"] for target in targets if target["required"])
    if sorted(required_ids) != expected:
        raise ActionResultContractError(
            "nextAction.submissionContract.requiredTargetIds must match required writeTargets"
        )
    return {"action": action, "requiredTargetIds": required_ids}


def _validate_request_ref(value: Any) -> dict[str, Any]:
    ref = _object(value, "requestRef")
    _exact_fields(ref, {"resultId", "actionResultHash"}, "requestRef")
    return {
        "resultId": _identifier(ref.get("resultId"), "requestRef.resultId"),
        "actionResultHash": _hash(ref.get("actionResultHash"), "requestRef.actionResultHash"),
    }


def _validate_target_receipt(item: Any, label: str) -> dict[str, Any]:
    receipt = _object(item, label)
    _exact_fields(receipt, {"targetId", "path", "mode", "submitted", "payloadHash"}, label)
    mode = _string(receipt.get("mode"), f"{label}.mode")
    if mode not in TARGET_MODES:
        raise ActionResultContractError(f"{label}.mode is invalid")
    submitted = receipt.get("submitted")
    if not isinstance(submitted, bool):
        raise ActionResultContractError(f"{label}.submitted must be boolean")
    return {
        "targetId": _identifier(receipt.get("targetId"), f"{label}.targetId"),
        "path": _path(receipt.get("path"), f"{label}.path"),
        "mode": mode,
        "submitted": submitted,
        "payloadHash": _hash(receipt.get("payloadHash"), f"{label}.payloadHash"),
    }


def _validate_target_receipts(values: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
        raise ActionResultContractError(f"{label} must be an array")
    receipts = [
        _validate_target_receipt(item, f"{label}[{index}]")
        for index, item in enumerate(values)
    ]
    target_ids = [receipt["targetId"] for receipt in receipts]
    if len(target_ids) != len(set(target_ids)):
        raise ActionResultContractError(f"{label}.targetId must be unique")
    return receipts


def _validate_blocker(item: Any, label: str) -> dict[str, Any]:
    item_object = _object(item, label)
    _exact_fields(
        item_object,
        {"blockerId", "code", "target", "reason", "actionable", "nextAction", "evidenceRefs"},
        label,
    )
    code = _identifier(item_object.get("code"), f"{label}.code")
    actionable = item_object.get("actionable")
    if actionable is not True:
        raise ActionResultContractError(f"{label} must be actionable")
    if code in LOW_SIGNAL_BLOCKER_CODES:
        raise ActionResultContractError(
            f"{label} is low-signal and must be represented as deferred"
        )
    return {
        "blockerId": _identifier(item_object.get("blockerId"), f"{label}.blockerId"),
        "code": code,
        "target": _string(item_object.get("target"), f"{label}.target"),
        "reason": _string(item_object.get("reason"), f"{label}.reason"),
        "actionable": True,
        "nextAction": _string(item_object.get("nextAction"), f"{label}.nextAction"),
        "evidenceRefs": _string_list(item_object.get("evidenceRefs"), f"{label}.evidenceRefs"),
    }


def _validate_repair_envelope(value: Any) -> dict[str, Any]:
    envelope = _object(value, "repair")
    _exact_fields(
        envelope,
        {"fingerprint", "targetId", "path", "field", "writeScope", "resubmit"},
        "repair",
    )
    write_scope = _object(envelope.get("writeScope"), "repair.writeScope")
    _exact_fields(write_scope, {"paths", "mode"}, "repair.writeScope")
    mode = _string(write_scope.get("mode"), "repair.writeScope.mode")
    if mode not in {"field_patch", "scoped_patch"}:
        raise ActionResultContractError("repair.writeScope.mode is invalid")
    resubmit = _object(envelope.get("resubmit"), "repair.resubmit")
    _exact_fields(resubmit, {"action", "requiredFields"}, "repair.resubmit")
    action = _string(resubmit.get("action"), "repair.resubmit.action")
    if action not in REPAIR_RESUBMIT_ACTIONS:
        raise ActionResultContractError("repair.resubmit.action must be continue or submit")
    paths = _string_list(write_scope.get("paths"), "repair.writeScope.paths", paths=True)
    path = _path(envelope.get("path"), "repair.path")
    if path not in paths:
        raise ActionResultContractError("repair.path must be inside repair.writeScope.paths")
    return {
        "fingerprint": _hash(envelope.get("fingerprint"), "repair.fingerprint"),
        "targetId": _identifier(envelope.get("targetId"), "repair.targetId"),
        "path": path,
        "field": _string(envelope.get("field"), "repair.field"),
        "writeScope": {
            "paths": paths,
            "mode": mode,
        },
        "resubmit": {
            "action": action,
            "requiredFields": _string_list(
                resubmit.get("requiredFields"),
                "repair.resubmit.requiredFields",
                field_names=True,
            ),
        },
    }


def _validate_user_gate(value: Any) -> dict[str, Any]:
    gate = _object(value, "userGate")
    _exact_fields(
        gate,
        {"gateId", "gateKind", "prompt", "preResponseReadGate", "allowedActions"},
        "userGate",
    )
    gate_kind = _string(gate.get("gateKind"), "userGate.gateKind")
    if gate_kind not in USER_GATE_KINDS:
        raise ActionResultContractError("userGate.gateKind is invalid")
    pre_response = _object(gate.get("preResponseReadGate"), "userGate.preResponseReadGate")
    _exact_fields(pre_response, {"required", "readBeforeResponding", "sources"}, "userGate.preResponseReadGate")
    required = pre_response.get("required")
    read_before = pre_response.get("readBeforeResponding")
    if not isinstance(required, bool) or not isinstance(read_before, bool):
        raise ActionResultContractError("userGate.preResponseReadGate booleans are invalid")
    sources = _validate_sources(pre_response.get("sources"), "userGate.preResponseReadGate.sources")
    if gate_kind == "pre_response_read" and (required is not True or read_before is not True):
        raise ActionResultContractError("pre_response_read gate must require reading before response")
    actions = _string_list(gate.get("allowedActions"), "userGate.allowedActions")
    if any(action not in ACTION_VALUES for action in actions):
        raise ActionResultContractError("userGate.allowedActions must be continue or submit")
    return {
        "gateId": _identifier(gate.get("gateId"), "userGate.gateId"),
        "gateKind": gate_kind,
        "prompt": _string(gate.get("prompt"), "userGate.prompt"),
        "preResponseReadGate": {
            "required": required,
            "readBeforeResponding": read_before,
            "sources": sources,
        },
        "allowedActions": actions,
    }


def _validate_next_action(value: Any) -> dict[str, Any]:
    next_action = _object(value, "nextAction")
    _exact_fields(
        next_action,
        {"action", "reason", "sources", "writeTargets", "submissionContract"},
        "nextAction",
    )
    action = _string(next_action.get("action"), "nextAction.action")
    if action not in ACTION_VALUES:
        raise ActionResultContractError("nextAction.action must be continue or submit")
    write_targets = _validate_write_targets(
        next_action.get("writeTargets"),
        "nextAction.writeTargets",
    )
    submission_contract = _validate_submission_contract(
        next_action.get("submissionContract"),
        write_targets,
    )
    if submission_contract["action"] != action:
        raise ActionResultContractError(
            "nextAction.submissionContract.action must match nextAction.action"
        )
    return {
        "action": action,
        "reason": _string(next_action.get("reason"), "nextAction.reason"),
        "sources": _validate_sources(next_action.get("sources"), "nextAction.sources"),
        "writeTargets": write_targets,
        "submissionContract": submission_contract,
    }


def _validate_hash_bound(payload: Mapping[str, Any], hash_field: str, label: str) -> None:
    expected = _hash(payload.get(hash_field), f"{label}.{hash_field}")
    body = dict(payload)
    body.pop(hash_field)
    if _canonical_hash(body) != expected:
        raise ActionResultContractError(f"{label}.{hash_field} does not match")


def build_submission(
    *,
    action_id: str,
    request_ref: Mapping[str, Any],
    run_id: str,
    task_id: str,
    action: str,
    expected_git_head: str,
    contract_hash: str,
    sources: Sequence[Mapping[str, Any]],
    read_receipts: Sequence[Mapping[str, Any]] | None = None,
    target_receipts: Sequence[Mapping[str, Any]] | None = None,
    payload: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a hash-bound `continue` or `submit` request."""

    if action not in ACTION_VALUES:
        raise ActionResultContractError("action must be continue or submit")
    submission = {
        "schemaVersion": 1,
        "actionId": _identifier(action_id, "action_id"),
        "requestRef": _validate_request_ref(request_ref),
        "runId": _identifier(run_id, "run_id"),
        "taskId": _identifier(task_id, "task_id"),
        "action": action,
        "expectedGitHead": _git_head(expected_git_head, "expected_git_head"),
        "contractHash": _hash(contract_hash, "contract_hash"),
        "sources": _validate_sources(sources, "sources"),
        "readReceipts": _validate_read_receipts(read_receipts or [], "readReceipts"),
        "targetReceipts": _validate_target_receipts(
            target_receipts or [],
            "targetReceipts",
        ),
        "payload": dict(_object(payload or {}, "payload")),
    }
    submission["submissionHash"] = _canonical_hash(submission)
    return submission


def validate_action_submission(submission: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize a Studio action submission."""

    submission = _object(submission, "submission")
    _exact_fields(
        submission,
        {
            "schemaVersion",
            "actionId",
            "requestRef",
            "runId",
            "taskId",
            "action",
            "expectedGitHead",
            "contractHash",
            "sources",
            "readReceipts",
            "targetReceipts",
            "payload",
            "submissionHash",
        },
        "submission",
    )
    action = _string(submission.get("action"), "submission.action")
    if action not in ACTION_VALUES:
        raise ActionResultContractError("submission.action must be continue or submit")
    normalized = build_submission(
        action_id=submission.get("actionId"),
        request_ref=submission.get("requestRef"),
        run_id=submission.get("runId"),
        task_id=submission.get("taskId"),
        action=action,
        expected_git_head=submission.get("expectedGitHead"),
        contract_hash=submission.get("contractHash"),
        sources=submission.get("sources"),
        read_receipts=submission.get("readReceipts"),
        target_receipts=submission.get("targetReceipts"),
        payload=_object(submission.get("payload"), "submission.payload"),
    )
    if normalized != dict(submission):
        raise ActionResultContractError("submission normalization drifted")
    _validate_hash_bound(submission, "submissionHash", "submission")
    return normalized


def _assert_receipts_cover_sources(
    sources: Sequence[Mapping[str, Any]],
    receipts: Sequence[Mapping[str, Any]],
    label: str,
) -> None:
    receipt_by_identity = {_source_identity(receipt): receipt for receipt in receipts}
    expected_identities = {_source_identity(source) for source in sources}
    if set(receipt_by_identity) != expected_identities:
        raise ActionResultContractError(
            f"{label} readReceipts must exactly match requested sources"
        )
    for source in sources:
        receipt = receipt_by_identity.get(_source_identity(source))
        if receipt is None:
            raise ActionResultContractError(f"{label} missing read receipt for {source['path']}")
        if source["mustReadFull"]:
            if receipt["fullRead"] is not True:
                raise ActionResultContractError(f"{label} requires full-read receipt for {source['path']}")
        else:
            required_groups = _source_groups(source)
            delivered = set(receipt["deliveredGroupIds"])
            if delivered != required_groups:
                raise ActionResultContractError(
                    f"{label} delivered readGroups must exactly match required groups for {source['path']}"
                )


def _assert_sources_exact(
    expected: Sequence[Mapping[str, Any]],
    actual: Sequence[Mapping[str, Any]],
    label: str,
) -> None:
    if list(actual) != list(expected):
        raise ActionResultContractError(f"{label} sources must exactly match requested sources")


def _assert_submission_context_matches(
    result: Mapping[str, Any],
    submission: Mapping[str, Any],
) -> None:
    if submission["requestRef"]["resultId"] != result["resultId"]:
        raise ActionResultContractError("submission requestRef.resultId does not match result")
    if submission["requestRef"]["actionResultHash"] != result["studioActionResultHash"]:
        raise ActionResultContractError("submission requestRef.actionResultHash does not match result")
    for field in ("runId", "taskId", "expectedGitHead", "contractHash"):
        if submission[field] != result[field]:
            raise ActionResultContractError(f"submission {field} does not match result")


def _assert_target_receipts_cover_next_action(
    next_action: Mapping[str, Any],
    receipts: Sequence[Mapping[str, Any]],
) -> None:
    receipt_by_id = {receipt["targetId"]: receipt for receipt in receipts}
    targets = {target["targetId"]: target for target in next_action["writeTargets"]}
    required = set(next_action["submissionContract"]["requiredTargetIds"])
    if set(receipt_by_id) - set(targets):
        raise ActionResultContractError("targetReceipts include targets outside nextAction.writeTargets")
    missing = required - {target_id for target_id, receipt in receipt_by_id.items() if receipt["submitted"]}
    if missing:
        raise ActionResultContractError("targetReceipts missing submitted requiredTargetIds")
    for target_id, receipt in receipt_by_id.items():
        target = targets[target_id]
        if receipt["path"] != target["path"] or receipt["mode"] != target["mode"]:
            raise ActionResultContractError("targetReceipts must match nextAction writeTargets")


def _assert_target_receipt_covers_repair(
    repair: Mapping[str, Any],
    receipts: Sequence[Mapping[str, Any]],
) -> None:
    receipt_by_id = {receipt["targetId"]: receipt for receipt in receipts}
    if set(receipt_by_id) != {repair["targetId"]}:
        raise ActionResultContractError(
            "targetReceipts must contain only the declared repair targetId"
        )
    receipt = receipt_by_id.get(repair["targetId"])
    if receipt is None or receipt["submitted"] is not True:
        raise ActionResultContractError("targetReceipts missing submitted repair targetId")
    if receipt["path"] != repair["path"] or receipt["mode"] != repair["writeScope"]["mode"]:
        raise ActionResultContractError("targetReceipts must match repair targetId path and mode")


def _assert_payload_contains_fields(
    payload: Mapping[str, Any],
    required_fields: Sequence[str],
) -> None:
    missing = [field for field in required_fields if field not in payload]
    if missing:
        raise ActionResultContractError("submission payload missing repair requiredFields")


def validate_pre_response_delivery(
    result: Mapping[str, Any],
    submission: Mapping[str, Any],
) -> dict[str, Any]:
    """Verify a pre-response user gate has delivered every required read."""

    normalized_result = validate_action_result(result)
    normalized_submission = validate_action_submission(submission)
    if normalized_result["status"] != "user_gate":
        raise ActionResultContractError("pre-response delivery requires a user_gate result")
    gate = normalized_result["userGate"]
    if gate["gateKind"] != "pre_response_read":
        raise ActionResultContractError("pre-response delivery requires pre_response_read gate")
    _assert_submission_context_matches(normalized_result, normalized_submission)
    _assert_sources_exact(
        gate["preResponseReadGate"]["sources"],
        normalized_submission["sources"],
        "pre-response delivery",
    )
    _assert_receipts_cover_sources(
        gate["preResponseReadGate"]["sources"],
        normalized_submission["readReceipts"],
        "pre-response delivery",
    )
    return {
        "schemaVersion": 1,
        "resultId": normalized_result["resultId"],
        "actionId": normalized_submission["actionId"],
        "delivered": True,
    }


def validate_submission_against_result(
    result: Mapping[str, Any],
    submission: Mapping[str, Any],
) -> dict[str, Any]:
    """Verify a submission is bound to and satisfies its StudioActionResult."""

    normalized_result = validate_action_result(result)
    normalized_submission = validate_action_submission(submission)
    _assert_submission_context_matches(normalized_result, normalized_submission)
    if normalized_submission["action"] != normalized_result["action"]:
        raise ActionResultContractError("submission action does not match result action")
    _assert_sources_exact(
        normalized_result["sources"],
        normalized_submission["sources"],
        "result delivery",
    )
    if normalized_result["status"] == "next_action_ready":
        next_action = normalized_result["nextAction"]
        _assert_sources_exact(
            next_action["sources"],
            normalized_submission["sources"],
            "next-action delivery",
        )
        _assert_receipts_cover_sources(
            next_action["sources"],
            normalized_submission["readReceipts"],
            "next-action delivery",
        )
        _assert_target_receipts_cover_next_action(
            next_action,
            normalized_submission["targetReceipts"],
        )
    elif normalized_result["status"] == "repair_required":
        repair = normalized_result["repair"]
        _assert_receipts_cover_sources(
            normalized_result["sources"],
            normalized_submission["readReceipts"],
            "repair delivery",
        )
        _assert_target_receipt_covers_repair(
            repair,
            normalized_submission["targetReceipts"],
        )
        _assert_payload_contains_fields(
            normalized_submission["payload"],
            repair["resubmit"]["requiredFields"],
        )
    elif normalized_result["status"] == "user_gate":
        gate = normalized_result["userGate"]["preResponseReadGate"]
        if gate["required"]:
            _assert_receipts_cover_sources(
                gate["sources"],
                normalized_submission["readReceipts"],
                "pre-response delivery",
            )
    return {
        "schemaVersion": 1,
        "resultId": normalized_result["resultId"],
        "actionId": normalized_submission["actionId"],
        "bound": True,
    }


def build_action_result(
    *,
    result_id: str,
    run_id: str,
    task_id: str,
    status: str,
    action: str,
    expected_git_head: str,
    contract_hash: str,
    summary: str,
    sources: Sequence[Mapping[str, Any]],
    next_action: Mapping[str, Any] | None = None,
    user_gate: Mapping[str, Any] | None = None,
    repair: Mapping[str, Any] | None = None,
    blockers: Sequence[Mapping[str, Any]] | None = None,
    deferred_reason: str | None = None,
    operation: Mapping[str, Any] | None = None,
    failure: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a unified, hash-bound StudioActionResult envelope."""

    if status not in STATUS_VALUES:
        raise ActionResultContractError("status is invalid")
    if action not in ACTION_VALUES:
        raise ActionResultContractError("action must be continue or submit")
    normalized_blockers = [
        _validate_blocker(item, f"blockers[{index}]")
        for index, item in enumerate(blockers or [])
    ]
    result: dict[str, Any] = {
        "schemaVersion": 1,
        "resultId": _identifier(result_id, "result_id"),
        "runId": _identifier(run_id, "run_id"),
        "taskId": _identifier(task_id, "task_id"),
        "status": status,
        "action": action,
        "expectedGitHead": _git_head(expected_git_head, "expected_git_head"),
        "contractHash": _hash(contract_hash, "contract_hash"),
        "summary": _string(summary, "summary"),
        "sources": _validate_sources(sources, "sources"),
        "nextAction": None,
        "userGate": None,
        "repair": None,
        "blockers": normalized_blockers,
        "deferredReason": None,
        "operation": None,
        "failure": None,
    }
    if next_action is not None:
        result["nextAction"] = _validate_next_action(next_action)
    if user_gate is not None:
        result["userGate"] = _validate_user_gate(user_gate)
    if repair is not None:
        result["repair"] = _validate_repair_envelope(repair)
    if deferred_reason is not None:
        result["deferredReason"] = _string(deferred_reason, "deferred_reason")
    if operation is not None:
        operation_object = _object(operation, "operation")
        _exact_fields(operation_object, {"operationId", "provider", "receiptHash"}, "operation")
        result["operation"] = {
            "operationId": _identifier(operation_object.get("operationId"), "operation.operationId"),
            "provider": _identifier(operation_object.get("provider"), "operation.provider"),
            "receiptHash": _hash(operation_object.get("receiptHash"), "operation.receiptHash"),
        }
    if failure is not None:
        failure_object = _object(failure, "failure")
        _exact_fields(failure_object, {"code", "message", "evidenceRefs"}, "failure")
        result["failure"] = {
            "code": _identifier(failure_object.get("code"), "failure.code"),
            "message": _string(failure_object.get("message"), "failure.message"),
            "evidenceRefs": _string_list(failure_object.get("evidenceRefs"), "failure.evidenceRefs"),
        }
    _validate_status_requirements(result)
    result["studioActionResultHash"] = _canonical_hash(result)
    return result


def _validate_status_requirements(result: Mapping[str, Any]) -> None:
    status = result["status"]
    payload_fields = {
        "nextAction",
        "userGate",
        "repair",
        "deferredReason",
        "operation",
        "failure",
    }
    allowed_payloads = {
        "next_action_ready": {"nextAction"},
        "user_gate": {"userGate"},
        "active_operation": {"operation"},
        "repair_required": {"repair"},
        "deferred": {"deferredReason"},
        "done": set(),
        "blocked": set(),
        "failed": {"failure"},
    }
    unexpected = {
        field
        for field in payload_fields - allowed_payloads[status]
        if result.get(field) is not None
    }
    if unexpected:
        raise ActionResultContractError(
            f"{status} has status-incompatible payload fields"
        )
    if status == "next_action_ready" and result.get("nextAction") is None:
        raise ActionResultContractError("next_action_ready requires nextAction")
    if status == "next_action_ready":
        if result["action"] != result["nextAction"]["action"]:
            raise ActionResultContractError(
                "next_action_ready result.action must match nextAction.action"
            )
        if result["sources"] != result["nextAction"]["sources"]:
            raise ActionResultContractError(
                "next_action_ready sources must match nextAction.sources"
            )
    if status == "user_gate" and result.get("userGate") is None:
        raise ActionResultContractError("user_gate requires userGate")
    if status == "user_gate" and result["action"] not in result["userGate"]["allowedActions"]:
        raise ActionResultContractError(
            "user_gate result.action must be allowed by userGate"
        )
    if (
        status == "user_gate"
        and result["sources"] != result["userGate"]["preResponseReadGate"]["sources"]
    ):
        raise ActionResultContractError(
            "user_gate sources must match preResponseReadGate.sources"
        )
    if status == "active_operation" and result.get("operation") is None:
        raise ActionResultContractError("active_operation requires operation")
    if status == "repair_required" and result.get("repair") is None:
        raise ActionResultContractError("repair_required requires repair")
    if status == "repair_required" and result["action"] != result["repair"]["resubmit"]["action"]:
        raise ActionResultContractError("repair_required result.action must match repair resubmit action")
    if status == "deferred" and result.get("deferredReason") is None:
        raise ActionResultContractError("deferred requires deferredReason")
    if status == "blocked" and not result.get("blockers"):
        raise ActionResultContractError("blocked requires actionable blockers")
    if status == "failed" and result.get("failure") is None:
        raise ActionResultContractError("failed requires failure")
    if result.get("blockers") and status not in {"blocked", "failed"}:
        raise ActionResultContractError("blockers are only valid for blocked or failed results")


def validate_action_result(result: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize a unified StudioActionResult."""

    result = _object(result, "result")
    _exact_fields(
        result,
        {
            "schemaVersion",
            "resultId",
            "runId",
            "taskId",
            "status",
            "action",
            "expectedGitHead",
            "contractHash",
            "summary",
            "sources",
            "nextAction",
            "userGate",
            "repair",
            "blockers",
            "deferredReason",
            "operation",
            "failure",
            "studioActionResultHash",
        },
        "result",
    )
    if result.get("schemaVersion") != 1:
        raise ActionResultContractError("result.schemaVersion must be 1")
    normalized = build_action_result(
        result_id=result.get("resultId"),
        run_id=result.get("runId"),
        task_id=result.get("taskId"),
        status=_string(result.get("status"), "result.status"),
        action=_string(result.get("action"), "result.action"),
        expected_git_head=result.get("expectedGitHead"),
        contract_hash=result.get("contractHash"),
        summary=result.get("summary"),
        sources=result.get("sources"),
        next_action=result.get("nextAction"),
        user_gate=result.get("userGate"),
        repair=result.get("repair"),
        blockers=result.get("blockers"),
        deferred_reason=result.get("deferredReason"),
        operation=result.get("operation"),
        failure=result.get("failure"),
    )
    if normalized != dict(result):
        raise ActionResultContractError("result normalization drifted")
    _validate_hash_bound(result, "studioActionResultHash", "result")
    return normalized
