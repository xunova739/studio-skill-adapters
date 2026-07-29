# Autonomous Studio 目标架构

## 设计结论

系统不再是一个承载所有流程的胖 Skill，而是“一个薄 Router、一个需求发现 Worker、一个产品规格 Worker、一个实施合同编译 Worker、一个显式 Runner、一个外部 Harness Provider、一个 project action engine，以及若干显式 Adapter”。

~~~mermaid
flowchart LR
    U["用户请求"] --> R["autonomous-studio Router"]
    R --> A["单一 action engine"]
    A --> DD["demand-discovery 需求发现 Worker"]
    DD --> PM["pm-spec 产品规格 Worker"]
    A --> PM["pm-spec 产品规格 Worker"]
    PM --> PR["PRD Review Provider"]
    PR --> BR["浏览器批注 / 版本对比"]
    PR --> PH["归档、批注、完成事件"]
    PM --> STC["spec-to-contract"]
    A --> W["原子 Worker / Context Adapter"]
    A --> SR["studio-runner"]
    SR --> MS["Main Seat 决策角色"]
    MS --> P["Studio Safe Runtime Provider"]
    SR --> RP["Ralph Harness Adapter"]
    RP --> TC["Task Context Compiler / Occupancy Projection"]
    TC --> W
    P --> V["隔离 Validator"]
    SR --> SE["Database Schema Executor"]
    SE --> DM["Database Migration Provider"]
    DM --> DV["Database Evidence Validator"]
    A --> C["Project Control"]
    A --> LW["Local Workspace Provider"]
    LW --> F["Feishu CLI / Skills"]
    LW --> GH["GitHub demand branch / draft PR"]
    W --> G["Git / 产品代码"]
    V --> G
    DM -. "外部环境授权连接；本地不连接" .-> DB["External Database"]
    R -. "只读解析" .-> M["artifact map"]
~~~

Router 选择动作，Runner 在每条 lane 只编排一个 Task，执行角色只能领取与自身权限一致的 Task，Provider 独占单次 run 状态，Validator 给出绑定证据。Code Executor、Database Schema Executor 与 Validator 彼此分离；Database Migration Provider 是唯一允许接触外部环境授权数据库连接的执行面。本地实现不连接真实外部数据库，也不读取凭证。个人文档/协作和代码托管通过独立 Local Workspace Provider 路由，不进入 Router。

Router 在实施前还执行变更深度分流：业务边界不变、同一模块 1-3 个文件的明确 Bug 走 Lite；触及权限、状态、数据事实或上下游的 Bug 走 Standard + Mini Spec；问题、责任、流程或业务事实不清时先交给 demand-discovery；已收敛的新产品口径再交给完整 PM Spec。追踪到更大影响面时必须升级，不能用少写文件的方式伪装成 Lite。

## 组件边界

