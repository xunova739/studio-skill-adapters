#!/usr/bin/env python3
"""Reverse-map a change to its consumers and independently check the review scope.

No source, test or configured command is executed. A pass is a coverage check only.
"""
import argparse
import ast
from collections import defaultdict, deque
from fnmatch import fnmatchcase
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import sys
from urllib.parse import unquote

from contract_tool import (
    ContractError, _atomic_write, _catalog, _index, _load_json, _project_file,
    _safe_relative, _string_list,
)

SKIP = {".git", ".hg", ".svn", ".codex", "node_modules", ".venv", "__pycache__",
        "dist", "build", "coverage", ".next", ".cache", ".test-build"}
JS = (".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
READABLE = {*JS, ".py", ".html", ".htm", ".css", ".md", ".mdx", ".vue", ".svelte"}
IMPORT = re.compile(
    r"""(?:\b(?:from|import|require|readFileSync|readFile|URL)\s*\(?\s*|\b(?:src|href)\s*=\s*|@import\s*)["']([^"'\n]+)["']"""
)
LINK = re.compile(r"""(?:\]\(|url\()\s*['"]?([^'")\s]+)""")
QUALIFIED = re.compile(r"^[a-z][a-z0-9+.-]*:|^//", re.I)


def git_files(root, base):
    def git(*args):
        return subprocess.run(
            ["git", "-C", str(root), "-c", "core.fsmonitor=false", *args], capture_output=True, check=True, timeout=30
        ).stdout
    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").strip())).resolve() != root:
        raise ValueError("--root must be the Git top level")
    rev = git("rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").strip().decode()
    paths = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", rev, "--")
    paths += git("ls-files", "--others", "--exclude-standard", "-z")
    return {os.fsdecode(path) for path in paths.split(b"\0") if path}, rev


def inventory(root):
    for base, children, names in os.walk(root):
        directory = Path(base)
        children[:] = [n for n in children if n not in SKIP and not (directory/n).is_symlink()]
        for name in names:
            path = directory / name
            if (name != ".env" and not name.startswith(".env.") and not path.is_symlink()
                    and path.is_file()):
                yield path.relative_to(root).as_posix()


def imports(path, text, issues):
    """Yield project-relative candidates, never open paths mentioned in source."""
    directory = posixpath.dirname(path)
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            issues.append(f"Python parse failed: {path}")
            return
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield alias.name.replace(".", "/")
            elif isinstance(node, ast.ImportFrom):
                base = posixpath.join(directory, *[".."] * (node.level - 1)) if node.level else ""
                name = posixpath.join(base, (node.module or "").replace(".", "/"))
                if node.module:
                    yield name
                for alias in node.names:
                    yield posixpath.join(name, alias.name)
        return
    refs = IMPORT.findall(text) + LINK.findall(text)
    for ref in refs:
        if QUALIFIED.match(ref):
            continue
        ref = unquote(re.split("[?#]", ref, maxsplit=1)[0])
        if ref.startswith("@/"):
            yield "src/" + ref[2:]
        elif ref.startswith("/"):
            yield ref[1:]
            yield "public/" + ref[1:]
        elif ref:
            yield posixpath.join(directory, ref)
            yield ref


def reverse_graph(root, existing, universe, issues):
    reverse = defaultdict(set)
    for path in sorted(existing):
        if PurePosixPath(path).suffix.lower() not in READABLE:
            continue
        try:
            text = (root / path).read_text(encoding="utf-8-sig")
        except (UnicodeError, OSError):
            issues.append(f"cannot inspect {path}")
            continue
        for ref in imports(path, text, issues):
            base = posixpath.normpath(ref)
            if base.startswith("../") or base.startswith("/"):
                continue
            suffixes = (".py", "/__init__.py") if path.endswith(".py") else JS
            for prefix in (base, base + "/index"):
                for suffix in ("", *suffixes):
                    candidate = prefix + suffix
                    if candidate in universe and candidate != path:
                        reverse[candidate].add(path)
    return reverse


def matches(paths, patterns):
    return {p for p in paths if any(fnmatchcase(p, rule) for rule in patterns)}


def evidence(modules, affected, existing, actions, issues):
    claims = defaultdict(list)
    for key, action in (actions or {}).items():
        if action.get("status") != "approved":
            continue
        rows = action.get("impact", [])
        if not isinstance(rows, list):
            raise ValueError(f"{key}.impact must be an array")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("moduleId"), str):
                raise ValueError(f"{key}: invalid impact entry")
            mid = row["moduleId"]
            if mid not in modules or modules[mid]["status"] != "active":
                issues.append(f"{key}: unknown or retired module {mid}")
            claims[mid].append((key, row))
    requirements = {}
    for mid in sorted(affected):
        mod = modules[mid]
        expected = {}
        for field in ("tests", "docs"):
            patterns = mod.get(field, [])
            expected[field] = sorted(matches(existing, patterns))
            for pattern in patterns:
                if not matches(existing, [pattern]):
                    issues.append(f"{mid}: missing {field} file {pattern}")
        requirements[mid] = expected
        if not expected["tests"]:
            issues.append(f"{mid}: no registered regression test")
        if set(expected["tests"]) & (matches(existing, mod.get("files", [])) | set(expected["docs"])):
            issues.append(f"{mid}: test must be distinct from product and document sources")
        if actions is None:
            continue
        if not claims[mid]:
            issues.append(f"{mid}: missing impact review on approved action")
        for key, row in claims[mid]:
            assertion = row.get("assertion")
            if not isinstance(assertion, str) or not assertion.strip():
                issues.append(f"{key}/{mid}: missing regression assertion")
            for field, paths in expected.items():
                given = set(_string_list(row.get(field, []), field, paths=True))
                if set(paths) != given:
                    issues.append(f"{key}/{mid}: {field} mismatch {sorted(set(paths)^given)}")
    return requirements


