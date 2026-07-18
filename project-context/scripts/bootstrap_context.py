#!/usr/bin/env python3
"""Preview and explicitly apply marker-bounded project context."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Dict, List, Mapping, Optional


class ContextError(RuntimeError):
    pass


SCRIPT_ROOT = Path(__file__).resolve().parent
TEMPLATE_ROOT = SCRIPT_ROOT.parent / "templates"
AGENTS_BEGIN = "<!-- STUDIO-CONTEXT:BEGIN -->"
AGENTS_END = "<!-- STUDIO-CONTEXT:END -->"
CLAUDE_BEGIN = "<!-- STUDIO-CLAUDE:BEGIN -->"
CLAUDE_END = "<!-- STUDIO-CLAUDE:END -->"
CLAUDE_AGENTS_IMPORT = "@AGENTS.md"


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _read_template(name: str) -> str:
    return (TEMPLATE_ROOT / name).read_text(encoding="utf-8").rstrip() + "\n"


def _merge_marker(
    current: str, template: str, begin: str, end: str, heading: str
) -> str:
    pattern = re.compile(
        re.escape(begin) + r".*?" + re.escape(end), flags=re.DOTALL
    )
    block = template.rstrip()
    if pattern.search(current):
        merged = pattern.sub(block, current).rstrip() + "\n"
    elif current.strip():
        merged = current.rstrip() + "\n\n" + block + "\n"
    else:
        merged = heading.rstrip() + "\n\n" + block + "\n"
    return merged


def _merge_imported_marker(
    current: str,
    template: str,
    begin: str,
    end: str,
    heading: str,
    required_import: str,
) -> str:
    """Merge a marker while keeping one standalone import outside the marker."""

    without_import = "".join(
        line
        for line in current.splitlines(keepends=True)
        if line.strip() != required_import
    )
    merged = _merge_marker(without_import, template, begin, end, heading)
    return required_import + "\n\n" + merged.lstrip("\r\n")


def _plan_file(
    root: Path,
    relative_path: str,
    template_name: str,
    begin: str,
    end: str,
    heading: str,
    required_import: Optional[str] = None,
) -> Optional[Dict[str, object]]:
    target = root / relative_path
    if target.is_symlink():
        raise ContextError("context target must not be a symlink")
    before = target.read_bytes() if target.exists() else b""
    current = before.decode("utf-8")
    template = _read_template(template_name)
    if required_import:
        desired_text = _merge_imported_marker(
            current,
            template,
            begin,
            end,
            heading,
            required_import,
        )
    else:
        desired_text = _merge_marker(current, template, begin, end, heading)
    desired = desired_text.encode("utf-8")
    if before == desired:
        return None
    return {
        "path": relative_path,
        "before_sha256": _sha256(before),
        "after_sha256": _sha256(desired),
        "before": current,
        "after": desired.decode("utf-8"),
    }


def plan_context(
    root: Path,
    platform: str,
    include_claude_delta: bool = False,
) -> Dict[str, object]:
    if platform not in {"codex", "claude", "cursor", "generic"}:
        raise ContextError("unsupported platform")
    root = root.resolve()
    if not root.is_dir():
        raise ContextError("project root must be an existing directory")

    changes: List[Dict[str, object]] = []
    agents = _plan_file(
        root,
        "AGENTS.md",
        "AGENTS.md.tmpl",
        AGENTS_BEGIN,
        AGENTS_END,
        "# Project Agent Rules",
    )
    if agents:
        changes.append(agents)
    if platform == "claude" and include_claude_delta:
        claude = _plan_file(
            root,
            "CLAUDE.md",
            "CLAUDE.md.tmpl",
            CLAUDE_BEGIN,
            CLAUDE_END,
            "# Claude Rules",
            required_import=CLAUDE_AGENTS_IMPORT,
        )
        if claude:
            changes.append(claude)
    return {
        "schema_version": 1,
        "platform": platform,
        "changes": changes,
    }


def _safe_target(root: Path, relative_path: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ContextError("context path escapes project root")
    target = root / relative
    current = root
    for component in relative.parts[:-1]:
        current = current / component
        if current.is_symlink():
            raise ContextError("context parent must not be a symlink")
    if target.is_symlink():
        raise ContextError("context target must not be a symlink")
    return target


def resolve_claude_startup_context(root: Path) -> Dict[str, object]:
    """Expand the required project-level @AGENTS.md startup import.

    This is a deterministic fixture for Claude Code's documented import
    contract.  It performs no model invocation and intentionally supports only
    the single project import that this adapter owns.
    """

    root = root.resolve()
    if not root.is_dir():
        raise ContextError("project root must be an existing directory")
    claude = _safe_target(root, "CLAUDE.md")
    agents = _safe_target(root, "AGENTS.md")
    if not claude.is_file() or not agents.is_file():
        raise ContextError("Claude startup requires CLAUDE.md and AGENTS.md")
    try:
        claude_text = claude.read_text(encoding="utf-8")
        agents_text = agents.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ContextError("Claude startup context is unreadable") from error

    lines = claude_text.splitlines(keepends=True)
    imports = [line.strip() for line in lines if line.strip().startswith("@")]
    if imports != [CLAUDE_AGENTS_IMPORT]:
        raise ContextError("CLAUDE.md requires exactly one @AGENTS.md import")
    first_nonempty = next((line.strip() for line in lines if line.strip()), None)
    if first_nonempty != CLAUDE_AGENTS_IMPORT:
        raise ContextError("@AGENTS.md must be the first startup directive")
    claude_without_import = "".join(
        line for line in lines if line.strip() != CLAUDE_AGENTS_IMPORT
    ).lstrip("\r\n")
    expanded = agents_text.rstrip() + "\n\n" + claude_without_import
    expanded_bytes = expanded.encode("utf-8")
    return {
        "schemaVersion": 1,
        "imports": ["AGENTS.md"],
        "claudeEntryHash": _sha256(claude_text.encode("utf-8")),
        "agentsHash": _sha256(agents_text.encode("utf-8")),
        "expandedContextHash": _sha256(expanded_bytes),
        "expandedText": expanded,
    }


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".studio-context-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def apply_context(root: Path, plan: Mapping[str, object]) -> Dict[str, object]:
    root = root.resolve()
    changes = plan.get("changes")
    if not isinstance(changes, list):
        raise ContextError("invalid context plan")

    prepared: List[tuple] = []
    for change in changes:
        if not isinstance(change, Mapping):
            raise ContextError("invalid context change")
        target = _safe_target(root, str(change.get("path", "")))
        current = target.read_bytes() if target.exists() else b""
        if _sha256(current) != change.get("before_sha256"):
            raise ContextError("context target changed after preview")
        after = str(change.get("after", "")).encode("utf-8")
        if _sha256(after) != change.get("after_sha256"):
            raise ContextError("context preview hash is invalid")
        prepared.append((target, after, str(change["path"])))

    changed: List[str] = []
    for target, payload, relative_path in prepared:
        _atomic_write(target, payload)
        changed.append(relative_path)
    return {"changed": changed}


def preview_patch(plan: Mapping[str, object]) -> str:
    chunks: List[str] = []
    for change in plan.get("changes", []):
        before = str(change["before"]).splitlines(keepends=True)
        after = str(change["after"]).splitlines(keepends=True)
        chunks.extend(
            difflib.unified_diff(
                before,
                after,
                fromfile="a/" + str(change["path"]),
                tofile="b/" + str(change["path"]),
            )
        )
    return "".join(chunks)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("project_root", type=Path)
    parser.add_argument(
        "--platform", choices=("codex", "claude", "cursor", "generic"), default="generic"
    )
    parser.add_argument("--include-claude-delta", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    plan = plan_context(
        args.project_root,
        platform=args.platform,
        include_claude_delta=args.include_claude_delta,
    )
    if args.apply:
        print(json.dumps(apply_context(args.project_root, plan), sort_keys=True))
    else:
        print(preview_patch(plan), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