| 组件 | 负责 | 明确不负责 |
|---|---|---|
| autonomous-studio | inspect、artifact map、选择一个 action、校验显式权限、收口 | 安装 Hook、后台循环、复制 Worker 流程、自动 commit/push |
| demand-discovery | 在 PRD 前澄清问题、目标、角色、流程、异常、业务事实与表收敛约束 | 编写 PRD、物理表/RPC/RLS 设计、实施合同或产品代码 |
| pm-spec | 从完整角色、上下游、数据语义、权限、状态、异常与补偿分析形成产品推荐和 PRD | 早期需求探索、技术选型、数据库表设计、机器 Task 合同或产品代码 |
| PRD Review Provider | 显式激活一轮只读 HTML 投影、选文批注、结构化回写、版本对比、不可覆盖归档与 hash 绑定完成事件 | 修改 canonical Markdown、决定产品口径、替代 pm-spec、默认公网暴露或伪造 Agent 已接管 |
| spec-to-contract | 把已批准 PRD 和仓库事实编译为唯一机器 Task 源、DAG、写入 scope、验收和环境边界 | 产品决策、产品代码、runtime 状态、公司环境操作 |
| action engine | canonical project state 的 CAS 写入与 action receipt | Story attempt/status/retry、长期设计正文 |
| studio-runner | mission、单 Task、预算、review package、证据失效、提交计划，以及无状态 `StudioActionResult` / `continue` / `submit` 合同 | 第二套 RunStore/EventLog/ReviewQueue，或替 Provider 保存 pull 状态 |
| Main Seat | 在显式有限授权内选择下一 Task、retry/defer/pause、请求批准或规划修订 | 产品代码、验收、merge、数据库批准/apply、安装、全局配置、凭证、Mission 扩张 |
| Studio Safe Runtime Provider | run-id、CAS snapshot、append-only event、lease/heartbeat、预算/retry/recovery、hash-bound process receipt | 产品/Git/数据库/全局写入；未配置 Adapter 时不启动真实 Agent |
| Runner execution policy | Run Contract Bundle、Story/Batch/Phase check plan、严格 evidence inheritance、局部环境 defer | 合同正文副本、真实调度或运行状态 |
| Ralph integration | 版本发现、control/full staging、精确 manifest、冲突/路径/能力门 | 复制或改写上游执行引擎、默认启用危险 run |
| Ponytail Plugin | 独立全局提供最小实现、当前 diff 过度设计 review 和阶段性全库 audit | 正确性、安全、产品决策，或从 Studio run 内自行安装/升级 |
| Provider execution policy | 只读 lane、写入 scope/资源锁、受控 Batch、脱敏瓶颈指标 | 放开 blocked run、执行 Git/DB 或保存合同/原始输出 |
| Database Schema Executor | 编写声明式 migration manifest、限定能力/范围、声明回滚策略 | 修改产品代码、执行 SQL、连接数据库、读取凭证、审批自己的变更 |
| Database Migration Provider | 校验环境所有者批准绑定后按 manifest apply，逐 operation/capability 返回脱敏证据 | 接受任意 SQL、DML/Drop、范围外 DDL、暴露凭证、把部分应用报成完成 |
| Database Evidence Validator | 只读校验 manifest/approval/apply/verification 的 hash、范围、完整性与状态推进 | 执行迁移、修改 manifest 或替缺失证据背书 |
| Context Adapter | 薄 AGENTS、可选平台差异、marker preview/apply | 把长流程或运行状态写入常驻入口 |
| Task Context Compiler | 每个 Task 的只读依赖发现、完整阅读计划、模型送达凭证、scope-gap 和跨会话指针 | 修改 Task 定义、放宽写入范围、用摘要替代关键源文件 |
| Claude Adapter | 官方 stdin parser、项目级显式安装/卸载 | 旧式环境变量、用户全局 settings |
| Local Workspace Provider | 将已验证 Feishu CLI user 资源与 bot 消息能力分别路由到独立 lark Skills，并把发布目标绑定到个人 GitHub 仓库 | 保存飞书凭证、混淆 user/bot 身份、绕过单次发送授权、自动 push、把旧公司包复制进分发 |
| eval runner | 真实 fixture、trigger/side-effect/state/bootstrap 断言 | 静态期望列表 |

## 每类事实一个权威源

