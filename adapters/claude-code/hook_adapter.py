#!/usr/bin/env python3
"""Opt-in Claude Code hook adapter using only the official stdin envelope."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shlex
import sys
from typing import Dict, Mapping, Optional, Sequence


class HookInputError(ValueError):
    pass


PROTECTED_RELATIVE_PATHS = frozenset(
    {
        ".studio/project-state.json",
        ".studio/artifact-map.json",
    }
)
WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
READ_ONLY_SHELL_COMMANDS = frozenset({"cat", "head", "ls", "pwd", "rg", "stat", "tail", "wc"})
READ_ONLY_GIT_SUBCOMMANDS = frozenset(
    {"diff", "log", "ls-files", "rev-parse", "show", "status"}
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
    if event != "PreToolUse":
        return None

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
    args = parser.parse_args()
    project_root = args.project_root.resolve()

    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
        decision = evaluate_event(payload, project_root)
    except (json.JSONDecodeError, HookInputError, OSError, ValueError):
        if _active(project_root):
            print("Studio hook rejected malformed or incomplete input.", file=sys.stderr)
            return 2
        return 0

    if decision is not None:
        print(json.dumps(decision, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
