#!/usr/bin/env python3
"""Deterministic artifact discovery, action validation, and project-state CAS.

This module is the only writer of ``.studio/project-state.json``. Discovery and
action selection are pure/read-only; callers must explicitly invoke
``write_project_state`` after an authorized action succeeds.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from typing import Any


SCHEMA_VERSION = 1
STATE_RELATIVE_PATH = Path(".studio/project-state.json")

ACTIONS = frozenset(
    {
        "inspect",
        "bootstrap-control",
        "bootstrap-context",
        "bootstrap-full",
        "configure-agent-center",
        "discover",
        "specify",
        "research",
        "plan",
        "prepare-change",
        "execute-one",
        "verify",
        "finalize",
        "deploy",
        "run",
        "resume",
    }
)

# This is the single durable action-transition matrix. ``inspect`` is allowed
# after any action because it is read-only; every mutating lifecycle action has
# an explicit predecessor set and cannot be reached by writing a plausible
# ``last_action`` string directly.
ACTION_PREDECESSORS = {
    "inspect": ACTIONS,
    "bootstrap-control": {"inspect", "bootstrap-control"},
    "bootstrap-context": {
        "inspect",
        "bootstrap-control",
        "bootstrap-context",
        "bootstrap-full",
    },
    "bootstrap-full": {"inspect", "bootstrap-control", "bootstrap-full"},
    "configure-agent-center": {
        "inspect",
        "bootstrap-full",
        "configure-agent-center",
    },
    "discover": {
        "inspect",
        "bootstrap-control",
        "bootstrap-context",
        "bootstrap-full",
        "configure-agent-center",
        "discover",
    },
    "specify": {
        "inspect",
        "bootstrap-control",
        "bootstrap-context",
        "bootstrap-full",
        "configure-agent-center",
        "discover",
        "specify",
    },
    "research": {"specify", "research"},
    "plan": {"specify", "research", "plan"},
    "prepare-change": {"plan", "prepare-change"},
    "execute-one": {"prepare-change", "execute-one", "verify"},
    "verify": {"execute-one", "verify"},
    "finalize": {"verify"},
    "deploy": {"finalize", "deploy"},
    "run": {"prepare-change", "execute-one", "verify", "run"},
    "resume": {"run", "resume"},
}


class ContractError(ValueError):
    """Raised when an artifact, action, or state contract is unsafe or invalid."""


def _project_root(root: str | os.PathLike[str]) -> Path:
    candidate = Path(root).expanduser()
    if not candidate.exists() or not candidate.is_dir():
        raise ContractError("project root must be an existing directory")
    return candidate.resolve()


def _assert_no_symlink(root: Path, relative: str) -> Path:
    """Return a candidate path after rejecting symlinks in its relative chain."""

    cursor = root
    for part in Path(relative).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ContractError(f"artifact path may not traverse a symlink: {relative}")
    return cursor


def _existing_file(root: Path, relative: str) -> Path | None:
    path = _assert_no_symlink(root, relative)
    if not path.exists():
        return None
    if not path.is_file():
        raise ContractError(f"artifact candidate is not a file: {relative}")
    return path


def _existing_contract_dir(root: Path, relative: str) -> bool:
    path = _assert_no_symlink(root, relative)
    if not path.exists():
        return False
    if not path.is_dir():
        raise ContractError(f"contract root is not a directory: {relative}")
    return True


def _format_for(relative: str) -> str:
    return "json" if relative.lower().endswith(".json") else "markdown"


def _artifact_entry(
    root: Path,
    candidates: tuple[str, ...],
    default: str,
    *,
    required: bool,
) -> dict[str, Any]:
    existing = [relative for relative in candidates if _existing_file(root, relative)]
    selected = existing[0] if existing else default
    entry: dict[str, Any] = {
        "path": selected,
        "exists": bool(existing),
        "editable": True,
        "required": required,
        "format": _format_for(selected),
    }
    if len(existing) > 1:
        entry["alternates"] = existing[1:]
    return entry


def _load_json(path: Path, relative: str) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ContractError(f"invalid JSON artifact: {relative}") from exc


def _contains_tasks(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    if isinstance(value.get("tasks"), list):
        return True
    nodes = value.get("nodes")
    return isinstance(nodes, list) and any(
        isinstance(node, Mapping) and isinstance(node.get("tasks"), list)
        for node in nodes
    )


def _task_candidate(root: Path, relative: str) -> dict[str, Any] | None:
    path = _existing_file(root, relative)
    if path is None:
        return None

    generated = False
    if path.suffix.lower() == ".json":
        value = _load_json(path, relative)
        if relative.endswith("prd.json") and not _contains_tasks(value):
            return None
        if not isinstance(value, Mapping):
            raise ContractError(f"task artifact must contain a JSON object: {relative}")
        metadata = value.get("metadata") or value.get("_meta") or {}
        if not isinstance(metadata, Mapping):
            metadata = {}
        generated = bool(
            value.get("generated") is True
            or value.get("projection") is True
            or value.get("editable") is False
            or value.get("generatedFrom")
            or value.get("generated_from")
            or value.get("projectionOf")
            or metadata.get("generated") is True
            or metadata.get("editable") is False
        )
    else:
        try:
            marker_text = path.read_text(encoding="utf-8")[:8192].lower()
        except (OSError, UnicodeError) as exc:
            raise ContractError(f"unreadable task artifact: {relative}") from exc
        generated = any(
            marker in marker_text
            for marker in (
                "generated - do not edit",
                "generated; do not edit",
                "generated projection",
                "derived projection",
                "禁止手改",
                "请勿手动编辑",
            )
        )

    return {
        "path": relative,
        "exists": True,
        "editable": not generated,
        "generated_projection": generated,
        "format": _format_for(relative),
        "required": True,
    }


def _discover_tasks(root: Path, default: str) -> dict[str, Any]:
    candidates = (
        ".planning/tasks.json",
        ".planning/TASKS.md",
        ".planning/prd.json",
        ".specs/tasks.json",
        ".specs/TASKS.md",
        "docs/TASKS.md",
        "TASKS.md",
        ".studio/tasks.json",
    )
    found = [entry for relative in candidates if (entry := _task_candidate(root, relative))]
    editable = [entry for entry in found if entry["editable"]]

    if len(editable) > 1:
        paths = ", ".join(entry["path"] for entry in editable)
        raise ContractError(f"multiple editable task sources: {paths}")
    if found and not editable:
        paths = ", ".join(entry["path"] for entry in found)
        raise ContractError(f"task projections exist without an editable source: {paths}")
    if not found:
        return {
            "path": default,
            "exists": False,
            "editable": True,
            "generated_projection": False,
            "format": _format_for(default),
            "required": True,
            "projections": [],
        }

    selected = dict(editable[0])
    selected["projections"] = [
        entry["path"] for entry in found if entry["generated_projection"]
    ]
    return selected


def _artifact_map_hash(artifact_map: Mapping[str, Any]) -> str:
    payload = {
        key: value for key, value in artifact_map.items() if key != "artifact_map_hash"
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _safe_declared_path(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ContractError("artifact path must be a relative POSIX path")
    candidate = Path(value)
    if candidate.is_absolute() or value.startswith("~") or any(
        part in {"", ".", ".."} for part in candidate.parts
    ):
        raise ContractError("artifact path must stay inside the project root")
    return candidate.as_posix()


def _explicit_artifact_map(project: Path) -> dict[str, Any] | None:
    relative = ".studio/artifact-map.json"
    path = _existing_file(project, relative)
    if path is None:
        return None
    value = _load_json(path, relative)
    if not isinstance(value, Mapping):
        raise ContractError("explicit artifact map must be a JSON object")
    if value.get("schemaVersion") != SCHEMA_VERSION:
        raise ContractError("unsupported explicit artifact-map schema")
    if value.get("authorityRoot") != ".":
        raise ContractError("artifact-map authority root must be the project root")
    if value.get("conflictPolicy") not in {None, "fail-and-report"}:
        raise ContractError("artifact-map conflict policy must fail and report")
    declared = value.get("artifacts")
    if not isinstance(declared, list) or not declared:
        raise ContractError("explicit artifact map requires an artifacts array")

    allowed_kinds = {
        "product",
        "architecture",
        "research",
        "tasks",
        "tasks-human-projection",
    }
    artifacts: dict[str, Any] = {}
    task_projections: list[dict[str, Any]] = []
    seen_kinds: set[str] = set()
    for index, raw in enumerate(declared):
        if not isinstance(raw, Mapping):
            raise ContractError(f"artifact declaration {index} must be an object")
        kind = raw.get("kind")
        if kind not in allowed_kinds:
            raise ContractError(f"artifact declaration {index} has an unknown kind")
        if kind in seen_kinds:
            raise ContractError(f"artifact kind is declared more than once: {kind}")
        seen_kinds.add(kind)
        declared_path = _safe_declared_path(raw.get("path"))
        target = _assert_no_symlink(project, declared_path)
        if target.exists() and not target.is_file():
            raise ContractError(f"artifact path is not a file: {declared_path}")
        editable = raw.get("editable")
        if not isinstance(editable, bool):
            raise ContractError(f"artifact editable flag is required: {kind}")
        entry = {
            "path": declared_path,
            "exists": target.is_file(),
            "editable": editable,
            "required": kind in {"product", "architecture", "tasks"},
            "format": _format_for(declared_path),
        }
        if kind == "tasks-human-projection":
            generated_from = _safe_declared_path(raw.get("generatedFrom"))
            if editable:
                raise ContractError("task projection may not be editable")
            entry["generated_from"] = generated_from
            task_projections.append(entry)
        else:
            artifacts[kind] = entry

    missing = {"product", "architecture", "tasks"} - set(artifacts)
    if missing:
        raise ContractError(f"explicit artifact map is missing required kinds: {sorted(missing)}")
    if artifacts["tasks"]["editable"] is not True:
        raise ContractError("canonical task source must be editable")
    for projection in task_projections:
        if projection["generated_from"] != artifacts["tasks"]["path"]:
            raise ContractError("task projection must derive from the canonical task source")
    artifacts["tasks"]["generated_projection"] = False
    artifacts["tasks"]["projections"] = [
        projection["path"] for projection in task_projections
    ]
    artifacts.setdefault(
        "research",
        {
            "path": "docs/RESEARCH.md",
            "exists": False,
            "editable": True,
            "required": False,
            "format": "markdown",
        },
    )
    normalized: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "authority_root": ".",
        "contract_roots": [],
        "artifacts": artifacts,
        "source": relative,
    }
    normalized["artifact_map_hash"] = _artifact_map_hash(normalized)
    return normalized


def discover_artifact_map(root: str | os.PathLike[str]) -> dict[str, Any]:
    """Discover authoritative project artifacts without creating or changing files.

    Existing ``.planning`` and ``.specs`` roots take precedence over a proposed
    ``docs`` layout. Product and architecture alternates are reported, while two
    editable task sources are rejected because task status must never be dual-write.
    """

    project = _project_root(root)
    explicit = _explicit_artifact_map(project)
    if explicit is not None:
        return explicit
    has_planning = _existing_contract_dir(project, ".planning")
    has_specs = _existing_contract_dir(project, ".specs")

    product_default = (
        ".planning/prd.md"
        if has_planning
        else ".specs/prd.md"
        if has_specs
        else "docs/PRD.md"
    )
    architecture_default = (
        ".specs/architecture.md"
        if has_specs
        else ".planning/architecture.md"
        if has_planning
        else "docs/ARCHITECTURE.md"
    )
    research_default = (
        ".specs/research.md"
        if has_specs
        else ".planning/research.md"
        if has_planning
        else "docs/RESEARCH.md"
    )
    tasks_default = (
        ".planning/tasks.json"
        if has_planning
        else ".specs/tasks.json"
        if has_specs
        else "docs/TASKS.md"
    )

    artifact_map: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "authority_root": ".",
        "contract_roots": [
            relative
            for relative, present in (
                (".planning", has_planning),
                (".specs", has_specs),
            )
            if present
        ],
        "artifacts": {
            "product": _artifact_entry(
                project,
                (
                    ".planning/prd.md",
                    ".planning/PRD.md",
                    ".specs/prd.md",
                    ".specs/PRD.md",
                    ".planning/prd.json",
                    "docs/PRD.md",
                    "PRD.md",
                ),
                product_default,
                required=True,
            ),
            "architecture": _artifact_entry(
                project,
                (
                    ".specs/architecture.md",
                    ".specs/ARCHITECTURE.md",
                    ".planning/architecture.md",
                    ".planning/tech-plan.md",
                    "docs/ARCHITECTURE.md",
                    "ARCHITECTURE.md",
                ),
                architecture_default,
                required=True,
            ),
            "research": _artifact_entry(
                project,
                (
                    ".specs/research.md",
                    ".planning/research.md",
                    "docs/RESEARCH.md",
                    "RESEARCH.md",
                ),
                research_default,
                required=False,
            ),
            "tasks": _discover_tasks(project, tasks_default),
        },
    }
    artifact_map["artifact_map_hash"] = _artifact_map_hash(artifact_map)
    return artifact_map


def decide_action(context: Mapping[str, Any]) -> str:
    """Select exactly one action; absence of an explicit request means inspect."""

    if not isinstance(context, Mapping):
        raise ContractError("action context must be an object")
    requested = context.get("requested_action")
    direct = context.get("action")
    if requested not in (None, "") and direct not in (None, "") and requested != direct:
        raise ContractError("request contains more than one action")
    action = requested if requested not in (None, "") else direct
    if action in (None, ""):
        return "inspect"
    if not isinstance(action, str):
        raise ContractError("requested action must be one string")
    action = action.strip()
    if action not in ACTIONS:
        raise ContractError(f"unknown or ambiguous action: {action}")
    return action


def select_workflow_weight(context: Mapping[str, Any]) -> str:
    """Choose the lightest sufficient Lite, Standard, or Full contract.

    The decision is pure and uses only explicit task-shape signals.  It does
    not start roles, create runtime state, or infer authorization from prose.
    """

    if not isinstance(context, Mapping):
        raise ContractError("workflow context must be an object")
    change_kind = context.get("changeKind")
    if not isinstance(change_kind, str) or not change_kind.strip():
        raise ContractError("workflow context requires changeKind")
    scope_count = context.get("scopeFileCount")
    if (
        isinstance(scope_count, bool)
        or not isinstance(scope_count, int)
        or scope_count < 0
    ):
        raise ContractError("scopeFileCount must be a non-negative integer")
    boolean_fields = (
        "hasAuthoritativeContract",
        "contractChange",
        "highRisk",
        "explicitContinuousRun",
        "databaseSchemaChange",
        "businessBoundaryChange",
        "singleBusinessModule",
    )
    for field in boolean_fields:
        if not isinstance(context.get(field), bool):
            raise ContractError(f"workflow context requires boolean {field}")
    research_questions = context.get("researchQuestionIds")
    if not isinstance(research_questions, list) or not all(
        isinstance(item, str) and item for item in research_questions
    ):
        raise ContractError("researchQuestionIds must be a string array")
    if len(research_questions) != len(set(research_questions)):
        raise ContractError("researchQuestionIds must not contain duplicates")

    if (
        context["explicitContinuousRun"]
        or context["databaseSchemaChange"]
        or context["highRisk"]
        or research_questions
    ):
        return "full"
    if (
        context["contractChange"]
        or not context["hasAuthoritativeContract"]
        or context["businessBoundaryChange"]
        or not context["singleBusinessModule"]
        or not 1 <= scope_count <= 3
    ):
        return "standard"
    if change_kind in {"single-file-bug", "small-direct-change"}:
        return "lite"
    return "standard"


def _validate_artifact_map(artifact_map: Mapping[str, Any]) -> None:
    if not isinstance(artifact_map, Mapping):
        raise ContractError("artifact map must be an object")
    if artifact_map.get("schema_version") != SCHEMA_VERSION:
        raise ContractError("unsupported artifact-map schema")
    if artifact_map.get("authority_root") != ".":
        raise ContractError("artifact-map authority root must be the project root")
    artifacts = artifact_map.get("artifacts")
    if not isinstance(artifacts, Mapping):
        raise ContractError("artifact map must contain artifacts")
    tasks = artifacts.get("tasks")
    if isinstance(tasks, Mapping) and tasks.get("conflicts"):
        raise ContractError("artifact map contains conflicting task sources")


def _value(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping:
            return mapping[key]
    return None


def _validate_finalize_evidence(evidence: Any) -> None:
    if not isinstance(evidence, Mapping):
        raise ContractError("finalize requires structured evidence")

    nested = evidence.get("verdict")
    verdict_data = nested if isinstance(nested, Mapping) else evidence
    verdict = _value(verdict_data, "verdict", "status")
    if verdict != "PASS":
        raise ContractError("finalize requires a PASS verdict")

    if _value(evidence, "fresh", "freshEvidence") is not True:
        raise ContractError("finalize evidence must be marked fresh")
    if _value(verdict_data, "isolated", "isolatedContext") is not True:
        raise ContractError("finalize verdict must come from an isolated validator")
    if _value(
        verdict_data, "product_source_read_only", "productSourceReadOnly"
    ) is not True:
        raise ContractError("validator must keep product source read-only")
    if _value(verdict_data, "committed") not in (None, False):
        raise ContractError("validator may not commit product code")

    identity_fields = (
        ("task id", ("task_id", "taskId")),
        ("definition hash", ("definition_hash", "definitionHash")),
        ("product hash", ("product_hash", "productHash")),
        ("diff hash", ("diff_hash", "diffHash")),
    )
    for label, keys in identity_fields:
        if not _value(verdict_data, *keys):
            raise ContractError(f"finalize evidence is missing {label}")
    if not _value(evidence, "verdict_hash", "verdictHash"):
        raise ContractError("finalize evidence is missing verdict hash")

    checks = evidence.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ContractError("finalize requires fresh machine checks")
    for check in checks:
        if not isinstance(check, Mapping):
            raise ContractError("check evidence must be structured")
        if _value(check, "exit_code", "exitCode") != 0:
            raise ContractError("nonzero check evidence cannot be finalized")
        if not _value(check, "checked_at", "checkedAt") or not _value(
            check, "output_hash", "outputHash"
        ):
            raise ContractError("check evidence must include time and output hash")


def validate_action_request(
    request: Mapping[str, Any], artifact_map: Mapping[str, Any]
) -> str:
    """Validate one requested action and return its canonical name.

    Every action except ``inspect`` can write or cause an external effect and
    therefore requires a literal ``explicit: true``. This function validates
    permission and prerequisites; it does not execute the action.
    """

    if not isinstance(request, Mapping):
        raise ContractError("action request must be an object")
    _validate_artifact_map(artifact_map)
    action = decide_action(request)

    if action == "inspect":
        if any(request.get(flag) is True for flag in ("apply", "write", "network")):
            raise ContractError("inspect is read-only")
        return action
    if request.get("explicit") is not True:
        raise ContractError(f"{action} requires an explicit request")

    if action == "research" and not _value(
        request, "research_question_id", "researchQuestionId"
    ):
        raise ContractError("research requires an approved research-question id")
    if action in {"prepare-change", "execute-one"} and not _value(
        request, "task_id", "taskId"
    ):
        raise ContractError(f"{action} requires one task id")
    if action == "resume" and not _value(request, "run_id", "runId"):
        raise ContractError("resume requires a run-id")
    if action == "finalize":
        _validate_finalize_evidence(request.get("evidence"))
    return action


def invalidate_downstream(
    previous_definition_hash: str,
    current_definition_hash: str,
    statuses: Mapping[str, Any],
) -> dict[str, Any]:
    """Invalidate all supplied downstream states when their definition drifts."""

    if not isinstance(statuses, Mapping):
        raise ContractError("downstream statuses must be an object")
    result = deepcopy(dict(statuses))
    if previous_definition_hash == current_definition_hash:
        return result

    for task_id, value in result.items():
        if isinstance(value, Mapping):
            updated = dict(value)
            updated["previous_status"] = updated.get("status")
            updated["status"] = "invalidated"
            updated["invalidated_by"] = "definition-drift"
            result[task_id] = updated
        else:
            result[task_id] = "invalidated"
    return result


def validate_action_transition(previous_action: str, next_action: str) -> None:
    """Reject a direct project-state jump outside the canonical action graph."""

    if previous_action not in ACTIONS or next_action not in ACTIONS:
        raise ContractError("action transition contains an unknown action")
    if previous_action not in ACTION_PREDECESSORS[next_action]:
        raise ContractError(
            f"illegal project-state action transition: {previous_action} -> {next_action}"
        )


def _serialized_state(state: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _validate_state(state: Mapping[str, Any]) -> None:
    if not isinstance(state, Mapping):
        raise ContractError("project state must be an object")
    if state.get("schema_version") != SCHEMA_VERSION:
        raise ContractError("unsupported project-state schema")
    revision = state.get("revision")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ContractError("project-state revision must be a non-negative integer")
    if not isinstance(state.get("artifact_map_hash"), str) or not state[
        "artifact_map_hash"
    ]:
        raise ContractError("project state requires an artifact-map hash")
    if state.get("last_action") not in ACTIONS:
        raise ContractError("project state contains an unknown last action")


def _read_current_state(path: Path) -> tuple[dict[str, Any], bytes] | None:
    if path.is_symlink():
        raise ContractError("project state may not be a symlink")
    if not path.exists():
        return None
    if not path.is_file():
        raise ContractError("project-state path is not a file")
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ContractError("existing project state is unreadable or corrupt") from exc
    _validate_state(value)
    return dict(value), raw


def _fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def write_project_state(
    root: str | os.PathLike[str],
    expected_hash: str | None,
    new_state: Mapping[str, Any],
) -> str:
    """Atomically compare-and-swap the canonical project state.

    ``expected_hash`` is the SHA-256 of the exact current file bytes. It must be
    ``None`` only for first creation. The function returns the SHA-256 of the
    bytes written, suitable for the next CAS call.
    """

    project = _project_root(root)
    _validate_state(new_state)
    studio_dir = project / ".studio"
    if studio_dir.is_symlink():
        raise ContractError(".studio may not be a symlink")
    if studio_dir.exists() and not studio_dir.is_dir():
        raise ContractError(".studio must be a directory")
    if not studio_dir.exists():
        if expected_hash is not None:
            raise ContractError("project state does not exist for the expected hash")
        if new_state.get("revision") != 0:
            raise ContractError("initial project-state revision must be zero")
        if new_state.get("last_action") != "inspect":
            raise ContractError("initial project state must begin with inspect")
    studio_dir.mkdir(mode=0o700, exist_ok=True)

    state_path = project / STATE_RELATIVE_PATH
    lock_path = studio_dir / "project-state.lock"
    try:
        lock_fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise ContractError("project-state writer is already active") from exc

    temporary_path: str | None = None
    try:
        with os.fdopen(lock_fd, "w", encoding="utf-8") as lock:
            lock.write(str(os.getpid()))
            lock.flush()
            os.fsync(lock.fileno())

        current = _read_current_state(state_path)
        if current is None:
            if expected_hash is not None:
                raise ContractError("project state does not exist for the expected hash")
            if new_state.get("revision") != 0:
                raise ContractError("initial project-state revision must be zero")
            if new_state.get("last_action") != "inspect":
                raise ContractError("initial project state must begin with inspect")
        else:
            current_state, current_bytes = current
            actual_hash = sha256(current_bytes).hexdigest()
            if expected_hash is None or expected_hash != actual_hash:
                raise ContractError("project-state compare-and-swap hash mismatch")
            if new_state.get("revision") != current_state["revision"] + 1:
                raise ContractError("project-state revision must advance by exactly one")
            validate_action_transition(
                current_state["last_action"], new_state["last_action"]
            )

        encoded = _serialized_state(new_state)
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=".project-state.", suffix=".tmp", dir=studio_dir
        )
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb") as temporary:
                temporary.write(encoded)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, state_path)
            temporary_path = None
            _fsync_directory(studio_dir)
        except BaseException:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except OSError:
                    pass
            raise
        return sha256(encoded).hexdigest()
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass
