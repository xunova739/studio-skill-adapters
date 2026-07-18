# Autonomous Studio 清理与结构化重构计划

## 目标

把混合了生命周期 Router、自治循环、Hook 安装器、重复 Skill、项目快照和多套状态的供体，重构为一个默认只读、职责可证明、可在本地 fixture 验证的独立仓库。

最终只保留三类运行职责：

1. autonomous-studio：薄生命周期 Router，一次只选择一个 action。
2. studio-runner：仅在用户显式要求持续执行或恢复 run-id 时工作，消费冻结的 mission/spec/tasks，并委托 Ralph Harness Provider。
3. Runtime / Provider Adapters：显式 preview/apply；默认不安装、不联网、不写全局配置、不提交或推送。

## 写入与只读边界

- 唯一写入根：本仓库。
- 只读供体：下载版 Autonomous Studio、当前安装版、Ralph Harness 母版、招聘助手 Full 案例。
- 禁止在供体中安装、修改、删除、提交、推送或运行副作用脚本。
- 禁止输出、复制或固化凭证值；安全材料只记录路径、类别和计数。
- 不新增第三方依赖；实现与测试仅用 Python 标准库、Shell 与现有工具。
- 不运行旧 Hook 安装器、旧自治循环、自动更新、部署或任何真实项目 bootstrap。

## 已冻结的架构决策

- Router、Runner、Runtime/Provider 必须物理分层；不存在“单 Skill 双入口”。
- 生命周期使用 action + artifact DAG，不用刚性长阶段链。
- 只有一个 action/transition engine；任何直接状态推进都失败。
- Studio 不实现第二套 Ralph RunStore、EventLog 或 ReviewQueue。
- 项目常驻上下文、产品/架构/研究/任务合同、Project Control、单次 runtime 和 Git 分别回答不同问题。
- 每个项目的任务定义只允许一个可编辑源；投影由脚本生成并标记禁止手改。
- Lite / Standard / Full 选择最轻流程；只有 Full 强制 Planner、Executor 和新上下文 Validator，存在 research-question ID 时才启用 Researcher。
- 自动模式是一次显式总授权，不是取消 PRD/mission/tasks/acceptance/checks/预算/停止条件。
- Validator 只能接收 immutable review package；缺证据、非零检查、定义漂移或产品 scope 漂移均 fail-closed。
- bootstrap-control、bootstrap-context、bootstrap-full、configure-agent-center 是四个独立权限动作。
- Provider 安装必须在一次性 staging 中运行并应用白名单 diff；拒绝宽泛 overwrite、运行快照、同名 Surface 冲突和 staging/fixture 绝对路径。
- 长链提速不进入 Router：Runner 维护只读 Run Contract Bundle/hash 索引与 Story/Batch/Phase 检查计划，Provider 负责最多三条完整 Builder→fresh Validator lane、写入/语义/资源冲突、恢复与脱敏指标。
- 小批次最多 5 个 Story，遇 retry/deferred/blocked/paused 立即停；实现 lane 默认 2、稳定后最多 3，只读 lane 默认 3/上限 8；Git Integration Queue 和数据库 apply 永远串行。
- candidate PASS 无合并权；唯一 integration branch 每次合并后重算 product/diff/semantic hash、重跑受影响检查，并使其他陈旧 verdict 回到 retry。
- 既有证据仅在 definition/acceptance、祖先提交、scope product hash 与可重放 checks 全部有效时继承；代码已存在不是 PASS。
- 缺少可丢弃数据库只 defer 受影响 Task；独立 ready Task 与静态数据库合同检查继续。

## P0 回归锁定矩阵

| ID | 必须先复现并锁定的缺陷 | 目标断言 |
|---|---|---|
| P0-HOOK | Hook 依赖旧环境变量，官方 stdin JSON 下静默放行 | Adapter 只解析 stdin 契约；缺字段或异常 fail-closed |
| P0-SKILL | 41/47 Skill 校验失败、入口字段非规范、重复副本漂移 | 最终分发 Skill 100% 通过官方 validator，且无重复 name |
| P0-STATE | planning、.planning、.pipeline、.claude 四套状态竞争 | action engine 是唯一项目级动作判定器；Provider 是唯一 run 状态源 |
| P0-GATE | 直接写状态、跳过 review、缺 evidence 放行 | 非法跳转、直接写入、缺证据和非零 checks 全部拒绝 |
| P0-RUNNER | 自动循环不读取 PRD/mission/tasks | Runner 必须绑定 definition/contract/engine/Git hashes，并一次领取一个 Task |
| P0-SPLIT | Router/Runner/Runtime 没有真正拆分 | 独立目录、独立触发、独立权限与测试证明边界 |
| P0-EVAL | evals.json 无 runner | 可执行 eval runner 收集 trigger、side-effect、state、recovery 和 bootstrap 断言 |
| P0-BOOT | Ralph full 安装夹带运行快照、绝对路径并扩大 overwrite | staging + allowlist + 冲突阻断 + 路径净化的 fixture 测试 |
| P0-SAFE | 普通激活联网、改全局配置、commit/push、启动无界循环 | 默认 inspect 的网络、全局写入、Git 与后台副作用均为零 |
| P0-LONG | 数百 Story 重复读全合同、每 Story 全量测试、文件外语义冲突与环境阻塞扩大 | hash Bundle + 三级检查 + 受控 Wave + scope/semantic/resource 冲突图 + Integration Queue + 局部 defer + 严格证据复用 |

