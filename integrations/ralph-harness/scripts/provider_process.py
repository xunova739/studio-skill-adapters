#!/usr/bin/env python3
"""Hash-bound, shell-free process adapter for Provider fixtures.

Production Agent adapters remain unconfigured.  This module proves the process
boundary with an explicitly hashed executable, a contained working directory,
an empty environment, a finite timeout, and hash-only output receipts.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import time
from typing import Any, Mapping


class ProcessAdapterError(RuntimeError):
    """A process launch would exceed the explicit Provider capability."""


_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_FORBIDDEN_ARGUMENTS = {
    "--permission-mode",
    "bypassPermissions",
    "--permission-mode=bypassPermissions",
    "--dangerously-skip-permissions",
    "--overwrite",
    "--overwrite-ralph",
    "--force-template-refresh",
    "--auto-commit",
    "--push",
    "--deploy",
}
_SPEC_FIELDS = {
    "schemaVersion",
    "adapterId",
    "executable",
    "executableHash",
    "arguments",
    "cwd",
    "timeoutSeconds",
    "environmentMode",
}
_APPROVAL_FIELDS = {
    "schemaVersion", "adapterId", "executable", "executableHash",
    "entryPoint", "entryPointHash", "argumentMode"
}
_FORBIDDEN_EXECUTABLE_NAMES = {"sh", "bash", "zsh", "dash", "fish", "env", "cat"}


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
        raise ProcessAdapterError("process value must be finite JSON data") from exc
    return hashlib.sha256(encoded).hexdigest()


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise ProcessAdapterError("executable cannot be hashed") from exc
    return digest.hexdigest()


def compute_executable_hash(path: Path) -> str:
    resolved = Path(path).expanduser().resolve(strict=True)
    if not resolved.is_file():
        raise ProcessAdapterError("executable must be a regular file")
    return _file_hash(resolved)


def _contained_cwd(project_root: Path, value: Any) -> Path:
    root = Path(project_root).resolve(strict=True)
    if not root.is_dir() or Path(project_root).is_symlink():
        raise ProcessAdapterError("project root must be a real directory")
    if not isinstance(value, str) or not value or value.startswith(("/", "\\")):
        raise ProcessAdapterError("process cwd must be project-relative")
    parts = PurePosixPath(value).parts
    if any(part in {"", ".", ".."} for part in parts):
        if value != ".":
            raise ProcessAdapterError("process cwd contains an unsafe segment")
        candidate = root
    else:
        candidate = root.joinpath(*parts)
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ProcessAdapterError("process cwd escapes project root") from exc
    if not resolved.is_dir() or candidate.is_symlink():
        raise ProcessAdapterError("process cwd must be a real directory")
    return resolved


def _validate_launch_spec_with_approval(
    spec: Mapping[str, Any], project_root: Path, approval: Mapping[str, Any]
) -> dict[str, Any]:
    if not isinstance(spec, Mapping) or set(spec) != _SPEC_FIELDS:
        raise ProcessAdapterError("launch spec must use the exact Provider contract")
    if spec["schemaVersion"] != 1 or isinstance(spec["schemaVersion"], bool):
        raise ProcessAdapterError("launch spec schemaVersion must be 1")
    adapter_id = spec["adapterId"]
    if not isinstance(adapter_id, str) or not _IDENTIFIER_RE.fullmatch(adapter_id):
        raise ProcessAdapterError("adapterId must be a bounded identifier")
    executable_value = spec["executable"]
    if not isinstance(executable_value, str) or not executable_value:
        raise ProcessAdapterError("executable must be an explicit path")
    executable = Path(executable_value).expanduser().resolve(strict=True)
    if not executable.is_file():
        raise ProcessAdapterError("executable must be a regular file")
    expected_hash = spec["executableHash"]
    if not isinstance(expected_hash, str) or not _SHA256_RE.fullmatch(expected_hash):
        raise ProcessAdapterError("executableHash must be a lowercase SHA-256 digest")
    if _file_hash(executable) != expected_hash:
        raise ProcessAdapterError("executable hash has drifted")
    if executable.name in _FORBIDDEN_EXECUTABLE_NAMES:
        raise ProcessAdapterError("shell and general-purpose file executables are forbidden")
    if not isinstance(approval, Mapping) or set(approval) != _APPROVAL_FIELDS:
        raise ProcessAdapterError("process adapter requires an exact Provider approval")
    if approval["schemaVersion"] != 1 or approval["argumentMode"] != "single-project-entry":
        raise ProcessAdapterError("process adapter approval mode is unsupported")
    for field, actual in (
        ("adapterId", adapter_id), ("executable", str(executable)),
        ("executableHash", expected_hash),
    ):
        if approval[field] != actual:
            raise ProcessAdapterError(f"process adapter approval {field} has drifted")
    arguments = spec["arguments"]
    if not isinstance(arguments, list) or len(arguments) > 128:
        raise ProcessAdapterError("arguments must be a bounded string array")
    normalized_arguments: list[str] = []
    for argument in arguments:
        if not isinstance(argument, str) or not argument or "\x00" in argument:
            raise ProcessAdapterError("arguments must contain non-empty strings")
        if any(
            argument == forbidden or argument.startswith(forbidden + "=")
            for forbidden in _FORBIDDEN_ARGUMENTS
        ):
            raise ProcessAdapterError("launch spec contains a forbidden argument")
        normalized_arguments.append(argument)
    if len(normalized_arguments) != 1 or normalized_arguments[0] != approval["entryPoint"]:
        raise ProcessAdapterError("arguments must name the single approved project entry point")
    entry_point = _contained_cwd(Path(project_root), ".") / approval["entryPoint"]
    if not entry_point.is_file() or entry_point.is_symlink():
        raise ProcessAdapterError("approved entry point must be a real project file")
    if not isinstance(approval["entryPointHash"], str) or not _SHA256_RE.fullmatch(approval["entryPointHash"]):
        raise ProcessAdapterError("entryPointHash must be a SHA-256 digest")
    if _file_hash(entry_point) != approval["entryPointHash"]:
        raise ProcessAdapterError("approved entry point hash has drifted")
    timeout = spec["timeoutSeconds"]
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 600:
        raise ProcessAdapterError("timeoutSeconds must be from one to 600")
    if spec["environmentMode"] != "empty":
        raise ProcessAdapterError("process environment must remain empty")
    cwd = _contained_cwd(Path(project_root), spec["cwd"])
    return {
        "schemaVersion": 1,
        "adapterId": adapter_id,
        "executable": str(executable),
        "executableHash": expected_hash,
        "arguments": normalized_arguments,
        "cwd": str(cwd),
        "timeoutSeconds": timeout,
        "environmentMode": "empty",
        "approvalHash": _canonical_hash(dict(approval)),
    }


def validate_fixture_launch_spec(
    spec: Mapping[str, Any], project_root: Path, approval: Mapping[str, Any]
) -> dict[str, Any]:
    if spec.get("adapterId") != "fixture" or Path(str(spec.get("executable"))).resolve() != Path(sys.executable).resolve():
        raise ProcessAdapterError("fixture adapter is restricted to the current Python test runtime")
    return _validate_launch_spec_with_approval(spec, project_root, approval)


def _trusted_approval(adapter_id: str) -> Mapping[str, Any]:
    policy_path = Path(__file__).resolve().parents[1] / "runtime-policy.json"
    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        approvals = policy["processAdapter"]["approvedProcessAdapters"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ProcessAdapterError("trusted process adapter registry is unavailable") from exc
    for approval in approvals:
        if isinstance(approval, Mapping) and approval.get("adapterId") == adapter_id:
            return approval
    raise ProcessAdapterError("process adapter is not in the trusted Provider registry")


def validate_launch_spec(spec: Mapping[str, Any], project_root: Path) -> dict[str, Any]:
    adapter_id = spec.get("adapterId") if isinstance(spec, Mapping) else None
    if not isinstance(adapter_id, str):
        raise ProcessAdapterError("adapterId is required")
    return _validate_launch_spec_with_approval(spec, project_root, _trusted_approval(adapter_id))


def run_process(spec: Mapping[str, Any], project_root: Path) -> dict[str, Any]:
    normalized = validate_launch_spec(spec, project_root)
    return _run_normalized_process(normalized)


def run_fixture_process(
    spec: Mapping[str, Any], project_root: Path, approval: Mapping[str, Any]
) -> dict[str, Any]:
    normalized = validate_fixture_launch_spec(spec, project_root, approval)
    return _run_normalized_process(normalized)


def _run_normalized_process(normalized: Mapping[str, Any]) -> dict[str, Any]:
    command = [normalized["executable"], *normalized["arguments"]]
    started = time.monotonic()
    timed_out = False
    try:
        completed = subprocess.run(
            command,
            cwd=normalized["cwd"],
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=normalized["timeoutSeconds"],
        )
        exit_code: int | None = completed.returncode
        stdout = completed.stdout
        stderr = completed.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = None
        stdout = exc.stdout or b""
        stderr = exc.stderr or b""
    duration_ms = max(0, int((time.monotonic() - started) * 1000))
    receipt = {
        "schemaVersion": 1,
        "adapterId": normalized["adapterId"],
        "executableHash": normalized["executableHash"],
        "approvalHash": normalized["approvalHash"],
        "invocationHash": _canonical_hash(
            {
                "adapterId": normalized["adapterId"],
                "executableHash": normalized["executableHash"],
                "arguments": normalized["arguments"],
                "cwd": normalized["cwd"],
                "timeoutSeconds": normalized["timeoutSeconds"],
                "environmentMode": normalized["environmentMode"],
            }
        ),
        "exitCode": exit_code,
        "timedOut": timed_out,
        "durationMs": duration_ms,
        "stdoutHash": hashlib.sha256(stdout).hexdigest(),
        "stderrHash": hashlib.sha256(stderr).hexdigest(),
        "rawOutputRetained": False,
        "environmentMode": "empty",
    }
    if not math.isfinite(float(receipt["durationMs"])):
        raise ProcessAdapterError("process duration is invalid")
    return receipt
