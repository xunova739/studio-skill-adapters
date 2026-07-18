#!/usr/bin/env python3
"""Read-only repository discovery for Task context and Git occupancy evidence."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
from typing import Any, Iterable, Mapping, Sequence


class TaskContextProviderError(RuntimeError):
    pass


_SOURCE_SUFFIXES = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".sql"})
_EXCLUDED_PARTS = frozenset({".git", "node_modules", "dist", "build", ".test-build", "coverage", "runtime", "runs"})
_JS_IMPORT = re.compile(
    r"(?:from\s+|import\s*\(|require\s*\()\s*['\"](?P<path>[^'\"]+)['\"]"
)
_PHASES = frozenset({"builder-start", "validator-start", "finalize"})


def _load_context_contract() -> Any:
    path = (
        Path(__file__).resolve().parents[3]
        / "packages"
        / "studio-runner"
        / "scripts"
        / "task_context_contract.py"
    )
    spec = importlib.util.spec_from_file_location("studio_task_context_contract", path)
    if spec is None or spec.loader is None:
        raise TaskContextProviderError("Task context contract is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _safe_root(root: Path) -> Path:
    resolved = root.resolve()
    if not resolved.is_dir():
        raise TaskContextProviderError("repository root must be an existing directory")
    return resolved


def _safe_file(root: Path, relative: str) -> Path:
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or "\\" in relative:
        raise TaskContextProviderError("repository path is unsafe")
    candidate = (root / Path(*path.parts)).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise TaskContextProviderError("repository path escapes through a symlink") from exc
    if not candidate.is_file():
        raise TaskContextProviderError(f"repository file is missing: {relative}")
    return candidate


def _iter_source_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if any(part in _EXCLUDED_PARTS for part in path.relative_to(root).parts):
            continue
        if path.is_file() and not path.is_symlink() and path.suffix in _SOURCE_SUFFIXES:
            yield path


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _file_evidence(root: Path, path: Path, reason: str) -> dict[str, Any]:
    payload = path.read_bytes()
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TaskContextProviderError(f"context file is not utf-8: {_relative(root, path)}") from exc
    line_count = len(text.splitlines())
    return {
        "path": _relative(root, path),
        "contentHash": hashlib.sha256(payload).hexdigest(),
        "lineCount": line_count,
        "estimatedTokens": max(1, (len(text) + 3) // 4),
        "reason": reason,
    }


def _git_head(root: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=False,
        capture_output=True,
        text=True,
    )
    head = completed.stdout.strip().lower()
    if completed.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
        raise TaskContextProviderError("repository Git HEAD is unavailable")
    return head


def _canonical_hash(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()


def _resolve_relative_import(root: Path, source: Path, specifier: str) -> Path | None:
    if not specifier.startswith("."):
        return None
    base = (source.parent / specifier).resolve()
    try:
        base.relative_to(root)
    except ValueError:
        return None
    candidates = [base]
    for suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py"):
        candidates.append(Path(str(base) + suffix))
    for name in ("index.ts", "index.tsx", "index.js", "index.jsx", "__init__.py"):
        candidates.append(base / name)
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def discover_task_context(
    repository_root: Path,
    *,
    scope_files: Sequence[str],
    semantic_symbols: Sequence[str] = (),
) -> dict[str, Any]:
    """Discover seeds, direct dependencies/consumers, tests, and symbol neighbors."""

    root = _safe_root(repository_root)
    seeds = [_safe_file(root, value) for value in scope_files]
    source_files = list(_iter_source_files(root))
    dependencies: dict[Path, str] = {}
    imported_by: dict[Path, set[Path]] = {}
    imports_by: dict[Path, set[Path]] = {}
    for source in source_files:
        try:
            text = source.read_text(encoding="utf-8")
        except UnicodeError as exc:
            raise TaskContextProviderError(f"source is not utf-8: {_relative(root, source)}") from exc
        resolved_imports = {
            target
            for match in _JS_IMPORT.finditer(text)
            if (target := _resolve_relative_import(root, source, match.group("path"))) is not None
        }
        imports_by[source] = resolved_imports
        for target in resolved_imports:
            imported_by.setdefault(target, set()).add(source)

    for seed in seeds:
        for target in imports_by.get(seed, set()):
            dependencies[target] = "direct-dependency"
        for consumer in imported_by.get(seed, set()):
            dependencies[consumer] = "direct-consumer"

    test_neighbors: dict[Path, str] = {}
    seed_stems = {seed.stem.lower() for seed in seeds}
    for source in source_files:
        relative = _relative(root, source).lower()
        if "test" not in relative and "spec" not in relative:
            continue
        if any(stem in source.stem.lower() for stem in seed_stems) or any(
            seed in imports_by.get(source, set()) for seed in seeds
        ):
            test_neighbors[source] = "focused-test"

    symbols = [symbol for symbol in semantic_symbols if isinstance(symbol, str) and len(symbol) >= 3]
    symbol_neighbors: dict[Path, str] = {}
    for source in source_files:
        if source in seeds or source in dependencies or source in test_neighbors:
            continue
        text = source.read_text(encoding="utf-8")
        if any(symbol in text for symbol in symbols):
            symbol_neighbors[source] = "semantic-symbol"

    full = {seed: "write-scope" for seed in seeds}
    full.update(dependencies)
    full.update(test_neighbors)
    inspect = symbol_neighbors
    return {
        "schemaVersion": 1,
        "repositoryRootHash": hashlib.sha256(str(root).encode("utf-8")).hexdigest(),
        "mustReadFull": [
            _file_evidence(root, path, reason) for path, reason in sorted(full.items(), key=lambda item: str(item[0]))
        ],
        "mustInspect": [
            _file_evidence(root, path, reason) for path, reason in sorted(inspect.items(), key=lambda item: str(item[0]))
        ],
    }


def prepare_role_context(
    repository_root: Path,
    *,
    task: Mapping[str, Any],
    context_id: str,
    model_profile: Mapping[str, Any],
    semantic_symbols: Sequence[str] = (),
) -> dict[str, Any]:
    """Build the exact ephemeral source payload and machine delivery receipt."""

    root = _safe_root(repository_root)
    scope_files = task.get("scopeFiles")
    if not isinstance(scope_files, Sequence) or isinstance(scope_files, (str, bytes)):
        raise TaskContextProviderError("Task scopeFiles must be an array")
    discovery = discover_task_context(
        root,
        scope_files=list(scope_files),
        semantic_symbols=semantic_symbols,
    )
    contract = _load_context_contract()
    head = _git_head(root)
    context_snapshot_hash = _canonical_hash(
        {
            "head": head,
            "mustReadFull": discovery["mustReadFull"],
            "mustInspect": discovery["mustInspect"],
        }
    )
    plan = contract.build_context_plan(
        task,
        expected_git_head=head,
        repository_snapshot_hash=context_snapshot_hash,
        must_read_full=[
            {**{key: value for key, value in entry.items() if key != "reason"}, "mode": "full"}
            for entry in discovery["mustReadFull"]
        ],
        must_inspect=[
            {**{key: value for key, value in entry.items() if key != "reason"}, "mode": "inspect"}
            for entry in discovery["mustInspect"]
        ],
        discovery_roots=sorted(
            {PurePosixPath(str(path)).parts[0] for path in scope_files if str(path)}
        ),
        model_profile=model_profile,
    )
    source_payload = []
    delivered_files = []
    for required in plan["mustReadFull"]:
        text = _safe_file(root, required["path"]).read_text(encoding="utf-8")
        source_payload.append(
            {
                "path": required["path"],
                "contentHash": required["contentHash"],
                "content": text,
            }
        )
        delivered_files.append(
            {
                "path": required["path"],
                "contentHash": required["contentHash"],
                "requiredMode": "full",
                "deliveredMode": "full",
                "lineCount": required["lineCount"],
                "deliveredLineCount": required["lineCount"],
            }
        )
    receipt = contract.build_delivery_receipt(
        plan,
        context_id=context_id,
        delivered_files=delivered_files,
    )
    invocation_payload_hash = _canonical_hash(
        {
            "taskId": plan["taskId"],
            "contextId": context_id,
            "contextPlanHash": plan["contextPlanHash"],
            "sourcePayload": source_payload,
        }
    )
    return {
        "schemaVersion": 1,
        "taskId": plan["taskId"],
        "contextId": context_id,
        "contextPlan": plan,
        "deliveryReceipt": receipt,
        "invocationPayloadHash": invocation_payload_hash,
        "sourcePayload": source_payload,
        "persistenceRule": "persist-hashes-and-receipt-only",
    }


def _semantic_evidence_from_repository(
    root: Path,
    evidence_refs: Sequence[Mapping[str, Any]],
    *,
    allowed_sides: frozenset[str],
) -> list[dict[str, str]]:
    if not isinstance(evidence_refs, Sequence) or isinstance(
        evidence_refs, (str, bytes)
    ):
        raise TaskContextProviderError("semantic evidence refs must be an array")
    evidence: list[dict[str, str]] = []
    for raw in evidence_refs:
        if not isinstance(raw, Mapping) or set(raw) != {"side", "path", "symbol"}:
            raise TaskContextProviderError("semantic evidence ref fields are invalid")
        side = raw.get("side")
        path = raw.get("path")
        symbol = raw.get("symbol")
        if side not in allowed_sides:
            raise TaskContextProviderError("semantic evidence side is invalid")
        if not isinstance(path, str):
            raise TaskContextProviderError("semantic evidence path is invalid")
        if (
            not isinstance(symbol, str)
            or not symbol
            or len(symbol) > 256
            or "\x00" in symbol
            or "\n" in symbol
            or "\r" in symbol
        ):
            raise TaskContextProviderError("semantic evidence symbol is invalid")
        source = _safe_file(root, path)
        evidence.append(
            {
                "side": side,
                "path": _relative(root, source),
                "contentHash": hashlib.sha256(source.read_bytes()).hexdigest(),
                "symbol": symbol,
            }
        )
    return evidence


def evaluate_semantic_compatibility(
    repository_root: Path,
    *,
    source_task_id: str,
    target_task_id: str,
    semantic_key: str,
    expected_values: Sequence[str],
    actual_values: Sequence[str],
    evidence_refs: Sequence[Mapping[str, Any]],
    target_status: str,
) -> dict[str, Any]:
    """Read repository bytes, build one event, and choose its mandatory route."""

    root = _safe_root(repository_root)
    contract = _load_context_contract()
    evidence = _semantic_evidence_from_repository(
        root,
        evidence_refs,
        allowed_sides=frozenset({"expected", "actual"}),
    )
    event = contract.build_semantic_compatibility_event(
        source_task_id=source_task_id,
        target_task_id=target_task_id,
        semantic_key=semantic_key,
        expected_values=expected_values,
        actual_values=actual_values,
        evidence=evidence,
    )
    route = contract.route_semantic_compatibility_event(
        event, target_status=target_status
    )
    return {
        "schemaVersion": 1,
        "event": event,
        "route": route,
        "persistenceOwner": "provider-state-and-event-chain",
    }


def resolve_semantic_compatibility(
    repository_root: Path,
    *,
    event: Mapping[str, Any],
    repaired_values: Sequence[str],
    evidence_refs: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Hash fresh repaired target bytes and close only the referenced mismatch."""

    root = _safe_root(repository_root)
    contract = _load_context_contract()
    evidence = _semantic_evidence_from_repository(
        root,
        evidence_refs,
        allowed_sides=frozenset({"actual"}),
    )
    resolution = contract.build_semantic_compatibility_resolution(
        event,
        repaired_values=repaired_values,
        evidence=evidence,
    )
    closure = contract.assert_semantic_compatibility_closed(
        [event], [resolution], target_task_id=event.get("targetTaskId")
    )
    return {
        "schemaVersion": 1,
        "resolution": resolution,
        "closure": closure,
        "requiresFreshValidator": True,
    }


