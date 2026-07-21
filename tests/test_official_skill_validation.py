from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_RELATIVE_PATH = Path(
    "skills/.system/skill-creator/scripts/quick_validate.py"
)
SKILL_PACKAGES = (
    Path("packages/1d-platform-dev"),
    Path("packages/autonomous-studio"),
    Path("packages/demand-discovery"),
    Path("packages/pm-spec"),
    Path("packages/spec-to-contract"),
    Path("packages/studio-self-improve"),
    Path("packages/studio-runner"),
)


def resolve_official_validator() -> Path:
    explicit = os.environ.get("OFFICIAL_SKILL_VALIDATOR")
    if explicit:
        candidate = Path(explicit).expanduser()
        if not candidate.is_file():
            raise AssertionError(
                "OFFICIAL_SKILL_VALIDATOR does not point to a readable file"
            )
        return candidate.resolve()

    candidates: list[Path] = []
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home:
        candidates.append(Path(codex_home).expanduser() / VALIDATOR_RELATIVE_PATH)
    candidates.append(Path.home() / ".codex" / VALIDATOR_RELATIVE_PATH)

    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()

    raise AssertionError(
        "official skill-creator quick_validate.py was not found; set "
        "OFFICIAL_SKILL_VALIDATOR or install it under CODEX_HOME"
    )


class OfficialSkillValidationTests(unittest.TestCase):
    def test_distributed_skills_pass_official_quick_validate(self) -> None:
        validator = resolve_official_validator()

        for package_relative_path in SKILL_PACKAGES:
            package = REPO_ROOT / package_relative_path
            with self.subTest(package=package_relative_path.as_posix()):
                self.assertTrue(package.is_dir(), f"missing skill package: {package}")
                completed = subprocess.run(
                    [sys.executable, str(validator), str(package)],
                    cwd=REPO_ROOT,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=30,
                )
                combined_output = "\n".join(
                    part.strip()
                    for part in (completed.stdout, completed.stderr)
                    if part.strip()
                )
                self.assertEqual(
                    completed.returncode,
                    0,
                    (
                        f"official quick_validate rejected {package_relative_path}: "
                        f"{combined_output or '<no output>'}"
                    ),
                )


if __name__ == "__main__":
    unittest.main()
