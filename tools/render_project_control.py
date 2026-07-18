#!/usr/bin/env python3
"""Render Project Control indexes from immutable record files."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import tempfile
from typing import Dict, List, Tuple


HEADING = re.compile(r"^#\s+([A-Z]+-[A-Za-z0-9-]+)\s+[—-]\s+(.+)$")
STATE = re.compile(r"^State:\s*(\S+)\s*$", re.MULTILINE)


def _records(root: Path, directory: str, prefix: str) -> List[Tuple[str, str, str]]:
    records: List[Tuple[str, str, str]] = []
    source = root / directory
    if not source.exists():
        return records
    for path in sorted(source.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        first = text.splitlines()[0] if text.splitlines() else ""
        match = HEADING.match(first)
        if not match or not match.group(1).startswith(prefix):
            continue
        state = STATE.search(text)
        records.append(
            (
                match.group(1),
                match.group(2).strip(),
                state.group(1) if state else "recorded",
            )
        )
    return records


def _table(title: str, records: List[Tuple[str, str, str]]) -> str:
    lines = [
        "<!-- generated projection; do not edit -->",
        "# " + title,
        "",
        "| ID | Title | State |",
        "|---|---|---|",
    ]
    if records:
        lines.extend("| {} | {} | {} |".format(*record) for record in records)
    else:
        lines.append("| none | none | none |")
    return "\n".join(lines) + "\n"


def render_indexes(root: Path) -> Dict[str, str]:
    return {
        "change-index.md": _table(
            "Change Index", _records(root, "changes", "CHG-")
        ),
        "bug-index.md": _table("Bug Index", _records(root, "bugs", "BUG-")),
        "decision-log.md": _table(
            "Decision Log", _records(root, "decisions", "DEC-")
        ),
    }


def _atomic_write(path: Path, payload: str) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=".control-index-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("project_control", type=Path)
    args = parser.parse_args()
    for relative, content in render_indexes(args.project_control).items():
        _atomic_write(args.project_control / relative, content)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