def inspect(args):
    root = args.root.resolve(strict=True)
    flow = _load_json(_project_file(root, args.flow, "flow")) if args.flow else {}
    source = args.modules or flow.get("moduleSource")
    if not isinstance(source, str):
        raise ValueError("missing project moduleSource")
    source = _safe_relative(source, "moduleSource")
    catalog = _load_json(_project_file(root, source, "modules"))
    modules = _catalog(catalog.get("modules"))
    if args.changed:
        changed = {x for group in args.changed for x in group}
        revision = None
    else:
        changed, revision = git_files(root, args.base or "HEAD")
    for path in changed:
        if _project_file(root, path, "changed file").is_dir():
            raise ValueError(f"expected a file, got directory {path}")
    changed = {_safe_relative(path, "changed file") for path in changed}
    existing = set(inventory(root))
    issues = []
    if not changed:
        issues.append("no changed files to review")
    if revision is None and changed - existing:
        issues.append("explicit path missing or excluded; use Git diff to verify deletions")
    reverse = reverse_graph(root, existing, existing | changed, issues)
    paths = set(changed)
    pending = deque(sorted(changed))
    via = {}
    while pending:
        path = pending.popleft()
        for consumer in sorted(reverse.get(path, set()) - paths):
            paths.add(consumer)
            via[consumer] = path
            pending.append(consumer)
    affected = {}
    mapped: set[str] = set()
    for key, module in modules.items():
        patterns = []
        for field in ("files", "docs", "tests"):
            patterns.extend(_string_list(module.get(field, []), field, paths=True))
        found = matches(paths, patterns)
        if found:
            if module["status"] == "retired":
                issues.append(f"{key}: retired module affected")
            affected[key] = sorted(found)
            mapped.update(found)
    if paths - mapped:
        issues.append("unmapped dependencies need review")
    actions = _index(flow.get("actions"), "actions") if args.flow else None
    if args.action:
        if not actions or args.action not in actions:
            raise ValueError("--action requires a known action in --flow")
        actions = {args.action: actions[args.action]}
    required = evidence(modules, affected, existing, actions, issues)
    tracked = paths | {source}
    if args.flow:
        tracked.add(args.flow)
    for fields in required.values():
        for values in fields.values():
            tracked.update(values)
    hashes = {k: sha256((root/k).read_bytes()).hexdigest() if k in existing else None
              for k in sorted(tracked)}
    report = {
        "mode": "coverage" if args.flow else "discovery",
        "base": revision, "action": args.action, "changedFiles": sorted(changed), "consumers": sorted(via),
        "via": via, "affectedModules": sorted(affected), "moduleFiles": affected,
        "unmapped": sorted(paths - mapped), "required": required, "sourceHashes": hashes,
        "issues": issues,
    }
    if args.verify:
        saved = _load_json(_project_file(root, args.verify, "previous report"))
        if saved != report:
            issues.append("stale impact report; recalculate scope and recheck affected tests")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--modules", help="discover affected modules only")
    mode.add_argument("--flow", help="check current impact claims")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", help="Git revision to compare with the working tree (default HEAD)")
    source.add_argument("--changed", nargs="+", action="append", help="explicit project-relative paths")
    parser.add_argument("--action", help="check only claims belonging to one approved action")
    parser.add_argument("--verify", help="compare against a previous project-relative report")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = inspect(args)
        if args.output:
            _atomic_write(args.output, report)
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return 1 if report["issues"] else 0
    except (ContractError, ValueError, OSError, subprocess.SubprocessError) as err:
        print(json.dumps({"error": str(err)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
