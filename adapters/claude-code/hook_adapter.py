#!/usr/bin/env python3
"""Opt-in Claude Code hook adapter using only the official stdin envelope."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import shlex
import sys
import tempfile
from typing import Dict, Mapping, Optional, Sequence


class HookInputError(ValueError):
    pass


PROTECTED_RELATIVE_PATHS = frozenset(
    {
        ".studio/project-state.json",
        ".studio/artifact-map.json",
        ".studio/runtime/provider/review-gate.json",
    }
)
PROVIDER_REVIEW_GATE_PATH = ".studio/runtime/provider/review-gate.json"
WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
READ_ONLY_SHELL_COMMANDS = frozenset({"cat", "head", "ls", "pwd", "rg", "stat", "tail", "wc"})
READ_ONLY_GIT_SUBCOMMANDS = frozenset(
    {"diff", "log", "ls-files", "rev-parse", "show", "status"}
)
NON_BLOCKING_CONTEXT_EVENTS = frozenset(
    {"PostToolUse", "PostToolBatch", "SubagentStart"}
)
REVIEW_GATE_EVENTS = frozenset({"TaskCompleted", "Stop", "SubagentStop", "TeammateIdle"})
CONFIG_POLICY_KEYS = frozenset(
    {"review_gate", "reviewGate", "reviewer_dispatch", "reviewerDispatch", "hook_enforcement", "hookEnforcement"}
)
SUPPORTED_EVENTS = frozenset(
    {
        "PreToolUse",
        "PostToolUse",
        "PostToolBatch",
        "SubagentStart",
        "SubagentStop",
        "TaskCompleted",
        "Stop",
        "ConfigChange",
        "TeammateIdle",
    }
)
SHELL_CONTROL_CHARACTERS = frozenset("\n\r;&|<>`$(){}\\")
_CREDENTIAL_COMPONENT = re.compile(
    r"(?i)(?:^|[._-])(?:api[-_]?key|credential|password|passwd|private[-_]?key|secret|token)(?:$|[._-])"
)
_CREDENTIAL_COMPONENTS = frozenset(
    {".aws", ".env", ".gnupg", ".netrc", ".ssh", "credentials", "secrets"}
)
_GIT_REVISION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@^~+:-]{0,255}$")
_RG_DENIED_OPTIONS = frozenset(
    {
        "--file",
        "--files-from",
        "--hostname-bin",
        "--ignore-file",
        "--pre",
        "--pre-glob",
        "-f",
    }
)
_RG_VALUE_OPTIONS = frozenset(
    {
        "--after-context",
        "--before-context",
        "--context",
        "--context-separator",
        "--dfa-size-limit",
        "--encoding",
        "--engine",
        "--field-context-separator",
        "--field-match-separator",
        "--glob",
        "--max-columns",
        "--max-count",
        "--max-depth",
        "--max-filesize",
        "--path-separator",
        "--regexp",
        "--replace",
        "--sort",
        "--sortr",
        "--type",
        "--type-add",
        "--type-clear",
        "--type-not",
        "-A",
        "-B",
        "-C",
        "-E",
        "-g",
        "-m",
        "-r",
        "-t",
        "-T",
    }
)
_HEAD_TAIL_VALUE_OPTIONS = frozenset({"-c", "-n", "--bytes", "--lines"})
_HEAD_SAFE_OPTIONS = frozenset({"-q", "-v", "--quiet", "--silent", "--verbose"})
_TAIL_SAFE_OPTIONS = _HEAD_SAFE_OPTIONS
_WC_SAFE_OPTIONS = frozenset(
    {"-c", "-l", "-L", "-m", "-w", "--bytes", "--chars", "--lines", "--max-line-length", "--words"}
)
_CAT_SAFE_OPTIONS = frozenset(
    {"-A", "-b", "-E", "-n", "-s", "-T", "-v", "--number", "--number-nonblank", "--show-all", "--show-ends", "--show-nonprinting", "--show-tabs", "--squeeze-blank"}
)
_LS_SHORT_OPTIONS = frozenset("1@ACFGRSTUabcdefghiklmnopqrstuwx%")


def _active(project_root: Path) -> bool:
    return (project_root / ".studio" / "project-state.json").is_file()


def _deny(reason: str) -> Dict[str, object]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _canonical_hash(payload: Mapping[str, object]) -> str:
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def _sha256ish(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{64}", value))


def _hook_context(event: str, message: str) -> Dict[str, object]:
    return {
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": message,
        }
    }


def _block(event: str, reason: str) -> Dict[str, object]:
    return {
        "decision": "block",
        "reason": reason,
        "hookSpecificOutput": {
            "hookEventName": event,
            "permissionDecisionReason": reason,
        },
    }


def _event_gate(event: str) -> str:
    return "complete"


def _stop_recursion_guard(payload: Mapping[str, object]) -> bool:
    if payload.get("stop_hook_active") is True:
        return True
    count = payload.get("stop_hook_count", payload.get("stopHookCount"))
    if isinstance(count, int) and count >= 8:
        return True
    return False


def _snapshot_hash(path: Path) -> tuple[str, str]:
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode):
        raise HookInputError("tracked snapshot path must be a regular file")
    file_mode = "100755" if metadata.st_mode & stat.S_IXUSR else "100644"
    digest = hashlib.sha256()
    digest.update(file_mode.encode("utf-8"))
    digest.update(b"\0")
    digest.update(path.read_bytes())
    return file_mode, digest.hexdigest()


def _validate_tracked_snapshot(evidence: Mapping[str, object], project_root: Path) -> tuple[bool, str]:
    snapshot = evidence.get("trackedSnapshot")
    if not isinstance(snapshot, Sequence) or isinstance(snapshot, (str, bytes, bytearray)):
        return False, "missing-tracked-snapshot"
    if not snapshot:
        return False, "empty-tracked-snapshot"
    project_root = project_root.resolve()
    for item in snapshot:
        if not isinstance(item, Mapping):
            return False, "invalid-tracked-snapshot-entry"
        raw_path = item.get("path")
        expected_mode = item.get("mode")
        expected_hash = item.get("sha256")
        if not isinstance(raw_path, str) or not raw_path or Path(raw_path).is_absolute():
            return False, "invalid-tracked-snapshot-path"
        relative = Path(raw_path)
        if any(part in {"", ".", ".."} for part in relative.parts):
            return False, "invalid-tracked-snapshot-path"
        candidate = project_root
        for part in relative.parts:
            candidate = candidate / part
            try:
                if candidate.is_symlink():
                    return False, "tracked-snapshot-symlink-path"
            except OSError:
                return False, "tracked-snapshot-file-unavailable"
        try:
            actual_mode, actual_hash = _snapshot_hash(candidate)
        except (OSError, HookInputError):
            return False, "tracked-snapshot-file-unavailable"
        if expected_mode != actual_mode or expected_hash != actual_hash:
            return False, f"tracked-snapshot-drift:{raw_path}"
    return True, "tracked-snapshot-valid"


def _load_provider_review_gate(project_root: Path) -> object:
    projection = project_root / PROVIDER_REVIEW_GATE_PATH
    if not projection.is_file():
        return None
    try:
        return json.loads(projection.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise HookInputError("provider projection target must not be a symlink")
    descriptor, temporary = tempfile.mkstemp(
        prefix=".review-gate-", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def write_provider_projection(evidence: object, project_root: Path) -> Dict[str, object]:
    """Refresh the Provider-authored projection after revalidating its bindings.

    This is a projection producer for already-authored Provider evidence.  It
    does not create PASS, run a reviewer, persist a ledger, or accept Hook
    payload claims as authority.
    """

    project_root = project_root.resolve()
    if not _active(project_root):
        raise HookInputError("provider projection requires an active Studio project")
    allowed, reason = _validate_provider_review_gate(
        evidence, "TaskCompleted", project_root
    )
    if not allowed:
        raise HookInputError(f"provider projection rejected: {reason}")
    projection = project_root / PROVIDER_REVIEW_GATE_PATH
    serialized = (
        json.dumps(evidence, ensure_ascii=False, sort_keys=True) + "\n"
    ).encode("utf-8")
    _atomic_write(projection, serialized)
    return {
        "schemaVersion": 1,
        "path": PROVIDER_REVIEW_GATE_PATH,
        "sha256": hashlib.sha256(serialized).hexdigest(),
        "changed": True,
    }


def _validate_provider_review_gate(
    evidence: object, event: str, project_root: Path
) -> tuple[bool, str]:
    if not isinstance(evidence, Mapping):
        return False, "missing-review-gate-evidence"
    if evidence.get("schemaVersion") != 1:
        return False, "invalid-review-gate-evidence-schema"
    if evidence.get("source") != "provider":
        return False, "review-gate-evidence-must-be-provider-authored"
    if evidence.get("authority") in {"http-fail-open", "experimental-agent-hook"}:
        return False, "non-authoritative-review-gate-source"
    if evidence.get("reviewerAvailable") is not True:
        return False, "reviewer-unavailable"

    package_hash = evidence.get("reviewPackageHash")
    verdict_hash = evidence.get("verdictHash")
    current_product_hash = evidence.get("currentProductHash")
    executor_context_id = evidence.get("executorContextId")
    validator_context_id = evidence.get("validatorContextId")
    if not (
        _sha256ish(package_hash)
        and _sha256ish(verdict_hash)
        and _sha256ish(current_product_hash)
    ):
        return False, "review-gate-evidence-missing-hash-binding"
    if (
        not isinstance(executor_context_id, str)
        or not executor_context_id
        or not isinstance(validator_context_id, str)
        or not validator_context_id
    ):
        return False, "review-gate-evidence-missing-context-binding"
    if executor_context_id == validator_context_id:
        return False, "reviewer-must-use-distinct-context"
    if evidence.get("productSourceReadOnly") is not True:
        return False, "reviewer-must-be-read-only"

    supplied_evidence_hash = evidence.get("evidenceHash")
    evidence_core = dict(evidence)
    evidence_core.pop("evidenceHash", None)
    if not _sha256ish(supplied_evidence_hash) or supplied_evidence_hash != _canonical_hash(evidence_core):
        return False, "review-gate-evidence-hash-mismatch"

    decision = evidence.get("decision")
    if not isinstance(decision, Mapping):
        return False, "missing-review-gate-decision"
    decision_core = dict(decision)
    supplied_decision_hash = decision_core.pop("decisionHash", None)
    decision_core.pop("gate", None)
    if not _sha256ish(supplied_decision_hash) or supplied_decision_hash != _canonical_hash(decision_core):
        return False, "review-gate-decision-hash-mismatch"

    if decision.get("schemaVersion") != 1:
        return False, "invalid-review-gate-decision-schema"
    if decision.get("gate") != _event_gate(event):
        return False, "review-gate-decision-event-mismatch"
    if decision.get("allowed") is not True:
        return False, str(decision.get("reason") or "review-gate-denied")
    if decision.get("reason") != "validated-pass" or decision.get("verdict") != "PASS":
        return False, "review-gate-decision-is-not-pass"
    if (
        decision.get("reviewPackageHash") != package_hash
        or decision.get("verdictHash") != verdict_hash
    ):
        return False, "review-gate-decision-binding-mismatch"
    snapshot_valid, snapshot_reason = _validate_tracked_snapshot(evidence, project_root)
    if not snapshot_valid:
        return False, snapshot_reason
    return True, "validated-pass"


def _lifecycle_gate(
    payload: Mapping[str, object], event: str, project_root: Path
) -> Optional[Dict[str, object]]:
    if event in {"Stop", "SubagentStop"} and _stop_recursion_guard(payload):
        return None
    allowed, reason = _validate_provider_review_gate(
        _load_provider_review_gate(project_root), event, project_root
    )
    if allowed:
        return None
    return _block(event, f"Studio review gate blocked {event}: {reason}")


def _subagent_start_context(payload: Mapping[str, object], project_root: Path) -> Dict[str, object]:
    handoff = payload.get("reviewer_handoff", payload.get("reviewerHandoff"))
    if isinstance(handoff, Mapping):
        task_id = handoff.get("taskId", "unknown-task")
        product_hash = handoff.get("productHash", "unknown-product-hash")
        package_hash = handoff.get("reviewPackageHash", "pending-review-package")
    else:
        evidence = _load_provider_review_gate(project_root)
        task_id = "provider-reviewer"
        product_hash = evidence.get("currentProductHash", "unknown-product-hash") if isinstance(evidence, Mapping) else "unknown-product-hash"
        package_hash = evidence.get("reviewPackageHash", "pending-review-package") if isinstance(evidence, Mapping) else "pending-review-package"
    return _hook_context(
        "SubagentStart",
        (
            "Studio review handoff: run a fresh read-only Validator in a distinct "
            f"context for {task_id}; bind productHash={product_hash}, "
            f"reviewPackageHash={package_hash}, and return Provider-authored PASS/RETRY/BLOCKED evidence."
        ),
    )


def _post_tool_context(event: str) -> Dict[str, object]:
    return _hook_context(
        event,
        (
            "Studio notice: this tool event has already executed. Hooks cannot roll it back; "
            "any product hash change invalidates older Review Gate evidence until the Provider "
            "authors a fresh hash-bound reviewer PASS."
        ),
    )


def _config_paths(value: object) -> list[str]:
    paths: list[str] = []
    if isinstance(value, str):
        paths.append(value)
    elif isinstance(value, Mapping):
        for key, child in value.items():
            paths.append(str(key))
            paths.extend(_config_paths(child))
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for child in value:
            paths.extend(_config_paths(child))
    return paths


def _config_change_decision(payload: Mapping[str, object], project_root: Path) -> Optional[Dict[str, object]]:
    source = payload.get("source")
    if source == "policy_settings":
        return _hook_context(
            "ConfigChange",
            "Studio review policy settings changes are observed but not blocked by this hook.",
        )
    if source in {"project_settings", "local_settings"}:
        return _block(
            "ConfigChange",
            "Studio project/local settings changes are blocked while Studio is active.",
        )
    paths = _config_paths(payload.get("changes", payload.get("config_changes", payload.get("configChanges"))))
    file_path = payload.get("file_path", payload.get("filePath"))
    if isinstance(file_path, str):
        paths.append(file_path)
    if any("policy_settings" in path for path in paths):
        return _hook_context(
            "ConfigChange",
            "Studio review policy settings changes are observed but not blocked by this hook.",
        )
    if any(any(key in path for key in CONFIG_POLICY_KEYS) for path in paths):
        return _block(
            "ConfigChange",
            "Studio review gate, reviewer dispatch, and hook enforcement cannot be disabled by config.",
        )
    if any(path.endswith(".claude/settings.json") or path == ".claude/settings.json" for path in paths):
        return _block(
            "ConfigChange",
            "Studio project settings changes are blocked while the active review gate is installed.",
        )
    allowed, reason = _validate_provider_review_gate(
        _load_provider_review_gate(project_root), "TaskCompleted", project_root
    )
    if allowed:
        return None
    return _block("ConfigChange", f"Studio review gate blocked ConfigChange: {reason}")


def _hook_cwd(payload: Mapping[str, object], project_root: Path) -> Optional[Path]:
    """Resolve the official Hook cwd and keep it inside the active project."""

    raw_cwd = payload.get("cwd")
    if not isinstance(raw_cwd, str) or not raw_cwd:
        raise HookInputError("PreToolUse input requires cwd")
    candidate = Path(raw_cwd)
    if not candidate.is_absolute():
        candidate = project_root / candidate
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(project_root.resolve())
    except ValueError:
        return None
    return resolved


def _relative_target(
    project_root: Path, cwd: Path, raw_path: object
) -> Optional[str]:
    if not isinstance(raw_path, str) or not raw_path:
        return None
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = cwd / candidate
    try:
        return candidate.resolve(strict=False).relative_to(
            project_root.resolve()
        ).as_posix()
    except ValueError:
        return None


def _credential_like_path(relative: Path) -> bool:
    for component in relative.parts:
        lowered = component.lower()
        if lowered in _CREDENTIAL_COMPONENTS or _CREDENTIAL_COMPONENT.search(lowered):
            return True
    return False


def _project_path_operand(raw: str, project_root: Path, cwd: Path) -> bool:
    """Accept one literal, non-secret path that resolves inside the project."""

    if (
        not raw
        or raw == "-"
        or raw.startswith("~")
        or Path(raw).is_absolute()
        or re.match(r"^[A-Za-z]:", raw)
        or "\\" in raw
    ):
        return False
    if raw == ".":
        resolved = cwd.resolve(strict=False)
    else:
        raw_parts = raw.split("/")
        if any(part in {"", ".", ".."} for part in raw_parts):
            return False
        resolved = (cwd / raw).resolve(strict=False)
    if raw != "." and not raw_parts:
        return False
    try:
        relative = resolved.relative_to(project_root.resolve())
    except ValueError:
        return False
    return not _credential_like_path(relative)


def _path_operands_safe(
    operands: Sequence[str], project_root: Path, cwd: Path
) -> bool:
    return bool(operands) and all(
        _project_path_operand(operand, project_root, cwd) for operand in operands
    )


def _simple_file_operands(
    executable: str, tokens: Sequence[str], project_root: Path, cwd: Path
) -> bool:
    operands: list[str] = []
    index = 0
    options_done = False
    while index < len(tokens):
        token = tokens[index]
        if not options_done and token == "--":
            options_done = True
        elif not options_done and token.startswith("-"):
            if executable == "cat" and token in _CAT_SAFE_OPTIONS:
                pass
            elif executable == "wc" and token in _WC_SAFE_OPTIONS:
                pass
            elif executable in {"head", "tail"} and token in _HEAD_TAIL_VALUE_OPTIONS:
                index += 1
                if index >= len(tokens) or not re.fullmatch(r"[0-9]+", tokens[index]):
                    return False
            elif executable == "head" and token in _HEAD_SAFE_OPTIONS:
                pass
            elif executable == "tail" and token in _TAIL_SAFE_OPTIONS:
                pass
            elif executable == "ls" and re.fullmatch(r"-[A-Za-z0-9@%]+", token) and set(token[1:]) <= _LS_SHORT_OPTIONS:
                pass
            elif executable == "stat" and token in {"-L", "-l", "-q", "-s", "-x"}:
                pass
            elif executable == "stat" and token == "-f":
                index += 1
                if index >= len(tokens) or not tokens[index] or "\x00" in tokens[index]:
                    return False
            else:
                return False
        else:
            operands.append(token)
        index += 1
    if not operands:
        return executable == "ls"
    return _path_operands_safe(operands, project_root, cwd)


def _rg_operands_safe(tokens: Sequence[str], project_root: Path, cwd: Path) -> bool:
    if "--no-config" not in tokens:
        return False
    positionals: list[str] = []
    pattern_supplied = False
    files_mode = "--files" in tokens
    index = 0
    options_done = False
    while index < len(tokens):
        token = tokens[index]
        option_name = token.split("=", 1)[0]
        if option_name in _RG_DENIED_OPTIONS:
            return False
        if not options_done and token == "--":
            options_done = True
        elif not options_done and token.startswith("-"):
            if option_name in _RG_VALUE_OPTIONS:
                if option_name in {"--regexp", "-e"}:
                    pattern_supplied = True
                if "=" not in token:
                    index += 1
                    if index >= len(tokens):
                        return False
            elif option_name in {"-e"}:
                if "=" not in token:
                    index += 1
                    if index >= len(tokens):
                        return False
                pattern_supplied = True
            # Unknown options are rejected instead of trying to emulate rg's parser.
            elif token not in {
                "--files", "--fixed-strings", "--ignore-case",
                "--json", "--line-number", "--no-config",
                "--no-messages", "--null", "--only-matching", "--quiet",
                "--smart-case", "--text", "--trim",
                "--with-filename", "-F", "-H", "-I", "-L", "-N", "-S",
                "-U", "-a", "-c", "-h", "-i", "-l", "-n", "-o", "-q",
                "-s", "-v", "-w", "-x",
            }:
                return False
        else:
            positionals.append(token)
        index += 1
    if files_mode:
        paths = positionals
    elif pattern_supplied:
        paths = positionals
    else:
        if not positionals:
            return False
        paths = positionals[1:]
    return all(_project_path_operand(path, project_root, cwd) for path in paths)


def _git_operands_safe(tokens: Sequence[str], project_root: Path, cwd: Path) -> bool:
    subcommand = tokens[0]
    if subcommand == "branch":
        return list(tokens[1:]) == ["--show-current"]
    if subcommand not in READ_ONLY_GIT_SUBCOMMANDS:
        return False
    denied = {
        "--config-env", "--exec-path", "--ext-diff", "--git-dir", "--output",
        "--paginate", "--path-format", "--super-prefix", "--work-tree",
    }
    after_separator = False
    paths: list[str] = []
    for token in tokens[1:]:
        option_name = token.split("=", 1)[0]
        if option_name in denied:
            return False
        if token == "--":
            after_separator = True
            continue
        if after_separator:
            paths.append(token)
            continue
        if token.startswith("-"):
            continue
        if subcommand == "show" and ":" in token:
            _, raw_path = token.split(":", 1)
            if raw_path and not _project_path_operand(raw_path, project_root, cwd):
                return False
        elif not _GIT_REVISION.fullmatch(token):
            return False
    return all(_project_path_operand(path, project_root, cwd) for path in paths)


def _read_only_bash(command: str, project_root: Path, cwd: Path) -> bool:
    """Accept one narrow, non-composing inspection command and nothing else.

    Shell text is not a safe authorization language.  The optional Hook therefore
    allows only a small read-only command grammar; every write or composite shell
    operation must use a Provider or the Studio action engine.
    """

    if not command.strip() or any(character in command for character in SHELL_CONTROL_CHARACTERS):
        return False
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return False
    if not tokens or tokens[0] != Path(tokens[0]).name:
        return False

    executable = tokens[0]
    if executable == "pwd":
        return len(tokens) == 1
    if executable == "rg":
        return _rg_operands_safe(tokens[1:], project_root, cwd)
    if executable in READ_ONLY_SHELL_COMMANDS:
        return _simple_file_operands(executable, tokens[1:], project_root, cwd)

    if executable != "git" or len(tokens) < 2:
        return False
    return _git_operands_safe(tokens[1:], project_root, cwd)


def evaluate_event(
    payload: Mapping[str, object], project_root: Path
) -> Optional[Dict[str, object]]:
    project_root = project_root.resolve()
    if not _active(project_root):
        return None
    if not isinstance(payload, Mapping):
        raise HookInputError("hook input must be an object")

    event = payload.get("hook_event_name")
    if not isinstance(event, str):
        raise HookInputError("hook_event_name is required")
    if event not in SUPPORTED_EVENTS:
        return None
    if event in NON_BLOCKING_CONTEXT_EVENTS:
        if event == "SubagentStart":
            return _subagent_start_context(payload, project_root)
        return _post_tool_context(event)
    if event in REVIEW_GATE_EVENTS:
        return _lifecycle_gate(payload, event, project_root)
    if event == "ConfigChange":
        return _config_change_decision(payload, project_root)

    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if not isinstance(tool_name, str) or not isinstance(tool_input, Mapping):
        raise HookInputError("PreToolUse requires tool_name and tool_input")

    if tool_name in WRITE_TOOLS:
        raw_path = tool_input.get(
            "file_path", tool_input.get("path", tool_input.get("notebook_path"))
        )
        if isinstance(payload.get("cwd"), str) and payload.get("cwd"):
            cwd = _hook_cwd(payload, project_root)
            if cwd is None:
                return _deny("Tool cwd must stay inside the active project.")
        elif isinstance(raw_path, str) and Path(raw_path).is_absolute():
            # Absolute official tool paths do not need cwd for resolution.  Keep
            # this compatibility path for older envelopes, while relative paths
            # remain fail-closed without the official cwd.
            cwd = project_root
        else:
            raise HookInputError("relative write input requires cwd")
        relative = _relative_target(project_root, cwd, raw_path)
        if relative is None:
            return _deny("Tool write targets must stay inside the active project.")
        if relative in PROTECTED_RELATIVE_PATHS:
            return _deny(
                "Direct Studio control-state writes are forbidden; use the action engine."
            )

    if tool_name == "Bash":
        command = tool_input.get("command")
        if not isinstance(command, str):
            raise HookInputError("Bash input requires command")
        cwd = _hook_cwd(payload, project_root)
        if cwd is None:
            return _deny(
                "Bash must stay outside Studio control state and inside the active project."
            )
        relative_cwd = cwd.relative_to(project_root).as_posix()
        if (
            relative_cwd == ".studio"
            or relative_cwd.startswith(".studio/")
            or _credential_like_path(Path(relative_cwd))
        ):
            return _deny(
                "Bash must stay outside Studio control state and inside the active project."
            )
        if not _read_only_bash(command, project_root, cwd):
            return _deny(
                "Active Studio Bash is limited to one read-only inspection command; use a Provider or the action engine for writes."
            )
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--write-provider-projection", action="store_true")
    args = parser.parse_args()
    project_root = args.project_root.resolve()

    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
        if args.write_provider_projection:
            result = write_provider_projection(payload, project_root)
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
            return 0
        decision = evaluate_event(payload, project_root)
    except (json.JSONDecodeError, HookInputError, OSError, ValueError):
        if args.write_provider_projection or _active(project_root):
            print("Studio hook rejected malformed or incomplete input.", file=sys.stderr)
            return 2
        return 0

    if decision is not None:
        event = payload.get("hook_event_name") if isinstance(payload, Mapping) else None
        if event in {"TaskCompleted", "TeammateIdle"} and decision.get("decision") == "block":
            print(str(decision.get("reason", "Studio hook blocked completion.")), file=sys.stderr)
            return 2
        print(json.dumps(decision, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
