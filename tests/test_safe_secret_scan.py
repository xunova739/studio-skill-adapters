from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.safe_secret_scan import scan_tree


class SafeSecretScanTests(unittest.TestCase):
    def test_clean_fixture_has_no_findings(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text(
                "This fixture contains ordinary documentation only.\n",
                encoding="utf-8",
            )

            report = scan_tree(root)

            self.assertEqual(report["finding_count"], 0)
            self.assertEqual(report["findings"], [])
            self.assertEqual(report["scanned_files"], 1)


if __name__ == "__main__":
    unittest.main()
