# Project Context Marker Contract

- AGENTS marker: STUDIO-CONTEXT:BEGIN / STUDIO-CONTEXT:END。
- Claude difference marker: STUDIO-CLAUDE:BEGIN / STUDIO-CLAUDE:END。
- 缺失 AGENTS 时可在 explicit apply 创建薄入口。
- 已有文件先生成 unified preview；apply 前校验原内容 hash。
- marker 已存在时只替换 marker 内内容，不改用户其他规则。
- 重复 apply 不产生重复块。
- CLAUDE 仅在选择 Claude 且确有平台差异时生成。
- Claude 项目入口在 marker 外保留且仅保留一条独立的 `@AGENTS.md`；重复 apply 会规范化重复导入，不复制通用规则。
- Claude Code 启动时展开 `@AGENTS.md`，让任意底层模型（包括 GLM-5.2）读取同一套通用项目规则；这只是上下文导入，不是模型路由或模型硬编码。
- `resolve_claude_startup_context` 作为本地只读启动契约 fixture：要求 `@AGENTS.md` 是首个且唯一导入，展开后 hash 绑定 CLAUDE 与 AGENTS；它不调用或伪造外部模型运行。
- symlink、路径越界、内容漂移或模板 hash 异常均阻断。
