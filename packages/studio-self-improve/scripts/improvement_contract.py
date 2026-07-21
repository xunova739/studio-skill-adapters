#!/usr/bin/env python3
"""Validate a frozen Studio self-improvement contract without side effects."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path, PurePosixPath
import re
from typing import Any, Mapping


class ImprovementContractError(ValueError):
    pass


IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
TOP_FIELDS = {
    "schemaVersion", "runId", "topicId", "objective", "primaryMetric",
    "direction", "benchmarkArgv", "baselineSamples", "trustConfirmed",
    "benchmarkConfirmed", "mutableScopes", "sealedFiles", "focusedChecks",
    "targetValue", "regressionThresholds", "limits", "externalSideEffects",
}
LIMIT_FIELDS = {
    "maxIterations", "maxCandidatesPerRound", "plateauWindow",
    "circuitBreaker", "maxDurationMinutes", "loserRetentionDays",
}
SIDE_EFFECT_FIELDS = {
    "network", "autoPush", "autoPr", "deploy", "database",
    "companyEnvironment",
}


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ImprovementContractError(f"{label} must be an object")
    return value


def _exact(value: Any, label: str, fields: set[str]) -> Mapping[str, Any]:
    result = _mapping(value, label)
    if set(result) != fields:
        raise ImprovementContractError(f"{label} must contain exactly {sorted(fields)}")
    return result


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ImprovementContractError(f"{label} must be a non-empty string")
    return value


def _identifier(value: Any, label: str) -> str:
    result = _text(value, label)
    if not IDENTIFIER.fullmatch(result):
        raise ImprovementContractError(f"{label} is invalid")
    return result


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ImprovementContractError(f"{label} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise ImprovementContractError(f"{label} must be finite")
    return result


def _safe_path(value: Any, label: str, allow_directory: bool = False) -> str:
    raw = _text(value, label)
    if raw.startswith(("/", "~")) or "\\" in raw:
        raise ImprovementContractError(f"{label} must be repository-relative")
    path = PurePosixPath(raw.rstrip("/") if allow_directory else raw)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ImprovementContractError(f"{label} is unsafe")
    normalized = path.as_posix()
    return normalized + "/" if allow_directory and raw.endswith("/") else normalized


def _argv(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ImprovementContractError(f"{label} must be a non-empty argv array")
    result = [_text(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if result[0] in {"sh", "bash", "zsh", "cmd", "powershell", "pwsh"}:
        raise ImprovementContractError(f"{label} cannot invoke a shell")
    return result


def validate_contract(value: Any) -> dict[str, Any]:
    contract = _exact(value, "contract", TOP_FIELDS)
    if contract["schemaVersion"] != 1:
        raise ImprovementContractError("schemaVersion must be 1")
    _identifier(contract["runId"], "runId")
    _identifier(contract["topicId"], "topicId")
    _text(contract["objective"], "objective")
    _identifier(contract["primaryMetric"], "primaryMetric")
    if contract["direction"] not in {"higher-is-better", "lower-is-better"}:
        raise ImprovementContractError("direction is invalid")
    _argv(contract["benchmarkArgv"], "benchmarkArgv")
    if contract["trustConfirmed"] is not True or contract["benchmarkConfirmed"] is not True:
        raise ImprovementContractError("repository trust and benchmark argv must be confirmed")
    samples = contract["baselineSamples"]
    if not isinstance(samples, list) or len(samples) < 3:
        raise ImprovementContractError("baselineSamples must contain at least three values")
    [_number(item, f"baselineSamples[{index}]") for index, item in enumerate(samples)]
    _number(contract["targetValue"], "targetValue")

    scopes = contract["mutableScopes"]
    if not isinstance(scopes, list) or not scopes:
        raise ImprovementContractError("mutableScopes must be non-empty")
    normalized_scopes = [_safe_path(item, "mutableScopes", True) for item in scopes]
    if normalized_scopes != sorted(set(normalized_scopes)):
        raise ImprovementContractError("mutableScopes must be sorted and unique")

    sealed = contract["sealedFiles"]
    if not isinstance(sealed, list) or not sealed:
        raise ImprovementContractError("sealedFiles must be non-empty")
    sealed_paths: list[str] = []
    for index, entry in enumerate(sealed):
        item = _exact(entry, f"sealedFiles[{index}]", {"path", "sha256"})
        path = _safe_path(item["path"], f"sealedFiles[{index}].path")
        if not SHA256.fullmatch(_text(item["sha256"], f"sealedFiles[{index}].sha256")):
            raise ImprovementContractError("sealed file hash must be lowercase SHA-256")
        sealed_paths.append(path)
    if sealed_paths != sorted(set(sealed_paths)):
        raise ImprovementContractError("sealedFiles must be sorted and unique")
    for path in sealed_paths:
        if any(path == scope.rstrip("/") or path.startswith(scope) for scope in normalized_scopes):
            raise ImprovementContractError("sealedFiles cannot overlap mutableScopes")

    checks = contract["focusedChecks"]
    if not isinstance(checks, list) or not checks:
        raise ImprovementContractError("focusedChecks must be non-empty")
    [_argv(item, f"focusedChecks[{index}]") for index, item in enumerate(checks)]

    regressions = contract["regressionThresholds"]
    if not isinstance(regressions, list):
        raise ImprovementContractError("regressionThresholds must be an array")
    for index, entry in enumerate(regressions):
        item = _exact(entry, f"regressionThresholds[{index}]", {"metric", "minimum", "maximum"})
        _identifier(item["metric"], f"regressionThresholds[{index}].metric")
        if item["minimum"] is not None:
            _number(item["minimum"], f"regressionThresholds[{index}].minimum")
        if item["maximum"] is not None:
            _number(item["maximum"], f"regressionThresholds[{index}].maximum")
        if item["minimum"] is None and item["maximum"] is None:
            raise ImprovementContractError("a regression threshold needs a bound")

    limits = _exact(contract["limits"], "limits", LIMIT_FIELDS)
    limit_ranges = {
        "maxIterations": (1, 20), "maxCandidatesPerRound": (1, 3),
        "plateauWindow": (1, 10), "circuitBreaker": (1, 10),
        "maxDurationMinutes": (1, 1440), "loserRetentionDays": (1, 90),
    }
    for field, (minimum, maximum) in limit_ranges.items():
        value = limits[field]
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
            raise ImprovementContractError(f"limits.{field} must be between {minimum} and {maximum}")

    effects = _exact(contract["externalSideEffects"], "externalSideEffects", SIDE_EFFECT_FIELDS)
    if any(value is not False for value in effects.values()):
        raise ImprovementContractError("all external side effects must be disabled")
    return dict(contract)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("validate",))
    parser.add_argument("contract", type=Path)
    args = parser.parse_args()
    try:
        contract = json.loads(args.contract.read_text(encoding="utf-8"))
        validated = validate_contract(contract)
    except (OSError, json.JSONDecodeError, ImprovementContractError) as error:
        print(json.dumps({"status": "REJECTED", "error": str(error)}, sort_keys=True))
        return 1
    print(json.dumps({"status": "PASS", "runId": validated["runId"], "topicId": validated["topicId"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
