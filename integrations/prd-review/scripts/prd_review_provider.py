#!/usr/bin/env python3
"""Local PRD review, annotation, version archive, and Agent handoff provider."""

from __future__ import annotations

import argparse
import base64
import contextlib
import datetime as dt
import difflib
import fcntl
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import tempfile
from typing import Any, Iterator, Mapping
from urllib.parse import parse_qs, urlparse
import uuid


class PrdReviewError(ValueError):
    pass


SCHEMA_VERSION = 1
VERSION_RE = re.compile(r"^V([1-9][0-9]*)\.([0-9]+)$")
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
IMAGE_MIMES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
STATUSES = {"open", "accepted", "partial", "rejected", "resolved"}


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(
        "utf-8"
    )


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PrdReviewError(f"invalid JSON: {path}") from exc


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _inside(root: Path, candidate: Path, field: str) -> Path:
    root = root.resolve()
    candidate = candidate.expanduser().resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise PrdReviewError(f"{field} must stay inside project root") from exc
    if not candidate.is_file():
        raise PrdReviewError(f"{field} must be an existing file")
    return candidate


def _layout(project_root: Path) -> dict[str, Path]:
    root = project_root.expanduser().resolve()
    base = root / "planning" / "prd"
    return {
        "root": root,
        "base": base,
        "current_md": base / "current.md",
        "current_html": base / "current.html",
        "annotations": base / "annotations.json",
        "state": base / "review-state.json",
        "complete": base / "review-complete.json",
        "archive": base / "archive",
        "versions": base / "versions",
        "assets": base / "review-assets",
        "lock": base / ".review.lock",
        "receipt": base / "last-version-receipt.json",
    }


@contextlib.contextmanager
def _project_lock(layout: Mapping[str, Path]) -> Iterator[None]:
    lock_path = layout["lock"]
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _validate_version(version: str) -> tuple[int, int]:
    match = VERSION_RE.fullmatch(version)
    if not match:
        raise PrdReviewError("version must use V<major>.<iteration>, for example V5.1")
    return int(match.group(1)), int(match.group(2))


def _empty_annotations(version: str, document_hash: str) -> dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "version": version,
        "documentHash": document_hash,
        "revision": 0,
        "annotations": [],
    }


