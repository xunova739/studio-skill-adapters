#!/usr/bin/env python3
"""Install one complete Studio bundle and expose its governed Skills."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple
import uuid


class LocalInstallError(RuntimeError):
    pass


SKILL_NAMES = (
    "1d-platform-dev",
    "autonomous-studio",
    "demand-discovery",
    "pm-spec",
    "spec-to-contract",
    "studio-self-improve",
    "studio-runner",
)
EXCLUDED_TOP_LEVEL = {
    ".git",
    ".codex",
    ".omc",
    ".ralph",
    ".tmp",
    "build",
    "dist",
    "htmlcov",
    "runtime",
    "runs",
    "tmp",
    "worktrees",
}
EXCLUDED_NAMES = {".DS_Store", "__pycache__", ".pytest_cache"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".log", ".pid", ".lock", ".patch"}


def _include(relative: Path) -> bool:
    if not relative.parts:
        return False
    if relative.parts[0] in EXCLUDED_TOP_LEVEL:
        return False
    if any(part in EXCLUDED_NAMES for part in relative.parts):
        return False
    if relative.parts[0] == ".studio" and relative.as_posix() != ".studio/artifact-map.json":
        return False
    if relative.name == ".env" or relative.name.startswith(".env."):
        return False
    if relative.suffix in EXCLUDED_SUFFIXES:
        return False
    if relative.as_posix().startswith("evidence/runtime/"):
        return False
    return True


def _iter_files(root: Path) -> Iterable[Tuple[Path, Path]]:
    for current, directories, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        relative_current = current_path.relative_to(root)
        directories[:] = sorted(
            name
            for name in directories
            if _include(relative_current / name)
            and not (current_path / name).is_symlink()
        )
        for name in sorted(files):
            path = current_path / name
            relative = path.relative_to(root)
            if not _include(relative):
                continue
            if path.is_symlink() or not path.is_file():
                raise LocalInstallError(
                    "Studio bundle sources must be regular files without symlinks"
                )
            yield relative, path


def _bundle_digest(root: Path) -> str:
    digest = hashlib.sha256()
    count = 0
    for relative, path in _iter_files(root):
        payload = path.read_bytes()
        digest.update(relative.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(payload).digest())
        count += 1
    if count == 0:
        raise LocalInstallError("Studio bundle has no distributable files")
    return digest.hexdigest()


def _legacy_digest(path: Path) -> str:
    if path.is_symlink():
        return hashlib.sha256(os.readlink(path).encode("utf-8")).hexdigest()
    if path.is_dir():
        return _bundle_digest(path)
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    return hashlib.sha256(b"absent").hexdigest()


def _exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _same_link(path: Path, target: Path) -> bool:
    if not path.is_symlink():
        return False
    try:
        return path.resolve(strict=True) == target.resolve(strict=True)
    except FileNotFoundError:
        return False


def _is_prior_local_link(path: Path, hub_root: Path, skill_name: str) -> bool:
    if not path.is_symlink():
        return False
    try:
        resolved = path.resolve(strict=True)
        relative = resolved.relative_to((hub_root / "bundles").resolve())
    except (FileNotFoundError, ValueError):
        return False
    return (
        len(relative.parts) == 3
        and relative.parts[0].startswith("autonomous-studio-local-")
        and relative.parts[1] == "packages"
        and relative.parts[2] == skill_name
    )


def _validate_source(source_root: Path) -> str:
    source_root = source_root.resolve()
    if not source_root.is_dir():
        raise LocalInstallError("Studio source root must be an existing directory")
    discovered = []
    for skill_file in source_root.rglob("SKILL.md"):
        relative = skill_file.relative_to(source_root)
        if _include(relative):
            discovered.append(relative.as_posix())
    expected = sorted("packages/{}/SKILL.md".format(name) for name in SKILL_NAMES)
    if sorted(discovered) != expected:
        raise LocalInstallError(
            "Studio source must expose exactly 1d-platform-dev, autonomous-studio, "
            "demand-discovery, pm-spec, spec-to-contract, studio-self-improve, "
            "and studio-runner"
        )
    for name in SKILL_NAMES:
        if not (source_root / "packages" / name / "SKILL.md").is_file():
            raise LocalInstallError("Studio source is missing a required Skill package")
    return _bundle_digest(source_root)


def plan_install(
    source_root: Path,
    hub_root: Path,
    client_skill_roots: Sequence[Path],
    explicit: bool,
) -> Dict[str, object]:
    if explicit is not True:
        raise LocalInstallError("local Studio installation requires an explicit request")
    source_root = source_root.resolve()
    hub_root = hub_root.expanduser().absolute()
    clients = [Path(path).expanduser().absolute() for path in client_skill_roots]
    if len(clients) != len(set(clients)) or not clients:
        raise LocalInstallError("client Skill roots must be non-empty and unique")
    source_digest = _validate_source(source_root)
    bundle_root = hub_root / "bundles" / (
        "autonomous-studio-local-{}".format(source_digest[:12])
    )
    desired = {
        name: bundle_root / "packages" / name for name in SKILL_NAMES
    }
    global_root = hub_root / "global"

    for client in clients:
        legacy_alias = client / "studio"
        if _exists(legacy_alias):
            raise LocalInstallError(
                "legacy studio alias must be removed or archived before installation"
            )
        for name in SKILL_NAMES:
            path = client / name
            allowed_target = global_root / name
            if _exists(path) and not (
                _same_link(path, allowed_target) or _same_link(path, desired[name])
            ):
                raise LocalInstallError(
                    "client Skill entry conflicts with the local Studio plan"
                )

    legacy = global_root / "autonomous-studio"
    if _same_link(legacy, desired["autonomous-studio"]):
        legacy_kind = "current"
        archive = None
    elif _is_prior_local_link(legacy, hub_root, "autonomous-studio"):
        legacy_kind = "prior-local"
        archive = None
    elif _exists(legacy):
        legacy_kind = "legacy"
        archive = hub_root / "archive" / (
            "autonomous-studio-company-legacy-{}".format(
                _legacy_digest(legacy)[:12]
            )
        )
        if _exists(archive):
            raise LocalInstallError("legacy Studio archive path already exists")
    else:
        legacy_kind = "absent"
        archive = None

    standalone_archives: Dict[str, str] = {}
    for name in (
        "1d-platform-dev",
        "demand-discovery",
        "pm-spec",
        "spec-to-contract",
        "studio-self-improve",
        "studio-runner",
    ):
        entry = global_root / name
        if _exists(entry) and not (
            _same_link(entry, desired[name])
            or _is_prior_local_link(entry, hub_root, name)
        ):
            if name == "spec-to-contract" and entry.is_dir() and not entry.is_symlink():
                archive_path = hub_root / "archive" / (
                    "spec-to-contract-standalone-{}".format(_legacy_digest(entry)[:12])
                )
                if _exists(archive_path):
                    raise LocalInstallError(
                        "standalone spec-to-contract archive path already exists"
                    )
                standalone_archives[name] = str(archive_path)
            else:
                raise LocalInstallError(
                    "global {} conflicts with the local plan".format(name)
                )

    return {
        "schemaVersion": 1,
        "action": "install-local-studio",
        "sourceRoot": str(source_root),
        "sourceDigest": source_digest,
        "hubRoot": str(hub_root),
        "bundleRoot": str(bundle_root),
        "globalRoot": str(global_root),
        "clientSkillRoots": [str(path) for path in clients],
        "legacyKind": legacy_kind,
        "legacyPath": str(legacy),
        "archivePath": str(archive) if archive else None,
        "standaloneArchives": standalone_archives,
    }


def _copy_bundle(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=False)
    for relative, path in _iter_files(source):
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def _atomic_symlink(path: Path, target: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / (".{}-{}".format(path.name, uuid.uuid4().hex))
    os.symlink(target, temporary)
    try:
        os.replace(temporary, path)
    finally:
        if temporary.is_symlink():
            temporary.unlink()


def apply_install(plan: Mapping[str, object]) -> Dict[str, object]:
    if plan.get("action") != "install-local-studio":
        raise LocalInstallError("invalid local Studio install preview")
    source = Path(str(plan.get("sourceRoot", ""))).resolve()
    if _validate_source(source) != plan.get("sourceDigest"):
        raise LocalInstallError("Studio source changed after preview")
    hub = Path(str(plan.get("hubRoot", "")))
    bundle = Path(str(plan.get("bundleRoot", "")))
    global_root = Path(str(plan.get("globalRoot", "")))
    clients = [Path(item) for item in plan.get("clientSkillRoots", [])]
    expected_bundle = hub / "bundles" / (
        "autonomous-studio-local-{}".format(str(plan["sourceDigest"])[:12])
    )
    if bundle != expected_bundle or global_root != hub / "global":
        raise LocalInstallError("local Studio install preview paths are invalid")

    created_bundle = False
    moved_legacy = False
    moved_standalone: List[Tuple[Path, Path]] = []
    created_links: List[Path] = []
    changed = 0
    archive = Path(str(plan["archivePath"])) if plan.get("archivePath") else None
    legacy = Path(str(plan["legacyPath"]))
    try:
        (hub / "bundles").mkdir(parents=True, exist_ok=True)
        if bundle.exists():
            if _bundle_digest(bundle) != plan["sourceDigest"]:
                raise LocalInstallError("installed Studio bundle hash has drifted")
        else:
            temporary = Path(
                tempfile.mkdtemp(prefix=".studio-bundle-", dir=hub / "bundles")
            )
            try:
                temporary.rmdir()
                _copy_bundle(source, temporary)
                if _bundle_digest(temporary) != plan["sourceDigest"]:
                    raise LocalInstallError("staged Studio bundle hash is invalid")
                os.replace(temporary, bundle)
                created_bundle = True
                changed += 1
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)

        desired = {
            name: bundle / "packages" / name for name in SKILL_NAMES
        }
        if plan.get("legacyKind") == "legacy":
            if not _exists(legacy) or archive is None:
                raise LocalInstallError("legacy Studio changed after preview")
            archive.parent.mkdir(parents=True, exist_ok=True)
            os.replace(legacy, archive)
            os.chmod(archive, 0o700, follow_symlinks=False)
            moved_legacy = True
            changed += 1

        standalone_archives = plan.get("standaloneArchives", {})
        if not isinstance(standalone_archives, Mapping):
            raise LocalInstallError("standalone archive plan is invalid")
        for name, archive_value in standalone_archives.items():
            if name != "spec-to-contract":
                raise LocalInstallError("unsupported standalone Studio entry")
            entry = global_root / name
            archive_path = Path(str(archive_value))
            if not entry.is_dir() or entry.is_symlink() or _exists(archive_path):
                raise LocalInstallError("standalone Studio entry changed after preview")
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(entry, archive_path)
            os.chmod(archive_path, 0o700, follow_symlinks=False)
            moved_standalone.append((entry, archive_path))
            changed += 1

        for name in SKILL_NAMES:
            entry = global_root / name
            if not _same_link(entry, desired[name]):
                if _exists(entry) and not (
                    _is_prior_local_link(entry, hub, name)
                ):
                    raise LocalInstallError("global Studio entry changed after preview")
                _atomic_symlink(entry, desired[name])
                created_links.append(entry)
                changed += 1

        for client in clients:
            for name in SKILL_NAMES:
                entry = client / name
                target = global_root / name
                if _same_link(entry, target) or _same_link(entry, desired[name]):
                    continue
                if _exists(entry):
                    raise LocalInstallError("client Studio entry changed after preview")
                _atomic_symlink(entry, target)
                created_links.append(entry)
                changed += 1

        return {
            "changed": changed,
            "bundleRoot": str(bundle),
            "archivePath": str(archive) if moved_legacy else None,
            "skills": list(SKILL_NAMES),
        }
    except Exception:
        for path in reversed(created_links):
            if path.is_symlink():
                path.unlink()
        for entry, archive_path in reversed(moved_standalone):
            if _exists(archive_path) and not _exists(entry):
                os.replace(archive_path, entry)
        if moved_legacy and archive is not None and _exists(archive) and not _exists(legacy):
            os.replace(archive, legacy)
        if created_bundle and bundle.exists():
            shutil.rmtree(bundle)
        raise


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--hub-root", type=Path, required=True)
    parser.add_argument("--client-skills", type=Path, action="append", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    plan = plan_install(
        args.source,
        args.hub_root,
        args.client_skills,
        explicit=True,
    )
    result = apply_install(plan) if args.apply else plan
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
