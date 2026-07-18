#!/usr/bin/env python3
"""Create and verify content-only source baselines without copying source data."""

from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Dict, Iterable, List, Mapping, MutableMapping, Sequence, Tuple


EXCLUDED_COMPONENTS = frozenset({".git"})
STRICT_DONOR_LABELS = ("installed-version", "new-snapshot", "ralph-provider")
RECRUITING_SOURCE_LABEL = "recruiting-case"
ALLOWED_RECRUITING_DRIFT_ROOTS = frozenset({".omc", ".omx"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_OID_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


def _iter_paths(root: Path) -> Iterable[Path]:
    for current, directories, files in os.walk(root, followlinks=False):
        directories[:] = sorted(
            name for name in directories if name not in EXCLUDED_COMPONENTS
        )
        current_path = Path(current)
        for name in sorted(files):
            yield current_path / name
        for name in sorted(directories):
            candidate = current_path / name
            if candidate.is_symlink():
                yield candidate


def _hash_regular_file(path: Path) -> Tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


def _entry(root: Path, path: Path) -> Dict[str, object]:
    relative = path.relative_to(root).as_posix()
    if path.is_symlink():
        target = os.readlink(path)
        payload = target.encode("utf-8", errors="surrogateescape")
        return {
            "path": relative,
            "type": "symlink",
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
    sha256, size = _hash_regular_file(path)
    return {
        "path": relative,
        "type": "file",
        "size": size,
        "sha256": sha256,
    }


def _aggregate_entries(entries: Sequence[Mapping[str, object]]) -> Dict[str, object]:
    aggregate = hashlib.sha256()
    total_size = 0
    for item in entries:
        total_size += int(item["size"])
        aggregate.update(str(item["path"]).encode("utf-8", errors="surrogateescape"))
        aggregate.update(b"\0")
        aggregate.update(str(item["type"]).encode("ascii"))
        aggregate.update(b"\0")
        aggregate.update(str(item["size"]).encode("ascii"))
        aggregate.update(b"\0")
        aggregate.update(str(item["sha256"]).encode("ascii"))
        aggregate.update(b"\n")
    return {
        "file_count": len(entries),
        "total_size": total_size,
        "aggregate_sha256": aggregate.hexdigest(),
        "excluded_components": sorted(EXCLUDED_COMPONENTS),
    }


def snapshot_directory(root: Path, include_manifest: bool = False) -> Dict[str, object]:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError("source must be an existing directory")

    entries = [_entry(root, path) for path in _iter_paths(root)]
    entries.sort(key=lambda item: str(item["path"]))

    result = _aggregate_entries(entries)
    if include_manifest:
        result["manifest"] = entries
    return result


def compare_snapshot(
    expected: Mapping[str, object], actual: Mapping[str, object]
) -> Dict[str, object]:
    expected_manifest = {
        str(item["path"]): item
        for item in expected.get("manifest", [])
        if isinstance(item, Mapping)
    }
    actual_manifest = {
        str(item["path"]): item
        for item in actual.get("manifest", [])
        if isinstance(item, Mapping)
    }

    changed_paths: List[str] = []
    if expected_manifest or actual_manifest:
        for path in sorted(set(expected_manifest) | set(actual_manifest)):
            if expected_manifest.get(path) != actual_manifest.get(path):
                changed_paths.append(path)

    matches = (
        expected.get("file_count") == actual.get("file_count")
        and expected.get("total_size") == actual.get("total_size")
        and expected.get("aggregate_sha256") == actual.get("aggregate_sha256")
        and not changed_paths
    )
    return {"matches": matches, "changed_paths": changed_paths}


def _manifest(snapshot: Mapping[str, object], label: str) -> List[Mapping[str, object]]:
    value = snapshot.get("manifest")
    if not isinstance(value, list):
        raise ValueError(f"{label} requires a full manifest")
    entries: List[Mapping[str, object]] = []
    seen = set()
    for index, item in enumerate(value):
        if not isinstance(item, Mapping) or set(item) != {"path", "type", "size", "sha256"}:
            raise ValueError(f"{label}.manifest[{index}] is malformed")
        path = item["path"]
        if (
            not isinstance(path, str)
            or not path
            or path.startswith("/")
            or "\\" in path
            or any(part in {"", ".", ".."} for part in path.split("/"))
            or path in seen
        ):
            raise ValueError(f"{label}.manifest contains an unsafe or duplicate path")
        if item["type"] not in {"file", "symlink"}:
            raise ValueError(f"{label}.manifest contains an unsupported entry type")
        if isinstance(item["size"], bool) or not isinstance(item["size"], int) or item["size"] < 0:
            raise ValueError(f"{label}.manifest contains an invalid size")
        if not isinstance(item["sha256"], str) or not _SHA256_RE.fullmatch(item["sha256"]):
            raise ValueError(f"{label}.manifest contains an invalid digest")
        seen.add(path)
        entries.append(dict(item))
    if [str(item["path"]) for item in entries] != sorted(seen):
        raise ValueError(f"{label}.manifest must be sorted")
    return entries


def _filtered_snapshot(
    snapshot: Mapping[str, object], *, excluded_roots: Sequence[str], label: str
) -> Dict[str, object]:
    roots = set(excluded_roots)
    entries = [
        item
        for item in _manifest(snapshot, label)
        if str(item["path"]).split("/", 1)[0] not in roots
    ]
    result = _aggregate_entries(entries)
    result["manifest"] = entries
    return result


def _required_source_maps(
    baseline: Mapping[str, object], actual_snapshots: Mapping[str, object]
) -> Tuple[Mapping[str, object], Mapping[str, object]]:
    baseline_sources = baseline.get("sources")
    if not isinstance(baseline_sources, Mapping):
        raise ValueError("baseline does not contain a sources mapping")
    required = set(STRICT_DONOR_LABELS) | {RECRUITING_SOURCE_LABEL}
    if set(baseline_sources) != required or set(actual_snapshots) != required:
        raise ValueError("release source evidence requires the exact four source labels")
    if any(not isinstance(baseline_sources[label], Mapping) for label in required):
        raise ValueError("baseline contains a malformed source snapshot")
    if any(not isinstance(actual_snapshots[label], Mapping) for label in required):
        raise ValueError("actual snapshots contain a malformed source snapshot")
    return baseline_sources, actual_snapshots


def _git_observation(value: Mapping[str, object]) -> Dict[str, object]:
    fields = {
        "baselineCommit",
        "baselineCutoffEpoch",
        "headCommitEpoch",
        "latestReflogEpoch",
        "headBefore",
        "headAfter",
        "reflogTipBefore",
        "reflogTipAfter",
        "trackedWorktreeClean",
        "indexClean",
        "headProductHash",
        "worktreeProductHash",
        "changedSinceBaselineRoots",
    }
    if not isinstance(value, Mapping) or set(value) != fields:
        raise ValueError("recruiting Git observation has an invalid shape")
    result = dict(value)
    for field in ("headBefore", "headAfter", "reflogTipBefore", "reflogTipAfter"):
        if not isinstance(result[field], str) or not _GIT_OID_RE.fullmatch(result[field]):
            raise ValueError(f"recruiting Git observation {field} is invalid")
    for field in ("trackedWorktreeClean", "indexClean"):
        if not isinstance(result[field], bool):
            raise ValueError(f"recruiting Git observation {field} must be boolean")
    if not isinstance(result["baselineCommit"], str) or not _GIT_OID_RE.fullmatch(
        result["baselineCommit"]
    ):
        raise ValueError("recruiting Git observation baselineCommit is invalid")
    for field in ("baselineCutoffEpoch", "headCommitEpoch", "latestReflogEpoch"):
        if isinstance(result[field], bool) or not isinstance(result[field], int) or result[field] < 0:
            raise ValueError(f"recruiting Git observation {field} is invalid")
    if (
        result["headCommitEpoch"] > result["baselineCutoffEpoch"]
        or result["latestReflogEpoch"] > result["baselineCutoffEpoch"]
    ):
        raise ValueError("recruiting Git activity is newer than the frozen baseline")
    for field in ("headProductHash", "worktreeProductHash"):
        if not isinstance(result[field], str) or not _SHA256_RE.fullmatch(result[field]):
            raise ValueError(f"recruiting Git observation {field} is invalid")
    roots = result["changedSinceBaselineRoots"]
    if (
        not isinstance(roots, list)
        or roots != sorted(set(roots))
        or any(not isinstance(root, str) or not root for root in roots)
    ):
        raise ValueError("recruiting Git observation drift roots are invalid")
    return result


def build_release_source_evidence(
    baseline: Mapping[str, object],
    actual_snapshots: Mapping[str, object],
    recruiting_git_observation: Mapping[str, object],
) -> Dict[str, object]:
    """Build path-neutral machine evidence for the four read-only sources."""

    baseline_sources, actual_sources = _required_source_maps(baseline, actual_snapshots)
    strict_donors: MutableMapping[str, object] = {}
    strict_pass = True
    for label in STRICT_DONOR_LABELS:
        expected = baseline_sources[label]
        actual = actual_sources[label]
        comparison = compare_snapshot(expected, actual)
        matches = bool(comparison["matches"])
        strict_pass = strict_pass and matches
        strict_donors[label] = {
            "strictAggregateMatch": matches,
            "expectedAggregateSha256": expected.get("aggregate_sha256"),
            "actualAggregateSha256": actual.get("aggregate_sha256"),
            "expectedFileCount": expected.get("file_count"),
            "actualFileCount": actual.get("file_count"),
            "expectedTotalSize": expected.get("total_size"),
            "actualTotalSize": actual.get("total_size"),
        }

    expected_recruiting = baseline_sources[RECRUITING_SOURCE_LABEL]
    actual_recruiting = actual_sources[RECRUITING_SOURCE_LABEL]
    full_comparison = compare_snapshot(expected_recruiting, actual_recruiting)
    observation = _git_observation(recruiting_git_observation)
    if isinstance(expected_recruiting.get("manifest"), list) and isinstance(
        actual_recruiting.get("manifest"), list
    ):
        expected_product = _filtered_snapshot(
            expected_recruiting,
            excluded_roots=sorted(ALLOWED_RECRUITING_DRIFT_ROOTS),
            label="baseline recruiting source",
        )
        actual_product = _filtered_snapshot(
            actual_recruiting,
            excluded_roots=sorted(ALLOWED_RECRUITING_DRIFT_ROOTS),
            label="actual recruiting source",
        )
        product_comparison = compare_snapshot(expected_product, actual_product)
        changed_paths = list(full_comparison["changed_paths"])
        drift_roots = sorted({path.split("/", 1)[0] for path in changed_paths})
        expected_product_hash = expected_product["aggregate_sha256"]
        actual_product_hash = actual_product["aggregate_sha256"]
        product_method = "manifest-excluding-runtime"
    elif "manifest" not in expected_recruiting and "manifest" not in actual_recruiting:
        expected_product_hash = observation["headProductHash"]
        actual_product_hash = observation["worktreeProductHash"]
        product_comparison = {"matches": expected_product_hash == actual_product_hash}
        drift_roots = list(observation["changedSinceBaselineRoots"])
        product_method = "stable-git-tracked-tree"
    else:
        raise ValueError("recruiting baseline and actual manifest modes differ")
    drift_roots_allowed = set(drift_roots) <= ALLOWED_RECRUITING_DRIFT_ROOTS
    full_match = bool(full_comparison["matches"])
    drift_shape_consistent = (full_match and not drift_roots) or (
        not full_match and bool(drift_roots)
    )

    head_stable = observation["headBefore"] == observation["headAfter"]
    reflog_stable = observation["reflogTipBefore"] == observation["reflogTipAfter"]
    product_pass = bool(product_comparison["matches"])
    recruiting_pass = all(
        (
            product_pass,
            drift_roots_allowed,
            drift_shape_consistent,
            head_stable,
            reflog_stable,
            observation["trackedWorktreeClean"],
            observation["indexClean"],
        )
    )
    recruiting = {
        "strictAggregateMatch": False,
        "fullAggregateMatch": full_match,
        "expectedFullAggregateSha256": expected_recruiting.get("aggregate_sha256"),
        "actualFullAggregateSha256": actual_recruiting.get("aggregate_sha256"),
        "productSourceMethod": product_method,
        "productSourceIntegrity": "PASS" if product_pass else "FAIL",
        "expectedProductAggregateSha256": expected_product_hash,
        "actualProductAggregateSha256": actual_product_hash,
        "baselineCommit": observation["baselineCommit"],
        "baselineCutoffEpoch": observation["baselineCutoffEpoch"],
        "headCommitEpoch": observation["headCommitEpoch"],
        "latestReflogEpoch": observation["latestReflogEpoch"],
        "headBefore": observation["headBefore"],
        "headAfter": observation["headAfter"],
        "headStable": head_stable,
        "reflogTipBefore": observation["reflogTipBefore"],
        "reflogTipAfter": observation["reflogTipAfter"],
        "reflogStable": reflog_stable,
        "trackedWorktreeClean": observation["trackedWorktreeClean"],
        "indexClean": observation["indexClean"],
        "driftRoots": drift_roots,
    }
    report = {
        "schemaVersion": 1,
        "evidenceType": "source-baseline-integrity",
        "status": "PASS" if strict_pass and recruiting_pass else "FAIL",
        "strictDonors": dict(strict_donors),
        "recruitingCase": recruiting,
    }
    if report["status"] == "PASS":
        validate_release_source_evidence(report)
    return report


def validate_release_source_evidence(value: Mapping[str, object]) -> Dict[str, object]:
    """Reject a self-declared PASS unless every machine field proves it."""

    top_fields = {
        "schemaVersion",
        "evidenceType",
        "status",
        "strictDonors",
        "recruitingCase",
    }
    if not isinstance(value, Mapping) or set(value) != top_fields:
        raise ValueError("release source evidence has an invalid shape")
    if value["schemaVersion"] != 1 or isinstance(value["schemaVersion"], bool):
        raise ValueError("release source evidence schemaVersion must be 1")
    if value["evidenceType"] != "source-baseline-integrity":
        raise ValueError("release source evidence type is invalid")
    if value["status"] != "PASS":
        raise ValueError("release source evidence status must be PASS")

    strict = value["strictDonors"]
    if not isinstance(strict, Mapping) or set(strict) != set(STRICT_DONOR_LABELS):
        raise ValueError("release source evidence requires exactly three strict donors")
    strict_fields = {
        "strictAggregateMatch",
        "expectedAggregateSha256",
        "actualAggregateSha256",
        "expectedFileCount",
        "actualFileCount",
        "expectedTotalSize",
        "actualTotalSize",
    }
    for label in STRICT_DONOR_LABELS:
        donor = strict[label]
        if not isinstance(donor, Mapping) or set(donor) != strict_fields:
            raise ValueError(f"strict donor {label} has an invalid shape")
        if donor["strictAggregateMatch"] is not True:
            raise ValueError(f"strict donor {label} did not match")
        expected_digest = donor["expectedAggregateSha256"]
        actual_digest = donor["actualAggregateSha256"]
        if (
            not isinstance(expected_digest, str)
            or not _SHA256_RE.fullmatch(expected_digest)
            or actual_digest != expected_digest
        ):
            raise ValueError(f"strict donor {label} aggregate digest is not equal")
        for expected_field, actual_field in (
            ("expectedFileCount", "actualFileCount"),
            ("expectedTotalSize", "actualTotalSize"),
        ):
            expected_number = donor[expected_field]
            if (
                isinstance(expected_number, bool)
                or not isinstance(expected_number, int)
                or expected_number < 0
                or donor[actual_field] != expected_number
            ):
                raise ValueError(f"strict donor {label} size/count is not equal")

    recruiting = value["recruitingCase"]
    recruiting_fields = {
        "strictAggregateMatch",
        "fullAggregateMatch",
        "expectedFullAggregateSha256",
        "actualFullAggregateSha256",
        "productSourceMethod",
        "productSourceIntegrity",
        "expectedProductAggregateSha256",
        "actualProductAggregateSha256",
        "baselineCommit",
        "baselineCutoffEpoch",
        "headCommitEpoch",
        "latestReflogEpoch",
        "headBefore",
        "headAfter",
        "headStable",
        "reflogTipBefore",
        "reflogTipAfter",
        "reflogStable",
        "trackedWorktreeClean",
        "indexClean",
        "driftRoots",
    }
    if not isinstance(recruiting, Mapping) or set(recruiting) != recruiting_fields:
        raise ValueError("recruiting source evidence has an invalid shape")
    if recruiting["strictAggregateMatch"] is not False:
        raise ValueError("recruiting strictAggregateMatch must remain false")
    if not isinstance(recruiting["fullAggregateMatch"], bool):
        raise ValueError("recruiting fullAggregateMatch must be boolean")
    for field in (
        "expectedFullAggregateSha256",
        "actualFullAggregateSha256",
        "expectedProductAggregateSha256",
        "actualProductAggregateSha256",
    ):
        if not isinstance(recruiting[field], str) or not _SHA256_RE.fullmatch(recruiting[field]):
            raise ValueError(f"recruiting {field} is invalid")
    if recruiting["productSourceMethod"] not in {
        "manifest-excluding-runtime",
        "stable-git-tracked-tree",
    }:
        raise ValueError("recruiting product source method is invalid")
    if not isinstance(recruiting["baselineCommit"], str) or not _GIT_OID_RE.fullmatch(
        recruiting["baselineCommit"]
    ):
        raise ValueError("recruiting baseline commit is invalid")
    for field in ("baselineCutoffEpoch", "headCommitEpoch", "latestReflogEpoch"):
        value_number = recruiting[field]
        if isinstance(value_number, bool) or not isinstance(value_number, int) or value_number < 0:
            raise ValueError(f"recruiting {field} is invalid")
    if (
        recruiting["headCommitEpoch"] > recruiting["baselineCutoffEpoch"]
        or recruiting["latestReflogEpoch"] > recruiting["baselineCutoffEpoch"]
    ):
        raise ValueError("recruiting Git activity postdates the source baseline")
    if recruiting["productSourceIntegrity"] != "PASS" or (
        recruiting["expectedProductAggregateSha256"]
        != recruiting["actualProductAggregateSha256"]
    ):
        raise ValueError("recruiting product source integrity did not pass")
    for before, after, stable in (
        ("headBefore", "headAfter", "headStable"),
        ("reflogTipBefore", "reflogTipAfter", "reflogStable"),
    ):
        if (
            not isinstance(recruiting[before], str)
            or not _GIT_OID_RE.fullmatch(recruiting[before])
            or recruiting[after] != recruiting[before]
            or recruiting[stable] is not True
        ):
            raise ValueError("recruiting HEAD/reflog observation is not stable")
    if recruiting["trackedWorktreeClean"] is not True or recruiting["indexClean"] is not True:
        raise ValueError("recruiting tracked worktree and index must be clean")
    roots = recruiting["driftRoots"]
    if (
        not isinstance(roots, list)
        or any(not isinstance(root, str) for root in roots)
        or roots != sorted(set(roots))
        or not set(roots) <= ALLOWED_RECRUITING_DRIFT_ROOTS
    ):
        raise ValueError("recruiting driftRoots exceed .omc/.omx")
    if recruiting["fullAggregateMatch"]:
        if (
            recruiting["expectedFullAggregateSha256"]
            != recruiting["actualFullAggregateSha256"]
            or roots
        ):
            raise ValueError("recruiting full aggregate PASS is internally inconsistent")
    elif (
        recruiting["expectedFullAggregateSha256"]
        == recruiting["actualFullAggregateSha256"]
        or not roots
    ):
        raise ValueError("recruiting runtime drift is internally inconsistent")
    return deepcopy(dict(value))


def _run_git(root: Path, *arguments: str) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(root), *arguments],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("recruiting Git evidence is unavailable") from error


def _reflog_tip_and_epoch(root: Path) -> Tuple[str, int]:
    line = _run_git(
        root,
        "reflog",
        "-1",
        "--date=unix",
        "--format=%H%x00%gd",
    )
    parts = line.split("\x00")
    match = re.fullmatch(r".+@\{([0-9]+)\}", parts[1]) if len(parts) == 2 else None
    if match is None:
        raise ValueError("recruiting reflog evidence is malformed")
    return parts[0], int(match.group(1))


def _changed_roots_since(root: Path, cutoff_epoch: int) -> List[str]:
    roots = set()
    for path in _iter_paths(root):
        try:
            modified = path.lstat().st_mtime
        except OSError as error:
            raise ValueError("recruiting source changed during observation") from error
        if modified > cutoff_epoch:
            roots.add(path.relative_to(root).parts[0])
    return sorted(roots)


def observe_recruiting_git(
    root: Path,
    *,
    baseline_commit: str,
    baseline_cutoff_epoch: int,
    head_before: str | None = None,
    reflog_before: str | None = None,
) -> Dict[str, object]:
    """Capture path-neutral Git/product proof around one read-only source scan."""

    root = root.resolve()
    initial_head = head_before or _run_git(root, "rev-parse", "HEAD")
    initial_reflog, _ = _reflog_tip_and_epoch(root)
    if reflog_before is not None:
        initial_reflog = reflog_before
    head_tree = _run_git(root, "rev-parse", "HEAD^{tree}")
    tracked_clean = subprocess.run(
        ["git", "-C", str(root), "diff", "--quiet", "--no-ext-diff"],
        check=False,
    ).returncode == 0
    index_clean = subprocess.run(
        ["git", "-C", str(root), "diff", "--cached", "--quiet", "--no-ext-diff"],
        check=False,
    ).returncode == 0
    product_hash = hashlib.sha256(("git-tree:" + head_tree).encode("ascii")).hexdigest()
    head_epoch_text = _run_git(root, "show", "-s", "--format=%ct", "HEAD")
    if not head_epoch_text.isdigit():
        raise ValueError("recruiting HEAD time is malformed")
    final_head = _run_git(root, "rev-parse", "HEAD")
    final_reflog, latest_reflog_epoch = _reflog_tip_and_epoch(root)
    return {
        "baselineCommit": baseline_commit,
        "baselineCutoffEpoch": baseline_cutoff_epoch,
        "headCommitEpoch": int(head_epoch_text),
        "latestReflogEpoch": latest_reflog_epoch,
        "headBefore": initial_head,
        "headAfter": final_head,
        "reflogTipBefore": initial_reflog,
        "reflogTipAfter": final_reflog,
        "trackedWorktreeClean": tracked_clean,
        "indexClean": index_clean,
        "headProductHash": product_hash,
        "worktreeProductHash": product_hash if tracked_clean and index_clean else "0" * 64,
        "changedSinceBaselineRoots": _changed_roots_since(root, baseline_cutoff_epoch),
    }


def _baseline_origin(repo: Path, baseline_path: Path) -> Tuple[str, int]:
    repo = repo.resolve()
    baseline = baseline_path.resolve()
    try:
        relative = baseline.relative_to(repo).as_posix()
    except ValueError as error:
        raise ValueError("baseline path must stay inside the refactor repository") from error
    commits = _run_git(
        repo,
        "log",
        "--diff-filter=A",
        "--follow",
        "--format=%H",
        "--",
        relative,
    ).splitlines()
    if len(commits) != 1:
        raise ValueError("source baseline must have one auditable origin commit")
    commit = commits[0]
    try:
        frozen = subprocess.run(
            ["git", "-C", str(repo), "show", f"{commit}:{relative}"],
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("source baseline origin cannot be read") from error
    if frozen != baseline.read_bytes():
        raise ValueError("source baseline changed after its origin commit")
    cutoff = _run_git(repo, "show", "-s", "--format=%ct", commit)
    if not cutoff.isdigit():
        raise ValueError("source baseline origin time is malformed")
    return commit, int(cutoff)


def build_release_source_evidence_from_paths(
    repo: Path,
    baseline_path: Path,
    sources: Mapping[str, Path],
) -> Dict[str, object]:
    """Recompute all donors and emit the closed release evidence contract."""

    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    baseline_sources = baseline.get("sources")
    if not isinstance(baseline_sources, Mapping):
        raise ValueError("baseline does not contain a sources mapping")
    required = set(STRICT_DONOR_LABELS) | {RECRUITING_SOURCE_LABEL}
    if set(sources) != required:
        raise ValueError("release source scan requires the exact four sources")
    baseline_commit, cutoff = _baseline_origin(repo, baseline_path)
    recruiting_root = sources[RECRUITING_SOURCE_LABEL].resolve()
    head_before = _run_git(recruiting_root, "rev-parse", "HEAD")
    reflog_before, _ = _reflog_tip_and_epoch(recruiting_root)
    actual = {
        label: snapshot_directory(
            path,
            include_manifest=isinstance(baseline_sources.get(label), Mapping)
            and "manifest" in baseline_sources[label],
        )
        for label, path in sources.items()
    }
    observation = observe_recruiting_git(
        recruiting_root,
        baseline_commit=baseline_commit,
        baseline_cutoff_epoch=cutoff,
        head_before=head_before,
        reflog_before=reflog_before,
    )
    return build_release_source_evidence(baseline, actual, observation)


def _parse_sources(values: Sequence[str]) -> List[Tuple[str, Path]]:
    parsed: List[Tuple[str, Path]] = []
    labels = set()
    for value in values:
        if "=" not in value:
            raise ValueError("each source must use label=path")
        label, raw_path = value.split("=", 1)
        if not label or label in labels:
            raise ValueError("source labels must be non-empty and unique")
        labels.add(label)
        parsed.append((label, Path(raw_path)))
    return parsed


def build_report(
    sources: Sequence[Tuple[str, Path]], full_manifest_labels: Sequence[str]
) -> Dict[str, object]:
    full = set(full_manifest_labels)
    unknown = full - {label for label, _ in sources}
    if unknown:
        raise ValueError("full-manifest label is not present in sources")
    return {
        "schema_version": 1,
        "sources": {
            label: snapshot_directory(path, include_manifest=label in full)
            for label, path in sources
        },
    }


def verify_report(
    baseline: Mapping[str, object], sources: Sequence[Tuple[str, Path]]
) -> Dict[str, object]:
    baseline_sources = baseline.get("sources")
    if not isinstance(baseline_sources, Mapping):
        raise ValueError("baseline does not contain a sources mapping")

    comparisons: MutableMapping[str, object] = {}
    for label, path in sources:
        expected = baseline_sources.get(label)
        if not isinstance(expected, Mapping):
            raise ValueError("baseline is missing a requested source label")
        actual = snapshot_directory(path, include_manifest="manifest" in expected)
        comparisons[label] = compare_snapshot(expected, actual)
    return {
        "matches": all(bool(item["matches"]) for item in comparisons.values()),
        "sources": comparisons,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", action="append", required=True)
    parser.add_argument("--full-manifest", action="append", default=[])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--release-evidence", action="store_true")
    args = parser.parse_args()

    sources = _parse_sources(args.source)
    if args.release_evidence:
        if args.verify is None or args.full_manifest:
            raise ValueError("release evidence requires --verify and no --full-manifest")
        report = build_release_source_evidence_from_paths(
            Path.cwd(),
            args.verify,
            {label: path for label, path in sources},
        )
        exit_code = 0
    elif args.verify:
        baseline = json.loads(args.verify.read_text(encoding="utf-8"))
        report = verify_report(baseline, sources)
        exit_code = 0 if report["matches"] else 1
    else:
        report = build_report(sources, args.full_manifest)
        exit_code = 0

    serialized = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