def _validate_store(value: Any, state: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PrdReviewError("annotation store must be an object")
    required = {"schemaVersion", "version", "documentHash", "revision", "annotations"}
    if set(value) != required or value.get("schemaVersion") != SCHEMA_VERSION:
        raise PrdReviewError("annotation store contract is invalid")
    if value.get("version") != state.get("version"):
        raise PrdReviewError("annotation store version drift")
    if value.get("documentHash") != state.get("documentHash"):
        raise PrdReviewError("annotation store document hash drift")
    if not isinstance(value.get("revision"), int) or value["revision"] < 0:
        raise PrdReviewError("annotation revision is invalid")
    if not isinstance(value.get("annotations"), list):
        raise PrdReviewError("annotations must be an array")
    return json.loads(json.dumps(value))


def _validate_image_paths(value: Any, version: str) -> list[str]:
    if not isinstance(value, list) or len(value) > 8 or not all(isinstance(item, str) for item in value):
        raise PrdReviewError("images must be an array of at most 8 paths")
    prefix = f"/review-assets/{version}/"
    for image in value:
        if not image.startswith(prefix):
            raise PrdReviewError("annotation image path is invalid")
        relative = PurePosixPath(image.removeprefix(prefix))
        if relative.is_absolute() or ".." in relative.parts or len(relative.parts) != 1:
            raise PrdReviewError("annotation image path is invalid")
    return list(value)


def _read_state(layout: Mapping[str, Path]) -> dict[str, Any]:
    state = _read_json(layout["state"])
    if not isinstance(state, dict) or state.get("schemaVersion") != SCHEMA_VERSION:
        raise PrdReviewError("review state is missing or invalid; prepare a version first")
    if not VERSION_RE.fullmatch(str(state.get("version", ""))):
        raise PrdReviewError("review state version is invalid")
    if not re.fullmatch(r"[0-9a-f]{64}", str(state.get("documentHash", ""))):
        raise PrdReviewError("review state documentHash is invalid")
    if not re.fullmatch(r"[0-9a-f]{64}", str(state.get("sourceHash", ""))):
        raise PrdReviewError("review state sourceHash is invalid")
    if not layout["current_md"].is_file() or not layout["current_html"].is_file():
        raise PrdReviewError("current PRD source or HTML projection is missing")
    if _sha256_file(layout["current_html"]) != state["documentHash"]:
        raise PrdReviewError("current PRD HTML drifted after review preparation")
    if _sha256_file(layout["current_md"]) != state["sourceHash"]:
        raise PrdReviewError("current canonical PRD drifted after review preparation")
    return state


def _copy_snapshot(destination: Path, files: Mapping[str, Path], metadata: Mapping[str, Any]) -> None:
    if destination.exists():
        raise PrdReviewError(f"version snapshot already exists: {destination.name}")
    destination.mkdir(parents=True, exist_ok=False)
    for output_name, source in files.items():
        if source.exists():
            shutil.copy2(source, destination / output_name)
    _atomic_write(destination / "manifest.json", _json_bytes(metadata))


def prepare_version(
    project_root: Path,
    source_md: Path,
    source_html: Path,
    version: str,
    title: str,
    *,
    explicit: bool,
) -> dict[str, Any]:
    """Archive the current review and atomically activate a clean new version."""

    if explicit is not True:
        raise PrdReviewError("version preparation requires an explicit request")
    major, iteration = _validate_version(version)
    if not isinstance(title, str) or not title.strip():
        raise PrdReviewError("title must be non-empty")
    layout = _layout(project_root)
    source_md = _inside(layout["root"], source_md, "source_md")
    source_html = _inside(layout["root"], source_html, "source_html")
    md_payload = source_md.read_bytes()
    html_payload = source_html.read_bytes()
    document_hash = _sha256_bytes(html_payload)
    source_hash = _sha256_bytes(md_payload)

    with _project_lock(layout):
        previous_state = _read_json(layout["state"])
        archived_to = None
        previous_version = None
        if previous_state is not None:
            previous_state = _read_state(layout)
            previous_version = previous_state["version"]
            previous_order = _validate_version(previous_version)
            if (major, iteration) <= previous_order:
                raise PrdReviewError("new PRD version must be greater than current version")
            previous_store = _validate_store(
                _read_json(layout["annotations"]), previous_state
            )
            archive_dir = layout["archive"] / f"V{previous_order[0]}" / previous_version
            archive_manifest = {
                "schemaVersion": SCHEMA_VERSION,
                "version": previous_version,
                "documentHash": previous_state["documentHash"],
                "sourceHash": previous_state["sourceHash"],
                "annotationRevision": previous_store["revision"],
                "annotationCount": len(previous_store["annotations"]),
                "archivedAt": _now(),
            }
            archive_files = {
                "prd.md": layout["current_md"],
                "prd.html": layout["current_html"],
                "annotations.json": layout["annotations"],
            }
            if layout["complete"].exists():
                archive_files["review-complete.json"] = layout["complete"]
            _copy_snapshot(archive_dir, archive_files, archive_manifest)
            archived_to = archive_dir.relative_to(layout["root"]).as_posix()

        version_dir = layout["versions"] / version
        _copy_snapshot(
            version_dir,
            {"prd.md": source_md, "prd.html": source_html},
            {
                "schemaVersion": SCHEMA_VERSION,
                "version": version,
                "title": title.strip(),
                "documentHash": document_hash,
                "sourceHash": source_hash,
                "createdAt": _now(),
            },
        )
        state = {
            "schemaVersion": SCHEMA_VERSION,
            "version": version,
            "title": title.strip(),
            "documentHash": document_hash,
            "sourceHash": source_hash,
            "status": "in_review",
            "previousVersion": previous_version,
            "preparedAt": _now(),
        }
        _atomic_write(layout["current_md"], md_payload)
        _atomic_write(layout["current_html"], html_payload)
        _atomic_write(layout["annotations"], _json_bytes(_empty_annotations(version, document_hash)))
        _atomic_write(layout["state"], _json_bytes(state))
        if layout["complete"].exists():
            layout["complete"].unlink()
        receipt = {
            "schemaVersion": SCHEMA_VERSION,
            "action": "prepare-prd-review-version",
            "version": version,
            "previousVersion": previous_version,
            "documentHash": document_hash,
            "sourceHash": source_hash,
            "archivedTo": archived_to,
            "activatedAt": _now(),
        }
        receipt["receiptHash"] = _sha256_bytes(_json_bytes(receipt))
        _atomic_write(layout["receipt"], _json_bytes(receipt))
        return receipt


def get_review_state(project_root: Path) -> dict[str, Any]:
    layout = _layout(project_root)
    state = _read_state(layout)
    store = _validate_store(_read_json(layout["annotations"]), state)
    return {**state, "annotationRevision": store["revision"], "annotationCount": len(store["annotations"])}


def get_annotations(project_root: Path) -> dict[str, Any]:
    layout = _layout(project_root)
    state = _read_state(layout)
    return _validate_store(_read_json(layout["annotations"]), state)


def _annotation_payload(payload: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any]:
    selected = str(payload.get("selectedText", "")).strip()
    comment = str(payload.get("comment", "")).strip()
    author = str(payload.get("author", "Reviewer")).strip() or "Reviewer"
    if len(selected) < 2 or len(selected) > 2000:
        raise PrdReviewError("selectedText must contain 2-2000 characters")
    if not comment or len(comment) > 5000:
        raise PrdReviewError("comment must contain 1-5000 characters")
    anchor = payload.get("anchor")
    if not isinstance(anchor, dict):
        raise PrdReviewError("annotation anchor must be an object")
    normalized_anchor = {
        "sectionId": str(anchor.get("sectionId", "document"))[:200],
        "prefix": str(anchor.get("prefix", ""))[-120:],
        "suffix": str(anchor.get("suffix", ""))[:120],
        "occurrence": int(anchor.get("occurrence", 0)),
        "startPath": str(anchor.get("startPath", ""))[:500],
        "startOffset": int(anchor.get("startOffset", 0)),
        "endPath": str(anchor.get("endPath", ""))[:500],
        "endOffset": int(anchor.get("endOffset", 0)),
        "textHash": _sha256_bytes(selected.encode("utf-8")),
    }
    if any(
        normalized_anchor[field] < 0
        for field in ("occurrence", "startOffset", "endOffset")
    ):
        raise PrdReviewError("anchor offsets must be non-negative")
    images = _validate_image_paths(payload.get("images", []), state["version"])
    now = _now()
    return {
        "id": f"ann-{uuid.uuid4().hex}",
        "version": state["version"],
        "documentHash": state["documentHash"],
        "selectedText": selected,
        "comment": comment,
        "author": author[:120],
        "assignee": str(payload.get("assignee", ""))[:120],
        "status": "open",
        "anchor": normalized_anchor,
        "images": images,
        "createdAt": now,
        "updatedAt": now,
    }


def add_annotation(project_root: Path, payload: Mapping[str, Any], expected_revision: int) -> dict[str, Any]:
    layout = _layout(project_root)
    with _project_lock(layout):
        state = _read_state(layout)
        if state.get("status") != "in_review":
            raise PrdReviewError("review is complete; prepare or reopen a version before writing")
        store = _validate_store(_read_json(layout["annotations"]), state)
        if expected_revision != store["revision"]:
            raise PrdReviewError("annotation revision conflict")
        annotation = _annotation_payload(payload, state)
        store["annotations"].append(annotation)
        store["revision"] += 1
        _atomic_write(layout["annotations"], _json_bytes(store))
        return {"annotation": annotation, "revision": store["revision"]}


def update_annotation(
    project_root: Path,
    annotation_id: str,
    patch: Mapping[str, Any],
    expected_revision: int,
) -> dict[str, Any]:
    layout = _layout(project_root)
    with _project_lock(layout):
        state = _read_state(layout)
        if state.get("status") != "in_review":
            raise PrdReviewError("review is complete; prepare or reopen a version before writing")
        store = _validate_store(_read_json(layout["annotations"]), state)
        if expected_revision != store["revision"]:
            raise PrdReviewError("annotation revision conflict")
        target = next((item for item in store["annotations"] if item.get("id") == annotation_id), None)
        if target is None:
            raise PrdReviewError("annotation not found")
        allowed = {"comment", "status", "assignee", "images"}
        if not set(patch) <= allowed:
            raise PrdReviewError("annotation patch contains unsupported fields")
        if "comment" in patch:
            comment = str(patch["comment"]).strip()
            if not comment or len(comment) > 5000:
                raise PrdReviewError("comment must contain 1-5000 characters")
            target["comment"] = comment
        if "status" in patch:
            if patch["status"] not in STATUSES:
                raise PrdReviewError("annotation status is invalid")
            target["status"] = patch["status"]
        if "assignee" in patch:
            target["assignee"] = str(patch["assignee"])[:120]
        if "images" in patch:
            target["images"] = _validate_image_paths(patch["images"], state["version"])
        target["updatedAt"] = _now()
        store["revision"] += 1
        _atomic_write(layout["annotations"], _json_bytes(store))
        return {"annotation": target, "revision": store["revision"]}


def complete_review(project_root: Path, expected_revision: int, reviewer: str) -> dict[str, Any]:
    layout = _layout(project_root)
    with _project_lock(layout):
        state = _read_state(layout)
        if state.get("status") != "in_review":
            raise PrdReviewError("review is already complete")
        store = _validate_store(_read_json(layout["annotations"]), state)
        if expected_revision != store["revision"]:
            raise PrdReviewError("annotation revision conflict")
        event = {
            "schemaVersion": SCHEMA_VERSION,
            "event": "prd-review-complete",
            "version": state["version"],
            "documentHash": state["documentHash"],
            "sourceHash": state["sourceHash"],
            "annotationRevision": store["revision"],
            "annotationCount": len(store["annotations"]),
            "openCount": sum(item.get("status") == "open" for item in store["annotations"]),
            "reviewer": (reviewer or "Reviewer")[:120],
            "completedAt": _now(),
        }
        event["eventHash"] = _sha256_bytes(_json_bytes(event))
        state["status"] = "review_complete"
        state["reviewCompletedAt"] = event["completedAt"]
        _atomic_write(layout["complete"], _json_bytes(event))
        _atomic_write(layout["state"], _json_bytes(state))
        return event


def list_history(project_root: Path) -> list[dict[str, Any]]:
    layout = _layout(project_root)
    history = []
    if not layout["archive"].exists():
        return history
    for manifest_path in sorted(layout["archive"].glob("V*/V*/manifest.json"), reverse=True):
        manifest = _read_json(manifest_path, {})
        annotations = _read_json(manifest_path.parent / "annotations.json", {})
        manifest["annotations"] = annotations.get("annotations", []) if isinstance(annotations, dict) else []
        history.append(manifest)
    return history


def render_diff(project_root: Path, version: str) -> str:
    _validate_version(version)
    layout = _layout(project_root)
    archived = layout["archive"] / f"V{_validate_version(version)[0]}" / version / "prd.md"
    if not archived.is_file():
        raise PrdReviewError("archived version not found")
    current = layout["current_md"].read_text(encoding="utf-8").splitlines()
    previous = archived.read_text(encoding="utf-8").splitlines()
    return difflib.HtmlDiff(wrapcolumn=90).make_table(
        previous, current, fromdesc=version, todesc="current", context=True, numlines=3
    )


def save_image(project_root: Path, payload: Mapping[str, Any]) -> dict[str, str]:
    layout = _layout(project_root)
    with _project_lock(layout):
        state = _read_state(layout)
        if state.get("status") != "in_review":
            raise PrdReviewError("review is complete; images can no longer be added")
        mime = str(payload.get("mime", ""))
        if mime not in IMAGE_MIMES:
            raise PrdReviewError("image mime type is unsupported")
        try:
            raw = base64.b64decode(str(payload.get("dataBase64", "")), validate=True)
        except ValueError as exc:
            raise PrdReviewError("image payload is invalid base64") from exc
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            raise PrdReviewError("image must contain 1 byte to 5 MiB")
        signatures = {
            "image/png": raw.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/jpeg": raw.startswith(b"\xff\xd8\xff"),
            "image/gif": raw.startswith((b"GIF87a", b"GIF89a")),
            "image/webp": raw.startswith(b"RIFF") and raw[8:12] == b"WEBP",
        }
        if not signatures[mime]:
            raise PrdReviewError("image signature does not match mime type")
        name = f"{uuid.uuid4().hex}{IMAGE_MIMES[mime]}"
        destination = layout["assets"] / state["version"] / name
        _atomic_write(destination, raw)
        return {"path": f"/review-assets/{state['version']}/{name}", "sha256": _sha256_bytes(raw)}


def _assets_root() -> Path:
    return Path(__file__).resolve().parents[1] / "assets"


class ReviewHandler(BaseHTTPRequestHandler):
    server_version = "PrdReviewProvider/1"

    @property
    def config(self) -> dict[str, Any]:
        return self.server.review_config  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; frame-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, value: Any) -> None:
        self._send(status, _json_bytes(value), "application/json; charset=utf-8")

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise PrdReviewError("invalid Content-Length") from exc
        if length <= 0 or length > MAX_JSON_BYTES:
            raise PrdReviewError("request body size is invalid")
        try:
            value = json.loads(self.rfile.read(length))
        except json.JSONDecodeError as exc:
            raise PrdReviewError("request body is invalid JSON") from exc
        if not isinstance(value, dict):
            raise PrdReviewError("request body must be an object")
        return value

    def _authorized(self) -> bool:
        token = self.config.get("write_token")
        if not token:
            return self.config["host"] in LOOPBACK_HOSTS
        return secrets.compare_digest(self.headers.get("X-PRD-Review-Token", ""), token)

    def _require_write(self) -> None:
        if not self._authorized():
            raise PermissionError("write token required")

    def _serve_file(self, path: Path, content_type: str | None = None) -> None:
        if not path.is_file():
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        mime = content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self._send(HTTPStatus.OK, path.read_bytes(), mime)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        layout = _layout(self.config["project_root"])
        try:
            if parsed.path == "/":
                self._serve_file(_assets_root() / "review-shell.html", "text/html; charset=utf-8")
            elif parsed.path == "/review.css":
                self._serve_file(_assets_root() / "review.css", "text/css; charset=utf-8")
            elif parsed.path == "/review.js":
                self._serve_file(_assets_root() / "review.js", "text/javascript; charset=utf-8")
            elif parsed.path == "/document":
                self._serve_file(layout["current_html"], "text/html; charset=utf-8")
            elif parsed.path == "/api/state":
                self._json(HTTPStatus.OK, get_review_state(layout["root"]))
            elif parsed.path == "/api/annotations":
                self._json(HTTPStatus.OK, get_annotations(layout["root"]))
            elif parsed.path == "/api/history":
                self._json(HTTPStatus.OK, list_history(layout["root"]))
            elif parsed.path == "/api/diff":
                version = parse_qs(parsed.query).get("version", [""])[0]
                self._send(HTTPStatus.OK, render_diff(layout["root"], version).encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path.startswith("/review-assets/"):
                relative = PurePosixPath(parsed.path.removeprefix("/review-assets/"))
                if relative.is_absolute() or ".." in relative.parts:
                    raise PrdReviewError("invalid asset path")
                self._serve_file(layout["assets"].joinpath(*relative.parts))
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        except PrdReviewError as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            self._require_write()
            body = self._body()
            root = self.config["project_root"]
            if parsed.path == "/api/annotations":
                result = add_annotation(root, body, int(body.pop("expectedRevision", -1)))
                self._json(HTTPStatus.CREATED, result)
            elif parsed.path == "/api/review/complete":
                result = complete_review(root, int(body.get("expectedRevision", -1)), str(body.get("reviewer", "Reviewer")))
                self._json(HTTPStatus.OK, result)
            elif parsed.path == "/api/images":
                self._json(HTTPStatus.CREATED, save_image(root, body))
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        except PermissionError as exc:
            self._json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except (PrdReviewError, ValueError) as exc:
            status = HTTPStatus.CONFLICT if "revision conflict" in str(exc) else HTTPStatus.BAD_REQUEST
            self._json(status, {"error": str(exc)})

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        try:
            self._require_write()
            match = re.fullmatch(r"/api/annotations/(ann-[0-9a-f]+)", parsed.path)
            if not match:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            body = self._body()
            revision = int(body.pop("expectedRevision", -1))
            result = update_annotation(self.config["project_root"], match.group(1), body, revision)
            self._json(HTTPStatus.OK, result)
        except PermissionError as exc:
            self._json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except (PrdReviewError, ValueError) as exc:
            status = HTTPStatus.CONFLICT if "revision conflict" in str(exc) else HTTPStatus.BAD_REQUEST
            self._json(status, {"error": str(exc)})


def create_server(project_root: Path, host: str, port: int, write_token: str | None) -> ThreadingHTTPServer:
    if host not in LOOPBACK_HOSTS and not write_token:
        raise PrdReviewError("non-loopback serving requires a write token; public writes never default open")
    get_review_state(project_root)
    server = ThreadingHTTPServer((host, port), ReviewHandler)
    server.review_config = {  # type: ignore[attr-defined]
        "project_root": project_root.expanduser().resolve(),
        "host": host,
        "write_token": write_token,
    }
    return server


def main() -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare = subparsers.add_parser("prepare")
    prepare.add_argument("--project-root", type=Path, required=True)
    prepare.add_argument("--source-md", type=Path, required=True)
    prepare.add_argument("--source-html", type=Path, required=True)
    prepare.add_argument("--version", required=True)
    prepare.add_argument("--title", required=True)
    prepare.add_argument("--apply", action="store_true")
    status = subparsers.add_parser("status")
    status.add_argument("--project-root", type=Path, required=True)
    serve = subparsers.add_parser("serve")
    serve.add_argument("--project-root", type=Path, required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=9100)
    serve.add_argument(
        "--write-token-env",
        default="PRD_REVIEW_WRITE_TOKEN",
        help="environment variable containing the non-loopback write token",
    )
    args = parser.parse_args()
    if args.command == "prepare":
        result = prepare_version(
            args.project_root,
            args.source_md,
            args.source_html,
            args.version,
            args.title,
            explicit=args.apply,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.command == "status":
        print(json.dumps(get_review_state(args.project_root), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    write_token = os.environ.get(args.write_token_env)
    server = create_server(args.project_root, args.host, args.port, write_token)
    print(f"PRD review: http://{args.host}:{server.server_address[1]}")
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
