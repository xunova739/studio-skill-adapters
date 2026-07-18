#!/usr/bin/env python3
"""Check the closed, installable Skill distribution without third-party YAML."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
from typing import Dict, List


FRONTMATTER_KEY = re.compile(r"^([A-Za-z0-9_-]+):(?:\s*(.*))?$")
MARKDOWN_LINK = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
ABSOLUTE_PATH = re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\\\)")
FORBIDDEN_PARTS = {
    "git-sessions",
    "intent-sources",
    ".opt-saved-patches",
    "runner-exec",
}


def read_frontmatter(path: Path) -> Dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---":
        raise ValueError("SKILL.md is missing opening frontmatter")
    try:
        end = lines.index("---", 1)
    except ValueError as error:
        raise ValueError("SKILL.md is missing closing frontmatter") from error

    result: Dict[str, str] = {}
    active = None
    for line in lines[1:end]:
        match = FRONTMATTER_KEY.match(line)
        if match:
            active = match.group(1)
            value = (match.group(2) or "").strip()
            if value in {"|", ">"}:
                value = ""
            result[active] = value.strip("\"'")
        elif active and line.startswith((" ", "\t")):
            continuation = line.strip()
            if continuation:
                result[active] = (result[active] + " " + continuation).strip()
        elif line.strip():
            raise ValueError("unsupported frontmatter syntax")
    return result


def _reference_errors(skill_root: Path) -> List[str]:
    errors: List[str] = []
    for markdown in skill_root.rglob("*.md"):
        text = markdown.read_text(encoding="utf-8")
        for target in MARKDOWN_LINK.findall(text):
            clean = target.split("#", 1)[0]
            if not clean or clean.startswith(("http://", "https://", "mailto:")):
                continue
            resolved = (markdown.parent / clean).resolve()
            try:
                resolved.relative_to(skill_root.resolve())
            except ValueError:
                errors.append(
                    "{} references outside its Skill package".format(
                        markdown.relative_to(skill_root)
                    )
                )
                continue
            if not resolved.exists():
                errors.append(
                    "{} has missing reference {}".format(
                        markdown.relative_to(skill_root), clean
                    )
                )
    return errors


def check_distribution(repo_root: Path) -> Dict[str, object]:
    packages = repo_root / "packages"
    errors: List[str] = []
    skill_names: List[str] = []
    if not packages.is_dir():
        return {"skill_names": [], "errors": ["packages directory is missing"]}

    skill_roots = sorted(
        path for path in packages.iterdir() if (path / "SKILL.md").is_file()
    )
    for skill_root in skill_roots:
        skill_file = skill_root / "SKILL.md"
        try:
            metadata = read_frontmatter(skill_file)
        except ValueError as error:
            errors.append("{}: {}".format(skill_root.name, error))
            continue
        name = metadata.get("name", "")
        skill_names.append(name)
        if set(metadata) != {"name", "description"}:
            errors.append("{} has non-standard frontmatter".format(skill_root.name))
        if name != skill_root.name:
            errors.append("{} name does not match directory".format(skill_root.name))
        if not metadata.get("description"):
            errors.append("{} has empty description".format(skill_root.name))
        if len(skill_file.read_text(encoding="utf-8").splitlines()) > 200:
            errors.append("{} SKILL.md exceeds 200 lines".format(skill_root.name))
        if not (skill_root / "agents" / "openai.yaml").is_file():
            errors.append("{} is missing agents/openai.yaml".format(skill_root.name))
        errors.extend(
            "{}: {}".format(skill_root.name, item)
            for item in _reference_errors(skill_root)
        )

        for path in skill_root.rglob("*"):
            relative = path.relative_to(skill_root)
            if any(part in FORBIDDEN_PARTS for part in relative.parts):
                errors.append("{} contains forbidden path {}".format(name, relative))
            if path.is_file():
                payload = path.read_bytes()
                if b"\0" not in payload[:4096]:
                    text = payload.decode("utf-8", errors="ignore")
                    if ABSOLUTE_PATH.search(text):
                        errors.append(
                            "{} contains a personal absolute path in {}".format(
                                name, relative
                            )
                        )

    if len(skill_names) != len(set(skill_names)):
        errors.append("Skill names are not unique")
    return {"skill_names": skill_names, "errors": sorted(set(errors))}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo_root", type=Path, nargs="?", default=Path.cwd())
    args = parser.parse_args()
    report = check_distribution(args.repo_root.resolve())
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if not report["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
