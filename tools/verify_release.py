#!/usr/bin/env python3
"""Fail-closed verification for the local Autonomous Studio release receipt.

The gate runs after the reviewed product/migration commit (Commit A) and before
the control-metadata commit (Commit B).  It is intentionally read-only: Git,
the receipt, the Validator verdict, and every evidence artifact are re-read
from disk; no status or receipt is written by this module.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
from typing import Any, Mapping, Sequence

try:
    from tools.source_inventory import validate_release_source_evidence
except ModuleNotFoundError:  # Direct `python tools/verify_release.py` execution.
    from source_inventory import validate_release_source_evidence


class ReleaseVerificationError(ValueError):
    """The release receipt does not prove the candidate it claims to bind."""


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_REQUIRED_EVIDENCE_KINDS = ("checks", "eval", "forward", "sourceBaseline")
_REQUIRED_RELEASE_BLOCKERS = {
    "credential-rotation-incomplete",
    "upstream-history-scan-incomplete",
}
_ALLOWED_RELEASE_BLOCKERS = _REQUIRED_RELEASE_BLOCKERS | {
    "large-file-binary-review-incomplete",
    "external-security-owner-approval-missing",
}
_MAX_RECEIPT_WINDOW = timedelta(days=7)
_REQUIRED_CHECK_IDS = {
    "unit-tests",
    "official-skill-validation",
    "distribution-check",
    "git-diff-check",
    "secret-scan",
}
_REQUIRED_EVAL_CASE_IDS = {
    "action-engine",
    "runner-fail-closed",
    "runner-long-chain-policy",
    "wave-scheduler-planning-contract",
    "full-role-isolation-fixture",
    "two-commit-git-fixture",
    "release-receipt-git-gate",
    "database-migration-fail-closed",
    "hook-official-stdin",
    "provider-real-full-fixture",
    "bootstrap-permission-domains",
    "official-skill-quick-validate",
    "safe-scan",
}
_FORWARD_SURFACES = {"router", "runner"}
_RUNNER_CONTRACT_MODULE: Any = None


def _run_git(repo: Path, *args: str, input_text: str | None = None) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            input=input_text,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseVerificationError("Git verification failed") from exc
    return result.stdout


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ReleaseVerificationError(f"{label} must be an object")
    return value


def _exact_fields(value: Any, label: str, expected: set[str]) -> Mapping[str, Any]:
    result = _mapping(value, label)
    if set(result) != expected:
        raise ReleaseVerificationError(
            f"{label} must contain exactly {sorted(expected)}"
        )
    return result


def _nonempty_string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ReleaseVerificationError(f"{label} must be a non-empty string")
    return value


def _identifier(value: Any, label: str) -> str:
    result = _nonempty_string(value, label)
    if not _ID_RE.fullmatch(result):
        raise ReleaseVerificationError(f"{label} contains unsupported characters")
    return result


def _sha256(value: Any, label: str) -> str:
    result = _nonempty_string(value, label)
    if not _SHA256_RE.fullmatch(result):
        raise ReleaseVerificationError(f"{label} must be a lowercase SHA-256 digest")
    return result


def _git_sha(value: Any, label: str) -> str:
    result = _nonempty_string(value, label)
    if not _GIT_SHA_RE.fullmatch(result):
        raise ReleaseVerificationError(f"{label} must be a full Git object ID")
    return result


def _safe_path(value: Any, label: str) -> str:
    raw = _nonempty_string(value, label)
    if (
        raw.startswith("/")
        or "\\" in raw
        or any(character in raw for character in "*?[]{}")
        or any(
            ord(character) < 32
            or ord(character) == 127
            or 0xD800 <= ord(character) <= 0xDFFF
            for character in raw
        )
    ):
        raise ReleaseVerificationError(f"{label} must be a literal repository-relative path")
    parts = raw.split("/")
    if (
        not parts
        or parts[0] == ".git"
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise ReleaseVerificationError(f"{label} contains an unsafe path segment")
    normalized = PurePosixPath(*parts)
    if normalized.is_absolute():
        raise ReleaseVerificationError(f"{label} must be relative")
    return normalized.as_posix()


def _path_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ReleaseVerificationError(f"{label} must be a non-empty array")
    paths = [_safe_path(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if paths != sorted(paths) or len(paths) != len(set(paths)):
        raise ReleaseVerificationError(f"{label} must be sorted and unique")
    return paths


def _parse_time(value: Any, label: str) -> datetime:
    text = _nonempty_string(value, label)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReleaseVerificationError(f"{label} must be an RFC 3339 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReleaseVerificationError(f"{label} must include a timezone")
    return parsed


def _hash_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def hash_file(path: Path) -> str:
    """Hash one regular file without following a symlink."""

    try:
        file_stat = path.lstat()
    except OSError as exc:
        raise ReleaseVerificationError(f"required artifact is unavailable: {path.name}") from exc
    if not stat.S_ISREG(file_stat.st_mode):
        raise ReleaseVerificationError("release evidence must be a regular file")
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
    except OSError as exc:
        raise ReleaseVerificationError(f"required artifact cannot be read: {path.name}") from exc
    return digest.hexdigest()


def _repo_file(repo: Path, relative_path: str, label: str) -> Path:
    """Resolve one repository file while rejecting every symlink component."""

    try:
        repo = repo.resolve(strict=True)
    except OSError as exc:
        raise ReleaseVerificationError("repository is unavailable") from exc
    current = repo
    parts = PurePosixPath(relative_path).parts
    for index, part in enumerate(parts):
        current = current / part
        try:
            item_stat = current.lstat()
        except OSError as exc:
            raise ReleaseVerificationError(f"{label} is unavailable") from exc
        if stat.S_ISLNK(item_stat.st_mode):
            raise ReleaseVerificationError(f"{label} cannot traverse a symlink")
        if index < len(parts) - 1 and not stat.S_ISDIR(item_stat.st_mode):
            raise ReleaseVerificationError(f"{label} has a non-directory parent")
    try:
        current.resolve(strict=True).relative_to(repo)
    except (OSError, ValueError) as exc:
        raise ReleaseVerificationError(f"{label} escapes the repository") from exc
    if not current.is_file():
        raise ReleaseVerificationError(f"{label} must be a regular file")
    return current


def _canonical_hash(value: Any) -> str:
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ReleaseVerificationError("candidate binding must be finite JSON data") from exc
    return _hash_bytes(encoded)


def _commit_file_entry(repo: Path, commit_sha: str, relative_path: str) -> dict[str, str]:
    tree_line = _run_git(
        repo,
        "-c",
        "core.quotePath=false",
        "ls-tree",
        commit_sha,
        "--",
        relative_path,
    ).rstrip("\n")
    if not tree_line:
        raise ReleaseVerificationError(f"Commit A is missing product path: {relative_path}")
    match = re.fullmatch(r"(100644|100755) blob [0-9a-f]{40,64}\t(.+)", tree_line)
    if match is None or match.group(2) != relative_path:
        raise ReleaseVerificationError(
            f"Commit A product path is not one regular file: {relative_path}"
        )
    try:
        payload = subprocess.run(
            ["git", "-C", str(repo), "show", f"{commit_sha}:{relative_path}"],
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseVerificationError(
            f"cannot read product path from Commit A: {relative_path}"
        ) from exc
    return {"path": relative_path, "mode": match.group(1), "sha256": _hash_bytes(payload)}


def _worktree_file_entry(repo: Path, relative_path: str) -> dict[str, str]:
    path = _repo_file(repo, relative_path, "current product path")
    try:
        file_stat = path.lstat()
    except OSError as exc:
        raise ReleaseVerificationError(f"current product path is unavailable: {relative_path}") from exc
    if not stat.S_ISREG(file_stat.st_mode):
        raise ReleaseVerificationError(f"current product path is not a regular file: {relative_path}")
    mode = "100755" if file_stat.st_mode & stat.S_IXUSR else "100644"
    return {"path": relative_path, "mode": mode, "sha256": hash_file(path)}


def compute_product_hash_at_commit(
    repo: Path, commit_sha: str, product_paths: Sequence[str]
) -> str:
    entries = [_commit_file_entry(repo, commit_sha, path) for path in product_paths]
    return _canonical_hash(entries)


def compute_product_hash_at_worktree(repo: Path, product_paths: Sequence[str]) -> str:
    entries = [_worktree_file_entry(repo, path) for path in product_paths]
    return _canonical_hash(entries)


def compute_diff_hash(
    repo: Path, base_sha: str, commit_sha: str, product_paths: Sequence[str]
) -> str:
    try:
        payload = subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "diff",
                "--binary",
                "--full-index",
                "--no-ext-diff",
                "--no-renames",
                base_sha,
                commit_sha,
                "--",
                *product_paths,
            ],
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseVerificationError("cannot reproduce the Commit A candidate diff") from exc
    return _hash_bytes(payload)


def compute_candidate_bindings(
    repo: Path, base_sha: str, commit_sha: str, product_paths: Sequence[str]
) -> dict[str, Any]:
    """Return the only product/diff binding format accepted by this gate."""

    safe_paths = [_safe_path(path, "product path") for path in product_paths]
    if not safe_paths or safe_paths != sorted(safe_paths) or len(safe_paths) != len(set(safe_paths)):
        raise ReleaseVerificationError("product paths must be a non-empty sorted unique list")
    changed_paths = _changed_paths_between(repo, base_sha, commit_sha)
    if changed_paths != safe_paths:
        raise ReleaseVerificationError("Commit A paths do not exactly match productPaths")
    return {
        "productPaths": safe_paths,
        "candidateProductHash": compute_product_hash_at_commit(repo, commit_sha, safe_paths),
        "candidateDiffHash": compute_diff_hash(repo, base_sha, commit_sha, safe_paths),
    }


def _changed_paths_between(repo: Path, base_sha: str, commit_sha: str) -> list[str]:
    output = _run_git(
        repo,
        "-c",
        "core.quotePath=false",
        "diff",
        "--name-only",
        "--no-renames",
        base_sha,
        commit_sha,
        "--",
    )
    paths = sorted(line for line in output.splitlines() if line)
    for index, path in enumerate(paths):
        _safe_path(path, f"Commit A path[{index}]")
    return paths


def _current_changed_paths(repo: Path, commit_sha: str) -> list[str]:
    tracked = {
        line
        for line in _run_git(
            repo,
            "-c",
            "core.quotePath=false",
            "diff",
            "--name-only",
            "--no-renames",
            commit_sha,
            "--",
        ).splitlines()
        if line
    }
    untracked_output = _run_git(
        repo, "ls-files", "--others", "--exclude-standard", "-z"
    )
    untracked = {path for path in untracked_output.split("\x00") if path}
    paths = sorted(tracked | untracked)
    for index, path in enumerate(paths):
        _safe_path(path, f"current metadata path[{index}]")
    return paths


def _verify_commit_topology(
    repo: Path,
    base_sha: str,
    commit_sha: str,
    *,
    expected_head: str | None,
) -> None:
    resolved_commit = _run_git(repo, "rev-parse", f"{commit_sha}^{{commit}}").strip()
    resolved_base = _run_git(repo, "rev-parse", f"{base_sha}^{{commit}}").strip()
    if resolved_commit != commit_sha or resolved_base != base_sha:
        raise ReleaseVerificationError("baseSha and commitASha must be canonical full object IDs")
    parents = _run_git(repo, "rev-list", "--parents", "-n", "1", commit_sha).split()
    if parents != [commit_sha, base_sha]:
        raise ReleaseVerificationError("Commit A must have exactly the frozen base as its parent")
    if expected_head is not None and _run_git(repo, "rev-parse", "HEAD").strip() != expected_head:
        raise ReleaseVerificationError("release verification is running at an unexpected HEAD")


def _verify_commit_b_topology(repo: Path, commit_a_sha: str, commit_b_sha: str) -> None:
    resolved = _run_git(repo, "rev-parse", f"{commit_b_sha}^{{commit}}").strip()
    if resolved != commit_b_sha:
        raise ReleaseVerificationError("Commit B must be a canonical full object ID")
    parents = _run_git(repo, "rev-list", "--parents", "-n", "1", commit_b_sha).split()
    if parents != [commit_b_sha, commit_a_sha]:
        raise ReleaseVerificationError("Commit B must be the direct child of Commit A")


def _parsed_lore_trailers(repo: Path, commit_sha: str, label: str) -> dict[str, list[str]]:
    message = _run_git(repo, "log", "-1", "--format=%B", commit_sha)
    parsed = _run_git(repo, "interpret-trailers", "--parse", input_text=message)
    trailers: dict[str, list[str]] = {}
    for line in parsed.splitlines():
        if ":" not in line:
            raise ReleaseVerificationError(f"{label} contains an invalid Lore trailer")
        key, value = line.split(":", 1)
        trailers.setdefault(key.strip(), []).append(value.strip())
    return trailers


def _verify_lore_message(
    repo: Path,
    commit_sha: str,
    *,
    task_id: str,
    change_id: str,
    receipt_id: str,
    verdict_hash: str,
    commit_a_sha: str | None = None,
    label: str = "Commit A",
) -> None:
    trailers = _parsed_lore_trailers(repo, commit_sha, label)
    required = {
        "Task-ID": task_id,
        "Change-ID": change_id,
        "Receipt-ID": receipt_id,
        "Verdict-Hash": verdict_hash,
    }
    if commit_a_sha is not None:
        required["Commit-A"] = commit_a_sha
    for key, expected in required.items():
        if trailers.get(key) != [expected]:
            raise ReleaseVerificationError(
                f"{label} must contain exactly one matching {key} Lore trailer"
            )


def _load_json(path: Path, label: str) -> Mapping[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReleaseVerificationError(f"{label} must be readable JSON") from exc
    return _mapping(value, label)


def _verify_file_reference(repo: Path, reference: Mapping[str, Any], label: str) -> Path:
    relative_path = _safe_path(reference["path"], f"{label}.path")
    expected_hash = _sha256(reference["sha256"], f"{label}.sha256")
    path = _repo_file(repo, relative_path, label)
    if hash_file(path) != expected_hash:
        raise ReleaseVerificationError(f"{label} hash does not match its current file")
    return path


def _runner_contract() -> Any:
    """Load the adjacent committed Runner contract without installing a package."""

    global _RUNNER_CONTRACT_MODULE
    if _RUNNER_CONTRACT_MODULE is not None:
        return _RUNNER_CONTRACT_MODULE
    path = (
        Path(__file__).resolve().parents[1]
        / "packages"
        / "studio-runner"
        / "scripts"
        / "runner_contract.py"
    )
    spec = importlib.util.spec_from_file_location("studio_release_runner_contract", path)
    if spec is None or spec.loader is None:
        raise ReleaseVerificationError("Runner evidence contract is unavailable")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except (OSError, ImportError, ValueError) as exc:
        raise ReleaseVerificationError("Runner evidence contract could not be loaded") from exc
    _RUNNER_CONTRACT_MODULE = module
    return module


def _validate_checks_evidence(value: Mapping[str, Any]) -> None:
    evidence = _exact_fields(
        value,
        "checks machine evidence",
        {"schemaVersion", "evidenceType", "status", "checks"},
    )
    if evidence["schemaVersion"] != 1 or evidence["evidenceType"] != "checks-summary":
        raise ReleaseVerificationError("checks machine evidence type/version is invalid")
    if evidence["status"] != "PASS" or not isinstance(evidence["checks"], list):
        raise ReleaseVerificationError("checks machine evidence did not prove PASS")
    identifiers: set[str] = set()
    for index, raw in enumerate(evidence["checks"]):
        item = _exact_fields(
            raw,
            f"checks machine evidence.checks[{index}]",
            {"id", "command", "exitCode", "outputHash", "observedAt"},
        )
        identifier = _identifier(item["id"], f"checks[{index}].id")
        if identifier in identifiers:
            raise ReleaseVerificationError("checks machine evidence IDs must be unique")
        identifiers.add(identifier)
        _nonempty_string(item["command"], f"checks[{index}].command")
        if isinstance(item["exitCode"], bool) or item["exitCode"] != 0:
            raise ReleaseVerificationError("every required release check must exit zero")
        _sha256(item["outputHash"], f"checks[{index}].outputHash")
        _parse_time(item["observedAt"], f"checks[{index}].observedAt")
    if not _REQUIRED_CHECK_IDS <= identifiers:
        raise ReleaseVerificationError("checks machine evidence is missing required check IDs")


def _validate_eval_evidence(value: Mapping[str, Any]) -> None:
    evidence = _exact_fields(
        value,
        "eval machine evidence",
        {"schemaVersion", "passed", "caseCount", "passedCount", "results"},
    )
    results = evidence["results"]
    if (
        evidence["schemaVersion"] != 1
        or evidence["passed"] is not True
        or isinstance(evidence["caseCount"], bool)
        or not isinstance(evidence["caseCount"], int)
        or isinstance(evidence["passedCount"], bool)
        or not isinstance(evidence["passedCount"], int)
        or not isinstance(results, list)
        or not results
        or evidence["caseCount"] != len(results)
        or evidence["passedCount"] != len(results)
    ):
        raise ReleaseVerificationError("eval machine evidence counts/status are inconsistent")
    identifiers: set[str] = set()
    for index, raw in enumerate(results):
        result = _mapping(raw, f"eval results[{index}]")
        identifier = _identifier(result.get("id"), f"eval results[{index}].id")
        if identifier in identifiers or result.get("passed") is not True:
            raise ReleaseVerificationError("eval results must be unique PASS records")
        identifiers.add(identifier)
        fields = set(result)
        if fields == {"id", "passed", "actualRoute", "expectedRoute"}:
            if result["actualRoute"] != result["expectedRoute"]:
                raise ReleaseVerificationError("trigger eval route differs from expectation")
            _nonempty_string(result["actualRoute"], f"eval results[{index}].actualRoute")
        elif fields == {"id", "passed", "exitCode", "outputSha256"}:
            if isinstance(result["exitCode"], bool) or result["exitCode"] != 0:
                raise ReleaseVerificationError("command eval did not exit zero")
            _sha256(result["outputSha256"], f"eval results[{index}].outputSha256")
        else:
            raise ReleaseVerificationError("eval result uses an unsupported or incomplete shape")
    if not _REQUIRED_EVAL_CASE_IDS <= identifiers:
        raise ReleaseVerificationError("eval machine evidence is missing required cases")


def _validate_forward_evidence(value: Mapping[str, Any]) -> None:
    evidence = _exact_fields(
        value,
        "forward machine evidence",
        {"schemaVersion", "evidenceType", "status", "receipts"},
    )
    receipts = evidence["receipts"]
    if (
        evidence["schemaVersion"] != 1
        or evidence["evidenceType"] != "fresh-model-forward-tests"
        or evidence["status"] != "PASS"
        or not isinstance(receipts, list)
        or len(receipts) != 2
    ):
        raise ReleaseVerificationError("forward machine evidence type/status is invalid")
    surfaces: set[str] = set()
    contexts: set[str] = set()
    for index, raw in enumerate(receipts):
        receipt = _exact_fields(
            raw,
            f"forward receipts[{index}]",
            {
                "surface",
                "contextId",
                "taskPromptHash",
                "responseHash",
                "isolatedContext",
                "minimalContext",
                "result",
                "assertions",
            },
        )
        surface = _nonempty_string(
            receipt["surface"], f"forward receipts[{index}].surface"
        )
        context = _nonempty_string(receipt["contextId"], f"forward receipts[{index}].contextId")
        if surface not in _FORWARD_SURFACES or surface in surfaces or context in contexts:
            raise ReleaseVerificationError("forward receipts require distinct Router and Runner contexts")
        surfaces.add(surface)
        contexts.add(context)
        _sha256(receipt["taskPromptHash"], f"forward receipts[{index}].taskPromptHash")
        _sha256(receipt["responseHash"], f"forward receipts[{index}].responseHash")
        if (
            receipt["isolatedContext"] is not True
            or receipt["minimalContext"] is not True
            or receipt["result"] != "PASS"
            or not isinstance(receipt["assertions"], list)
            or not receipt["assertions"]
        ):
            raise ReleaseVerificationError("forward receipt did not prove a fresh minimal-context PASS")
        assertion_ids: set[str] = set()
        for assertion_index, raw_assertion in enumerate(receipt["assertions"]):
            assertion = _exact_fields(
                raw_assertion,
                f"forward receipts[{index}].assertions[{assertion_index}]",
                {"id", "passed", "evidenceHash"},
            )
            assertion_id = _identifier(assertion["id"], "forward assertion id")
            if assertion_id in assertion_ids or assertion["passed"] is not True:
                raise ReleaseVerificationError("forward assertions must be unique PASS records")
            assertion_ids.add(assertion_id)
            _sha256(assertion["evidenceHash"], "forward assertion evidenceHash")
    if surfaces != _FORWARD_SURFACES:
        raise ReleaseVerificationError("forward evidence must cover Router and Runner exactly")


def _verify_validator(
    repo: Path,
    value: Any,
    *,
    task_id: str,
    definition_hash: str,
    base_sha: str,
    product_hash: str,
    diff_hash: str,
    candidate_time: datetime,
    issued_time: datetime,
) -> tuple[dict[str, Any], str]:
    fields = {"path", "sha256", "reviewPackage", "verdict", "observedAt"}
    reference = _exact_fields(value, "receipt.validator", fields)
    if reference["verdict"] != "PASS":
        raise ReleaseVerificationError("receipt.validator.verdict must be PASS")
    observed = _parse_time(reference["observedAt"], "receipt.validator.observedAt")
    if not candidate_time <= observed <= issued_time:
        raise ReleaseVerificationError("Validator evidence is not fresh for this candidate")
    path = _verify_file_reference(repo, reference, "receipt.validator")
    review_reference = _exact_fields(
        reference["reviewPackage"],
        "receipt.validator.reviewPackage",
        {"path", "sha256"},
    )
    review_path = _verify_file_reference(
        repo, review_reference, "receipt.validator.reviewPackage"
    )
    if review_path == path:
        raise ReleaseVerificationError("Validator verdict and review package must be distinct files")
    package = _load_json(review_path, "Validator review package")
    verdict = _load_json(path, "Validator verdict")
    runner = _runner_contract()
    try:
        normalized_package = runner.validate_review_package(package)
        normalized_verdict = runner.validate_verdict(
            normalized_package, verdict, product_hash
        )
    except (TypeError, ValueError) as exc:
        raise ReleaseVerificationError(
            "Validator package/verdict did not satisfy the closed Runner contract"
        ) from exc
    expected = {
        "taskId": task_id,
        "definitionHash": definition_hash,
        "baseSha": base_sha,
        "productHash": product_hash,
        "diffHash": diff_hash,
    }
    if normalized_verdict.get("verdict") != "PASS":
        raise ReleaseVerificationError("Validator verdict must be PASS")
    for field, expected_value in expected.items():
        if normalized_package.get(field) != expected_value or normalized_verdict.get(field) != expected_value:
            raise ReleaseVerificationError(f"Validator evidence does not bind candidate {field}")
    return dict(reference), _sha256(reference["sha256"], "receipt.validator.sha256")


def _verify_evidence(
    repo: Path,
    value: Any,
    *,
    task_id: str,
    base_sha: str,
    commit_sha: str,
    product_hash: str,
    diff_hash: str,
    candidate_time: datetime,
    issued_time: datetime,
) -> tuple[dict[str, list[dict[str, Any]]], set[str]]:
    evidence = _exact_fields(value, "receipt.evidence", set(_REQUIRED_EVIDENCE_KINDS))
    normalized: dict[str, list[dict[str, Any]]] = {}
    paths: set[str] = set()
    reference_fields = {
        "path",
        "sha256",
        "result",
        "observedAt",
        "taskId",
        "baseSha",
        "commitASha",
        "candidateProductHash",
        "candidateDiffHash",
    }
    expected_bindings = {
        "taskId": task_id,
        "baseSha": base_sha,
        "commitASha": commit_sha,
        "candidateProductHash": product_hash,
        "candidateDiffHash": diff_hash,
    }
    for kind in _REQUIRED_EVIDENCE_KINDS:
        items = evidence[kind]
        if not isinstance(items, list) or not items:
            raise ReleaseVerificationError(f"receipt.evidence.{kind} must not be empty")
        normalized_items: list[dict[str, Any]] = []
        for index, item in enumerate(items):
            label = f"receipt.evidence.{kind}[{index}]"
            reference = _exact_fields(item, label, reference_fields)
            if reference["result"] != "PASS":
                raise ReleaseVerificationError(f"{label}.result must be PASS")
            observed = _parse_time(reference["observedAt"], f"{label}.observedAt")
            if not candidate_time <= observed <= issued_time:
                raise ReleaseVerificationError(f"{label} is not fresh for this candidate")
            for field, expected_value in expected_bindings.items():
                if reference[field] != expected_value:
                    raise ReleaseVerificationError(f"{label}.{field} does not bind the candidate")
            path = _verify_file_reference(repo, reference, label)
            machine_evidence = _load_json(path, f"{kind} machine evidence")
            if kind == "sourceBaseline":
                try:
                    validate_release_source_evidence(machine_evidence)
                except (TypeError, ValueError) as exc:
                    raise ReleaseVerificationError(
                        "sourceBaseline inner machine evidence did not prove PASS"
                    ) from exc
            elif kind == "checks":
                _validate_checks_evidence(machine_evidence)
            elif kind == "eval":
                _validate_eval_evidence(machine_evidence)
            elif kind == "forward":
                _validate_forward_evidence(machine_evidence)
            relative = path.relative_to(repo).as_posix()
            if relative in paths:
                raise ReleaseVerificationError("each release evidence path must be bound once")
            paths.add(relative)
            normalized_items.append(dict(reference))
        normalized[kind] = normalized_items
    return normalized, paths


def _verify_supplemental_metadata(repo: Path, value: Any) -> set[str]:
    if not isinstance(value, list):
        raise ReleaseVerificationError("receipt.supplementalMetadata must be an array")
    paths: set[str] = set()
    for index, item in enumerate(value):
        label = f"receipt.supplementalMetadata[{index}]"
        reference = _exact_fields(item, label, {"path", "sha256", "kind"})
        if reference["kind"] != "project-control-index":
            raise ReleaseVerificationError(
                f"{label}.kind must be project-control-index"
            )
        path = _verify_file_reference(repo, reference, label)
        relative = path.relative_to(repo).as_posix()
        if relative in paths:
            raise ReleaseVerificationError("supplemental metadata paths must be unique")
        paths.add(relative)
    return paths


def _verify_change(
    repo: Path, value: Any, *, change_id: str, receipt_id: str
) -> tuple[dict[str, Any], str]:
    reference = _exact_fields(
        value,
        "receipt.verifiedChange",
        {"path", "sha256", "state"},
    )
    if reference["state"] != "verified":
        raise ReleaseVerificationError("receipt.verifiedChange.state must be verified")
    path = _verify_file_reference(repo, reference, "receipt.verifiedChange")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ReleaseVerificationError("verified Change must be readable UTF-8") from exc
    state_lines = re.findall(r"(?m)^State:\s*(\S+)\s*$", text)
    receipt_lines = re.findall(r"(?m)^Preallocated Receipt-ID:\s*(\S+)\s*$", text)
    heading_match = re.search(rf"(?m)^#\s+{re.escape(change_id)}(?:\s|$)", text)
    if state_lines != ["verified"] or receipt_lines != [receipt_id] or heading_match is None:
        raise ReleaseVerificationError(
            "verified Change must bind its ID, verified state, and preallocated Receipt-ID"
        )
    relative = path.relative_to(repo).as_posix()
    return dict(reference), relative


def _verify_task_definition(
    repo: Path,
    value: Any,
    *,
    task_id: str,
    definition_hash: str,
    commit_sha: str,
) -> str:
    reference = _exact_fields(
        value,
        "receipt.taskDefinitionSource",
        {"path", "sha256"},
    )
    relative_path = _safe_path(reference["path"], "receipt.taskDefinitionSource.path")
    source_hash = _sha256(
        reference["sha256"], "receipt.taskDefinitionSource.sha256"
    )
    current_path = _repo_file(repo, relative_path, "Task definition source")
    if hash_file(current_path) != source_hash:
        raise ReleaseVerificationError("current Task definition source has drifted")
    try:
        committed_bytes = subprocess.run(
            ["git", "-C", str(repo), "show", f"{commit_sha}:{relative_path}"],
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ReleaseVerificationError("Task definition source is absent from Commit A") from exc
    if _hash_bytes(committed_bytes) != source_hash:
        raise ReleaseVerificationError("Task definition source is not bound to Commit A")
    try:
        source = _mapping(json.loads(committed_bytes.decode("utf-8")), "Task definition source")
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ReleaseVerificationError("Task definition source must be UTF-8 JSON") from exc
    tasks = source.get("tasks")
    if not isinstance(tasks, list):
        raise ReleaseVerificationError("Task definition source must contain a tasks array")
    matches = [task for task in tasks if isinstance(task, Mapping) and task.get("id") == task_id]
    if len(matches) != 1:
        raise ReleaseVerificationError("Task definition source must contain the Task ID exactly once")
    task = dict(matches[0])
    declared_hash = task.pop("definitionHash", None)
    recomputed_hash = _canonical_hash(task)
    if declared_hash != recomputed_hash or definition_hash != recomputed_hash:
        raise ReleaseVerificationError("taskDefinitionHash does not match the frozen Task")
    return relative_path


def _validate_receipt_shape(receipt: Any) -> Mapping[str, Any]:
    fields = {
        "schemaVersion",
        "receiptId",
        "taskId",
        "changeId",
        "taskDefinitionHash",
        "taskDefinitionSource",
        "receiptPath",
        "baseSha",
        "commitASha",
        "productPaths",
        "metadataPaths",
        "candidateProductHash",
        "candidateDiffHash",
        "candidatePreparedAt",
        "issuedAt",
        "validator",
        "verifiedChange",
        "evidence",
        "supplementalMetadata",
        "postCommitBPolicy",
        "releaseBlocked",
        "releaseBlockers",
        "installationAllowed",
        "publicationAllowed",
    }
    return _exact_fields(receipt, "receipt", fields)


def _verify_post_commit_b_policy(value: Any) -> None:
    policy = _exact_fields(
        value,
        "receipt.postCommitBPolicy",
        {
            "directChildOfCommitA",
            "exactMetadataPaths",
            "preserveCandidateProductHash",
            "cleanWorktreeRequired",
            "messageTrailers",
        },
    )
    if any(
        policy[field] is not True
        for field in (
            "directChildOfCommitA",
            "exactMetadataPaths",
            "preserveCandidateProductHash",
            "cleanWorktreeRequired",
        )
    ):
        raise ReleaseVerificationError("every post-Commit-B mechanical gate must be true")
    if policy["messageTrailers"] != [
        "Commit-A",
        "Task-ID",
        "Change-ID",
        "Receipt-ID",
        "Verdict-Hash",
    ]:
        raise ReleaseVerificationError("post-Commit-B Lore trailer policy is invalid")


def verify_release(
    repo: Path,
    receipt_path: Path,
    *,
    post_commit_b: bool = False,
) -> dict[str, Any]:
    """Verify the pre-B or post-B gate without writing repository state."""

    repo = repo.resolve()
    if not (repo / ".git").exists():
        raise ReleaseVerificationError("repository must be a local Git worktree")
    candidate_receipt = receipt_path if receipt_path.is_absolute() else repo / receipt_path
    try:
        relative_receipt = candidate_receipt.resolve().relative_to(repo).as_posix()
    except (OSError, ValueError) as exc:
        raise ReleaseVerificationError("receipt must be inside the repository") from exc
    relative_receipt = _safe_path(relative_receipt, "receipt path")
    receipt_file = _repo_file(repo, relative_receipt, "release receipt")
    receipt = _validate_receipt_shape(_load_json(receipt_file, "release receipt"))
    _verify_post_commit_b_policy(receipt["postCommitBPolicy"])

    if receipt["schemaVersion"] != 1 or isinstance(receipt["schemaVersion"], bool):
        raise ReleaseVerificationError("receipt.schemaVersion must be 1")
    receipt_id = _identifier(receipt["receiptId"], "receipt.receiptId")
    task_id = _identifier(receipt["taskId"], "receipt.taskId")
    change_id = _identifier(receipt["changeId"], "receipt.changeId")
    definition_hash = _sha256(
        receipt["taskDefinitionHash"], "receipt.taskDefinitionHash"
    )
    if _safe_path(receipt["receiptPath"], "receipt.receiptPath") != relative_receipt:
        raise ReleaseVerificationError("receipt.receiptPath does not identify this receipt")

    base_sha = _git_sha(receipt["baseSha"], "receipt.baseSha")
    commit_sha = _git_sha(receipt["commitASha"], "receipt.commitASha")
    product_paths = _path_list(receipt["productPaths"], "receipt.productPaths")
    metadata_paths = _path_list(receipt["metadataPaths"], "receipt.metadataPaths")
    product_hash = _sha256(
        receipt["candidateProductHash"], "receipt.candidateProductHash"
    )
    diff_hash = _sha256(receipt["candidateDiffHash"], "receipt.candidateDiffHash")
    current_head = _run_git(repo, "rev-parse", "HEAD").strip()
    commit_b_sha = current_head if post_commit_b else None

    candidate_time = _parse_time(receipt["candidatePreparedAt"], "receipt.candidatePreparedAt")
    issued_time = _parse_time(receipt["issuedAt"], "receipt.issuedAt")
    if issued_time < candidate_time or issued_time - candidate_time > _MAX_RECEIPT_WINDOW:
        raise ReleaseVerificationError("release evidence window must be ordered and at most 7 days")

    if receipt["releaseBlocked"] is not True:
        raise ReleaseVerificationError("releaseBlocked must remain true")
    if receipt["installationAllowed"] is not False or receipt["publicationAllowed"] is not False:
        raise ReleaseVerificationError("installation and publication must remain blocked")
    blockers = receipt["releaseBlockers"]
    if not isinstance(blockers, list) or blockers != sorted(set(blockers)):
        raise ReleaseVerificationError("releaseBlockers must be a sorted unique array")
    if not _REQUIRED_RELEASE_BLOCKERS <= set(blockers) or not set(blockers) <= _ALLOWED_RELEASE_BLOCKERS:
        raise ReleaseVerificationError(
            "releaseBlockers must include credential rotation and upstream history scan"
        )

    _verify_commit_topology(
        repo,
        base_sha,
        commit_sha,
        expected_head=None if post_commit_b else commit_sha,
    )
    if post_commit_b:
        if commit_b_sha is None or commit_b_sha == commit_sha:
            raise ReleaseVerificationError("post-B verification requires a distinct Commit B")
        _verify_commit_b_topology(repo, commit_sha, commit_b_sha)
    task_source_path = _verify_task_definition(
        repo,
        receipt["taskDefinitionSource"],
        task_id=task_id,
        definition_hash=definition_hash,
        commit_sha=commit_sha,
    )
    bindings = compute_candidate_bindings(repo, base_sha, commit_sha, product_paths)
    if bindings["candidateProductHash"] != product_hash:
        raise ReleaseVerificationError("candidateProductHash cannot be reproduced from Commit A")
    if bindings["candidateDiffHash"] != diff_hash:
        raise ReleaseVerificationError("candidateDiffHash cannot be reproduced from Commit A")
    if compute_product_hash_at_worktree(repo, product_paths) != product_hash:
        raise ReleaseVerificationError("current product files have drifted after Commit A")
    if post_commit_b and compute_product_hash_at_commit(
        repo, commit_b_sha, product_paths
    ) != product_hash:
        raise ReleaseVerificationError("Commit B changed the candidate product hash")

    normalized_validator, verdict_hash = _verify_validator(
        repo,
        receipt["validator"],
        task_id=task_id,
        definition_hash=definition_hash,
        base_sha=base_sha,
        product_hash=product_hash,
        diff_hash=diff_hash,
        candidate_time=candidate_time,
        issued_time=issued_time,
    )
    _verify_lore_message(
        repo,
        commit_sha,
        task_id=task_id,
        change_id=change_id,
        receipt_id=receipt_id,
        verdict_hash=verdict_hash,
    )
    if post_commit_b:
        _verify_lore_message(
            repo,
            commit_b_sha,
            task_id=task_id,
            change_id=change_id,
            receipt_id=receipt_id,
            verdict_hash=verdict_hash,
            commit_a_sha=commit_sha,
            label="Commit B",
        )

    normalized_change, change_path = _verify_change(
        repo,
        receipt["verifiedChange"],
        change_id=change_id,
        receipt_id=receipt_id,
    )
    normalized_evidence, evidence_paths = _verify_evidence(
        repo,
        receipt["evidence"],
        task_id=task_id,
        base_sha=base_sha,
        commit_sha=commit_sha,
        product_hash=product_hash,
        diff_hash=diff_hash,
        candidate_time=candidate_time,
        issued_time=issued_time,
    )
    supplemental_paths = _verify_supplemental_metadata(
        repo, receipt["supplementalMetadata"]
    )

    referenced_metadata = {
        relative_receipt,
        change_path,
        _safe_path(normalized_validator["path"], "receipt.validator.path"),
        _safe_path(
            normalized_validator["reviewPackage"]["path"],
            "receipt.validator.reviewPackage.path",
        ),
        *evidence_paths,
        *supplemental_paths,
    }
    if len(referenced_metadata) != 4 + len(evidence_paths) + len(supplemental_paths):
        raise ReleaseVerificationError(
            "receipt, Change, Validator, and evidence paths must be pairwise distinct"
        )
    if set(product_paths) & referenced_metadata:
        raise ReleaseVerificationError("productPaths and metadataPaths must be disjoint")
    if task_source_path in referenced_metadata:
        raise ReleaseVerificationError("Task definition source cannot be post-A metadata")
    if metadata_paths != sorted(referenced_metadata):
        raise ReleaseVerificationError(
            "metadataPaths must be the exact receipt/change/Validator/evidence path set"
        )
    if post_commit_b:
        if _changed_paths_between(repo, commit_sha, commit_b_sha) != metadata_paths:
            raise ReleaseVerificationError(
                "Commit B paths do not exactly match metadataPaths"
            )
        if _current_changed_paths(repo, commit_b_sha):
            raise ReleaseVerificationError("post-B verification requires a clean worktree")
    else:
        current_paths = _current_changed_paths(repo, commit_sha)
        if current_paths != metadata_paths:
            raise ReleaseVerificationError(
                "the post-Commit-A worktree contains missing or out-of-scope metadata"
            )

    return {
        "status": "PASS",
        "gate": "post-commit-b" if post_commit_b else "pre-commit-b",
        "taskId": task_id,
        "changeId": change_id,
        "receiptId": receipt_id,
        "baseSha": base_sha,
        "commitASha": commit_sha,
        "commitBSha": commit_b_sha,
        "candidateProductHash": product_hash,
        "candidateDiffHash": diff_hash,
        "verdictHash": verdict_hash,
        "productPathCount": len(product_paths),
        "metadataPathCount": len(metadata_paths),
        "evidenceCounts": {
            kind: len(normalized_evidence[kind]) for kind in _REQUIRED_EVIDENCE_KINDS
        },
        "verifiedChangeHash": normalized_change["sha256"],
        "releaseBlocked": True,
        "releaseBlockers": blockers,
        "installationAllowed": False,
        "publicationAllowed": False,
    }


def verify_post_commit_b(repo: Path, receipt_path: Path) -> dict[str, Any]:
    """Verify immutable Commit B facts after metadata has been committed."""

    return verify_release(repo, receipt_path, post_commit_b=True)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify an Autonomous Studio release receipt without changing state."
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--post-commit-b", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = verify_release(
            args.repo,
            args.receipt,
            post_commit_b=args.post_commit_b,
        )
    except ReleaseVerificationError as exc:
        print(json.dumps({"status": "FAIL", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
