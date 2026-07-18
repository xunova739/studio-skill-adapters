# 浏览器评审与版本规则

## 何时使用

仅在用户明确要求浏览器预览、选词批注、版本对比、归档或把评审结果交回 Agent
时启用。普通 PRD 编写不启动服务器、不创建 HTML，也不产生评审状态。

## 权威与写入边界

- `planning/prd/current.md`：当前 canonical PRD。
- `planning/prd/current.html`：只读浏览器投影，不是第二份产品口径。
- `planning/prd/annotations.json`：当前版本结构化批注、revision 和 document hash。
- `planning/prd/review-complete.json`：用户点击完成后产生的 Agent 交接事件。
- `planning/prd/archive/Vx/Vx.y/`：旧版 PRD、HTML、批注、完成事件和 manifest。
- `planning/prd/versions/Vx.y/`：每个激活版本的不可覆盖快照。

浏览器不得直接修改 `current.md`。Agent 读取 `review-complete.json` 与
`annotations.json`，逐条决定采纳、部分采纳或拒绝，再由 `pm-spec` 修改新的版本源。

## 激活和归档

先把新 Markdown 和 HTML 放在项目内的候选路径，再从 bundle 根目录执行：

```bash
python3 integrations/prd-review/scripts/prd_review_provider.py prepare \
  --project-root <project-root> \
  --source-md <project-relative-new.md> \
  --source-html <project-relative-new.html> \
  --version V5.1 \
  --title "<PRD title>" \
  --apply
```

Provider 在项目锁内校验版本单调递增和候选文件边界；若已有当前版本，先归档
当前 Markdown、HTML、批注、完成事件和 hash manifest，再写入新 current、清空
批注并生成 receipt。任何已有版本目录都拒绝覆盖。

## 启动评审

本地默认：

```bash
python3 integrations/prd-review/scripts/prd_review_provider.py serve \
  --project-root <project-root>
```

默认仅绑定 `127.0.0.1`。非 loopback 绑定必须先把短期 token 放入
`PRD_REVIEW_WRITE_TOKEN`（或用 `--write-token-env` 指定另一环境变量名）；不得把 token
直接放入命令行，也不得自动调用
公网端口映射。公开分享若只需阅读，应使用独立只读静态导出，而不是暴露本地写 API。

## Agent 接管

普通 Codex/Claude 会话不会被浏览器自动唤醒。用户点击“完成本轮评审”后，Provider
写入 hash 绑定的完成事件：

1. 当前会话在用户说“批完了”后读取该事件；或
2. 已显式启动的 Studio 长期 run 由 Provider 监听该事件，再唤醒 Main Seat。

没有完成事件时可以保存草稿批注，但 Agent 不得推断本轮人工评审已经结束。