def verify_role_context(
    repository_root: Path,
    *,
    context_plan: Mapping[str, Any],
    delivery_receipt: Mapping[str, Any],
    phase: str,
) -> dict[str, Any]:
    """Recalculate repository bytes before Validator launch or finalization."""

    if phase not in _PHASES:
        raise TaskContextProviderError("hash gate phase is invalid")
    root = _safe_root(repository_root)
    contract = _load_context_contract()
    plan = contract.validate_context_plan(context_plan)
    receipt = contract.validate_delivery_receipt(plan, delivery_receipt)
    if _git_head(root) != plan["expectedGitHead"]:
        raise TaskContextProviderError("context_stale: Git HEAD drifted")
    for required in plan["mustReadFull"]:
        evidence = _file_evidence(root, _safe_file(root, required["path"]), "verify")
        if (
            evidence["contentHash"] != required["contentHash"]
            or evidence["lineCount"] != required["lineCount"]
        ):
            raise TaskContextProviderError(
                f"context_stale: required file drifted: {required['path']}"
            )
    gate = {
        "schemaVersion": 1,
        "phase": phase,
        "taskId": plan["taskId"],
        "contextId": receipt["contextId"],
        "expectedGitHead": plan["expectedGitHead"],
        "contextPlanHash": plan["contextPlanHash"],
        "deliveryReceiptHash": receipt["deliveryReceiptHash"],
        "status": "verified",
    }
    gate["hashGateReceiptHash"] = _canonical_hash(gate)
    return gate


