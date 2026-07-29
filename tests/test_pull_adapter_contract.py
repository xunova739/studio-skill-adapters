import json
from pathlib import Path
import unittest

from module_loader import REPO_ROOT


class PullAdapterContractTests(unittest.TestCase):
    def test_codex_and_claude_are_stateless_pull_adapters(self) -> None:
        for relative in (
            "adapters/codex/adapter-contract.json",
            "adapters/claude-code/adapter-contract.json",
        ):
            with self.subTest(adapter=relative):
                contract = json.loads(
                    (REPO_ROOT / relative).read_text(encoding="utf-8")
                )
                self.assertTrue(contract["supportsPullProtocol"])
                self.assertEqual(
                    contract["pullProtocolActions"], ["continue", "submit"]
                )
                self.assertFalse(contract["pullProtocolStateOwner"])
                self.assertEqual(contract["contractSchemaRole"], "structural-only")
                validator = Path(contract["actionContractValidator"])
                self.assertFalse(validator.is_absolute())
                self.assertTrue((REPO_ROOT / validator).is_file())
                for key in ("actionResultSchema", "actionSubmissionSchema"):
                    path = Path(contract[key])
                    self.assertFalse(path.is_absolute())
                    self.assertTrue((REPO_ROOT / path).is_file())


if __name__ == "__main__":
    unittest.main()
