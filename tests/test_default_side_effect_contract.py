import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest import mock
import urllib.request

from module_loader import load_module


class DefaultSideEffectContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.router = load_module(
            "studio_action_side_effects",
            "packages/autonomous-studio/scripts/studio_action.py",
        )

    def test_default_inspect_has_no_network_global_write_or_git_side_effect(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            home = root / "home"
            project.mkdir()
            home.mkdir()
            (project / "sentinel.txt").write_text("user-wip\n", encoding="utf-8")
            (home / "global-sentinel.txt").write_text(
                "global-config\n", encoding="utf-8"
            )
            subprocess.run(
                ["git", "init", "-q", str(project)],
                check=True,
                capture_output=True,
            )
            before_project = self._snapshot(project)
            before_home = self._snapshot(home)
            before_git = subprocess.run(
                ["git", "-C", str(project), "status", "--porcelain=v1"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout

            with mock.patch.dict(os.environ, {"HOME": str(home)}, clear=False):
                with mock.patch.object(
                    socket, "create_connection", side_effect=AssertionError("network")
                ), mock.patch.object(
                    urllib.request, "urlopen", side_effect=AssertionError("network")
                ), mock.patch.object(
                    subprocess, "run", side_effect=AssertionError("subprocess")
                ), mock.patch.object(
                    subprocess, "Popen", side_effect=AssertionError("subprocess")
                ), mock.patch.object(
                    os, "system", side_effect=AssertionError("shell")
                ):
                    artifact_map = self.router.discover_artifact_map(project)
                    action = self.router.validate_action_request(
                        {"action": self.router.decide_action({}), "explicit": False},
                        artifact_map,
                    )

            after_git = subprocess.run(
                ["git", "-C", str(project), "status", "--porcelain=v1"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            self.assertEqual(action, "inspect")
            self.assertEqual(self._snapshot(project), before_project)
            self.assertEqual(self._snapshot(home), before_home)
            self.assertEqual(after_git, before_git)

    @staticmethod
    def _snapshot(root: Path) -> dict[str, bytes]:
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }


if __name__ == "__main__":
    unittest.main()