| 事实 | 权威源 | 不得写入 |
|---|---|---|
| 常驻导航与稳定红线 | 根 AGENTS + artifact map | Provider runtime、平台副本 |
| 产品目标与验收 | PRD | Story attempt、实施完成状态 |
| 当前 PRD 评审正文 | `planning/prd/current.md` | HTML 投影、批注或完成事件 |
| PRD 人工批注与交接 | `annotations.json` + `review-complete.json` + version/hash | 当前对话记忆、HTML 内联数据、Runner review queue |
| 架构边界与取舍 | ARCHITECTURE | 运行事件 |
| 外部事实 | 可选 RESEARCH，按 question ID | 模型猜测、资料堆积 |
| Task 定义 | artifact map 指定的唯一 editable source | runtime status/retry |
| 数据库迁移意图与允许范围 | Task/Mission + hash 绑定的声明式 manifest | 产品代码、自由文本 SQL、Provider 临时状态 |
| 外部数据库批准 | 外部 approval receipt，绑定 manifest/scope/capabilities/connection reference | manifest 本身、模型自报、Project Control |
| 数据库实际结果 | Database Migration Provider 的 apply/verification receipt | Task 文本、普通 check 输出、部分成功推断 |
| 跨会话意图/决定/稳定现实 | Project Control | 单次 attempt/status |
| 单次执行当前态 | Provider state.json | 项目长期合同 |
| run 内读取索引 | Run Contract Bundle（artifact/section ID + hash） | 合同正文、第二份 PRD/Task |
| Task 阅读与占用证据 | Provider 派生的 context plan/delivery receipt/occupancy projection | Task 定义、第二份 Story 状态账本 |
| 单步 Agent 交接 | Provider 生成并绑定的 `StudioActionResult` + submission receipt | Adapter 私有状态、聊天摘要或第二份任务账本 |
| 运行审计 | append-only event/progress | 当前态反推或手工覆盖 |
| 性能指标 | Provider metric sample/aggregate（ID/hash/数字/分类） | 原始输出、合同正文、凭证、个人路径 |
| review 闭环 | Provider review queue/results | PRD 或 reality ledger |
| 实际实现 | Git base/Story commit/product hash | Markdown 自报完成 |

业务审核与技术证据保留同一份事实，但使用两层表达：先说用户、角色、流程、数据、异常和验收，再给路径/hash/check。每个技术路径后必须附业务模块和本次作用说明，不创建另一份业务结论。

## Action 模型

Router 每次只返回以下之一：

- inspect
- bootstrap-control
- bootstrap-context
- bootstrap-full
- configure-agent-center
- discover
- specify
- research
- plan
- prepare-change
- execute-one
- verify
- finalize
- deploy
- run
- resume

inspect 默认只读。bootstrap、配置、部署、run/resume 和其他外部副作用 action 必须 explicit。research 只有在存在批准的 research-question ID 时可选。

Runner 与 Agent Adapter 之间使用 pull 协议，不把 Agent 变成长驻状态机：

1. Adapter 以精确动作 `continue` 请求下一步，Provider 返回一个
   `StudioActionResult`。
2. `next_action_ready` 只开放结果中声明的 `writeTargets`，并附带
   `readGroups` 与提交合同。结构化 PRD/架构/Task 工件可按 hash 绑定的字段组读取；
   代码、测试、依赖源始终进入 `mustReadFull`，不能用摘要或字段选择器替代。
3. `user_gate` 在展示问题前执行 `preResponseReadGate`；缺送达回执时不能向用户
   提问，避免在未读产品上下文时制造伪澄清。
4. Agent 用精确动作 `submit` 回传同一个 `requestRef`、合同 fingerprint、读取送达
   回执与目标产物 hash。Provider 校验通过后，下一次 `continue` 才能推进。
5. `repair_required` 只开放 envelope 中的目标、字段与写入范围，并返回精确
   `resubmitAction`；有效内容默认保留，不允许整份重写。

`StudioActionResult` 的状态为 `next_action_ready`、`user_gate`、
`active_operation`、`repair_required`、`deferred`、`done`、`blocked` 或
`failed`。`blocked` 必须包含可执行 blocker；临时环境约束和低信号停滞只能进入
`deferred`。该合同是无状态校验层，不创建 RunStore、EventLog 或 ReviewQueue。

action engine 保存的 project state 只含 artifact-map hash、revision、last action、receipt/run 指针；不复制 Task 清单或 Provider 的 Story 状态。写入使用 hash compare-and-swap、revision 单调递增、临时文件、fsync 和原子替换。合法前驱由唯一 transition matrix 明确列出；即使 CAS hash 与 revision 正确，`specify → finalize` 这类跳级也会在写入前失败。

## Lite / Standard / Full

