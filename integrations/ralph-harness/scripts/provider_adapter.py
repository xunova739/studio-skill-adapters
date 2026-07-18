#!/usr/bin/env python3
"""Safety adapter for a read-only Ralph Harness provider.

The adapter never invokes the provider installers.  Callers may run an audited
provider installer in a disposable staging directory, then use this module to
preview and apply only the pinned, safe subset.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
from typing import Any


class ProviderError(RuntimeError):
    """Raised when a provider operation would cross its safety contract."""


CONTRACT_PATH = Path(__file__).resolve().parents[1] / "provider-contract.json"


def _load_contract() -> dict[str, Any]:
    try:
        payload = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProviderError("provider contract is unavailable or invalid") from exc
    if not isinstance(payload, dict):
        raise ProviderError("provider contract must be a JSON object")
    manifest = payload.get("manifest")
    if not isinstance(manifest, dict):
        raise ProviderError("provider contract has no manifest")
    allowed = manifest.get("allowedFiles")
    expected = manifest.get("candidateFileCount")
    if not isinstance(allowed, list) or len(allowed) != expected:
        raise ProviderError("provider contract candidate count does not match manifest")
    if len(set(allowed)) != len(allowed):
        raise ProviderError("provider contract contains duplicate allowed paths")
    rewrite_required = manifest.get("rewriteRequired")
    rewrite_constraints = manifest.get("rewriteConstraints")
    if not isinstance(rewrite_required, list) or not isinstance(rewrite_constraints, list):
        raise ProviderError("provider rewrite constraints are missing")
    constrained_paths = [item.get("path") for item in rewrite_constraints if isinstance(item, dict)]
    if sorted(constrained_paths) != sorted(rewrite_required):
        raise ProviderError("provider rewrite constraints do not match required paths")
    return payload


CONTRACT = _load_contract()
ALLOWED_FILES = frozenset(CONTRACT["manifest"]["allowedFiles"])
REWRITE_REQUIRED = frozenset(CONTRACT["manifest"]["rewriteRequired"])
GENERATED_AGENT_CENTER_FILES = frozenset(
    CONTRACT["manifest"]["generatedOnlyByConfigureAgentCenter"]
)
PINNED_PROVIDER_FILES = {
    "bootstrap/install_project_control.py": "installProjectControlSha256",
    "bootstrap/install_full_harness.py": "installFullHarnessSha256",
    "bootstrap/install_harness.py": "installHarnessSha256",
    "bootstrap/ensure_agent_center.py": "ensureAgentCenterSha256",
}


_POSIX_HOME_PATH = re.compile(rb"/(?:Users|home)/[A-Za-z0-9._-]+/")
_WINDOWS_HOME_PATH = re.compile(rb"[A-Za-z]:\\Users\\[^\\\r\n]+\\")
_FIXTURE_ABSOLUTE_PATH = re.compile(
    rb"/(?:private/)?tmp/[^\s'\"`]*(?:fixture|staging)[^\s'\"`]*",
    re.IGNORECASE,
)
_SECRET_PATTERNS = (
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(rb"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(rb"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(
        rb"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)"
        rb"\s*[:=]\s*['\"]?[A-Za-z0-9_./+=:-]{12,}"
    ),
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_hash(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return _sha256_bytes(encoded)


def _lexists(path: Path) -> bool:
    return os.path.lexists(path)


def _kind(path: Path) -> str:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return "missing"
    if stat.S_ISLNK(mode):
        return "symlink"
    if stat.S_ISDIR(mode):
        return "directory"
    if stat.S_ISREG(mode):
        return "file"
    return "special"


def _require_directory(path: Path, label: str) -> Path:
    path = Path(path)
    kind = _kind(path)
    if kind == "symlink":
        raise ProviderError(f"{label} must not be a symlink")
    if kind != "directory":
        raise ProviderError(f"{label} must be an existing directory")
    return path


def _safe_relative(value: str) -> PurePosixPath:
    relative = PurePosixPath(value)
    if relative.is_absolute() or not relative.parts:
        raise ProviderError("provider path must be relative")
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise ProviderError("provider path contains an unsafe segment")
    return relative


def _join_relative(root: Path, relative: str) -> Path:
    parts = _safe_relative(relative).parts
    return root.joinpath(*parts)


def _ensure_safe_destination(root: Path, relative: str) -> Path:
    """Return a contained destination and reject every existing symlink hop."""

    root = _require_directory(root, "target root")
    candidate = _join_relative(root, relative)
    current = root
    for part in _safe_relative(relative).parts[:-1]:
        current = current / part
        kind = _kind(current)
        if kind == "symlink":
            raise ProviderError(f"unsafe destination path: {relative}")
        if kind not in {"missing", "directory"}:
            raise ProviderError(f"unsafe destination path: {relative}")

    candidate_kind = _kind(candidate)
    if candidate_kind in {"symlink", "special", "directory"}:
        raise ProviderError(f"unsafe destination path: {relative}")

    resolved_root = root.resolve()
    resolved_candidate = candidate.resolve(strict=False)
    try:
        resolved_candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise ProviderError(f"destination escapes target root: {relative}") from exc
    return candidate


def _walk_entries(root: Path) -> list[tuple[str, Path, str]]:
    """Walk without following symlinks and return deterministic entries."""

    entries: list[tuple[str, Path, str]] = []
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as iterator:
            children = sorted(iterator, key=lambda entry: entry.name, reverse=True)
        for entry in children:
            path = Path(entry.path)
            relative = path.relative_to(root).as_posix()
            if entry.is_symlink():
                entries.append((relative, path, "symlink"))
            elif entry.is_dir(follow_symlinks=False):
                pending.append(path)
            elif entry.is_file(follow_symlinks=False):
                entries.append((relative, path, "file"))
            else:
                entries.append((relative, path, "special"))
    return sorted(entries, key=lambda item: item[0])


def _content_risks(data: bytes, staging_root: Path) -> list[str]:
    risks: list[str] = []
    staging_bytes = str(staging_root.resolve()).encode("utf-8")
    if staging_bytes and staging_bytes in data:
        risks.append("staging-absolute-path")
    if _FIXTURE_ABSOLUTE_PATH.search(data):
        risks.append("fixture-absolute-path")
    if _POSIX_HOME_PATH.search(data) or _WINDOWS_HOME_PATH.search(data):
        risks.append("personal-absolute-path")
    if any(pattern.search(data) for pattern in _SECRET_PATTERNS):
        risks.append("secret-like-content")
    return sorted(set(risks))


def _known_deny_reason(relative: str) -> str | None:
    if relative in GENERATED_AGENT_CENTER_FILES:
        return "agent-center-generated-file"

    pure = _safe_relative(relative)
    deny = CONTRACT["deny"]
    if any(part in deny["segments"] for part in pure.parts):
        return "denied-path-segment"

    name = pure.name
    lowered = name.lower()
    if name in deny["basenames"] or name == ".DS_Store":
        return "runtime-basename"
    if name.startswith(".env.") or name == ".env":
        return "environment-file"
    if any(lowered.endswith(suffix.lower()) for suffix in deny["suffixes"]):
        return "runtime-suffix"
    if any(fragment.lower() in lowered for fragment in deny["nameContains"]):
        return "runtime-name"
    if any(name.startswith(prefix) for prefix in deny["prefixes"]):
        return "runtime-prefix"
    return None


def _copy_new_files(files: dict[str, Path], target_root: Path) -> list[str]:
    """Copy preflighted missing files and roll back only this call's creations."""

    created_files: list[tuple[Path, str]] = []
    created_dirs: list[Path] = []
    temp_paths: list[Path] = []

    # Complete containment and existence checks before the first write.
    destinations: dict[str, Path] = {}
    for relative, source in sorted(files.items()):
        if _kind(source) != "file":
            raise ProviderError(f"source changed after preview: {relative}")
        destination = _ensure_safe_destination(target_root, relative)
        if _lexists(destination):
            raise ProviderError(f"destination changed after preview: {relative}")
        destinations[relative] = destination

    try:
        for relative, source in sorted(files.items()):
            destination = destinations[relative]
            missing_parents: list[Path] = []
            parent = destination.parent
            while parent != target_root and not _lexists(parent):
                missing_parents.append(parent)
                parent = parent.parent
            for directory in reversed(missing_parents):
                directory.mkdir()
                created_dirs.append(directory)

            with tempfile.NamedTemporaryFile(
                prefix=".studio-provider-",
                suffix=".tmp",
                dir=destination.parent,
                delete=False,
            ) as handle:
                temporary = Path(handle.name)
            temp_paths.append(temporary)
            shutil.copy2(source, temporary)
            expected_hash = _sha256_file(source)
            if _sha256_file(temporary) != expected_hash:
                raise ProviderError(f"copy verification failed: {relative}")
            os.replace(temporary, destination)
            temp_paths.remove(temporary)
            created_files.append((destination, expected_hash))
    except Exception as exc:
        for temporary in temp_paths:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        for destination, expected_hash in reversed(created_files):
            try:
                if _kind(destination) == "file" and _sha256_file(destination) == expected_hash:
                    destination.unlink()
            except OSError:
                pass
        for directory in reversed(created_dirs):
            try:
                directory.rmdir()
            except OSError:
                pass
        if isinstance(exc, ProviderError):
            raise
        raise ProviderError("provider apply failed and created files were rolled back") from exc

    return [relative for relative in sorted(files)]


