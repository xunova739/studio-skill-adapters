#!/usr/bin/env python3
"""Render a detached candidate refresh plan from an official HEAD event.

The CLI is intentionally read-only: it reads a queue and event, validates both,
and prints either the wakeup plan or the hypothetical updated queue plus plan.
The configured Provider remains responsible for persistence and agent wakeups.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from wave_scheduler import (
    WaveSchedulerError,
    apply_integration_head_advanced_event,
    plan_candidate_refreshes,
)


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WaveSchedulerError(f"{label} is unavailable or invalid") from exc
    if not isinstance(value, dict):
        raise WaveSchedulerError(f"{label} must be a JSON object")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Plan candidate refreshes after an official integration HEAD advance."
    )
    parser.add_argument("--queue", required=True, type=Path)
    parser.add_argument("--event", required=True, type=Path)
    parser.add_argument("--mode", choices=("plan", "apply"), default="plan")
    args = parser.parse_args(argv)
    try:
        queue = _read_json(args.queue, "merge queue")
        event = _read_json(args.event, "integration-head event")
        result = (
            plan_candidate_refreshes(queue, event)
            if args.mode == "plan"
            else apply_integration_head_advanced_event(queue, event)
        )
    except WaveSchedulerError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
