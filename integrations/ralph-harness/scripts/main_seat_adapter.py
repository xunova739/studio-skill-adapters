#!/usr/bin/env python3
"""Pure Main Seat contracts for bounded automatic Studio decisions.

This module never starts a model, writes run state, edits product files, invokes
Git, installs a Skill, or connects to an external service.  It builds and
validates the immutable surfaces used by a separately configured Provider.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any, Mapping, Sequence


class MainSeatContractError(ValueError):
    """A Main Seat policy, authorization, invocation, or decision is unsafe."""


INTEGRATION_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = INTEGRATION_ROOT.parents[1]
PROMPT_PATH = REPO_ROOT / "packages" / "studio-runner" / "references" / "main-seat-protocol.md"
DECISION_METHOD_PATH = (
    REPO_ROOT
    / "packages"
    / "studio-runner"
    / "references"
    / "main-seat-decision-method.md"
)
RUNTIME_VERSION = "studio-safe-runtime-v1"

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_ACTIONS = {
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
_FORBIDDEN_CAPABILITIES = {
    "approve_database",
    "edit_product",
    "expand_mission",
    "install_global",
    "merge_git",
    "read_credentials",
    "validate_own_work",
    "weaken_checks",
}
_POLICY_FIELDS = {
    "schemaVersion",
    "mainSeatPromptHash",
    "providerRuntimeVersion",
    "decisionAuthority",
    "heartbeatPolicy",
    "maxConsecutiveRetries",
    "notificationPolicy",
    "skillRouting",
}
_AUTHORIZATION_FIELDS = {
    "schemaVersion",
    "authorizationId",
    "runId",
    "issuedAt",
    "expiresAt",
    "missionHash",
    "mainSeatPromptHash",
    "providerRuntimeVersion",
    "controlMode",
    "grantedActions",
    "grantedByRef",
    "externalWrites",
    "network",
    "databaseApproval",
    "installationAllowed",
    "authorizationHash",
}
_DECISION_REQUIRED_FIELDS = {
    "schemaVersion",
    "decisionId",
    "eventId",
    "runId",
    "createdAt",
    "action",
    "authorityLevel",
    "reasonCode",
    "stateHash",
    "missionHash",
    "contractHash",
    "productHash",
    "expectedGitHead",
    "mainSeatPromptHash",
    "providerRuntimeVersion",
    "budgetSnapshot",
    "taskIds",
    "requiresApproval",
    "notificationRequired",
    "decisionHash",
}
_DECISION_OPTIONAL_FIELDS = {"confidenceScore", "skillWorkflow"}


def _canonical_bytes(value: Any) -> bytes:
    try:
        serialized = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise MainSeatContractError("value must be finite JSON data") from exc
    return serialized.encode("utf-8")


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _object(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise MainSeatContractError(f"{label} must be an object")
    return value


def _exact_object(value: Any, label: str, fields: set[str]) -> Mapping[str, Any]:
    result = _object(value, label)
    if set(result) != fields:
        raise MainSeatContractError(f"{label} must contain exactly {sorted(fields)}")
    return result


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise MainSeatContractError(f"{label} must be a bounded identifier")
    return value


def _sha256(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise MainSeatContractError(f"{label} must be a lowercase SHA-256 digest")
    return value


def _git_sha(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _GIT_SHA_RE.fullmatch(value):
        raise MainSeatContractError(f"{label} must be a full Git object ID")
    return value


def _timestamp(value: Any, label: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise MainSeatContractError(f"{label} must be a UTC date-time ending in Z")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise MainSeatContractError(f"{label} must be a valid date-time") from exc
    if parsed.tzinfo is None:
        raise MainSeatContractError(f"{label} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _now(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise MainSeatContractError("now must include a timezone")
        return value.astimezone(timezone.utc)
    return _timestamp(value, "now")


def _unique_identifiers(value: Any, label: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise MainSeatContractError(f"{label} must be a bounded identifier array")
    result = [_identifier(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise MainSeatContractError(f"{label} must not contain duplicates")
    return result


def compute_main_seat_prompt_hash() -> str:
    try:
        payload = PROMPT_PATH.read_bytes()
    except OSError as exc:
        raise MainSeatContractError("Main Seat prompt is unavailable") from exc
    return hashlib.sha256(payload).hexdigest()


def compute_mission_hash(mission: Mapping[str, Any]) -> str:
    return _hash(dict(_object(mission, "mission")))


def compute_authorization_hash(authorization: Mapping[str, Any]) -> str:
    payload = deepcopy(dict(_object(authorization, "authorization")))
    payload.pop("authorizationHash", None)
    return _hash(payload)


def compute_decision_hash(decision: Mapping[str, Any]) -> str:
    payload = deepcopy(dict(_object(decision, "decision")))
    payload.pop("decisionHash", None)
    return _hash(payload)


def validate_autonomy_policy(value: Mapping[str, Any]) -> dict[str, Any]:
    policy = _exact_object(value, "autonomyPolicy", _POLICY_FIELDS)
    if policy["schemaVersion"] != 1 or isinstance(policy["schemaVersion"], bool):
        raise MainSeatContractError("autonomyPolicy.schemaVersion must be 1")
    prompt_hash = _sha256(policy["mainSeatPromptHash"], "autonomyPolicy.mainSeatPromptHash")
    if prompt_hash != compute_main_seat_prompt_hash():
        raise MainSeatContractError("autonomyPolicy main-seat prompt hash has drifted")
    if policy["providerRuntimeVersion"] != RUNTIME_VERSION:
        raise MainSeatContractError("autonomyPolicy provider runtime version is unsupported")

    authority = _exact_object(
        policy["decisionAuthority"],
        "autonomyPolicy.decisionAuthority",
        {
            "autoActions",
            "notifyActions",
            "approvalRequiredActions",
            "forbiddenCapabilities",
        },
    )
    partitions: list[set[str]] = []
    for field in ("autoActions", "notifyActions", "approvalRequiredActions"):
        actions = set(_unique_identifiers(authority[field], f"decisionAuthority.{field}"))
        if not actions <= _ACTIONS:
            raise MainSeatContractError(f"decisionAuthority.{field} contains an unknown action")
        partitions.append(actions)
    if any(partitions[index] & partitions[other] for index in range(3) for other in range(index + 1, 3)):
        raise MainSeatContractError("decision authority action classes must be disjoint")
    if set().union(*partitions) != _ACTIONS:
        raise MainSeatContractError("decision authority must classify every Main Seat action")
    forbidden = set(
        _unique_identifiers(
            authority["forbiddenCapabilities"],
            "decisionAuthority.forbiddenCapabilities",
        )
    )
    if forbidden != _FORBIDDEN_CAPABILITIES:
        raise MainSeatContractError("forbidden Main Seat capabilities are incomplete")

    heartbeat = _exact_object(
        policy["heartbeatPolicy"],
        "autonomyPolicy.heartbeatPolicy",
        {"intervalSeconds", "leaseSeconds", "idleTickSeconds", "maxIdleTicks"},
    )
    for field, minimum, maximum in (
        ("intervalSeconds", 1, 3600),
        ("leaseSeconds", 2, 86400),
        ("idleTickSeconds", 1, 86400),
        ("maxIdleTicks", 1, 100),
    ):
        item = heartbeat[field]
        if isinstance(item, bool) or not isinstance(item, int) or not minimum <= item <= maximum:
            raise MainSeatContractError(f"heartbeatPolicy.{field} is out of bounds")
    if heartbeat["leaseSeconds"] < heartbeat["intervalSeconds"] * 2:
        raise MainSeatContractError("heartbeat lease must cover at least two intervals")
    if heartbeat["idleTickSeconds"] < heartbeat["intervalSeconds"]:
        raise MainSeatContractError("idle tick cannot be faster than the heartbeat")

    retries = policy["maxConsecutiveRetries"]
    if isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= 10:
        raise MainSeatContractError("maxConsecutiveRetries must be from zero to ten")
    if policy["notificationPolicy"] not in {"on-change", "on-risk", "always"}:
        raise MainSeatContractError("notificationPolicy is invalid")
    routing = _exact_object(
        policy["skillRouting"],
        "autonomyPolicy.skillRouting",
        {"governance", "creator", "refinement", "installer", "installation"},
    )
    if dict(routing) != {
        "governance": "skill-governance-router",
        "creator": "skill-creator",
        "refinement": "luban",
        "installer": "skill-installer",
        "installation": "explicit-only",
    }:
        raise MainSeatContractError("Skill routing contract has drifted")
    return deepcopy(dict(policy))


def authority_for_action(policy: Mapping[str, Any], action: str) -> str:
    normalized = validate_autonomy_policy(policy)
    _identifier(action, "action")
    authority = normalized["decisionAuthority"]
    if action in authority["autoActions"]:
        return "auto"
    if action in authority["notifyActions"]:
        return "notify"
    if action in authority["approvalRequiredActions"]:
        return "approval-required"
    raise MainSeatContractError("action is not authorized by the autonomy policy")


def validate_run_authorization(
    authorization: Mapping[str, Any],
    mission: Mapping[str, Any],
    *,
    now: str | datetime,
) -> dict[str, Any]:
    value = _exact_object(authorization, "authorization", _AUTHORIZATION_FIELDS)
    mission_object = _object(mission, "mission")
    if mission_object.get("controlMode") != "autonomous":
        raise MainSeatContractError("run authorization requires an autonomous Mission")
    policy = validate_autonomy_policy(_object(mission_object.get("autonomyPolicy"), "autonomyPolicy"))
    if value["schemaVersion"] != 1 or isinstance(value["schemaVersion"], bool):
        raise MainSeatContractError("authorization.schemaVersion must be 1")
    _identifier(value["authorizationId"], "authorization.authorizationId")
    _identifier(value["runId"], "authorization.runId")
    issued = _timestamp(value["issuedAt"], "authorization.issuedAt")
    expires = _timestamp(value["expiresAt"], "authorization.expiresAt")
    current = _now(now)
    if not issued <= current < expires:
        raise MainSeatContractError("run authorization is not currently valid")
    if expires <= issued or (expires - issued).total_seconds() > 86400:
        raise MainSeatContractError("run authorization must be finite and at most 24 hours")
    if _sha256(value["missionHash"], "authorization.missionHash") != compute_mission_hash(mission_object):
        raise MainSeatContractError("authorization mission hash does not match")
    if value["mainSeatPromptHash"] != policy["mainSeatPromptHash"]:
        raise MainSeatContractError("authorization prompt hash does not match")
    if value["providerRuntimeVersion"] != policy["providerRuntimeVersion"]:
        raise MainSeatContractError("authorization Provider version does not match")
    if value["controlMode"] != "autonomous":
        raise MainSeatContractError("authorization controlMode must be autonomous")
    granted = set(_unique_identifiers(value["grantedActions"], "authorization.grantedActions"))
    if not granted <= _ACTIONS:
        raise MainSeatContractError("authorization grants an unknown action")
    _identifier(value["grantedByRef"], "authorization.grantedByRef")
    for field in ("externalWrites", "network", "databaseApproval", "installationAllowed"):
        if value[field] is not False:
            raise MainSeatContractError(f"authorization.{field} must remain false")
    expected_hash = compute_authorization_hash(value)
    if _sha256(value["authorizationHash"], "authorization.authorizationHash") != expected_hash:
        raise MainSeatContractError("authorization hash does not match")
    return deepcopy(dict(value))


def _budget(value: Any, label: str) -> dict[str, int | float]:
    budget = _exact_object(
        value,
        label,
        {"roundsRemaining", "secondsRemaining", "costRemainingUsd"},
    )
    rounds = budget["roundsRemaining"]
    seconds = budget["secondsRemaining"]
    cost = budget["costRemainingUsd"]
    if any(isinstance(item, bool) or not isinstance(item, int) or item < 0 for item in (rounds, seconds)):
        raise MainSeatContractError(f"{label} integer values must be non-negative")
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(float(cost)) or cost < 0:
        raise MainSeatContractError(f"{label}.costRemainingUsd must be finite and non-negative")
    return {"roundsRemaining": rounds, "secondsRemaining": seconds, "costRemainingUsd": cost}


def validate_main_seat_decision(
    decision: Mapping[str, Any],
    policy: Mapping[str, Any],
    state: Mapping[str, Any],
    *,
    ready_task_ids: Sequence[str],
) -> dict[str, Any]:
    value = _object(decision, "decision")
    fields = set(value)
    if not _DECISION_REQUIRED_FIELDS <= fields or not fields <= _DECISION_REQUIRED_FIELDS | _DECISION_OPTIONAL_FIELDS:
        raise MainSeatContractError("decision fields do not match the Main Seat contract")
    normalized_policy = validate_autonomy_policy(policy)
    state_object = _object(state, "state")
    if value["schemaVersion"] != 1 or isinstance(value["schemaVersion"], bool):
        raise MainSeatContractError("decision.schemaVersion must be 1")
    for field in ("decisionId", "eventId", "runId", "reasonCode"):
        _identifier(value[field], f"decision.{field}")
    _timestamp(value["createdAt"], "decision.createdAt")
    action = _identifier(value["action"], "decision.action")
    expected_authority = authority_for_action(normalized_policy, action)
    if value["authorityLevel"] != expected_authority:
        raise MainSeatContractError("decision authority level does not match policy")
    if action not in set(state_object.get("grantedActions", [])):
        raise MainSeatContractError("decision action is outside the run authorization")
    bindings = {
        "runId": "runId",
        "stateHash": "stateHash",
        "missionHash": "missionHash",
        "contractHash": "contractHash",
        "productHash": "productHash",
        "expectedGitHead": "expectedGitHead",
        "mainSeatPromptHash": "mainSeatPromptHash",
        "providerRuntimeVersion": "providerRuntimeVersion",
    }
    for decision_field, state_field in bindings.items():
        if value[decision_field] != state_object.get(state_field):
            raise MainSeatContractError(f"decision {decision_field} has drifted from Provider state")
    for field in (
        "stateHash",
        "missionHash",
        "contractHash",
        "productHash",
        "mainSeatPromptHash",
    ):
        _sha256(value[field], f"decision.{field}")
    _git_sha(value["expectedGitHead"], "decision.expectedGitHead")
    if value["providerRuntimeVersion"] != RUNTIME_VERSION:
        raise MainSeatContractError("decision Provider version is unsupported")
    if value["requiresApproval"] is not (expected_authority == "approval-required"):
        raise MainSeatContractError("decision approval flag does not match authority")
    if value["notificationRequired"] is not (expected_authority in {"notify", "approval-required"}):
        raise MainSeatContractError("decision notification flag does not match authority")
    decision_budget = _budget(value["budgetSnapshot"], "decision.budgetSnapshot")
    state_budget = _object(state_object.get("budgetRemaining"), "state.budgetRemaining")
    if decision_budget != {
        "roundsRemaining": state_budget.get("rounds"),
        "secondsRemaining": state_budget.get("seconds"),
        "costRemainingUsd": state_budget.get("costUsd"),
    }:
        raise MainSeatContractError("decision budget snapshot has drifted")
    task_ids = _unique_identifiers(value["taskIds"], "decision.taskIds", allow_empty=True)
    if len(task_ids) > 5:
        raise MainSeatContractError("decision may reference at most five Tasks")
    task_bounds = {
        "select_task": (1, 1),
        "propose_wave": (1, 3),
        "retry_current": (1, 1),
        "defer_affected": (1, 5),
    }
    minimum, maximum = task_bounds.get(action, (0, 0))
    if not minimum <= len(task_ids) <= maximum:
        raise MainSeatContractError("decision taskIds do not match the selected action")
    ready = set(_unique_identifiers(list(ready_task_ids), "readyTaskIds", allow_empty=True))
    if action in {"select_task", "propose_wave"} and not set(task_ids) <= ready:
        raise MainSeatContractError("decision selected a Task that is not ready")
    if action == "retry_current" and not set(task_ids) <= set(state_object.get("activeTaskIds", [])):
        raise MainSeatContractError("retry_current must target the active Task")
    if "confidenceScore" in value:
        confidence = value["confidenceScore"]
        if isinstance(confidence, bool) or not isinstance(confidence, int) or not 0 <= confidence <= 100:
            raise MainSeatContractError("confidenceScore must be from zero to one hundred")
    if "skillWorkflow" in value:
        workflow = value["skillWorkflow"]
        if workflow not in (build_skill_workflow("create"), build_skill_workflow("refine")):
            raise MainSeatContractError("decision contains an unsupported Skill workflow")
    expected_hash = compute_decision_hash(value)
    if _sha256(value["decisionHash"], "decision.decisionHash") != expected_hash:
        raise MainSeatContractError("decision hash does not match")
    return deepcopy(dict(value))


def build_skill_workflow(operation: str, *, install_authorized: bool = False) -> list[str]:
    if install_authorized:
        raise MainSeatContractError("Main Seat cannot authorize Skill installation")
    if operation not in {"create", "update", "refine"}:
        raise MainSeatContractError("Skill workflow operation is unsupported")
    steps = [
        "skill-governance-router",
        "skill-creator",
        "official-skill-validator",
    ]
    if operation == "refine":
        steps.append("luban")
    steps.append("fresh-validator")
    return steps


def build_invocation_envelope(
    mission: Mapping[str, Any],
    state: Mapping[str, Any],
    *,
    ready_tasks: Sequence[Mapping[str, Any]],
    recent_events: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    mission_object = _object(mission, "mission")
    state_object = _object(state, "state")
    policy = validate_autonomy_policy(_object(mission_object.get("autonomyPolicy"), "autonomyPolicy"))
    if state_object.get("missionHash") != compute_mission_hash(mission_object):
        raise MainSeatContractError("Provider state does not bind the current Mission")
    if state_object.get("mainSeatPromptHash") != policy["mainSeatPromptHash"]:
        raise MainSeatContractError("Provider state does not bind the current Main Seat prompt")
    if len(ready_tasks) > 100 or len(recent_events) > 50:
        raise MainSeatContractError("Main Seat invocation inputs must remain bounded")
    task_summaries: list[dict[str, Any]] = []
    for item in ready_tasks:
        task = _object(item, "ready task")
        task_summaries.append(
            {
                "id": _identifier(task.get("id"), "ready task id"),
                "definitionHash": _sha256(task.get("definitionHash"), "ready task definitionHash"),
                "dependsOn": _unique_identifiers(task.get("dependsOn", []), "ready task dependsOn", allow_empty=True),
                "scopeHash": _sha256(task.get("scopeHash"), "ready task scopeHash"),
                "semanticConflictKeys": _unique_identifiers(
                    task.get("semanticConflictKeys", []),
                    "ready task semanticConflictKeys",
                    allow_empty=True,
                ),
            }
        )
    event_summaries: list[dict[str, Any]] = []
    for item in recent_events:
        event = _object(item, "recent event")
        summary = {
            "eventId": _identifier(event.get("eventId"), "eventId"),
            "type": _identifier(event.get("type"), "event type"),
            "eventHash": _sha256(event.get("eventHash"), "eventHash"),
        }
        if event.get("taskId") is not None:
            summary["taskId"] = _identifier(event["taskId"], "event taskId")
        event_summaries.append(summary)
    return {
        "schemaVersion": 1,
        "runId": _identifier(state_object.get("runId"), "state.runId"),
        "stateHash": _sha256(state_object.get("stateHash"), "state.stateHash"),
        "missionHash": _sha256(state_object.get("missionHash"), "state.missionHash"),
        "contractHash": _sha256(state_object.get("contractHash"), "state.contractHash"),
        "productHash": _sha256(state_object.get("productHash"), "state.productHash"),
        "expectedGitHead": _git_sha(state_object.get("expectedGitHead"), "state.expectedGitHead"),
        "mainSeatPromptHash": policy["mainSeatPromptHash"],
        "providerRuntimeVersion": policy["providerRuntimeVersion"],
        "budgetRemaining": deepcopy(dict(_object(state_object.get("budgetRemaining"), "budgetRemaining"))),
        "activeTaskIds": list(state_object.get("activeTaskIds", [])),
        "readyTasks": task_summaries,
        "recentEvents": event_summaries,
        "decisionAuthority": deepcopy(policy["decisionAuthority"]),
        "decisionMethodRef": "references/main-seat-decision-method.md",
    }