- Lite：scope、实现、确定性 checks、精确总结或提交；无 runtime 事件账本。
- Standard：解析既有合同，建立 planned Change/分支，单 Task 实现与 checks，必要时升级独立 Validator。
- Full：Planner 冻结合同；仅有未知项时启用 Researcher；Coordinator 建 Change/run/Receipt；Executor 单 Task；新上下文 Validator；两阶段绑定；再取下一 Task。

角色是互斥权限，不是模型品牌。Full 才建立带输入 artifact hash 的角色事件；Lite/Standard 不创建角色 runtime 账本。Planner/Researcher 只能写权威合同或研究工件，Executor 只能写 Task scope 且其自报 PASS 无效，Coordinator 独占提交与 finalize。Validator 不继承 Executor 对话，只接收 immutable review package。

### 长链执行效率合同

Full run 启动时，Runner 用 `artifactMapHash + contractHash` 初始化一次 Run Contract Bundle。Bundle 只保存 PRD/架构/权限/数据/测试的 artifact ID、section ID、各自 hash 及 Story→section 引用；不复制正文。相同 run/hash 命中缓存，任一 hash 漂移则 fail-closed invalidated。

检查分三层：每个 Task 的聚焦 Story checks；连续稳定达到 Mission 的 3–5 Story 边界或共享高风险路径变化时的 Batch checks；阶段结束的 full/security Phase checks。Task 可声明最小检查层级，自动策略只能升级，不能低于该下限。

Provider 预入队最多 5 个 Story，四类异常状态立即停。Wave 默认 2 条、稳定后最多 3 条完整 Builder→focused checks→fresh Validator lane；只读 lane 默认 3、上限 8。写入 scope、semantic key 或 migration/provider/page lock 重叠时拒绝进入同一 Wave，Git Integration Queue 与 Database Migration apply 始终独占。缺少可丢弃数据库只 defer 明确依赖它的 Task，依赖链暂停，其他 independent ready Task 继续。

跨 run 继承仅接受 exact definition/acceptance、当前 HEAD 的祖先提交、未漂移 scope product hash、未漂移 Story contract refs hash，以及本次可重放且全部退出 0 的 checks。Provider 聚合 Builder/Validator/test 耗时、retry、缓存命中率、最慢 check、剩余 Task IDs 和环境阻塞分类，不保留正文或原始输出。

### Wave 与 Integration Queue

`scopeFiles` 只定义写入白名单，不再兼任阅读清单。Provider 在领取 Lane
前先刷新 Task occupancy：拉通活跃 lease、共享 Git worktree、prepared
envelope、candidate commit 与 Integration Queue；存在其他 owner 或既有候选时先
检查/接管，不重复开工。随后用确定性依赖与语义符号发现生成旁路 Context Plan，
所有写文件、直接上下游、核心合同和聚焦测试必须全文送入当前 Builder context，
覆盖率不足、截断、漂移或超出模型能力预算时均不得进入 building。只读范围可以
动态补充且不改变旧 Story `definitionHash`；确需写 scope 外文件时生成 scope-gap，
由 Coordinator 审核扩围后重建计划，不以绕路代码或重做 Story 代替。

Runner 从依赖已满足的 Task 中提出 Wave；Provider 的 planning-only scheduler 再用 `scopeFiles + semanticConflictKeys + resourceLocks` 构建冲突图。semantic key 至少覆盖 DB object、RPC/action、shared type/provider、state transition、permission/role、task side effect 与 outbox/event。同 key 默认串行；固定表名只能缩小 DB object 命名冲突，不能消除事务、权限、状态和事件冲突。

每条 lane 只含一个 Task、独立 branch/worktree 计划、一个 Builder、聚焦检查和一个 fresh read-only Validator，终点只能是 retry 或 candidate PASS。candidate PASS 不是 Builder 的最小自报：它必须绑定互不相同的 Builder/Validator context、fresh/isolated/read-only/pre-commit 断言、Validator invocation hash、每条退出码为 0 且有 output hash 的聚焦检查，以及逐项引用成功检查的 acceptance evidence；缺项、非零、可写 Validator、同 context 或未清空 review items 都不能入队。三条是稳定状态下的最大并发，不是必须填满；只有一个安全 ready Task 就只创建一条。candidate PASS 不具备合并权。