## 实施顺序

### 1. 冻结与证据

- 记录四个只读源的文件清单、大小、聚合 hash 和关键入口。
- 做只输出路径/类别/计数的 secret scan。
- 建立保留、重写、下沉、兼容、隔离和不采用矩阵。
- 复核会影响实现的 Hook stdin、状态写入者、重复 Skill、Provider 安装边界。

### 2. 先锁行为

- 建立标准库测试框架与可执行 eval runner。
- 先写 P0 失败用例，再实现生产代码。
- 所有测试只在本仓库临时目录或一次性 fixture 中写入。

### 3. 建立清洁结构

- 初始化受治理的 installable Skill，并生成 agents/openai.yaml。
- 实现 artifact map、action engine、合同 hash、证据失效与角色权限。
- 提供薄项目上下文模板和 marker-bounded preview。
- 实现 Ralph Provider discovery/preview/staging/apply/status bridge，不复制上游执行引擎。
- 将 Claude、Codex 与未来平台差异限制在 Adapter 层；删除未接通的内部平台占位 Adapter。

### 4. 集成与安全

- 用 fixture 验证 control/context/full/agent-center 四个权限动作。
- Hook fixture 使用官方 stdin JSON。
- 安全检查拒绝 secret-like 内容、个人绝对路径、运行历史、高权限默认和自动 push。
- 记录迁移映射：当前版、新版、planning、.planning、.pipeline 与既有 docs/spec 根。

### 5. 独立验收

- 运行 quick validation、单元/集成/eval、语法、静态、安全和 git diff --check。
- 用最小上下文新子代理分别 forward-test Router、Runner。
- 用独立只读 Validator 反证架构、状态、证据、bootstrap 与副作用主张。
- 任何 RETRY 先修复再重跑，不用文档存在替代运行证据。

## 提交策略

每个提交只承载一个可逆语义：

1. 冻结计划与基线证据。
2. P0 回归测试与 eval harness。
3. Router/action engine 与上下文合同。
4. Runner/证据/恢复合同。
5. Ralph Provider 与 Runtime/平台 Adapters。
6. 迁移、安全与最终验证材料。

每次只显式暂存本需求文件，提交使用 Lore trailers；不 push、不建远程、不发 PR。

## 完成门

- 两个源版与 Ralph 母版结束聚合 hash 与开始时一致；招聘助手若有外部 `.omc/.omx` runtime 漂移，必须同时证明 Git HEAD 未移动、tracked/index 零差异并在回执中显式列为 volatile-runtime drift，不能伪报四项聚合一致。
- 所有最终 Skill 均通过官方 validator，入口不超过 200 行且无非规范 frontmatter。
- 只有一个主 Router、一个显式 Runner、一个 Provider runtime 和一个 action engine。
- 默认调用零网络、零全局写入、零 Git 副作用、零后台循环。
- 缺 evidence、定义/hash 漂移、非法 action、Validator 非隔离或非零 checks 均不能完成。
- control/context/full/agent-center 全部只在 fixture 真实验证。
- 测试、eval、静态、安全、forward-test 与独立验收均有新鲜证据。
- 在凭证轮换与上游历史清理完成前，正式安装、分享和发布保持阻断。

## 2026-07-13 个人本地版收口

最新用户授权把“清洁重构”和“个人机器安装”合并为同一需求，但不允许把旧公司包改名后继续使用。执行顺序固定为：

1. 先用回归测试锁定本地安装必须保留完整 bundle、只暴露受治理的正式 Skill、旧递归 `studio` 不再被发现、Codex/Claude 指向同一版本。
2. 把旧公司母目录原子移动到非发现 archive；不复制、不扫描输出其凭证值，也不把 archive 放进 Git 或分发包。
3. 用内容 hash 命名完整本地 bundle；`global`、Codex 与 Claude 入口只通过软链接暴露受治理的 `packages/*` Skill。
4. 在独立 Local Workspace Provider 中把文档、Base、表格、云盘和消息路由到既有 Feishu CLI/Skills。认证留在 `lark-cli`；user 资源会话与 bot 消息能力分别验证，缺少对应证据时必须 fail-closed。
5. GitHub 发布目标放在 Provider 合同与 Git remote，不写回 Skill frontmatter。目标仓库为 `xunova739/studio-skill-adapters`，只允许显式 demand branch / draft PR，不启用自动 push。
6. 删除未接通的公司平台 Adapter；数据库审批术语泛化为外部环境所有者审批，但 Database Migration Provider、真实 Agent、worktree/merge 和数据库连接继续保持未配置。
7. 安装前后分别运行 Skill validator、完整测试、eval、秘密扫描、链接/加载检查与 Git diff 检查；只在证据通过后切换入口。

本阶段推翻的只是旧“清洁产物不得本地安装”限制。旧公司历史、凭证形态文件和供体仍不得分享或发布；允许分享的是重新扫描通过、没有供体 `.git`/运行态/archive 的清洁本地版 bundle。
