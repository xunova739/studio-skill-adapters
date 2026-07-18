#!/usr/bin/env python3
"""Report only secret-risk paths, rule categories, and counts."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple


MAX_FILE_SIZE = 5 * 1024 * 1024
EXCLUDED_COMPONENTS = frozenset({".git"})

CONTENT_RULES = {
    "private-key-material": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.IGNORECASE
    ),
    "bearer-authorization": re.compile(
        r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE
    ),
    "credential-assignment": re.compile(
        r"\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret|password|auth[_-]?ticket)"
        r"\s*[:=]\s*[\"']?[^\s\"'{}<>]{8,}",
        re.IGNORECASE,
    ),
    "credential-url": re.compile(r"https?://[^\s/:@]+:[^\s/@]+@", re.IGNORECASE),
    "environment-value-in-url": re.compile(
        r"https?://[^\s]*(?:\$\{?[A-Z_][A-Z0-9_]*\}?|os\.environ|getenv)",
        re.IGNORECASE,
    ),
    "provider-key-prefix": re.compile(
        r"\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{20,})"
    ),
}


def _path_categories(relative_path: str) -> List[str]:
    lowered = relative_path.lower()
    categories: List[str] = []
    if (
        "/.claude/audits/" in "/" + lowered
        or "/.claude/archive/" in "/" + lowered
        or "/.claude/research/" in "/" + lowered
        or "/.claude/decisions/case-" in "/" + lowered
    ):
        categories.append("sensitive-history-path")
    if "/planning/intent-sources/" in "/" + lowered:
        categories.append("intent-source-path")
    name = Path(relative_path).name.lower()
    if (
        name.endswith((".log", ".pid", ".lock", ".patch"))
        or "checkpoint" in name
        or "session" in lowered
        or name in {"audit-cycle-state.json", "audit-events.jsonl"}
    ):
        categories.append("runtime-artifact-path")
    if "/home/" in "/" + lowered or lowered.startswith("home/"):
        categories.append("environment-snapshot-path")
    return categories


def _iter_files(root: Path) -> Iterable[Path]:
    for current, directories, files in os.walk(root, followlinks=False):
        directories[:] = sorted(
            name for name in directories if name not in EXCLUDED_COMPONENTS
        )
        current_path = Path(current)
        for name in sorted(files):
            path = current_path / name
            if not path.is_symlink():
                yield path


def _scan_content(path: Path) -> Tuple[Mapping[str, int], str]:
    size = path.stat().st_size
    if size > MAX_FILE_SIZE:
        return {}, "large"
    payload = path.read_bytes()
    if b"\0" in payload[:4096]:
        return {}, "binary"
    text = payload.decode("utf-8", errors="ignore")
    return {
        category: len(pattern.findall(text))
        for category, pattern in CONTENT_RULES.items()
        if pattern.search(text)
    }, "scanned"


def scan_tree(root: Path) -> Dict[str, object]:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError("source must be an existing directory")

    findings: List[Dict[str, object]] = []
    scanned_files = 0
    skipped_binary = 0
    skipped_large = 0

    for path in _iter_files(root):
        relative = path.relative_to(root).as_posix()
        counts: Dict[str, int] = {
            category: 1 for category in _path_categories(relative)
        }
        content_counts, state = _scan_content(path)
        if state == "binary":
            skipped_binary += 1
        elif state == "large":
            skipped_large += 1
        else:
            scanned_files += 1
        for category, count in content_counts.items():
            counts[category] = counts.get(category, 0) + count
        if counts:
            findings.append(
                {
                    "path": relative,
                    "categories": [
                        {"category": category, "count": counts[category]}
                        for category in sorted(counts)
                    ],
                }
            )

    findings.sort(key=lambda item: str(item["path"]))
    return {
        "schema_version": 1,
        "scanned_files": scanned_files,
        "skipped_binary_files": skipped_binary,
        "skipped_large_files": skipped_large,
        "files_with_findings": len(findings),
        "finding_count": sum(
            int(category["count"])
            for finding in findings
            for category in finding["categories"]
        ),
        "findings": findings,
        "report_contract": "paths-categories-counts-only",
    }


def _parse_sources(values: Sequence[str]) -> List[Tuple[str, Path]]:
    result: List[Tuple[str, Path]] = []
    seen = set()
    for value in values:
        if "=" not in value:
            raise ValueError("each source must use label=path")
        label, raw_path = value.split("=", 1)
        if not label or label in seen:
            raise ValueError("source labels must be non-empty and unique")
        seen.add(label)
        result.append((label, Path(raw_path)))
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", action="append", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    report = {
        "schema_version": 1,
        "sources": {
            label: scan_tree(path) for label, path in _parse_sources(args.source)
        },
    }
    serialized = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
