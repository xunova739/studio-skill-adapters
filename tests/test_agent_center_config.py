import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from module_loader import load_module


class AgentCenterConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "configure_agent_center",
            "integrations/ralph-harness/scripts/configure_agent_center.py",
        )

    def test_configuration_is_independent_explicit_and_path_neutral(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(self.module.AgentCenterConfigError):
                self.module.plan_configuration(root, explicit=False)

            plan = self.module.plan_configuration(root, explicit=True)
            self.assertFalse((root / ".studio/providers/ralph.json").exists())
            result = self.module.apply_configuration(root, plan)
            config_path = root / ".studio/providers/ralph.json"
            config = json.loads(config_path.read_text(encoding="utf-8"))

            self.assertEqual(result["changed"], 1)
            self.assertEqual(
                config["agentCenter"]["variable"], "RALPH_AGENT_CENTER"
            )
            self.assertNotIn(str(root), config_path.read_text(encoding="utf-8"))
            self.assertEqual(
                config["experienceCapability"],
                "unsupported-until-runtime-path-shim",
            )

            second = self.module.plan_configuration(root, explicit=True)
            self.assertEqual(
                self.module.apply_configuration(root, second)["changed"], 0
            )


if __name__ == "__main__":
    unittest.main()
