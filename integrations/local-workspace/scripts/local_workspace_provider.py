#!/usr/bin/env python3
"""Build and atomically install the path-neutral personal workspace profile."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Dict, Mapping


class LocalWorkspaceProviderError(RuntimeError):
    pass


CONFIG_RELATIVE_PATH = ".studio/providers/local-workspace.json"
GITHUB_REPOSITORY = "xunova739/studio-skill-adapters"
GITHUB_REMOTE_URL = "https://github.com/xunova739/studio-skill-adapters.git"
REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ROUTES = {
    "documents": "lark-doc",
    "base": "lark-base",
    "sheets": "lark-sheets",
    "drive": "lark-drive",
    "messages": "lark-im",
}
BOT_MESSAGE_COMMAND = "lark-cli im +messages-send"
BOT_MESSAGE_SCOPE = "im:message:send_as_bot"
BOT_MESSAGE_EVIDENCE = {
    "unverified",
    "operator-confirmed-prior-success",
    "live-send-receipt",
}


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def build_profile(
    github_repository: str,
    lark_user_auth_verified: bool,
    bot_message_evidence: str,
) -> Dict[str, object]:
    if (
        not isinstance(github_repository, str)
        or not REPOSITORY_PATTERN.fullmatch(github_repository)
        or github_repository != GITHUB_REPOSITORY
    ):
        raise LocalWorkspaceProviderError(
            "GitHub repository is outside the local Studio allowlist"
        )
    if not isinstance(lark_user_auth_verified, bool):
        raise LocalWorkspaceProviderError("Feishu user auth evidence must be boolean")
    if bot_message_evidence not in BOT_MESSAGE_EVIDENCE:
        raise LocalWorkspaceProviderError("Feishu bot message evidence is invalid")

    bot_message_verified = bot_message_evidence != "unverified"

    routes = {
        capability: {
            "skill": skill,
            "identity": "bot" if capability == "messages" else "user",
            "status": (
                "available"
                if (
                    bot_message_verified
                    if capability == "messages"
                    else lark_user_auth_verified
                )
                else (
                    "blocked-unverified-bot-capability"
                    if capability == "messages"
                    else "blocked-unverified-user-auth"
                )
            ),
        }
        for capability, skill in ROUTES.items()
    }
    return {
        "schemaVersion": 2,
        "providerId": "local-workspace",
        "communication": {
            "provider": "lark-cli",
            "executable": "lark-cli",
            "authentication": "split-user-oauth-and-bot-app-session",
            "userResources": {
                "identity": "user",
                "authVerified": lark_user_auth_verified,
            },
            "botMessages": {
                "identity": "bot",
                "capabilityVerified": bot_message_verified,
                "verificationBasis": bot_message_evidence,
                "command": BOT_MESSAGE_COMMAND,
                "requiredScope": BOT_MESSAGE_SCOPE,
            },
            "routes": routes,
            "credentialStorage": "forbidden",
        },
        "sourceControl": {
            "provider": "github",
            "repository": github_repository,
            "remoteName": "origin",
            "remoteUrl": GITHUB_REMOTE_URL,
            "defaultBranch": "main",
            "publishPolicy": "explicit-demand-branch-draft-pr",
            "autoPush": False,
            "forcePush": False,
        },
        "deniedLegacyProviders": [
            "dingtalk-mcp",
            "gitlab",
            "internal-cloud-schedulers",
        ],
        "externalWrites": "explicit-only",
    }


def validate_profile(profile: Mapping[str, object]) -> Dict[str, object]:
    if not isinstance(profile, Mapping):
        raise LocalWorkspaceProviderError("local workspace profile must be an object")
    communication = profile.get("communication")
    source_control = profile.get("sourceControl")
    if not isinstance(communication, Mapping) or not isinstance(
        source_control, Mapping
    ):
        raise LocalWorkspaceProviderError(
            "local workspace profile is missing provider sections"
        )
    user_resources = communication.get("userResources")
    bot_messages = communication.get("botMessages")
    if not isinstance(user_resources, Mapping) or not isinstance(
        bot_messages, Mapping
    ):
        raise LocalWorkspaceProviderError(
            "local workspace profile is missing Feishu identity evidence"
        )
    expected = build_profile(
        github_repository=str(source_control.get("repository", "")),
        lark_user_auth_verified=user_resources.get("authVerified"),
        bot_message_evidence=bot_messages.get("verificationBasis"),
    )
    if dict(profile) != expected:
        raise LocalWorkspaceProviderError(
            "local workspace profile differs from the closed contract"
        )
    return expected


def assert_capability_allowed(
    profile: Mapping[str, object], capability: str
) -> Dict[str, str]:
    validated = validate_profile(profile)
    routes = validated["communication"]["routes"]
    if capability not in routes:
        raise LocalWorkspaceProviderError("unknown Feishu capability")
    route = routes[capability]
    if route["status"] != "available":
        raise LocalWorkspaceProviderError(
            "Feishu capability is blocked until its CLI evidence is verified"
        )
    return dict(route)


def _serialize(profile: Mapping[str, object]) -> bytes:
    validated = validate_profile(profile)
    return (
        json.dumps(validated, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def plan_configuration(
    target_root: Path,
    profile: Mapping[str, object],
    explicit: bool,
) -> Dict[str, object]:
    if explicit is not True:
        raise LocalWorkspaceProviderError(
            "local workspace configuration requires an explicit request"
        )
    target_root = target_root.resolve()
    if not target_root.is_dir():
        raise LocalWorkspaceProviderError("target root must be an existing directory")
    target = target_root / CONFIG_RELATIVE_PATH
    if target.is_symlink():
        raise LocalWorkspaceProviderError("local workspace config must not be a symlink")
    before = target.read_bytes() if target.exists() else b""
    after = _serialize(profile)
    return {
        "schemaVersion": 1,
        "action": "configure-local-workspace",
        "beforeSha256": _sha(before),
        "afterSha256": _sha(after),
        "after": after.decode("utf-8"),
        "changed": before != after,
    }


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".local-workspace-", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def apply_configuration(
    target_root: Path, plan: Mapping[str, object]
) -> Dict[str, object]:
    if plan.get("action") != "configure-local-workspace":
        raise LocalWorkspaceProviderError("invalid local workspace preview")
    target_root = target_root.resolve()
    target = target_root / CONFIG_RELATIVE_PATH
    if target.is_symlink():
        raise LocalWorkspaceProviderError("local workspace config must not be a symlink")
    before = target.read_bytes() if target.exists() else b""
    if _sha(before) != plan.get("beforeSha256"):
        raise LocalWorkspaceProviderError("local workspace config changed after preview")
    after = str(plan.get("after", "")).encode("utf-8")
    if _sha(after) != plan.get("afterSha256"):
        raise LocalWorkspaceProviderError("local workspace preview hash is invalid")
    if not plan.get("changed"):
        return {"changed": 0, "paths": []}
    _atomic_write(target, after)
    return {"changed": 1, "paths": [CONFIG_RELATIVE_PATH]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("target_root", type=Path)
    parser.add_argument("--github-repository", default=GITHUB_REPOSITORY)
    parser.add_argument("--lark-user-auth-verified", action="store_true")
    parser.add_argument(
        "--bot-message-evidence",
        choices=sorted(BOT_MESSAGE_EVIDENCE),
        default="unverified",
    )
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    profile = build_profile(
        github_repository=args.github_repository,
        lark_user_auth_verified=args.lark_user_auth_verified,
        bot_message_evidence=args.bot_message_evidence,
    )
    plan = plan_configuration(args.target_root, profile, explicit=True)
    result = (
        apply_configuration(args.target_root, plan)
        if args.apply
        else {"changed": int(bool(plan["changed"])), "paths": [CONFIG_RELATIVE_PATH]}
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