def plan_control(source: Path, target: Path) -> dict[str, Any]:
    """Preview a missing-only Project Control installation."""

    source = _require_directory(Path(source), "project-control source")
    target = _require_directory(Path(target), "target root")
    entries = _walk_entries(source)

    add: list[str] = []
    preserve: list[str] = []
    source_manifest: dict[str, str] = {}
    target_state: dict[str, str] = {}

    for relative, path, kind in entries:
        destination_relative = f".project-control/{relative}"
        if kind != "file":
            raise ProviderError(f"project-control source contains unsafe entry: {relative}")
        destination = _ensure_safe_destination(target, destination_relative)
        source_hash = _sha256_file(path)
        source_manifest[destination_relative] = source_hash
        destination_kind = _kind(destination)
        if destination_kind == "missing":
            add.append(destination_relative)
            target_state[destination_relative] = "missing"
        elif destination_kind == "file":
            preserve.append(destination_relative)
            target_state[destination_relative] = _sha256_file(destination)
        else:
            raise ProviderError(f"project-control destination is unsafe: {destination_relative}")

    token_payload = {
        "action": "bootstrap-control",
        "add": sorted(add),
        "preserve": sorted(preserve),
        "sourceManifest": source_manifest,
        "targetState": target_state,
    }
    return {
        **token_payload,
        "previewToken": _canonical_hash(token_payload),
    }