实现 lane 必须产出真实 scope 内代码、完整 acceptance→代码/测试矩阵和聚焦检查证据；只读盘点不能占用实现 lane，也不能冒充 prepared candidate。任一 lane 的 candidate 已持久入队或 retry handoff 已记录后，Provider 立即根据最新 DAG、scope、semantic key 与资源锁投影滚动补位，不等待整批 Wave 全部结束。旧 worktree 只有在 base HEAD、Task revision、scope 和 tracked snapshot 全匹配且无越界改动时才能复用；否则保留并报告，不静默清理。

Coordinator 的唯一 Integration Queue 按 DAG 顺序把候选分支逐个集成到一个 integration branch。Queue 保存并在每次读取时复验完整 lane plan 与 candidate evidence 快照，不能只复制一个 PASS 字符串或单个 verdict hash。fresh candidate PASS 前禁止提交；PASS 后只有独立 Git 授权可以生成与被审查 tree 完全一致的 branch-local transport commit。该 commit 只是运输载体，集成时不得直接生成正式产品 commit，必须重新计算 integration head、product/diff/semantic/affected-scope hash，重跑受影响检查并交给 fresh integration Validator。非零结果立即 retry/stop；head 或 base 变化使旧 verdict 失效但不丢候选代码。正式 finalize 会生成 hash-bound `integration_head_advanced` 事件：直接文件或语义冲突为红色，必须做 merge audit；明确下游影响为黄色，重跑完整 Story 矩阵和受影响回归；无声明影响为绿色，只需换绑最新 HEAD、重放聚焦检查。三类都必须用 fresh candidate Validator 重新入队；Git hook 只能唤醒 Provider，不能修改正式状态。第一次 retry 要修全部 review items 并横扫同类问题；连续第二次 retry 必须先做根因审计并重建完整 acceptance matrix，Validator 每轮都检查全部 AC，不允许逐项早退。当前 Wave Scheduler 仍只产出 hash-bound plan/schema/fixture，`runnable=false`，不会创建真实 worktree 或合并 Git。新增的 `studio-safe-runtime` 已能在项目级 runtime 目录执行确定性的 create/status/heartbeat/pause/resume/stop/recover/complete 状态生命周期，并能用 hash-bound fixture 进程证明调用边界；由于 production Agent Adapter 仍为 `unconfigured`，它不会启动真实 Builder/Validator。这两个能力不能混报。GitHub 只是一条显式发布路由，本地 worktree/branch 不依赖远端。

对用户而言，Router 决定阶段；需求尚未收敛时由 demand-discovery 形成发现摘要和业务事实，再由 pm-spec 形成全链路推荐与 PRD，最后由 spec-to-contract 编译实施合同；Runner 选择 Task/Wave，Provider 在内部准备隔离上下文和 worktree，Database Migration Provider 执行受限 Schema 动作，Validator 独立验收。Provider 是内部 Adapter/运行边界，不是用户日常需要手动调用的 Skill。

### 执行角色合同

所有 Task 与 Mission 都必须携带：

- `executionRole`：`code-executor` 或 `database-schema-executor`。
- `databaseMode`：代码任务固定为 `none`；数据库任务固定为 `migration-provider`。
- `databaseCapabilities`：Task 为请求能力列表；Mission 为九类能力的完整权限矩阵。
- `databaseScopes`：允许的 schema/resource 前缀；代码任务为空。
- `requiresApproval`：代码任务为 false；数据库任务必须为 true。

Code Executor 的数据库能力矩阵全部为 `denied`。Database Schema Executor 的矩阵值只能是 `denied` 或 `approval-required`，至少一项为 `approval-required`，且 Task 请求不得超出 Mission 权限和 scope。角色不匹配时 Runner 不领取 Task；不得通过改变 action、Provider 或模型名称绕过。

### Database Migration Provider 合同

