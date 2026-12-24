"""Check recorded UI observations against an independent old-page inventory."""
import argparse
import hashlib
import json
from pathlib import Path
import sys


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def token(value, label):
    require(isinstance(value, str) and value.strip() == value and value, label)
    return value


def index(rows, label):
    require(isinstance(rows, list), f"{label} must be an array")
    result = {}
    for row in rows:
        require(isinstance(row, dict), f"invalid row in {label}")
        key = token(row.get("id"), f"missing id in {label}")
        require(key not in result, f"duplicate {label} id: {key}")
        result[key] = row
    return result


def names(values, label):
    require(isinstance(values, list), f"{label} must be an array")
    keys = {token(value, label) for value in values}
    require(len(keys) == len(values), f"duplicate ID in {label}")
    return keys


def match(expected, observed, label):
    diff = sorted(set(expected) ^ set(observed))
    require(not diff, f"{label} missing or unexpected: {diff}")


def artifact(root, relative):
    path = (root / token(relative, "missing evidence path")).resolve()
    require(not Path(relative).is_absolute() and root in path.parents and path.is_file()
            and path.stat().st_size > 0, "need a nonempty local evidence file inside replay directory")
    return path


def visual(changes, baseline, replay, root):
    regions = names(changes.get("unchangedRegions", []), "unchangedRegions")
    altered = changes.get("changedRegions", {})
    require(isinstance(altered, dict), "changedRegions must map regions to reasons")
    for name, reason in altered.items():
        token(name, "region id")
        token(reason, f"missing reason for changing {name}")
    require(not regions.intersection(altered), "region cannot be changed and unchanged")
    if "regions" in baseline:
        match(names(baseline["regions"], "baseline regions"), regions.union(altered), "region inventory")
    shots = index(replay.get("regions", []), "screenshots")
    match(regions, shots, "screenshots")
    different = []
    for key, row in shots.items():
        before, after = [artifact(root, row.get(k)) for k in ("before", "after")]
        require(not before.samefile(after), f"{key}: supply two screenshots")
        images = [p.read_bytes() for p in (before, after)]
        require(all(im.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in im[-12:] for im in images),
                f"{key}: expected PNG screenshots")
        if images[0] != images[1]:
            different.append(key)
    return {"visualStatus": "needs-review" if shots else "unverified",
            "differentPngBytes": sorted(different), "baselineRegionsDeclared": bool(baseline.get("regions"))}


def same_value(left, right):
    return (json.dumps(left, sort_keys=True, allow_nan=False)
            == json.dumps(right, sort_keys=True, allow_nan=False))