def apply_control(source: Path, target: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """Apply a previously previewed missing-only Project Control plan."""

    if not isinstance(plan, dict) or plan.get("action") != "bootstrap-control":
        raise ProviderError("invalid project-control preview")
    current = plan_control(source, target)
    if plan.get("previewToken") != current["previewToken"]:
        raise ProviderError("project-control source or target changed after preview")

    source = _require_directory(Path(source), "project-control source")
    target = _require_directory(Path(target), "target root")
    files: dict[str, Path] = {}
    for destination_relative in current["add"]:
        relative = destination_relative.removeprefix(".project-control/")
        files[destination_relative] = _join_relative(source, relative)

    created = _copy_new_files(files, target)
    return {
        "action": "bootstrap-control",
        "created": created,
        "preserved": current["preserve"],
        "previewToken": current["previewToken"],
    }


def inspect_staging(staging: Path, target: Path) -> dict[str, Any]:
    """Inspect an already-created staging tree without exposing file content."""

    staging = _require_directory(Path(staging), "staging root")
    target = _require_directory(Path(target), "target root")

    allowed: list[str] = []
    add: list[str] = []
    unchanged: list[str] = []
    denied: list[str] = []
    unknown: list[str] = []
    blocked: list[str] = []
    conflicts: list[str] = []
    preserved: list[str] = []
    rewrite_verified: list[str] = []
    denied_reasons: dict[str, list[str]] = {}
    blocked_reasons: dict[str, list[str]] = {}
    source_manifest: dict[str, str] = {}
    target_state: dict[str, str] = {}
    staging_entries: list[dict[str, str]] = []

    for relative, path, kind in _walk_entries(staging):
        entry: dict[str, str] = {"path": relative, "kind": kind}
        if kind != "file":
            blocked.append(relative)
            blocked_reasons[relative] = ["non-regular-entry"]
            staging_entries.append(entry)
            continue

        source_hash = _sha256_file(path)
        entry["sha256"] = source_hash
        staging_entries.append(entry)

        deny_reason = _known_deny_reason(relative)
        if deny_reason is not None:
            denied.append(relative)
            denied_reasons[relative] = [deny_reason]
            continue

        destination: Path | None = None
        try:
            destination = _ensure_safe_destination(target, relative)
        except ProviderError:
            blocked.append(relative)
            blocked_reasons.setdefault(relative, []).append("unsafe-target-path")

        if destination is not None:
            destination_kind = _kind(destination)
            if destination_kind == "missing":
                target_state[relative] = "missing"
            elif destination_kind == "file":
                destination_hash = _sha256_file(destination)
                target_state[relative] = destination_hash
                if (
                    destination_hash != source_hash
                    and relative.startswith(".project-control/")
                ):
                    preserved.append(relative)
                elif destination_hash != source_hash:
                    conflicts.append(relative)
            else:
                target_state[relative] = destination_kind
                conflicts.append(relative)

        if relative not in ALLOWED_FILES:
            denied.append(relative)
            unknown.append(relative)
            denied_reasons[relative] = ["not-in-pinned-manifest"]
            continue

        allowed.append(relative)
        source_manifest[relative] = source_hash
        risks = _content_risks(path.read_bytes(), staging)
        if risks:
            blocked.append(relative)
            blocked_reasons.setdefault(relative, []).extend(risks)
        elif relative in REWRITE_REQUIRED:
            rewrite_verified.append(relative)

        if destination is not None and relative not in conflicts:
            if target_state[relative] == "missing":
                add.append(relative)
            elif target_state[relative] == source_hash:
                unchanged.append(relative)

    for relative in sorted(ALLOWED_FILES - set(allowed)):
        blocked.append(relative)
        blocked_reasons.setdefault(relative, []).append("missing-pinned-file")

    report_core = {
        "action": "bootstrap-full",
        "allowed": sorted(set(allowed)),
        "add": sorted(set(add)),
        "unchanged": sorted(set(unchanged)),
        "denied": sorted(set(denied)),
        "unknown": sorted(set(unknown)),
        "blocked": sorted(set(blocked)),
        "conflicts": sorted(set(conflicts)),
        "preserved": sorted(set(preserved)),
        "rewriteConstraints": sorted(REWRITE_REQUIRED),
        "rewriteVerified": sorted(set(rewrite_verified)),
        "deniedReasons": {key: sorted(set(value)) for key, value in sorted(denied_reasons.items())},
        "blockedReasons": {key: sorted(set(value)) for key, value in sorted(blocked_reasons.items())},
        "sourceManifest": source_manifest,
        "targetState": target_state,
        "stagingFingerprint": _canonical_hash(staging_entries),
        "contractFingerprint": _sha256_file(CONTRACT_PATH),
        "candidateFileCount": CONTRACT["manifest"]["candidateFileCount"],
    }
    return {
        **report_core,
        "previewToken": _canonical_hash(report_core),
    }


def apply_staging(staging: Path, target: Path, report: dict[str, Any]) -> dict[str, Any]:
    """Apply an inspected staging tree after atomic conflict preflight."""

    if not isinstance(report, dict) or report.get("action") != "bootstrap-full":
        raise ProviderError("invalid provider staging preview")
    current = inspect_staging(staging, target)
    if report.get("previewToken") != current["previewToken"]:
        raise ProviderError("staging source or target changed after preview")
    if current["conflicts"] or current["blocked"] or current["unknown"]:
        raise ProviderError("provider staging apply blocked by safety checks")

    staging = _require_directory(Path(staging), "staging root")
    target = _require_directory(Path(target), "target root")
    files = {
        relative: _join_relative(staging, relative)
        for relative in current["add"]
    }
    created = _copy_new_files(files, target)
    return {
        "action": "bootstrap-full",
        "created": created,
        "unchanged": current["unchanged"],
        "preserved": current["preserved"],
        "denied": current["denied"],
        "previewToken": current["previewToken"],
    }


def verify_provider_version(provider_root: Path) -> dict[str, str]:
    """Verify every pinned installer before any staging subprocess runs."""

    provider_root = _require_directory(Path(provider_root), "provider root")
    verified: dict[str, str] = {}
    for relative, contract_key in PINNED_PROVIDER_FILES.items():
        path = _join_relative(provider_root, relative)
        if _kind(path) != "file":
            raise ProviderError(f"pinned provider file is missing: {relative}")
        actual = _sha256_file(path)
        if actual != CONTRACT["hashes"].get(contract_key):
            raise ProviderError(f"pinned provider file changed: {relative}")
        verified[relative] = actual
    return verified


def assert_run_allowed(contract: dict[str, Any], mission: dict[str, Any]) -> bool:
    """Fail closed unless both provider and mission prohibit unsafe execution."""

    if not isinstance(contract, dict) or not isinstance(mission, dict):
        raise ProviderError("run authorization requires provider and mission objects")
    capabilities = contract.get("capabilities")
    if not isinstance(capabilities, dict):
        raise ProviderError("provider capabilities are missing")
    if capabilities.get("runResume") not in {"supported", "allowed"}:
        raise ProviderError("provider run/resume capability is blocked")
    if capabilities.get("unsafePermissionFlags") is not False:
        raise ProviderError("provider uses unsafe permission flags")
    if capabilities.get("autoGitSideEffects") is not False:
        raise ProviderError("provider has automatic Git side effects")
    if mission.get("externalWrites", "deny") != "deny":
        raise ProviderError("mission permits external writes")
    if mission.get("network", "deny") != "deny":
        raise ProviderError("mission permits network access")
    if mission.get("overwrite") not in {None, False}:
        raise ProviderError("mission requests forbidden overwrite behavior")
    arguments = mission.get("arguments", [])
    if not isinstance(arguments, list):
        raise ProviderError("mission arguments must be a list")
    forbidden = set(contract.get("forbiddenArguments", CONTRACT["forbiddenArguments"]))
    normalized_arguments = [str(argument) for argument in arguments]
    if any(
        argument == flag or argument.startswith(f"{flag}=")
        for argument in normalized_arguments
        for flag in forbidden
    ):
        raise ProviderError("mission contains a forbidden provider argument")
    return True


def load_provider_contract() -> dict[str, Any]:
    """Return a detached copy so callers cannot mutate module policy."""

    return json.loads(json.dumps(CONTRACT))