Schema Executor 只能提交结构化 operation；Provider 不接受任意 SQL 字符串。每份 manifest 至少绑定 Task ID/definition hash、Provider ID、connection reference、base schema hash、allowed scopes、operations、idempotency key、rollback strategy 与 manifest hash。批准回执至少绑定 manifest hash、scope hash、批准能力、connection reference、外部 change ticket 与审批主体引用。

Provider 只在以下条件同时成立时授权连接：外部 Provider 已配置、connection reference 在授权列表、凭证访问模式为 `provider-only`、arbitrary SQL 明确为 false、批准回执与当前 manifest 完全匹配。凭证不得进入 Task、Mission、manifest、日志或回执。

允许的 operation 由外部环境权限矩阵和 scope 共同约束。任意 SQL、DML、Drop、未声明/范围外 DDL 与无授权连接一律 fail-closed；本地 contract fixture 只模拟这些判定，不发起真实连接。

### 数据库状态与证据

数据库 Task 使用受限状态链：

~~~mermaid
stateDiagram-v2
    [*] --> migration_authored
    migration_authored --> validated: manifest-validated
    validated --> awaiting_approval: approval-required
    awaiting_approval --> schema_applied: approval valid + all operations applied/unchanged
    schema_applied --> schema_verified: all operations independently verified
~~~

状态不能跳级。manifest、scope、Task definition、connection reference 或 capability 变化会使批准及其后证据失效。`schema_applied` 要求每个 operation 都有 `applied` 或带证据的幂等 `unchanged` 结果、receipt hash 有效且 `rolledBack=false`；任何 failed/missing/rolled-back operation 都不能完成。`schema_verified` 还要求逐 operation verification evidence 绑定 apply receipt hash。

每份 capability report 必须恰好包含九类：`tables`、`fields`、`indexes`、`constraints`、`rls`、`rpc`、`triggers`、`views`、`storagePolicies`。每类分别记录外部环境权限、当前请求、apply 状态/证据和 verify 状态/证据；未请求但无权限的项明确为 denied，不得用一个总体成功值覆盖。完整字段见 [DATABASE-MIGRATION.md](DATABASE-MIGRATION.md)。

## 证据与失效

review package 必须包含 Task/definition hash、base SHA、product subtree hash、精确 diff hash和每个 check 的命令、退出码、时间与输出 hash。

数据库 Task 的 review package 还必须包含 execution role、database mode、九类能力与 scope、manifest/approval/apply/verification receipt 的引用及 hash、connection reference（非凭证）、idempotency key、rollback 结果、逐 operation 与逐 capability 证据。代码 diff PASS 不能替代数据库证据；`schema_applied` 也不能替代 `schema_verified`。

PASS 需要：

- 所有确定性 checks 退出码为 0。
- 每条 acceptance 都有 pass 与 evidence reference。
- isolatedContext 为 true。
- productSourceReadOnly 为 true，Validator 未提交代码。
- 当前 definition/product/diff/base 与 package 完全一致。

任一上游定义、产品 scope、diff、engine、expected head 或强制 check 变化，旧 PASS 失效。自然语言中的“pass”“200”或 confidence 不能覆盖结构化失败。

## 两阶段提交绑定

- 提交 A 只含 Task scope 产品文件；Lore message 用精确 trailer 引用 Task-ID、Change-ID、预分配 Receipt-ID 与 verdict hash。
- 提交 B 只含最终 receipt、verified Change 和必要 metadata；message 引用 A，receipt 逐字段绑定 A 的 SHA、同一 Task/Change/Receipt/verdict 与候选 product/diff hash。
- A 与 B 之间产品 scope 变化会使 verdict 失效。

本仓库实现的是提交计划与绑定校验，不替用户自动 merge/push。

## Provider 安全状态

当前锁定的 Ralph Provider 支持：

- bootstrap-control：staging/missing-only。
- bootstrap-full：staging + 精确 manifest + rewrite receipt。
- bootstrap-context：Studio 自有。
- configure-agent-center：仅配置契约，runtime 路径 shim 未完成。

