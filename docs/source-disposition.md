# 能力供体处置矩阵

## 规则

- 只抽取可验证的思想、字段和接口，不复制整目录。
- 任何运行历史、个人上下文、凭证风险、全局安装和自动外部副作用均隔离。
- 现有原子 Worker 保持独立，通过 Router 引用，不打包进 Studio。

## 处置矩阵

| 供体能力 | 处置 | 新归属 | 原因 |
|---|---|---|---|
| 根 Studio 的阶段识别与下一步建议 | 重写 | autonomous-studio | 保留导航价值，改为 action + artifact DAG |
| studio-inject 的渐进加载思想 | 下沉 | Context Adapter / references | 只能显式 preview/apply，不默认注入 |
| 根 Studio 普通激活中的更新、Hook 安装和配置改写 | 不采用 | 无 | 宽触发不应产生永久或全局副作用 |
| skills/studio 第二套生命周期 | 迁移说明 | docs/migration.md | 不保留第二个 Router；无证据表明需运行期 shim |
| planning/.planning/.pipeline/.claude 状态推进 | 不采用 | 单一 action engine + Provider runtime | 四套同类状态无法仲裁 |
| stage-gate 的阶段门概念 | 重写 | action engine | 结构化证据、依赖失效、默认 fail-closed |
| status guard 的直接写保护意图 | 重写 | action engine CLI | 所有动作判定走一个入口，不依赖未注册 Hook |
| phase 按需加载 | 保留思想 | Skill references | 避免 Router 百科化 |
| PRD 硬门与代码事实对照 | 重写 | artifact contracts / verifier | 人工与自动模式都绑定 machine contract |
| blockedBy + files DAG | 抽取 | task contract | 稳定定义与动态 run 状态分离 |
| worktree/隔离 clone | 抽取 | Runner / Provider contract | 高风险或长跑才启用，隔离副本不成为权威根 |
| 单 Story 实现、检查、复核、提交 | 重写 | Runner + Validator contract | 使用 immutable review package 和两阶段绑定 |
| 原 autonomous-loop 的 shell/状态/循环实现 | 不采用 | studio-runner 委托 Studio Safe Runtime Provider | 它是持续自审引擎，不是 PRD Runner；无界循环、高权限调用、混合状态与错误码吞噬不迁移 |
| decision-agent-prompt 的判断方法与安全原则 | 下沉重写 | Main Seat protocol + 按需 decision method reference | 保留问题诊断、证据纪律、预算、停止和权限思想；改成 hash 绑定、有限授权、单 decision 输出，不复制旧 Prompt 运行面 |
| Hook stdin 处理 | 重写 | Claude Runtime Adapter | 只接受官方 stdin JSON；缺字段 fail-closed |
| auto-commit/push/deploy | 不采用默认 | 显式 Coordinator/Deploy Adapter | 外部或 Git 副作用必须明确授权 |
| unlimited loop / bypassPermissions | 不采用 | 有界 mission limits | 轮数、时间、费用、路径、网络和外部写入均有上限 |
| 16 条 eval 的有效意图 | 抽取并扩展 | executable eval runner | 从静态期望变成可阻断断言 |
| bundled skills 与重复副本 | 隔离 | 外部原子 Skill 路由 | 17 个冗余实例不进入分发 |
| OMC `self-improve` 的锦标赛与基准迭代思想 | 清洁改写 | studio-self-improve + studio-runner/Provider | 保留 sealed benchmark、单假设候选和有限停止；不复制 OMC 状态、agent 名、破坏性 reset 或自动 push；保留 MIT 来源声明 |
| audit/case/intent/research/log/pid/session | 隔离 | 无 | 敏感上下文和运行态不得进入 Skill 包 |
| Ralph Project Control 安装入口 | Provider 引用 | bootstrap-control | 保持上游只补缺失文件语义 |
| Ralph full 安装入口 | Provider 引用 | bootstrap-full | 只在 staging 调用并应用白名单 diff |
| Ralph RunStore/EventLog/ReviewQueue | 外部委托 | ralph-harness integration | Studio 不重写第二套执行引擎 |
| Agent Surfaces | 白名单桥接 | Provider Adapter | 同名冲突默认阻断，不允许宽泛 overwrite |
| 根 AGENTS/可选 CLAUDE 缺口 | 新增独立动作 | bootstrap-context | 与 control/full 权限域分离 |
| Agent Center 指针 | 新增独立动作 | configure-agent-center | 不由 full bootstrap 隐式写真实路径 |
| 招聘助手薄 AGENTS 与平台差异层 | 抽象 | project-context templates | 提炼权威顺序和边界，不复制招聘领域事实 |
| 招聘助手 Story/hash/event/review/results | 抽象合同 | Runner references/tests | 只提炼通用接口，不复制业务 Story 或运行记录 |
