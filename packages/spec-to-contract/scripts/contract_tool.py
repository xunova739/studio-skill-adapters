#!/usr/bin/env python3
"""Stamp and validate spec-to-contract manifests without third-party packages."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
from typing import Any


SCHEMA_VERSION = 1
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
CONFLICT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
ENVIRONMENT_MODES = {
    "none",
    "migration_only",
    "disposable_database",
    "company_only",
}
EXECUTION_ROLES = {"code-executor", "database-schema-executor"}
CHECK_LEVELS = {"story", "batch", "phase"}
DATABASE_CAPABILITIES = {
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
SOURCE_KINDS = {"prd", "architecture", "permissions", "data", "tests", "tasks"}
TOP_LEVEL_KEYS = {"schemaVersion", "sourceArtifacts", "tasks"}
SOURCE_KEYS = {"kind", "path", "sha256"}
TASK_KEYS = {
    "id",
    "title",
    "sourceRefs",
    "dependsOn",
    "scopeFiles",
    "acceptanceCriteria",
    "checks",
    "mustNot",
    "actors",
    "stateTransitions",
    "writes",
    "sideEffects",
    "semanticConflictKeys",
    "executionRole",
    "environmentMode",
    "databaseCapabilities",
    "databaseScopes",
    "externalOnly",
    "requiresApproval",
    "minimumCheckLevel",
    "definitionHash",
}
DYNAMIC_TASK_KEYS = {
    "status",
    "attempt",
    "attempts",
    "passed",
    "commit",
    "result",
    "reviewQueue",
    "blockingReason",
}
VAGUE_ACCEPTANCE = re.compile(
    r"^(?:工作正常|接好接口|接口已接好|页面正确|页面正确显示|支持权限|测试通过|works?|done)$",
    re.IGNORECASE,
)


class ContractError(ValueError):
    """A deterministic contract check failed."""


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ContractError(f"invalid JSON: {path}") from exc
    if not isinstance(value, dict):
        raise ContractError("contract root must be an object")
    return value


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _hash_bytes(value: bytes) -> str:
    return sha256(value).hexdigest()


def _file_hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise ContractError(f"{field} must be a non-empty relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or value.startswith("~") or any(
        part in {"", ".", ".."} for part in path.parts
    ):
        raise ContractError(f"{field} must stay inside the project root: {value!r}")
    return path.as_posix()


def _project_file(root: Path, relative: str, field: str) -> Path:
    safe = _safe_relative(relative, field)
    # macOS exposes temporary paths through both /var and /private/var. Resolve
    # the root before containment checks so the same real directory is not
    # mistaken for a path escape.
    root = root.resolve()
    cursor = root
    for part in PurePosixPath(safe).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ContractError(f"{field} may not traverse a symlink: {safe}")
    resolved = cursor.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ContractError(f"{field} escapes the project root: {safe}") from exc
    return cursor


def _string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{field} must be a non-empty string")
    return value.strip()


def _string_list(
    value: Any,
    field: str,
    *,
    non_empty: bool = False,
    paths: bool = False,
) -> list[str]:
    if not isinstance(value, list) or (non_empty and not value):
        suffix = "non-empty " if non_empty else ""
        raise ContractError(f"{field} must be a {suffix}array")
    normalized: list[str] = []
    for index, item in enumerate(value):
        normalized.append(
            _safe_relative(item, f"{field}[{index}]")
            if paths
            else _string(item, f"{field}[{index}]")
        )
    if len(normalized) != len(set(normalized)):
        raise ContractError(f"{field} must not contain duplicates")
    return normalized


def _exact_keys(value: dict[str, Any], expected: set[str], field: str) -> None:
    missing = expected - set(value)
    extra = set(value) - expected
    if missing or extra:
        raise ContractError(
            f"{field} keys drifted; missing={sorted(missing)}, extra={sorted(extra)}"
        )


def _split_source_ref(value: str, field: str) -> tuple[str, str]:
    if "#" not in value:
        raise ContractError(f"{field} must use <source-path>#<stable-id>")
    path, anchor = value.rsplit("#", 1)
    return _safe_relative(path, field), _string(anchor, field)


def _task_definition_hash(
    task: dict[str, Any], source_hashes: dict[str, str]
) -> str:
    payload = deepcopy(task)
    payload.pop("definitionHash", None)
    bound_hashes: dict[str, str] = {}
    for index, ref in enumerate(payload.get("sourceRefs", [])):
        path, _ = _split_source_ref(ref, f"task.sourceRefs[{index}]")
        if path not in source_hashes:
            raise ContractError(f"sourceRef points to undeclared source artifact: {path}")
        bound_hashes[path] = source_hashes[path]
    payload["sourceArtifactHashes"] = bound_hashes
    return _hash_bytes(_canonical(payload))


def _validate_transition(value: Any, field: str) -> None:
    if not isinstance(value, dict):
        raise ContractError(f"{field} must be an object")
    expected = {"aggregate", "from", "action", "to"}
    _exact_keys(value, expected, field)
    for key in sorted(expected):
        _string(value[key], f"{field}.{key}")


def _validate_task(
    task: Any,
    index: int,
    root: Path,
    source_texts: dict[str, str],
    source_hashes: dict[str, str],
    *,
    check_hash: bool,
) -> dict[str, Any]:
    field = f"tasks[{index}]"
    if not isinstance(task, dict):
        raise ContractError(f"{field} must be an object")
    if DYNAMIC_TASK_KEYS & set(task):
        raise ContractError(
            f"{field} contains runtime state keys: {sorted(DYNAMIC_TASK_KEYS & set(task))}"
        )
    _exact_keys(task, TASK_KEYS, field)

    task_id = _string(task["id"], f"{field}.id")
    if not ID_RE.fullmatch(task_id):
        raise ContractError(f"{field}.id has an invalid format")
    _string(task["title"], f"{field}.title")
    source_refs = _string_list(task["sourceRefs"], f"{field}.sourceRefs", non_empty=True)
    _string_list(task["dependsOn"], f"{field}.dependsOn")
    scopes = _string_list(
        task["scopeFiles"], f"{field}.scopeFiles", non_empty=True, paths=True
    )
    for scope_index, scope in enumerate(scopes):
        _project_file(root, scope, f"{field}.scopeFiles[{scope_index}]")

    criteria = _string_list(
        task["acceptanceCriteria"],
        f"{field}.acceptanceCriteria",
        non_empty=True,
    )
    for criterion in criteria:
        if VAGUE_ACCEPTANCE.fullmatch(criterion.strip()):
            raise ContractError(f"{field} contains vague acceptance criterion: {criterion!r}")
    _string_list(task["checks"], f"{field}.checks", non_empty=True)
    _string_list(task["mustNot"], f"{field}.mustNot", non_empty=True)

    actors = task["actors"]
    if not isinstance(actors, dict):
        raise ContractError(f"{field}.actors must be an object")
    _exact_keys(actors, {"allowed", "forbidden"}, f"{field}.actors")
    _string_list(actors["allowed"], f"{field}.actors.allowed")
    _string_list(actors["forbidden"], f"{field}.actors.forbidden")

    transitions = task["stateTransitions"]
    if not isinstance(transitions, list):
        raise ContractError(f"{field}.stateTransitions must be an array")
    for transition_index, transition in enumerate(transitions):
        _validate_transition(
            transition, f"{field}.stateTransitions[{transition_index}]"
        )
    _string_list(task["writes"], f"{field}.writes")
    _string_list(task["sideEffects"], f"{field}.sideEffects")

    conflict_keys = _string_list(
        task["semanticConflictKeys"], f"{field}.semanticConflictKeys"
    )
    if len(conflict_keys) > 32 or any(
        not CONFLICT_RE.fullmatch(key) for key in conflict_keys
    ):
        raise ContractError(f"{field}.semanticConflictKeys contains an invalid key")

    role = task["executionRole"]
    mode = task["environmentMode"]
    if role not in EXECUTION_ROLES:
        raise ContractError(f"{field}.executionRole is invalid")
    if mode not in ENVIRONMENT_MODES:
        raise ContractError(f"{field}.environmentMode is invalid")
    capabilities = _string_list(
        task["databaseCapabilities"], f"{field}.databaseCapabilities"
    )
    if any(item not in DATABASE_CAPABILITIES for item in capabilities):
        raise ContractError(f"{field}.databaseCapabilities contains an unknown capability")
    database_scopes = _string_list(
        task["databaseScopes"], f"{field}.databaseScopes"
    )

    external_only = task["externalOnly"]
    requires_approval = task["requiresApproval"]
    if not isinstance(external_only, bool) or not isinstance(requires_approval, bool):
        raise ContractError(f"{field} externalOnly/requiresApproval must be booleans")
    if task["minimumCheckLevel"] not in CHECK_LEVELS:
        raise ContractError(f"{field}.minimumCheckLevel is invalid")

    if role == "code-executor" and (capabilities or database_scopes):
        raise ContractError(f"{field} code-executor cannot claim database capabilities")
    if role == "database-schema-executor" and (
        not capabilities or not database_scopes or mode == "none"
    ):
        raise ContractError(
            f"{field} database-schema-executor requires database scope and a database environment mode"
        )
    if mode == "none" and external_only:
        raise ContractError(f"{field} local mode cannot be externalOnly")
    if mode == "migration_only" and external_only:
        raise ContractError(f"{field} migration_only must remain a local artifact task")
    if mode == "disposable_database" and not requires_approval:
        raise ContractError(f"{field} disposable database access requires approval")
    if mode == "company_only" and (not external_only or not requires_approval):
        raise ContractError(
            f"{field} company_only requires externalOnly=true and requiresApproval=true"
        )

    for ref_index, ref in enumerate(source_refs):
        path, anchor = _split_source_ref(ref, f"{field}.sourceRefs[{ref_index}]")
        if path not in source_texts:
            raise ContractError(f"{field} references undeclared source: {path}")
        if anchor not in source_texts[path]:
            raise ContractError(f"{field} source anchor is missing: {ref}")

    definition_hash = task["definitionHash"]
    if not isinstance(definition_hash, str) or not SHA256_RE.fullmatch(definition_hash):
        raise ContractError(f"{field}.definitionHash must be lowercase sha256")
    expected_hash = _task_definition_hash(task, source_hashes)
    if check_hash and definition_hash != expected_hash:
        raise ContractError(
            f"{field}.definitionHash drifted; expected={expected_hash}, actual={definition_hash}"
        )
    return task


def _detect_cycle(tasks: list[dict[str, Any]]) -> None:
    by_id = {task["id"]: task for task in tasks}
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in visiting:
            raise ContractError(f"task dependency cycle includes {task_id}")
        if task_id in visited:
            return
        visiting.add(task_id)
        for dependency in by_id[task_id]["dependsOn"]:
            if dependency not in by_id:
                raise ContractError(f"task {task_id} depends on unknown task {dependency}")
            visit(dependency)
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in by_id:
        visit(task_id)


def _index(rows: Any, field: str) -> dict[str, dict]:
    if not isinstance(rows, list):
        raise ContractError(f"{field} must be an array")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ContractError(f"{field}: expected object")
        key = _string(row.get("id"), field)
        if not ID_RE.fullmatch(key) or key in result or key != row["id"]:
            raise ContractError(f"{field}: duplicate or invalid id {key}")
        result[key] = row
    return result


def _catalog(rows: Any) -> dict[str, dict]:
    modules = _index(rows, "modules")
    names: set[str] = set()
    for key, module in modules.items():
        if not re.fullmatch(r"MOD-[A-Za-z0-9][A-Za-z0-9._-]*", key) or module.get("status") not in ("active", "retired"):
            raise ContractError(f"{key}: invalid module id or status")
        for field in ("name", "owner", "responsibility"):
            _string(module.get(field), key + "." + field)
        for name in [module["name"], *_string_list(module.get("aliases"), key + ".aliases")]:
            token = "".join(name.casefold().split())
            if token in names:
                raise ContractError(f"{key}: duplicate module name or alias {name}")
            names.add(token)
        _string_list(module.get("pages", []), key + ".pages")
    return modules


def _current_rule(rule: dict, rows: Any, day: date) -> None:
    key = rule["id"]
    version = _string(rule.get("version"), key + ".version")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ContractError(f"{key}: invalid policy index")
    current = []
    for row in rows:
        if row.get("id") != key or row.get("status") != "active":
            continue
        try:
            start = date.fromisoformat(row["effectiveFrom"])
            stop = date.fromisoformat(row["effectiveTo"]) if row.get("effectiveTo") else None
        except (KeyError, ValueError, TypeError) as exc:
            raise ContractError(f"{key}: invalid effective date") from exc
        if start <= day and (stop is None or day < stop):
            current.append(row.get("version"))
    if current != [version]:
        raise ContractError(f"{key}: missing, conflicting or stale rule version {version}")


def _action_coverage(sources: list, texts: dict, hashes: dict, tasks: list) -> dict:
    """Check both directions. Legacy contracts without an action index stay readable."""
    prds = [s["path"] for s in sources if s["kind"] == "prd"]
    flows = [p for p in texts if PurePosixPath(p).name == "flow.json"]
    headings = [m for path in prds for m in re.findall(
        r"^##[ \t]+(ACT-[\w.-]+)(?=[ \t]|$)", texts[path], re.MULTILINE)]
    if not headings and not flows:
        return {"coverageMode": "legacy-structure-only"}
    if len(prds) != 1 or len(flows) != 1 or not headings or len(headings) != len(set(headings)):
        raise ContractError("need one PRD with unique ## ACT-... headings and one flow.json")
    prd, path = prds[0], flows[0]
    data = {s["path"] for s in sources if s["kind"] == "data"}

    def read(ref: str) -> dict:
        if not isinstance(ref, str) or ref not in data:
            raise ContractError(f"undeclared data source: {ref}")
        try:
            obj = json.loads(texts[ref])
        except ValueError as err:
            raise ContractError(f"bad JSON: {ref}") from err
        if not isinstance(obj, dict):
            raise ContractError(f"expected object: {ref}")
        return obj

    flow = read(path)
    if flow.get("prdSha256") != hashes[prd]:
        raise ContractError("flow.json prdSha256 drift: review changes before regenerating")
    if flow.get("scope") == "local-demo" and any(
        task["environmentMode"] != "none" or task["executionRole"] != "code-executor"
        for task in tasks
    ):
        raise ContractError("local-demo cannot enter external or database execution")
    catalog = _string(flow.get("moduleSource"), "moduleSource")
    modules = _catalog(read(catalog).get("modules"))
    actions = _index(flow.get("actions"), "actions")
    diff = set(headings) ^ actions.keys()
    if diff:
        raise ContractError(f"PRD vs flow.json mismatch: {sorted(diff)}")
    policies = _index(flow.get("rules"), "rules")
    commands = set(_string_list(flow.get("checks"), "checks", non_empty=True))
    managed = {catalog, *(_string(row.get("source"), "rule.source") for row in policies.values())}
    bound: dict[str, list] = {key: [] for key in actions}
    for task in tasks:
        refs = set(task["sourceRefs"])
        ids = {anchor for ref in refs for src, anchor in [ref.rsplit("#", 1)]
               if src == prd and anchor.startswith("ACT-")}
        if len(ids) != 1 or not ids <= actions.keys():
            raise ContractError(f"{task['id']}: expected one known action, found {sorted(ids)}")
        key = next(iter(ids))
        if {ref for ref in refs if ref.startswith(path + "#")} != {path + "#" + key}:
            raise ContractError(f"{key}: mismatched flow.json reference")
        if not set(task["checks"]) <= commands:
            raise ContractError(f"{key}: check outside project check inventory")
        bound[key].append(task)

    blocked, covered = [], []
    used_cases: set[str] = set()
    impact = {}
    day = date.today()
    for key, action in actions.items():
        group = bound[key]
        module_id = _string(action.get("moduleId"), key + ".moduleId")
        module = modules.get(module_id)
        if action.get("status") == "blocked":
            _string(action.get("reason"), key + ".reason")
            if group:
                raise ContractError(f"{key}: blocked action must have no task")
            blocked.append(key)
            continue
        if not module or module["status"] != "active":
            raise ContractError(f"{key}: unknown or retired module {module_id}")
        if "pageId" in action and action["pageId"] not in module.get("pages", []):
            raise ContractError(f"{key}: page outside module")
        if action.get("status") != "approved" or not group:
            raise ContractError(f"{key}: approval or task missing")
        for dependency in _string_list(action.get("requires", []), key + ".requires"):
            prerequisites = {t["id"] for t in bound.get(dependency, [])}
            if dependency == key or not prerequisites or not any(
                prerequisites.intersection(t["dependsOn"]) for t in group
            ):
                raise ContractError(f"{key}: missing or blocked dependency {dependency}")
        required = {catalog + "#" + module_id}
        rule_ids = _string_list(action.get("rules"), key + ".rules")
        for rule_id in rule_ids:
            if rule_id not in policies:
                raise ContractError(f"{key}: missing rule {rule_id}")
            rule = policies[rule_id]
            src = _string(rule.get("source"), rule_id + ".source")
            _current_rule(rule, read(src).get("rules"), day)
            required.add(src + "#" + rule_id)
        if any({ref for ref in t["sourceRefs"] if ref.rsplit("#", 1)[0] in managed}
               != required for t in group):
            raise ContractError(f"{key}: unbound module or rule source")
        actors = action.get("actors")
        if not isinstance(actors, dict):
            raise ContractError(f"{key}: missing actors")
        for role in ("allowed", "forbidden"):
            roles = set(_string_list(actors.get(role), key + "." + role, non_empty=role == "allowed"))
            if any(set(t["actors"][role]) != roles for t in group):
                raise ContractError(f"{key}: {role} roles differ")
        if set(actors["allowed"]) & set(actors["forbidden"]):
            raise ContractError(f"{key}: conflicting roles")
        for field in ("writes", "sideEffects", "mustNot"):
            expected = set(_string_list(action.get(field), key + "." + field, non_empty=field=="mustNot"))
            actual = {value for t in group for value in t[field]}
            if field == "mustNot":
                if any(not expected <= set(t[field]) for t in group):
                    raise ContractError(f"{key}: missing mustNot")
            elif expected != actual:
                raise ContractError(f"{key}: {field} mismatch")
        edges = action.get("stateTransitions")
        if not isinstance(edges, list):
            raise ContractError(f"{key}: missing stateTransitions")
        for edge in edges:
            _validate_transition(edge, key)
        if {_canonical(e) for e in edges} != {_canonical(e) for t in group for e in t["stateTransitions"]}:
            raise ContractError(f"{key}: stateTransitions mismatch")
        cases = set(_string_list(action.get("cases"), key + ".cases", non_empty=True))
        linked = set()
        for task in group:
            for ac in task["acceptanceCriteria"]:
                match = re.match(r"^\[([A-Za-z0-9_.-]+)\]\s+(.+)", ac.strip(), re.S)
                if not match or VAGUE_ACCEPTANCE.fullmatch(match.group(2).strip()):
                    raise ContractError(f"{task['id']}: missing case prefix or vague outcome")
                linked.add(match.group(1))
        if cases != linked or cases & used_cases:
            raise ContractError(f"{key}: missing, unexpected or reused cases {sorted(cases ^ linked)}")
        used_cases.update(cases)
        impact[key] = {"module": module_id, "page": action.get("pageId"), "rules": rule_ids,
                       "tasks": [t["id"] for t in group], "cases": sorted(cases)}
        covered.append(key)
    if "uiCases" in flow:
        unknown = set(_string_list(flow["uiCases"], "uiCases")) - used_cases
        if unknown:
            raise ContractError(f"unbound UI cases: {sorted(unknown)}")
    return {"coverageMode":"actions", "coveredActions":covered, "blockedActions":blocked,
            "evaluatedOn":day.isoformat(), "impact":impact}


def _validate_contract(
    contract: dict[str, Any], root: Path, *, check_hash: bool
) -> dict[str, Any]:
    _exact_keys(contract, TOP_LEVEL_KEYS, "contract")
    if contract["schemaVersion"] != SCHEMA_VERSION:
        raise ContractError("unsupported schemaVersion")

    sources = contract["sourceArtifacts"]
    if not isinstance(sources, list) or not sources:
        raise ContractError("sourceArtifacts must be a non-empty array")
    source_texts: dict[str, str] = {}
    source_hashes: dict[str, str] = {}
    for index, source in enumerate(sources):
        field = f"sourceArtifacts[{index}]"
        if not isinstance(source, dict):
            raise ContractError(f"{field} must be an object")
        _exact_keys(source, SOURCE_KEYS, field)
        if source["kind"] not in SOURCE_KINDS:
            raise ContractError(f"{field}.kind is invalid")
        relative = _safe_relative(source["path"], f"{field}.path")
        if relative in source_texts:
            raise ContractError(f"duplicate source artifact path: {relative}")
        path = _project_file(root, relative, f"{field}.path")
        if not path.is_file():
            raise ContractError(f"source artifact does not exist: {relative}")
        try:
            source_texts[relative] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ContractError(f"source artifact is not readable UTF-8: {relative}") from exc
        actual_hash = _file_hash(path)
        source_hashes[relative] = actual_hash
        declared_hash = source["sha256"]
        if not isinstance(declared_hash, str) or not SHA256_RE.fullmatch(declared_hash):
            raise ContractError(f"{field}.sha256 must be lowercase sha256")
        if check_hash and declared_hash != actual_hash:
            raise ContractError(
                f"source artifact hash drifted: {relative}; expected={actual_hash}, actual={declared_hash}"
            )

    tasks = contract["tasks"]
    if not isinstance(tasks, list) or not tasks:
        raise ContractError("tasks must be a non-empty array")
    normalized = [
        _validate_task(
            task,
            index,
            root,
            source_texts,
            source_hashes,
            check_hash=check_hash,
        )
        for index, task in enumerate(tasks)
    ]
    ids = [task["id"] for task in normalized]
    if len(ids) != len(set(ids)):
        raise ContractError("task ids must be unique")
    _detect_cycle(normalized)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "sourceArtifacts": len(sources),
        "tasks": len(tasks),
        **_action_coverage(sources, source_texts, source_hashes, normalized),
        "sourceRefs": len(
            {ref for task in normalized for ref in task["sourceRefs"]}
        ),
        "environmentModes": {
            mode: sum(task["environmentMode"] == mode for task in normalized)
            for mode in sorted(ENVIRONMENT_MODES)
        },
    }


def _stamp(contract: dict[str, Any], root: Path) -> dict[str, Any]:
    stamped = deepcopy(contract)
    _exact_keys(stamped, TOP_LEVEL_KEYS, "contract")
    source_hashes: dict[str, str] = {}
    for index, source in enumerate(stamped.get("sourceArtifacts", [])):
        if not isinstance(source, dict):
            raise ContractError(f"sourceArtifacts[{index}] must be an object")
        _exact_keys(source, SOURCE_KEYS, f"sourceArtifacts[{index}]")
        relative = _safe_relative(source["path"], f"sourceArtifacts[{index}].path")
        path = _project_file(root, relative, f"sourceArtifacts[{index}].path")
        if not path.is_file():
            raise ContractError(f"source artifact does not exist: {relative}")
        source["sha256"] = _file_hash(path)
        source_hashes[relative] = source["sha256"]
    for index, task in enumerate(stamped.get("tasks", [])):
        if not isinstance(task, dict):
            raise ContractError(f"tasks[{index}] must be an object")
        task["definitionHash"] = _task_definition_hash(task, source_hashes)
    _validate_contract(stamped, root, check_hash=True)
    return stamped


def _atomic_write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("stamp", "validate"):
        subparser = subparsers.add_parser(command)
        subparser.add_argument("--project-root", required=True)
        subparser.add_argument("--input", required=True)
        subparser.add_argument("--require-flow", action="store_true", help="Reject legacy structure-only checks")
        if command == "stamp":
            subparser.add_argument("--output", required=True)
    return parser


def main() -> int:
    args = _parser().parse_args()
    root = Path(args.project_root).expanduser().resolve()
    if not root.is_dir():
        raise ContractError("project-root must be an existing directory")
    contract = _load_json(Path(args.input).expanduser())
    if args.command == "stamp":
        stamped = _stamp(contract, root)
        summary = _validate_contract(stamped, root, check_hash=True)
    else:
        summary = _validate_contract(contract, root, check_hash=True)
    if args.require_flow and summary["coverageMode"] != "actions":
        raise ContractError("action coverage required: supply a PRD with ## ACT-... and flow.json")
    if args.command == "stamp":
        output = Path(args.output).expanduser()
        _atomic_write(output, stamped)
        summary["output"] = str(output)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ContractError as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
