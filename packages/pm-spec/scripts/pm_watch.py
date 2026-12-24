"""Project-local, read-only drift reminders for explicitly registered PM modules."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile


def need(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    obj = json.loads(path.read_bytes())
    need(isinstance(obj, dict), f"{path.name} 须为 JSON 对象")
    return obj


def save(path, value):
    raw = value if isinstance(value, bytes) else (
        json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    ).encode()
    if path.exists() and raw == path.read_bytes():
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(raw)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def digest(root, name):
    need(isinstance(name, str) and name and not any(ord(c) < 32 for c in name),
         "无效的项目文件名")
    rel = Path(name)
    need(not rel.is_absolute() and rel.as_posix() == name and ".." not in rel.parts
         and ".git" not in rel.parts and ".codex" not in rel.parts, "只接受项目内普通文件")
    path = root
    for part in rel.parts:
        path = path / part
        need(not path.is_symlink(), f"拒绝符号链接 {name}")
    if not path.exists():
        return None
    need(path.is_file(), f"只登记单个文件 {name}")
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot(root, names):
    result = {}
    for name in names:
        current = digest(root, name)
        need(current, f"缺少文件 {name}，请核实来源或迁移路径")
        result[name] = current
    return result


def initialize(config, state, script, hooks):
    cfg = load(hooks) if hooks.exists() else {}
    events = cfg.setdefault("hooks", {})
    need(isinstance(events, dict), "hooks 须为对象")
    source = Path(__file__).read_bytes()
    need(not script.exists() or script.read_bytes() == source,
         "项目提醒脚本版本不同，请先审查差异，未覆盖")
    command = "python3 -I -B " + shlex.quote(str(script)) + " hook"
    for event in ("SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"):
        groups = events.setdefault(event, [])
        need(isinstance(groups, list), f"无效的 {event} 配置")
        installed = False
        for group in groups:
            need(isinstance(group, dict) and isinstance(group.get("hooks"), list),
                 f"无效的 {event} 分组")
            for item in group["hooks"]:
                need(isinstance(item, dict), "无效的 Hook")
                if item.get("command") == command:
                    installed = True
        if not installed:
            new_group: dict = {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
            if event == "PostToolUse":
                new_group["matcher"] = "^(apply_patch|Edit|Write)$"
            groups.append(new_group)
    config.mkdir(exist_ok=True)
    save(script, source)
    if not state.exists():
        save(state, {"version": 1, "modules": {}})
    save(hooks, cfg)
    print("项目提醒已登记。请在 Codex 核对 Hook 信任状态，未自动授信。")


def check(root, modules, selected):
    need(modules, "尚未登记模块，请先 track")
    if selected:
        need(selected in modules, f"未登记模块 {selected}")
    warnings = []
    for key in ([selected] if selected else sorted(modules)):
        row = modules[key]
        need(isinstance(row, dict), "模块记录格式无效")
        changed = []
        for section in ("watch", "review"):
            files = row.get(section)
            need(isinstance(files, dict) and files, f"{key} 缺少 {section}")
            for name, previous in files.items():
                current = digest(root, name)
                if not current or previous != current:
                    changed.append(name + ("" if current else "（已删除）"))
        if changed:
            warnings.append(f"{key} 变更 {'、'.join(changed)}。请复核 {'、'.join(row['review'])}。")
    if warnings:
        warnings.append("核实现行口径、受影响页面和回归用例。按需回填，未变说明依据，复核后显式 ack。")
    return "\n".join(warnings)


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, timeout=6, check=True).stdout.rstrip("\n")


def manage_git(root, enable, modules_file):
    """Register only this checkout. Never chain or replace somebody else's hook."""
    need(Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root,
         "请指定 Git 工作区根目录")
    configured = subprocess.run(["git", "-C", str(root), "config", "--get", "core.hooksPath"],
                                capture_output=True, timeout=5)
    need(configured.returncode == 1, "已有自定义 hooksPath，请由维护者合并调用")
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    hooks = common / "hooks"
    target = hooks / "post-commit"
    need(not hooks.is_symlink() and not target.is_symlink(), "拒绝符号链接 Hook")
    # Keep reviewed code outside the working tree and pin one path per installation.
    runner = Path(__file__).resolve()
    need(root not in runner.parents, "请从已审核的外部 Skill 目录运行安装命令")
    quote = shlex.quote
    marker = "# pm-review-v1 " + sha256(str(root).encode()).hexdigest()
    extra = ""
    if modules_file:
        need(digest(root, modules_file), "模块目录不存在")
        extra = " --modules-file " + quote(modules_file)
    text = (f"#!/bin/sh\n{marker}\n"
            f'[ "$(pwd -P)" = {quote(str(root))} ] || exit 0\n'
            f'{quote(sys.executable)} -I -B {quote(str(runner))} git-event --root .{extra} >&2\n'
            'exit 0\n')
    if target.exists():
        need(target.is_file() and target.read_text() == text,
             "已有其他 post-commit 或内容已变，保留原文件。请由维护者合并调用")
        if not enable:
            target.unlink()
            print("仅移除了本工作区匹配的提交提醒")
        return
    if enable:
        hooks.mkdir(exist_ok=True)
        with target.open("x") as handle:
            handle.write(text)
        target.chmod(0o700)
        print("已登记本工作区的 Git 提交后提醒，不会阻止提交")