旧 Ralph run/resume 保持 fail-closed：上游仍硬编码高权限参数、自动 Git 初始化/commit，并可能 push/建 PR。安装成功不等于运行权限合同通过。自动模式只使用 Studio 自有安全控制面；真实 Agent 执行必须等独立 Adapter 通过权限、进程、凭证与 Git 边界审查后再启用。

### Main Seat 与心跳

自动 Mission 必须精确绑定 Main Seat protocol hash、`studio-safe-runtime-v1`、product hash、完整 required Task ID 集合和有限 authorization。Main Seat decision 还绑定当前 Provider state hash、budget snapshot、ready Task 集合和自己的 decision hash；confidence 只表达不确定性，不能提升权限。

Provider 的 heartbeat 不调用模型，只续租、追加幂等事件并检查 authorization/idle/lease/budget 条件，且续租不能越过 authorization expiry。租约过期、连续 retry 超限或 idle 超限进入 paused；预算耗尽进入 stopped；完成要求 required Task 全部完成，并消费逐 check 退出码、输出 hash、Mission/contract/product/Git/Task 集合全绑定的 Phase Gate receipt。恢复必须提交 recovery envelope，并证明 authorization、Git head 和 product hash 没有漂移。状态转换使用可重放 prepare journal 与 OS 文件锁；stop 与 complete 都不能被 watchdog 或旧 decision 复活。

本地 process Adapter 使用参数数组直接启动，不经过 shell；生产入口只读取仓库固定 Provider registry，精确绑定 adapter ID、executable/hash、项目内唯一 entry point/hash 和参数模式。调用方自造 approval、shell、env、通用文件读取入口及未批准脚本均被拒绝。回执只含 approval/invocation/executable/stdout/stderr hash、真实退出码和耗时，不保存原始输出。生产 approved adapter 列表当前为空；另有明确命名的 test-fixture API 仅供本地边界测试。

## Hook 契约

Claude Adapter 只读取 stdin JSON 的 hook_event_name、tool_name、tool_input；Bash 还必须读取官方 cwd 并证明命令位于当前项目。PreToolUse 阻断使用 hookSpecificOutput.permissionDecision=deny；输入损坏且项目已激活时退出码 2。旧 CLAUDE_HOOK_* 环境变量不参与判断。Shell 文本不能作为写权限合同：激活后的 Bash 只允许单条、无重定向/管道/变量展开的只读检查命令，其他命令必须经 Provider 或 action engine；因此 `cd .studio && ... > project-state.json`、变量间接写入和 Python/Perl 写入都默认拒绝。允许命令的每个路径操作数还必须按官方 cwd 解析后留在项目根内，`~`、绝对路径、`..`、symlink 外逃、credential-like 路径，以及 `rg --files-from/--pre/--hostname-bin/--ignore-file` 等间接读取入口均 fail-closed；相对 Write 目标同样按官方 cwd 解析，不能借子目录绕过 Studio 控制文件保护。

Hook 仅项目级显式安装。preview 不写文件；apply 保护既有 settings；重复安装幂等；卸载只删除 receipt 证明由本次创建且 hash 未变的产物。

## 安全与恢复

- 默认无网络、无全局写、无 Git/部署、无后台循环。
- 所有路径先做 containment、symlink、文件类型和冲突检查。
- Provider staging 拒绝 git-sessions、env、patch、status、log、pid、session、checkpoint、lock、HARNESS_LIBRARY 和 manifest 外文件。
- Database Provider 边界拒绝 arbitrary SQL、DML、Drop、范围外 DDL、凭证读取/回传和未批准连接；数据库权限不能由通用网络或 external-write 开关隐式放开。
- building/validating 中断：HEAD 与 scope 未漂移则 deferred，否则 paused。
- blocked 只用于真实外部阻塞；停止或失败不能被改写为 PASS。
- apply receipt 支持只删除本次创建且 hash 仍匹配的文件；不使用 hard reset。