def discover_git_worktree_occupancy(
    repository_root: Path, task_ids: Sequence[str]
) -> list[dict[str, Any]]:
    """Read Git's shared worktree registry; naming matches are evidence, not claims."""

    root = _safe_root(repository_root)
    completed = subprocess.run(
        ["git", "-C", str(root), "worktree", "list", "--porcelain"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise TaskContextProviderError("git worktree registry is unavailable")
    records: list[dict[str, str | None]] = []
    current: dict[str, str | None] = {}
    for line in completed.stdout.splitlines() + [""]:
        if not line:
            if current:
                records.append(current)
                current = {}
            continue
        key, _, value = line.partition(" ")
        if key in {"worktree", "HEAD", "branch"}:
            current[key] = value or None

    evidence: list[dict[str, Any]] = []
    for record in records:
        worktree = record.get("worktree")
        head = record.get("HEAD")
        if not worktree or not head:
            continue
        name = Path(worktree).name.lower()
        collapsed_name = re.sub(r"[^a-z0-9]", "", name)
        matches = []
        for task_id in task_ids:
            lowered = task_id.lower()
            collapsed = re.sub(r"[^a-z0-9]", "", lowered)
            bounded = re.search(rf"(?:^|[-_.]){re.escape(lowered)}(?:$|[-_.])", name)
            if bounded or (len(collapsed) >= 5 and collapsed in collapsed_name):
                matches.append(task_id)
        if len(matches) == 1:
            evidence.append(
                {
                    "taskId": matches[0],
                    "path": str(Path(worktree).resolve().relative_to(root.parent.resolve()))
                    if Path(worktree).resolve().is_relative_to(root.parent.resolve())
                    else Path(worktree).name,
                    "head": head,
                    "branch": record.get("branch"),
                }
            )
    return sorted(evidence, key=lambda item: (item["taskId"], item["path"]))


__all__ = [
    "TaskContextProviderError",
    "discover_git_worktree_occupancy",
    "discover_task_context",
    "prepare_role_context",
    "verify_role_context",
]