def git_impact(root, modules_file):
    if not modules_file:
        return ""
    need(digest(root, modules_file), "模块目录不存在")
    scanner = Path(__file__).resolve().parents[2] / "spec-to-contract/scripts/check_impact.py"
    need(scanner.is_file(), "影响检查工具缺失，请手动复核")
    paths = git(root, "diff-tree", "--root", "--first-parent", "-m", "--no-commit-id",
                "--no-renames", "--name-only", "-r", "-z", "HEAD").split("\0")
    paths = sorted(set(filter(None, paths)))
    if not paths:
        return ""
    need(len(paths) <= 300 and not any(p.startswith("-") for p in paths),
         "提交范围需单独执行影响检查")
    result = subprocess.run([sys.executable, "-B", str(scanner), "--root", str(root),
                             "--modules", modules_file, "--changed", *paths],
                            capture_output=True, text=True, timeout=10)
    need(result.returncode in (0, 1), "提交影响分析失败，请手工核查")
    report = json.loads(result.stdout)
    names = "、".join(report["affectedModules"]) or "未识别"
    return (f"提交影响模块：{names}。静态候选，需复核。"
            f"未映射 {len(report['unmapped'])} 项，检查问题 {len(report['issues'])} 项。")


def run(args):
    root = args.root.resolve(strict=True)
    config = root / ".codex"
    state, script, hooks = (config / file for file in ("pm-watch.json", "pm-watch.py", "hooks.json"))
    need(root.is_dir() and root not in (Path.home(), Path(root.anchor)), "请指定项目目录")
    need(not any(p.is_symlink() for p in (config,state,script,hooks)), "拒绝配置符号链接")
    key = args.module
    if key:
        need(re.fullmatch(r"MOD-[a-zA-Z0-9][a-zA-Z0-9._-]*",key), "请使用稳定模块 ID，如 MOD-LOAN")
    if args.command == "init":
        initialize(config, state, script, hooks)
        return 0
    if args.command in ("enable-git","disable-git"):
        if args.command == "enable-git":
            need(state.exists() and load(state).get("modules"), "请先启用并登记模块")
        manage_git(root, args.command == "enable-git", args.modules_file)
        return 0
    need(state.exists(), "未登记项目，请先 init")
    doc = load(state)
    modules = doc.get("modules")
    need(doc.get("version") == 1 and isinstance(modules,dict), "无效的项目登记文件")
    if args.command == "track":
        need(not set(args.watch) & set(args.review), "请区分监测与复核文件")
        if key in modules:
            row = modules[key]
            need(set(row["watch"]) == set(args.watch) and set(row["review"]) == set(args.review),
                 "已登记范围不同，请先核对目录和影响范围，未重置基线")
            print("原登记已保留，请运行 check 核对")
            return 0
        modules[key] = {"watch":snapshot(root,args.watch), "review":snapshot(root,args.review)}
    elif args.command == "ack":
        need(key in modules, f"未登记模块 {key}")
        need(args.reason.strip(), "请记录回填或维持原口径的依据")
        row = modules[key]
        modules[key] = {"watch":snapshot(root,row["watch"]), "review":snapshot(root,row["review"]),
                        "reason":args.reason.strip()}
    else:
        message = check(root, modules, key)
        if args.command == "git-event":
            if message:
                print(message)
            impact = git_impact(root, args.modules_file)
            if impact:
                print(impact)
            return 0
        if args.command == "hook":
            response = {}
            if message:
                response["systemMessage"] = message
                if args.event in ("SessionStart", "UserPromptSubmit", "PostToolUse"):
                    response["hookSpecificOutput"] = {"hookEventName": args.event, "additionalContext":message}
            print(json.dumps(response,ensure_ascii=False))
            return 0
        print(message or "已登记文件无变化；未验证业务正确性")
        return int(bool(message))
    save(state,doc)
    print(f"{key} 已更新登记基线，其他模块保持原样。")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command",required=True)
    for cmd in ("init","track","check","ack","hook","enable-git","disable-git","git-event"):
        sub = subs.add_parser(cmd)
        default = Path(__file__).resolve().parents[1] if cmd == "hook" else Path.cwd()
        sub.add_argument("--root",type=Path,default=default)
        sub.add_argument("--module",required=cmd in ("track","ack"))
        if cmd in ("enable-git","disable-git","git-event"):
            sub.add_argument("--modules-file")
        if cmd == "track":
            sub.add_argument("--watch",action="append",required=True)
            sub.add_argument("--review",action="append",required=True)
        if cmd == "ack":
            sub.add_argument("--reason",required=True)
    args = parser.parse_args()
    try:
        if args.command == "hook":
            event = json.load(sys.stdin)
            need(isinstance(event,dict), "无效 Hook 输入")
            args.event = event.get("hook_event_name")
            need(args.event in ("SessionStart","UserPromptSubmit","PostToolUse","Stop"), "不支持的 Hook 事件")
            if event.get("cwd"):
                Path(event["cwd"]).resolve().relative_to(args.root.resolve())
        return run(args)
    except (KeyError,TypeError,OSError,ValueError,subprocess.SubprocessError) as exc:
        if args.command == "hook":
            print(json.dumps({"systemMessage":"项目提醒未完成，请在当前项目执行 pm_watch.py check。"},
                             ensure_ascii=False))
            return 0
        print(f"检查失败：{exc}",file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