def check(flow, baseline, changes, replay, root, *, strict=False, run_hash=None):
    seen_files = set()
    if strict:
        require(run_hash and replay.get("runSha256") == run_hash, "stale or missing runSha256")
        match(names(flow.get("uiCases"), "flow.uiCases"),
              names(changes.get("uiCases"), "changes.uiCases"), "uiCases")
    root = root.resolve()
    actions = index(flow["actions"], "actions")
    old = index(baseline["controls"], "controls")
    require(old, "missing original controls")
    add = index(changes.get("add", []), "add")
    modify = index(changes.get("modify", []), "modify")
    remove = names(changes.get("remove", []), "remove")
    require(not old.keys() & add.keys(), "new ID collides with existing control")
    require((modify.keys() | remove) <= old.keys() and not modify.keys() & remove,
            "unknown or overlapping modification/removal")
    controls = {**old, **add, **modify}
    results = index(replay["results"], "results")
    match(controls, results, "control replay")
    cases = set()
    for key, control in controls.items():
        result = results[key]
        for field in ("selector", "role", "state", "event"):
            token(control.get(field), f"{key}: missing {field}")
            if strict:
                require(result.get(field) == control[field], f"{key}: wrong replay {field}")
        if key in remove:
            expected = "removed"
        else:
            expected = control["expect"]
            if key in add or key in modify or "action" in control or "case" in control:
                action = token(control.get("action"), f"{key}: missing action")
                case = token(control.get("case"), f"{key}: missing case")
                require(action in actions and actions[action].get("status") == "approved",
                        f"{key}: action missing or not approved: {action}")
                require(case in names(actions[action]["cases"], action), f"{key}: unknown case {case}")
                require((result.get("action"), result.get("case")) == (action, case),
                        f"{key}: evidence bound to wrong action or case")
                cases.add(case)
            else:
                require(not {"action", "case"} & result.keys(), f"{key}: undeclared action or case")
        if isinstance(expected, str):
            token(expected, f"{key}: empty expectation")
        elif not isinstance(expected, (int, float)):
            require(isinstance(expected, dict) and expected, f"{key}: invalid expectation")
        require(same_value(expected, result.get("actual")), f"{key}: observed outcome differs")
        trace_path = artifact(root, result.get("evidence"))
        if strict:
            info = trace_path.stat()
            file_id = (info.st_dev, info.st_ino)
            require(file_id not in seen_files, f"{key}: reused evidence file")
            seen_files.add(file_id)
            trace = json.loads(trace_path.read_bytes(), object_pairs_hook=unique_object)
            require(isinstance(trace, dict) and trace.get("id") == key
                    and same_value(trace.get("actual"), result["actual"]),
                    f"{key}: evidence id or actual differs")
            require(trace.get("runSha256") == run_hash, f"{key}: stale or unbound evidence")
            for field in ("action", "case", "selector", "role", "state", "event"):
                require(field not in trace or trace[field] == result.get(field),
                        f"{key}: evidence {field} differs")
    if "uiCases" in changes:
        match(names(changes["uiCases"], "uiCases"), cases, "UI case replay")
    return {"matchedControls": len(controls), "matchedCases": len(cases),
            "uiCasesDeclared": bool(changes.get("uiCases")), **visual(changes, baseline, replay, root)}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def target_tree(target):
    """Hash filenames and contents, ignoring the machine-specific checkout prefix."""
    files = {}

    def record(path):
        require(not path.is_symlink(), f"symlink in target: {path.name}")
        if path.is_dir():
            for child in path.iterdir():
                record(child)
            return
        require(path.is_file(), f"missing or non-file target: {path.name}")
        checksum = hashlib.sha256()
        with path.open("rb") as content:
            for block in iter(lambda: content.read(1024 * 1024), b""):
                checksum.update(block)
        files[path.relative_to(target).as_posix() if path != target else path.name] = checksum.hexdigest()

    record(target)
    require(files, "empty target")
    return {"kind": "directory" if target.is_dir() else "file", "files": files}


def freeze(raw, targets):
    require(targets, "strict replay requires --target for the tested build")
    hashes = {key: hashlib.sha256(data).hexdigest() for key, data in raw.items()}
    hashes["target"] = digest([target_tree(path) for path in targets])
    return {"inputs": hashes, "runSha256": digest(hashes)}


def read_inputs(flow, baseline, changes):
    return {"flow": flow.read_bytes(), "baseline": baseline.read_bytes(),
            "changes": changes.read_bytes()}


def snapshot(flow_path, baseline_path, changes_path, *, targets):
    return freeze(read_inputs(flow_path, baseline_path, changes_path), targets)


def verify_files(flow_path, baseline_path, changes_path, replay_path, *, strict=False, targets=None):
    # Parse and hash the same bytes. Do not trust the replay to select its own build.
    raw = read_inputs(flow_path, baseline_path, changes_path)
    replay = json.loads(replay_path.read_bytes(), object_pairs_hook=unique_object)
    require(isinstance(replay, dict), "replay must be an object")
    run_hash = None
    if strict:
        frozen = freeze(raw, targets)
        require(replay.get("inputs") == frozen["inputs"], "replay.inputs missing or stale")
        run_hash = frozen["runSha256"]
    flow, baseline, changes = [json.loads(data, object_pairs_hook=unique_object) for data in raw.values()]
    require(all(isinstance(d, dict) for d in (flow, baseline, changes)), "JSON roots must be objects")
    report = check(flow, baseline, changes, replay, replay_path.resolve().parent,
                   strict=strict, run_hash=run_hash)
    if strict:
        report.update(strict=True, runSha256=run_hash)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--strict", action="store_true", help="verify frozen inputs, build and traces")
    mode.add_argument("--snapshot", action="store_true", help="freeze inputs and build before replay")
    parser.add_argument("--target", type=Path, action="append", help="tested file or directory; repeatable")
    for arg in ("flow", "baseline", "changes"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("replay", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        if args.snapshot:
            require(args.replay is None, "snapshot does not take an existing replay")
            report = snapshot(args.flow, args.baseline, args.changes, targets=args.target)
        else:
            require(args.replay, "need replay.json")
            require(not args.target or args.strict, "--target requires --strict or --snapshot")
            report = verify_files(args.flow, args.baseline, args.changes, args.replay,
                                  strict=args.strict, targets=args.target)
        print(json.dumps(report, ensure_ascii=False))
    except (KeyError, OSError, ValueError, TypeError) as exc:
        print(f"replay rejected: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
