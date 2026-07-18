from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from urllib import error, request

from module_loader import REPO_ROOT, load_module


class PrdReviewProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module(
            "prd_review_provider",
            "integrations/prd-review/scripts/prd_review_provider.py",
        )

    def candidate(self, root: Path, version: str, body: str) -> tuple[Path, Path]:
        directory = root / "planning/candidates" / version
        directory.mkdir(parents=True)
        markdown = directory / "prd.md"
        html = directory / "prd.html"
        markdown.write_text(f"# {version}\n\n{body}\n", encoding="utf-8")
        html.write_text(
            f"<!doctype html><html><body><h1>{version}</h1><h2 id='flow'>流程</h2><p>{body}</p></body></html>",
            encoding="utf-8",
        )
        return markdown, html

    def prepare(self, root: Path, version: str = "V1.0", body: str = "第一版") -> dict:
        markdown, html = self.candidate(root, version, body)
        return self.module.prepare_version(
            root, markdown, html, version, f"测试 PRD {version}", explicit=True
        )

    def annotation(self, text: str = "第一版") -> dict:
        return {
            "selectedText": text,
            "comment": "请补充无权限和并发场景",
            "author": "Reviewer",
            "assignee": "PM",
            "images": [],
            "anchor": {
                "sectionId": "flow",
                "prefix": "",
                "suffix": "",
                "occurrence": 0,
            },
        }

    def test_prepare_archives_exact_previous_version_and_resets_review(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = self.prepare(root)
            added = self.module.add_annotation(root, self.annotation(), 0)
            self.module.complete_review(root, added["revision"], "Reviewer")

            second_md, second_html = self.candidate(root, "V1.1", "第二版")
            second = self.module.prepare_version(
                root,
                second_md,
                second_html,
                "V1.1",
                "测试 PRD V1.1",
                explicit=True,
            )

            archive = root / "planning/prd/archive/V1/V1.0"
            self.assertEqual(second["archivedTo"], "planning/prd/archive/V1/V1.0")
            self.assertTrue((archive / "prd.md").is_file())
            self.assertTrue((archive / "prd.html").is_file())
            self.assertTrue((archive / "review-complete.json").is_file())
            archived_store = json.loads((archive / "annotations.json").read_text())
            self.assertEqual(len(archived_store["annotations"]), 1)
            current = self.module.get_annotations(root)
            self.assertEqual(current["version"], "V1.1")
            self.assertEqual(current["revision"], 0)
            self.assertEqual(current["annotations"], [])
            self.assertFalse((root / "planning/prd/review-complete.json").exists())
            self.assertNotEqual(first["documentHash"], second["documentHash"])

    def test_versions_are_monotonic_and_existing_snapshots_are_never_overwritten(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.prepare(root)
            markdown, html = self.candidate(root, "V1.1", "第二版")
            self.module.prepare_version(root, markdown, html, "V1.1", "V1.1", explicit=True)
            with self.assertRaisesRegex(self.module.PrdReviewError, "greater"):
                self.module.prepare_version(root, markdown, html, "V1.0", "旧版", explicit=True)

    def test_annotation_revision_prevents_lost_updates_and_binds_document(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.prepare(root)
            result = self.module.add_annotation(root, self.annotation(), 0)
            annotation = result["annotation"]
            state = self.module.get_review_state(root)
            self.assertEqual(annotation["documentHash"], state["documentHash"])
            self.assertEqual(annotation["version"], "V1.0")
            self.assertRegex(annotation["id"], r"^ann-[0-9a-f]{32}$")
            with self.assertRaisesRegex(self.module.PrdReviewError, "revision conflict"):
                self.module.add_annotation(root, self.annotation(), 0)

            updated = self.module.update_annotation(
                root,
                annotation["id"],
                {
                    "status": "accepted",
                    "comment": "已确认补充",
                    "images": ["/review-assets/V1.0/evidence.png"],
                },
                result["revision"],
            )
            self.assertEqual(updated["annotation"]["status"], "accepted")
            self.assertEqual(updated["annotation"]["comment"], "已确认补充")
            self.assertEqual(
                updated["annotation"]["images"],
                ["/review-assets/V1.0/evidence.png"],
            )

    def test_complete_review_writes_hash_bound_agent_handoff(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.prepare(root)
            added = self.module.add_annotation(root, self.annotation(), 0)
            event = self.module.complete_review(root, added["revision"], "业务负责人")
            disk = json.loads((root / "planning/prd/review-complete.json").read_text())
            self.assertEqual(disk, event)
            self.assertEqual(event["event"], "prd-review-complete")
            self.assertEqual(event["annotationRevision"], 1)
            self.assertEqual(event["openCount"], 1)
            self.assertRegex(event["sourceHash"], r"^[0-9a-f]{64}$")
            self.assertRegex(event["eventHash"], r"^[0-9a-f]{64}$")
            with self.assertRaisesRegex(self.module.PrdReviewError, "review is complete"):
                self.module.add_annotation(root, self.annotation(), 1)
            with self.assertRaisesRegex(self.module.PrdReviewError, "already complete"):
                self.module.complete_review(root, 1, "业务负责人")

    def test_canonical_markdown_drift_invalidates_review(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.prepare(root)
            (root / "planning/prd/current.md").write_text("# 未准备的改动\n", encoding="utf-8")
            with self.assertRaisesRegex(self.module.PrdReviewError, "canonical PRD drifted"):
                self.module.get_review_state(root)

    def test_history_and_diff_use_archived_canonical_markdown(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.prepare(root)
            markdown, html = self.candidate(root, "V1.1", "第二版新增内容")
            self.module.prepare_version(root, markdown, html, "V1.1", "V1.1", explicit=True)
            history = self.module.list_history(root)
            self.assertEqual([item["version"] for item in history], ["V1.0"])
            diff = self.module.render_diff(root, "V1.0")
            self.assertIn("第二版新增内容", diff)
            self.assertIn("第一版", diff)

    def test_non_loopback_server_requires_token_and_local_api_writes_file(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.prepare(root)
            with self.assertRaisesRegex(self.module.PrdReviewError, "write token"):
                self.module.create_server(root, "0.0.0.0", 0, None)

            server = self.module.create_server(root, "127.0.0.1", 0, None)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                state = json.loads(request.urlopen(f"{base}/api/state").read())
                self.assertEqual(state["version"], "V1.0")
                payload = {**self.annotation(), "expectedRevision": 0}
                req = request.Request(
                    f"{base}/api/annotations",
                    data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                response = json.loads(request.urlopen(req).read())
                self.assertEqual(response["revision"], 1)
                stored = json.loads((root / "planning/prd/annotations.json").read_text())
                self.assertEqual(len(stored["annotations"]), 1)
                shell_response = request.urlopen(f"{base}/")
                self.assertIn("Content-Security-Policy", shell_response.headers)
                self.assertIn("object-src 'none'", shell_response.headers["Content-Security-Policy"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_review_ui_is_three_panel_and_has_no_direct_prd_edit(self) -> None:
        html = (REPO_ROOT / "integrations/prd-review/assets/review-shell.html").read_text()
        css = (REPO_ROOT / "integrations/prd-review/assets/review.css").read_text()
        script = (REPO_ROOT / "integrations/prd-review/assets/review.js").read_text()
        contract = json.loads(
            (REPO_ROOT / "integrations/prd-review/provider-contract.json").read_text()
        )
        for required in ("outline-panel", "document-panel", "comments-panel", "完成本轮评审"):
            self.assertIn(required, html)
        self.assertIn("grid-template-columns", css)
        self.assertIn("/api/review/complete", script)
        self.assertFalse(contract["directPrdMutationFromBrowser"])
        self.assertFalse(contract["automaticPublicMapping"])


if __name__ == "__main__":
    unittest.main()
