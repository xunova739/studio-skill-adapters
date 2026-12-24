#!/usr/bin/env python3
"""Project-scoped Provider runtime for bounded autonomous Studio state.

The runtime owns one run state and one append-only event chain.  It does not
launch an Agent, edit product files, invoke Git, access credentials, connect to
a database, install a Skill, or touch global configuration.  Host-specific
Agent launch remains behind an explicit adapter capability.
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import math
import os
import fcntl
from pathlib import Path
import re
from typing import Any, Callable, Iterator, Mapping, Sequence


class ProviderRuntimeError(RuntimeError):
    """The requested Provider runtime transition is unsafe or stale."""


SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[2]
MAIN_SEAT_PATH = SCRIPT_DIR / "main_seat_adapter.py"
RUNNER_PATH = REPO_ROOT / "packages" / "studio-runner" / "scripts" / "runner_contract.py"
RUNTIME_VERSION = "studio-safe-runtime-v1"

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_TERMINAL_STATUSES = {"stopped", "completed"}
_FINALIZED_REVIEW_STATUSES = {"phase-complete", "completed"}
_EVENT_FIELDS = {
    "schemaVersion",
    "eventId",
    "runId",
    "type",
    "observedAt",
    "revision",
    "taskId",
    "payloadHash",
    "previousEventHash",
    "eventHash",
}


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ProviderRuntimeError(f"cannot load required module: {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MAIN_SEAT = _load_module("studio_main_seat_runtime_contract", MAIN_SEAT_PATH)
RUNNER = _load_module("studio_runner_runtime_contract", RUNNER_PATH)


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
        raise ProviderRuntimeError("runtime value must be finite JSON data") from exc
    return serialized.encode("utf-8")


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise ProviderRuntimeError(f"{label} must be a bounded identifier")
    return value


def _sha256(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ProviderRuntimeError(f"{label} must be a lowercase SHA-256 digest")
    return value


def _parse_time(value: Any, label: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ProviderRuntimeError(f"{label} must be a UTC date-time ending in Z")
    try:
        result = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ProviderRuntimeError(f"{label} must be a valid date-time") from exc
    return result.astimezone(timezone.utc)


def _format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _root(value: Path) -> Path:
    path = Path(value)
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ProviderRuntimeError("runtime root must already exist") from exc
    if not resolved.is_dir() or path.is_symlink():
        raise ProviderRuntimeError("runtime root must be a real directory")
    return resolved


def _run_dir(root: Path, run_id: str, *, must_exist: bool = True) -> Path:
    root = _root(root)
    run_id = _identifier(run_id, "runId")
    candidate = root / run_id
    if candidate.parent != root:
        raise ProviderRuntimeError("run directory escapes runtime root")
    if must_exist:
        if not candidate.is_dir() or candidate.is_symlink():
            raise ProviderRuntimeError("run does not exist")
    return candidate


def _state_hash(state: Mapping[str, Any]) -> str:
    payload = deepcopy(dict(state))
    payload.pop("stateHash", None)
    return _hash(payload)


def _event_hash(event: Mapping[str, Any]) -> str:
    payload = deepcopy(dict(event))
    payload.pop("eventHash", None)
    return _hash(payload)


def _atomic_write_json(path: Path, value: Mapping[str, Any]) -> None:
    if path.exists() and (path.is_symlink() or not path.is_file()):
        raise ProviderRuntimeError("runtime state target is not a regular file")
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    payload = _canonical_bytes(value) + b"\n"
    try:
        with temporary.open("xb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ProviderRuntimeError("failed to atomically write Provider state") from exc


def _append_event(path: Path, event: Mapping[str, Any]) -> None:
    if path.exists() and (path.is_symlink() or not path.is_file()):
        raise ProviderRuntimeError("Provider event log is not a regular file")
    try:
        with path.open("ab") as handle:
            handle.write(_canonical_bytes(event) + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        raise ProviderRuntimeError("failed to append Provider event") from exc


def _event_by_id(run_dir: Path, event_id: str) -> dict[str, Any] | None:
    path = run_dir / "events.jsonl"
    if not path.exists():
        return None
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if isinstance(event, dict) and event.get("eventId") == event_id:
                return event
    except (OSError, json.JSONDecodeError) as exc:
        raise ProviderRuntimeError("Provider event log is invalid") from exc
    return None


@contextmanager
def _lock(run_dir: Path) -> Iterator[None]:
    lock_path = run_dir / ".provider-lock"
    try:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise ProviderRuntimeError("cannot acquire Provider run lock") from exc
    with os.fdopen(descriptor, "a+b") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ProviderRuntimeError("Provider run is locked by another writer") from exc
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _read_state_unlocked(run_dir: Path) -> dict[str, Any]:
    path = run_dir / "state.json"
    if not path.is_file() or path.is_symlink():
        raise ProviderRuntimeError("Provider state is unavailable")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProviderRuntimeError("Provider state is invalid") from exc
    if not isinstance(value, dict):
        raise ProviderRuntimeError("Provider state must be an object")
    if value.get("stateHash") != _state_hash(value):
        raise ProviderRuntimeError("Provider state hash does not match")
    return value


def _recover_pending_transition(run_dir: Path) -> None:
    journal_path = run_dir / "pending-transition.json"
    if not journal_path.exists():
        return
    if journal_path.is_symlink() or not journal_path.is_file():
        raise ProviderRuntimeError("Provider transition journal is unsafe")
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProviderRuntimeError("Provider transition journal is invalid") from exc
    if not isinstance(journal, dict) or set(journal) != {
        "schemaVersion", "previousStateHash", "event", "nextState"
    }:
        raise ProviderRuntimeError("Provider transition journal fields are invalid")
    event = journal["event"]
    next_state = journal["nextState"]
    current = _read_state_unlocked(run_dir)
    existing = _event_by_id(run_dir, event.get("eventId"))
    if current["stateHash"] == next_state.get("stateHash"):
        if existing != event:
            raise ProviderRuntimeError("committed state is missing its journal event")
    elif current["stateHash"] == journal["previousStateHash"]:
        if existing is None:
            _append_event(run_dir / "events.jsonl", event)
        elif existing != event:
            raise ProviderRuntimeError("journal event conflicts with event log")
        _atomic_write_json(run_dir / "state.json", next_state)
    else:
        raise ProviderRuntimeError("transition journal does not match Provider state")
    journal_path.unlink()


def read_state(runtime_root: Path, run_id: str) -> dict[str, Any]:
    run_dir = _run_dir(runtime_root, run_id)
    with _lock(run_dir):
        _recover_pending_transition(run_dir)
        return deepcopy(_read_state_unlocked(run_dir))


def _new_event(
    state: Mapping[str, Any],
    *,
    event_id: str,
    event_type: str,
    observed_at: str,
    revision: int,
    task_id: str | None,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    event = {
        "schemaVersion": 1,
        "eventId": _identifier(event_id, "eventId"),
        "runId": _identifier(state["runId"], "runId"),
        "type": _identifier(event_type, "event type"),
        "observedAt": observed_at,
        "revision": revision,
        "taskId": None if task_id is None else _identifier(task_id, "taskId"),
        "payloadHash": _hash(dict(payload)),
        "previousEventHash": state.get("lastEventHash"),
    }
    event["eventHash"] = _event_hash(event)
    return event


def _remember_event(state: dict[str, Any], event: Mapping[str, Any]) -> None:
    processed = list(state.get("processedEventIds", []))
    processed.append(event["eventId"])
    state["processedEventIds"] = processed[-128:]
    state["lastEventId"] = event["eventId"]
    state["lastEventHash"] = event["eventHash"]


def _commit_transition(
    run_dir: Path,
    state: dict[str, Any],
    *,
    event_id: str,
    event_type: str,
    now: str,
    task_id: str | None,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    previous_state_hash = state["stateHash"]
    state["revision"] += 1
    state["updatedAt"] = now
    event = _new_event(
        state,
        event_id=event_id,
        event_type=event_type,
        observed_at=now,
        revision=state["revision"],
        task_id=task_id,
        payload=payload,
    )
    _remember_event(state, event)
    state["stateHash"] = _state_hash(state)
    journal = {
        "schemaVersion": 1,
        "previousStateHash": previous_state_hash,
        "event": event,
        "nextState": state,
    }
    journal_path = run_dir / "pending-transition.json"
    _atomic_write_json(journal_path, journal)
    _append_event(run_dir / "events.jsonl", event)
    _atomic_write_json(run_dir / "state.json", state)
    journal_path.unlink()
    return deepcopy(state)


def _transition(
    runtime_root: Path,
    run_id: str,
    *,
    event_id: str,
    now: str,
    expected_revision: int,
    allowed_statuses: set[str],
    event_type: str,
    task_id: str | None,
    payload: Mapping[str, Any],
    mutate: Callable[[dict[str, Any], datetime], None],
    reject_after_finalization: bool = False,
) -> dict[str, Any]:
    run_dir = _run_dir(runtime_root, run_id)
    event_id = _identifier(event_id, "eventId")
    current_time = _parse_time(now, "now")
    with _lock(run_dir):
        _recover_pending_transition(run_dir)
        state = _read_state_unlocked(run_dir)
        existing = _event_by_id(run_dir, event_id)
        if existing is not None:
            if (
                existing.get("type") != event_type
                or existing.get("taskId") != task_id
                or existing.get("payloadHash") != _hash(dict(payload))
                or existing.get("observedAt") != now
                or existing.get("revision") != expected_revision + 1
            ):
                raise ProviderRuntimeError("eventId was reused for a different request")
            return deepcopy(state)
        if reject_after_finalization:
            _reject_already_finalized_review_reentry(state)
        if isinstance(expected_revision, bool) or expected_revision != state["revision"]:
            raise ProviderRuntimeError("Provider state revision has changed")
        if state["status"] not in allowed_statuses:
            raise ProviderRuntimeError("Provider transition is not allowed from current status")
        if current_time < _parse_time(state["updatedAt"], "state.updatedAt"):
            raise ProviderRuntimeError("Provider transition time moved backwards")
        if event_type in {"heartbeat", "idle-tick", "usage-recorded", "task-result", "run-completed"}:
            if current_time >= _parse_time(state["authorizationExpiresAt"], "authorizationExpiresAt"):
                raise ProviderRuntimeError("run authorization expired")
            if current_time > _parse_time(state["leaseExpiresAt"], "leaseExpiresAt"):
                raise ProviderRuntimeError("run lease expired")
        mutate(state, current_time)
        return _commit_transition(
            run_dir,
            state,
            event_id=event_id,
            event_type=event_type,
            now=now,
            task_id=task_id,
            payload=payload,
        )


def _reject_already_finalized_review_reentry(state: Mapping[str, Any]) -> None:
    """Reject duplicate review/challenge evidence after formal finalization."""
    if state.get("status") in _FINALIZED_REVIEW_STATUSES:
        raise ProviderRuntimeError(
            "already-finalized run rejects duplicate review/challenge actions"
        )


def create_run(
    runtime_root: Path,
    mission: Mapping[str, Any],
    authorization: Mapping[str, Any],
    *,
    now: str,
) -> dict[str, Any]:
    root = _root(runtime_root)
    try:
        normalized_mission = RUNNER.validate_mission(mission)
    except Exception as exc:
        raise ProviderRuntimeError("Mission is invalid for Provider runtime") from exc
    if normalized_mission.get("controlMode") != "autonomous":
        raise ProviderRuntimeError("Provider runtime requires an autonomous Mission")
    try:
        normalized_authorization = MAIN_SEAT.validate_run_authorization(
            authorization,
            normalized_mission,
            now=now,
        )
    except Exception as exc:
        raise ProviderRuntimeError("run authorization is invalid") from exc
    run_id = _identifier(normalized_authorization["runId"], "runId")
    run_dir = _run_dir(root, run_id, must_exist=False)
    try:
        run_dir.mkdir()
    except FileExistsError as exc:
        raise ProviderRuntimeError("run already exists") from exc
    except OSError as exc:
        raise ProviderRuntimeError("cannot create run directory") from exc
    current_time = _parse_time(now, "now")
    lease_seconds = normalized_mission["autonomyPolicy"]["heartbeatPolicy"]["leaseSeconds"]
    state: dict[str, Any] = {
        "schemaVersion": 1,
        "runId": run_id,
        "revision": 1,
        "status": "running",
        "controlMode": "autonomous",
        "missionHash": normalized_authorization["missionHash"],
        "authorizationHash": normalized_authorization["authorizationHash"],
        "authorizationExpiresAt": normalized_authorization["expiresAt"],
        "contractHash": normalized_mission["contractHash"],
        "productHash": normalized_mission["productHash"],
        "expectedGitHead": normalized_mission["expectedGitHead"],
        "mainSeatPromptHash": normalized_authorization["mainSeatPromptHash"],
        "providerRuntimeVersion": normalized_authorization["providerRuntimeVersion"],
        "createdAt": now,
        "updatedAt": now,
        "lastHeartbeatAt": now,
        "lastProgressAt": now,
        "leaseExpiresAt": _format_time(current_time + timedelta(seconds=lease_seconds)),
        "heartbeatCount": 0,
        "modelInvocationCount": 0,
        "idleTicks": 0,
        "heartbeatPolicy": deepcopy(
            normalized_mission["autonomyPolicy"]["heartbeatPolicy"]
        ),
        "maxConsecutiveRetries": normalized_mission["autonomyPolicy"][
            "maxConsecutiveRetries"
        ],
        "requiredTaskIds": sorted(normalized_mission["taskIds"]),
        "taskDefinitionHashes": deepcopy(normalized_mission["taskDefinitionHashes"]),
        "activeTaskIds": [],
        "completedTaskIds": [],
        "deferredTaskIds": [],
        "blockedTaskIds": [],
        "retryCounts": {},
        "budgetRemaining": {
            "rounds": normalized_mission["limits"]["maxRounds"],
            "seconds": normalized_mission["limits"]["maxSeconds"],
            "costUsd": normalized_mission["limits"]["maxCostUsd"],
        },
        "grantedActions": normalized_authorization["grantedActions"],
        "processedEventIds": [],
        "lastDecisionHash": None,
        "lastEventId": "RUN-CREATED",
        "lastEventHash": "0" * 64,
        "pauseReason": None,
        "stopRequested": False,
        "completionEvidenceHash": None,
    }
    event = _new_event(
        {**state, "lastEventHash": None},
        event_id="RUN-CREATED",
        event_type="run-created",
        observed_at=now,
        revision=1,
        task_id=None,
        payload={
            "missionHash": state["missionHash"],
            "authorizationHash": state["authorizationHash"],
        },
    )
    try:
        _append_event(run_dir / "events.jsonl", event)
        _remember_event(state, event)
        state["stateHash"] = _state_hash(state)
        _atomic_write_json(run_dir / "state.json", state)
    except Exception:
        for child in run_dir.iterdir():
            if child.is_file() and not child.is_symlink():
                child.unlink()
        run_dir.rmdir()
        raise
    return deepcopy(state)


def heartbeat(
    runtime_root: Path,
    run_id: str,
    *,
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    def mutate(state: dict[str, Any], current: datetime) -> None:
        if current >= _parse_time(state["authorizationExpiresAt"], "authorizationExpiresAt"):
            raise ProviderRuntimeError("run authorization expired")
        if current > _parse_time(state["leaseExpiresAt"], "state.leaseExpiresAt"):
            raise ProviderRuntimeError("run lease expired; explicit recovery is required")
        policy_seconds = state["heartbeatPolicy"]["leaseSeconds"]
        state["lastHeartbeatAt"] = now
        next_lease = min(
            current + timedelta(seconds=policy_seconds),
            _parse_time(state["authorizationExpiresAt"], "authorizationExpiresAt"),
        )
        state["leaseExpiresAt"] = _format_time(next_lease)
        state["heartbeatCount"] += 1

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"running"},
        event_type="heartbeat",
        task_id=None,
        payload={"modelInvocation": False},
        mutate=mutate,
    )


def pause_run(
    runtime_root: Path,
    run_id: str,
    *,
    reason: str,
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    reason = _identifier(reason, "pause reason")

    def mutate(state: dict[str, Any], _: datetime) -> None:
        state["status"] = "paused"
        state["pauseReason"] = reason

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"running", "awaiting-approval", "awaiting-clarification"},
        event_type="run-paused",
        task_id=None,
        payload={"reason": reason},
        mutate=mutate,
    )


def stop_run(
    runtime_root: Path,
    run_id: str,
    *,
    reason: str,
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    reason = _identifier(reason, "stop reason")

    def mutate(state: dict[str, Any], _: datetime) -> None:
        state["status"] = "stopped"
        state["pauseReason"] = reason
        state["stopRequested"] = True
        state["activeTaskIds"] = []

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={
            "running",
            "paused",
            "awaiting-approval",
            "awaiting-clarification",
            "phase-complete",
            "blocked",
        },
        event_type="run-stopped",
        task_id=None,
        payload={"reason": reason},
        mutate=mutate,
    )


def expire_lease(
    runtime_root: Path,
    run_id: str,
    *,
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    def mutate(state: dict[str, Any], current: datetime) -> None:
        if current <= _parse_time(state["leaseExpiresAt"], "state.leaseExpiresAt"):
            raise ProviderRuntimeError("run lease has not expired")
        state["status"] = "paused"
        state["pauseReason"] = "lease-expired"

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"running"},
        event_type="lease-expired",
        task_id=None,
        payload={"recoveryRequired": True},
        mutate=mutate,
    )


def _authorization_matches_state(
    authorization: Mapping[str, Any], state: Mapping[str, Any], now: str
) -> None:
    value = dict(authorization)
    if value.get("authorizationHash") != MAIN_SEAT.compute_authorization_hash(value):
        raise ProviderRuntimeError("recovery authorization hash does not match")
    if value.get("authorizationHash") != state["authorizationHash"]:
        raise ProviderRuntimeError("recovery authorization differs from run creation")
    for field in ("runId", "missionHash", "mainSeatPromptHash", "providerRuntimeVersion"):
        if value.get(field) != state[field]:
            raise ProviderRuntimeError(f"recovery authorization {field} has drifted")
    current = _parse_time(now, "now")
    if not _parse_time(value.get("issuedAt"), "authorization.issuedAt") <= current < _parse_time(
        value.get("expiresAt"), "authorization.expiresAt"
    ):
        raise ProviderRuntimeError("recovery authorization is expired")
    for field in ("externalWrites", "network", "databaseApproval", "installationAllowed"):
        if value.get(field) is not False:
            raise ProviderRuntimeError("recovery authorization expands side effects")


def recover_run(
    runtime_root: Path,
    run_id: str,
    authorization: Mapping[str, Any],
    *,
    current_git_head: str,
    current_product_hash: str,
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    def mutate(state: dict[str, Any], current: datetime) -> None:
        if state["stopRequested"] or state["status"] in _TERMINAL_STATUSES:
            raise ProviderRuntimeError("stopped run cannot be recovered")
        if state["pauseReason"] not in {"lease-expired", "provider-interrupted"}:
            raise ProviderRuntimeError("run pause reason does not permit automatic recovery")
        _authorization_matches_state(authorization, state, now)
        if current_git_head != state["expectedGitHead"]:
            raise ProviderRuntimeError("Git head drift blocks recovery")
        if current_product_hash != state["productHash"]:
            raise ProviderRuntimeError("product hash drift blocks recovery")
        previous_lease_seconds = state["heartbeatPolicy"]["leaseSeconds"]
        state["status"] = "running"
        state["pauseReason"] = None
        state["lastHeartbeatAt"] = now
        state["leaseExpiresAt"] = _format_time(
            min(
                current + timedelta(seconds=previous_lease_seconds),
                _parse_time(state["authorizationExpiresAt"], "authorizationExpiresAt"),
            )
        )

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"paused"},
        event_type="run-recovered",
        task_id=None,
        payload={"hashesMatched": True},
        mutate=mutate,
    )


def resume_run(
    runtime_root: Path,
    run_id: str,
    authorization: Mapping[str, Any],
    *,
    current_git_head: str,
    current_product_hash: str,
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    def mutate(state: dict[str, Any], current: datetime) -> None:
        if state["stopRequested"] or state["status"] in _TERMINAL_STATUSES:
            raise ProviderRuntimeError("stopped run cannot be resumed")
        if state["pauseReason"] not in {"user-request", "main-seat"}:
            raise ProviderRuntimeError("run pause reason requires recovery, not resume")
        _authorization_matches_state(authorization, state, now)
        if current_git_head != state["expectedGitHead"]:
            raise ProviderRuntimeError("Git head drift blocks resume")
        if current_product_hash != state["productHash"]:
            raise ProviderRuntimeError("product hash drift blocks resume")
        state["status"] = "running"
        state["pauseReason"] = None
        state["lastHeartbeatAt"] = now
        state["leaseExpiresAt"] = _format_time(
            min(
                current + timedelta(seconds=state["heartbeatPolicy"]["leaseSeconds"]),
                _parse_time(state["authorizationExpiresAt"], "authorizationExpiresAt"),
            )
        )

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"paused"},
        event_type="run-resumed",
        task_id=None,
        payload={"explicit": True, "hashesMatched": True},
        mutate=mutate,
    )


def idle_tick(
    runtime_root: Path,
    run_id: str,
    *,
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    def mutate(state: dict[str, Any], current: datetime) -> None:
        elapsed = (
            current - _parse_time(state["lastProgressAt"], "state.lastProgressAt")
        ).total_seconds()
        if elapsed < state["heartbeatPolicy"]["idleTickSeconds"]:
            raise ProviderRuntimeError("idle tick is not due")
        state["idleTicks"] += 1
        state["lastHeartbeatAt"] = now
        state["leaseExpiresAt"] = _format_time(
            min(
                current + timedelta(seconds=state["heartbeatPolicy"]["leaseSeconds"]),
                _parse_time(state["authorizationExpiresAt"], "authorizationExpiresAt"),
            )
        )
        if state["idleTicks"] >= state["heartbeatPolicy"]["maxIdleTicks"]:
            state["status"] = "paused"
            state["pauseReason"] = "idle-limit"

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"running"},
        event_type="idle-tick",
        task_id=None,
        payload={"modelInvocation": False},
        mutate=mutate,
    )


def record_usage(
    runtime_root: Path,
    run_id: str,
    *,
    seconds_used: int,
    cost_used_usd: int | float,
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    if isinstance(seconds_used, bool) or not isinstance(seconds_used, int) or seconds_used < 0:
        raise ProviderRuntimeError("seconds_used must be a non-negative integer")
    if (
        isinstance(cost_used_usd, bool)
        or not isinstance(cost_used_usd, (int, float))
        or not math.isfinite(float(cost_used_usd))
        or cost_used_usd < 0
    ):
        raise ProviderRuntimeError("cost_used_usd must be finite and non-negative")

    def mutate(state: dict[str, Any], _: datetime) -> None:
        remaining = state["budgetRemaining"]
        remaining["seconds"] = max(0, remaining["seconds"] - seconds_used)
        remaining["costUsd"] = max(0.0, remaining["costUsd"] - float(cost_used_usd))
        if (
            remaining["rounds"] <= 0
            or remaining["seconds"] <= 0
            or remaining["costUsd"] <= 0
        ):
            state["status"] = "stopped"
            state["pauseReason"] = "budget-exhausted"
            state["stopRequested"] = True
            state["activeTaskIds"] = []

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"running"},
        event_type="usage-recorded",
        task_id=None,
        payload={"secondsUsed": seconds_used, "costUsedUsd": cost_used_usd},
        mutate=mutate,
    )


def _validate_phase_gate_receipt(receipt: Mapping[str, Any], state: Mapping[str, Any]) -> str:
    if not isinstance(receipt, Mapping) or set(receipt) != {
        "schemaVersion", "runId", "missionHash", "contractHash", "productHash",
        "expectedGitHead", "requiredTaskIds", "completedTaskIds", "checks", "evidenceHash"
    }:
        raise ProviderRuntimeError("phase gate receipt fields are invalid")
    if receipt["schemaVersion"] != 1:
        raise ProviderRuntimeError("phase gate receipt schemaVersion must be 1")
    for field in ("runId", "missionHash", "contractHash", "productHash", "expectedGitHead"):
        if receipt[field] != state[field]:
            raise ProviderRuntimeError(f"phase gate receipt {field} has drifted")
    for field in ("requiredTaskIds", "completedTaskIds"):
        if receipt[field] != state[field]:
            raise ProviderRuntimeError(f"phase gate receipt {field} has drifted")
    checks = receipt["checks"]
    if not isinstance(checks, list) or not checks:
        raise ProviderRuntimeError("phase gate receipt requires checks")
    for check in checks:
        if not isinstance(check, Mapping) or set(check) != {"checkId", "exitCode", "outputHash"}:
            raise ProviderRuntimeError("phase gate check fields are invalid")
        _identifier(check["checkId"], "phase checkId")
        if check["exitCode"] != 0 or isinstance(check["exitCode"], bool):
            raise ProviderRuntimeError("phase gate checks must exit zero")
        _sha256(check["outputHash"], "phase outputHash")
    payload = deepcopy(dict(receipt))
    supplied = payload.pop("evidenceHash")
    if _sha256(supplied, "phase evidenceHash") != _hash(payload):
        raise ProviderRuntimeError("phase gate evidence hash does not match")
    return supplied


def complete_run(
    runtime_root: Path,
    run_id: str,
    *,
    phase_gate_receipt: Mapping[str, Any],
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    def mutate(state: dict[str, Any], _: datetime) -> None:
        if state["activeTaskIds"]:
            raise ProviderRuntimeError("active Tasks block run completion")
        if state["completedTaskIds"] != state["requiredTaskIds"]:
            raise ProviderRuntimeError("all required Tasks must complete before run completion")
        evidence_hash = _validate_phase_gate_receipt(phase_gate_receipt, state)
        state["status"] = "completed"
        state["completionEvidenceHash"] = evidence_hash

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"phase-complete"},
        event_type="run-completed",
        task_id=None,
        payload={"phaseGateEvidenceHash": phase_gate_receipt.get("evidenceHash")},
        mutate=mutate,
    )


def apply_main_seat_decision(
    runtime_root: Path,
    run_id: str,
    mission: Mapping[str, Any],
    decision: Mapping[str, Any],
    *,
    ready_task_ids: Sequence[str],
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    run_dir = _run_dir(runtime_root, run_id)
    event_id = _identifier(decision.get("eventId"), "decision.eventId")
    current_time = _parse_time(now, "now")
    with _lock(run_dir):
        _recover_pending_transition(run_dir)
        state = _read_state_unlocked(run_dir)
        decision_payload = {
            "decisionHash": decision.get("decisionHash"), "action": decision.get("action")
        }
        existing = _event_by_id(run_dir, event_id)
        if existing is not None:
            if (
                existing.get("type") != "main-seat-decision"
                or existing.get("payloadHash") != _hash(decision_payload)
                or existing.get("observedAt") != now
                or existing.get("revision") != expected_revision + 1
            ):
                raise ProviderRuntimeError("eventId was reused for a different Main Seat decision")
            return deepcopy(state)
        _reject_already_finalized_review_reentry(state)
        if state["status"] != "running":
            raise ProviderRuntimeError("Main Seat decisions require a running run")
        if state["revision"] != expected_revision:
            raise ProviderRuntimeError("Provider state revision has changed")
        if current_time >= _parse_time(state["authorizationExpiresAt"], "authorizationExpiresAt"):
            raise ProviderRuntimeError("run authorization expired")
        if current_time > _parse_time(state["leaseExpiresAt"], "leaseExpiresAt"):
            raise ProviderRuntimeError("run lease expired")
        decision_time = _parse_time(decision.get("createdAt"), "decision.createdAt")
        if not _parse_time(state["updatedAt"], "state.updatedAt") <= decision_time <= current_time:
            raise ProviderRuntimeError("Main Seat decision time is stale or in the future")
        try:
            normalized_mission = RUNNER.validate_mission(mission)
            if MAIN_SEAT.compute_mission_hash(normalized_mission) != state["missionHash"]:
                raise ProviderRuntimeError("Mission hash has drifted")
            normalized = MAIN_SEAT.validate_main_seat_decision(
                decision,
                normalized_mission["autonomyPolicy"],
                state,
                ready_task_ids=ready_task_ids,
            )
        except ProviderRuntimeError:
            raise
        except Exception as exc:
            raise ProviderRuntimeError("Main Seat decision is invalid") from exc
        action = normalized["action"]
        task_ids = list(normalized["taskIds"])
        if action in {"select_task", "propose_wave", "retry_current"}:
            if state["budgetRemaining"]["rounds"] <= 0:
                raise ProviderRuntimeError("round budget is exhausted")
            if action != "retry_current":
                state["activeTaskIds"] = task_ids
            state["budgetRemaining"]["rounds"] -= 1
        elif action == "defer_affected":
            state["deferredTaskIds"] = sorted(set(state["deferredTaskIds"]) | set(task_ids))
            state["activeTaskIds"] = [item for item in state["activeTaskIds"] if item not in task_ids]
        elif action == "request_clarification":
            state["status"] = "awaiting-clarification"
        elif action in {"escalate_approval", "request_planning_revision", "request_research"}:
            state["status"] = "awaiting-approval"
        elif action == "pause_run":
            state["status"] = "paused"
            state["pauseReason"] = "main-seat"
        elif action == "stop_run":
            state["status"] = "stopped"
            state["stopRequested"] = True
            state["activeTaskIds"] = []
        elif action == "finalize_phase":
            if (
                state["activeTaskIds"]
                or ready_task_ids
                or state["completedTaskIds"] != state["requiredTaskIds"]
            ):
                raise ProviderRuntimeError("active or ready Tasks block phase finalization")
            state["status"] = "phase-complete"
        state["modelInvocationCount"] += 1
        state["lastDecisionHash"] = normalized["decisionHash"]
        return _commit_transition(
            run_dir,
            state,
            event_id=event_id,
            event_type="main-seat-decision",
            now=now,
            task_id=task_ids[0] if len(task_ids) == 1 else None,
            payload=decision_payload,
        )


def _validate_task_result_receipt(
    receipt: Mapping[str, Any], state: Mapping[str, Any], task_id: str, result: str
) -> str:
    fields = {
        "schemaVersion", "runId", "taskId", "result", "missionHash", "productHash",
        "expectedGitHead", "definitionHash", "builderContextId", "validatorContextId",
        "isolatedReadOnly", "checks", "receiptHash"
    }
    if not isinstance(receipt, Mapping) or set(receipt) != fields or receipt["schemaVersion"] != 1:
        raise ProviderRuntimeError("task result receipt fields are invalid")
    for field, expected in (
        ("runId", state["runId"]), ("taskId", task_id), ("result", result),
        ("missionHash", state["missionHash"]), ("productHash", state["productHash"]),
        ("expectedGitHead", state["expectedGitHead"]),
        ("definitionHash", state["taskDefinitionHashes"][task_id]),
    ):
        if receipt[field] != expected:
            raise ProviderRuntimeError(f"task result receipt {field} has drifted")
    builder = _identifier(receipt["builderContextId"], "builderContextId")
    validator = _identifier(receipt["validatorContextId"], "validatorContextId")
    if builder == validator or receipt["isolatedReadOnly"] is not True:
        raise ProviderRuntimeError("task result requires an independent read-only Validator")
    checks = receipt["checks"]
    if not isinstance(checks, list) or not checks:
        raise ProviderRuntimeError("task result receipt requires checks")
    for check in checks:
        if not isinstance(check, Mapping) or set(check) != {"checkId", "exitCode", "outputHash"}:
            raise ProviderRuntimeError("task result check fields are invalid")
        _identifier(check["checkId"], "task checkId")
        if check["exitCode"] != 0 or isinstance(check["exitCode"], bool):
            raise ProviderRuntimeError("task result checks must exit zero")
        _sha256(check["outputHash"], "task outputHash")
    payload = deepcopy(dict(receipt))
    supplied = payload.pop("receiptHash")
    if _sha256(supplied, "task receiptHash") != _hash(payload):
        raise ProviderRuntimeError("task result receipt hash does not match")
    return supplied


def record_task_result(
    runtime_root: Path,
    run_id: str,
    *,
    task_id: str,
    result: str,
    evidence_hash: Mapping[str, Any],
    event_id: str,
    now: str,
    expected_revision: int,
) -> dict[str, Any]:
    task_id = _identifier(task_id, "taskId")
    if not isinstance(evidence_hash, Mapping):
        raise ProviderRuntimeError("task result requires a structured Validator receipt")
    if result not in {"passed", "schema_verified", "retry", "deferred", "blocked"}:
        raise ProviderRuntimeError("task result is unsupported")

    def mutate(state: dict[str, Any], _: datetime) -> None:
        if task_id not in state["activeTaskIds"]:
            raise ProviderRuntimeError("task result must target an active Task")
        _validate_task_result_receipt(evidence_hash, state, task_id, result)
        state["lastProgressAt"] = now
        state["idleTicks"] = 0
        if result in {"passed", "schema_verified"}:
            state["completedTaskIds"] = sorted(set(state["completedTaskIds"]) | {task_id})
            state["activeTaskIds"] = [item for item in state["activeTaskIds"] if item != task_id]
        elif result == "retry":
            attempts = int(state["retryCounts"].get(task_id, 0)) + 1
            state["retryCounts"][task_id] = attempts
            if attempts > state["maxConsecutiveRetries"]:
                state["status"] = "paused"
                state["pauseReason"] = "retry-limit"
        elif result == "deferred":
            state["deferredTaskIds"] = sorted(set(state["deferredTaskIds"]) | {task_id})
            state["activeTaskIds"] = [item for item in state["activeTaskIds"] if item != task_id]
        elif result == "blocked":
            state["blockedTaskIds"] = sorted(set(state["blockedTaskIds"]) | {task_id})
            state["activeTaskIds"] = [item for item in state["activeTaskIds"] if item != task_id]

    return _transition(
        runtime_root,
        run_id,
        event_id=event_id,
        now=now,
        expected_revision=expected_revision,
        allowed_statuses={"running"},
        event_type="task-result",
        task_id=task_id,
        payload={"result": result, "evidenceHash": evidence_hash.get("receiptHash")},
        mutate=mutate,
        reject_after_finalization=True,
    )


def verify_event_chain(runtime_root: Path, run_id: str) -> dict[str, Any]:
    run_dir = _run_dir(runtime_root, run_id)
    path = run_dir / "events.jsonl"
    if not path.is_file() or path.is_symlink():
        raise ProviderRuntimeError("Provider event log is unavailable")
    previous: str | None = None
    count = 0
    identifiers: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ProviderRuntimeError("Provider event log cannot be read") from exc
    for index, line in enumerate(lines):
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ProviderRuntimeError("Provider event log contains invalid JSON") from exc
        if not isinstance(event, dict) or set(event) != _EVENT_FIELDS:
            raise ProviderRuntimeError("Provider event fields are invalid")
        if event["runId"] != run_id or event["previousEventHash"] != previous:
            raise ProviderRuntimeError("Provider event chain binding is invalid")
        if event["eventHash"] != _event_hash(event):
            raise ProviderRuntimeError("Provider event hash does not match")
        if event["eventId"] in identifiers:
            raise ProviderRuntimeError("Provider event IDs must be unique")
        if event["revision"] != index + 1:
            raise ProviderRuntimeError("Provider event revision sequence is invalid")
        identifiers.add(event["eventId"])
        previous = event["eventHash"]
        count += 1
    state = _read_state_unlocked(run_dir)
    if count == 0 or state["lastEventHash"] != previous:
        raise ProviderRuntimeError("Provider state and event log disagree")
    return {"runId": run_id, "eventCount": count, "lastEventHash": previous}
