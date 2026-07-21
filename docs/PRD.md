# Autonomous Studio 结构化重构 PRD

## 问题

供体同时承担 Skill 仓库、生命周期 Router、自治审计循环、Hook 固件、安装器、个人工作台和运行历史。结果是触发边界过宽、四套状态竞争、关键 Gate 未接通、自动模式不消费 PRD/Task、重复 Skill 漂移，并把全局副作用带入普通调用。

## 用户与目标

主要用户是需要让单一模型在大型项目中连续承担规划、执行和复核角色，同时又要保留明确权限、恢复能力与新鲜证据的开发者。

目标：

- 普通调用只做只读识别并选择一个 action。
- 自动执行必须有显式总授权、冻结合同、有限预算、单任务领取和停止条件。
- 受控执行权限必须区分 Code Executor、Database Schema Executor 与独立 Validator；角色不能在一次 Task 中隐式升级或混用。
- 数百 Story 的 run 必须减少重复读合同与无意义全量测试，同时不降低单 Story 证据门、失败停止和最终全量门禁。
- Router、Runner、Runtime/Provider 和平台 Adapter 可分别理解、测试和替换。
- 每类事实只有一个权威写入者，不制造第二套 Story 或状态账本。
- 安装与运行都能在 fixture 中验证，默认不污染项目、用户环境或 Git。

## 非目标

- 不修复或发布供体中的全部 47 个 Skill。
- 不复制 Ralph Harness、招聘助手领域合同或 bundled Worker。
- 不在普通 Router 调用中自动安装；个人本地安装必须是独立显式 action，并同时更新 Codex/Claude 两端入口。
- 不运行旧自治循环，不向生产系统部署，不 push 或创建远程仓库。
- 不在本轮实现上游 Ralph 高权限与自动 Git 行为的兼容 shim。
- 不连接真实外部数据库，不读取数据库凭证，也不把本地合同测试表述为迁移已执行。

## 核心用户流

### 生命周期导航

1. 用户提出需求或询问下一步。
2. Router 只读解析 artifact map 和代码事实。
3. action engine 选择一个 action，并说明输入、允许写入与授权要求。
4. 原子 Worker 或 Adapter 完成该 action。
5. Coordinator 用结构化回执收口；不自动进入下一个有副作用 action。

### 显式持续执行

1. 用户明确 run 或 resume run-id。
2. Runner 校验 mission、artifact/contract/engine/Git hash、有限预算和 Provider 能力。
3. 每次只领取一个依赖已满足的 Task。
4. Executor 在 scope 内实现；确定性 checks 在隔离 sandbox 运行。
5. 新上下文 Validator 只读复核 immutable review package。
6. PASS 才生成两阶段提交计划；RETRY 回到同一 Task；真实外部阻塞才是 BLOCKED。

### 有限授权的自动模式

1. 用户先冻结 Mission，再用有限时效的 authorization receipt 明确允许哪些动作可自动决定、哪些必须等待批准、哪些永远禁止；“自动做完”这类没有 Mission/run-id 的话仍只进入 Router 检查。
2. Runner 校验 Mission、product、Provider runtime version 与 Main Seat system prompt 的精确 hash。任何一项漂移都拒绝沿用旧授权。
3. Main Seat 只代替人做“下一步选哪个 Task、是否 retry/defer/pause、何时请求规划修订或批准”这些推进判断。它不能写产品代码、自己验收、merge、批准或 apply 数据库、安装 Skill、修改全局配置、读取凭证或扩张 Mission。
4. Provider 是唯一运行状态源，维护 lease、heartbeat、预算、retry、暂停、停止和恢复。心跳是确定性状态操作，不调用模型；租约过期只暂停，不能自行复活已停止 run。
5. 每个实际 Builder/Validator 调用都必须通过独立、hash 绑定的进程 Adapter。当前仓库已提供本地 fixture 控制面与进程边界，但没有配置真实生产 Agent Adapter，也不放开旧 Ralph run/resume。
6. Skill 创建类任务必须依次经过治理路由、创建器、官方校验、可选打磨和新上下文 Validator；安装仍是独立人工授权动作。

### 外部数据库 Schema 迁移

1. Planner 将数据库变更拆成独立 Task；Task 与 Mission 都明确 `executionRole=database-schema-executor`、`databaseMode=migration-provider`、九类能力、资源范围与 `requiresApproval=true`。
2. Schema Executor 只产出声明式 manifest 和回滚策略，进入 `migration_authored`；它不修改产品代码、不连接数据库、不读取凭证，也不能提交任意 SQL。
3. Runner 校验 Task/Mission/manifest、任务定义 hash、manifest hash、scope hash、能力和范围，成功后进入 `validated`；任一漂移使既有验证和批准失效。
4. 环境所有者批准必须绑定 manifest hash、scope hash、能力集合和 connection reference；未获批准时进入 `awaiting_approval`，不得降级成普通 Code Executor 执行。
5. 只有独立 Database Migration Provider 可在外部环境授权连接上 apply。Provider 默认拒绝任意 SQL、DML、Drop、范围外 DDL、凭证回传和未授权连接。
6. Provider 对 manifest 每个 operation 返回 apply 证据，并按 tables、fields、indexes、constraints、RLS、RPC、triggers、views、storagePolicies 九类分别报告权限与结果。仅当全部 operation 为 `applied` 或已证明幂等的 `unchanged`，且没有回滚，才进入 `schema_applied`。
7. 独立验证回执必须逐 operation 绑定 apply receipt 与证据；全部验证通过后才进入 `schema_verified`。部分应用、部分验证或某一能力无证据均不得报数据库完成。

本仓库只实现上述合同、状态机、证据校验与本地 fixture；真实环境所有者批准、连接授权和数据库执行属于外部 Database Migration Provider 的能力。

### 个人本地工作台

1. 完整重构套件安装到一个内容 hash 命名的非发现 bundle；Provider、数据库合同、Adapter、测试和文档都保留在 bundle 内。
2. `global`、Codex 与 Claude 只发现 `1d-platform-dev`、`autonomous-studio`、`demand-discovery`、`pm-spec`、`spec-to-contract`、`studio-runner` 和 `studio-self-improve` 七个正式入口，且都指向同一 bundle；旧递归 `studio` 不建立兼容入口。
3. 旧公司母包只做同文件系统原子移动，进入非发现 archive；不复制、不上传、不读取输出其中的凭证值。
4. Local Workspace Provider 把文档、Base、电子表格、云盘和消息分别路由到 `lark-doc`、`lark-base`、`lark-sheets`、`lark-drive` 与 `lark-im`，实际认证由 `lark-cli` 独占。
5. Feishu 用户资源认证与 bot 消息能力分别验证：文档/Base/表格/云盘走 user，当前消息发送入口走 bot。任一能力缺少对应证据时单独 fail-closed；能力可用也不等于某次外部写已获授权。
6. GitHub 发布目标固定为 `xunova739/studio-skill-adapters`，仓库级 remote 与 Provider 合同负责绑定；七个 Skill 的标准 frontmatter 仍只有 `name` 和 `description`。
7. 发布策略只允许显式 demand branch 与 draft PR，默认不自动 push、不 force push、不覆盖 `main`。
8. 用户显式要求浏览器 PRD 评审时，`pm-spec` 把预览、选文批注、版本对比、归档与完成事件交给内部 PRD Review Provider；Markdown 仍是唯一产品正文，浏览器不直接改它。
9. 每轮新版必须先在项目锁中精确归档旧 Markdown、HTML、批注、完成事件与 hash manifest；不允许根据“选中文字还能否命中”猜测版本。

### 长链执行效率

1. Runner 在 run 启动时把 PRD、架构、权限、数据和测试合同编译为只含 artifact/section ID 与 hash 的 Run Contract Bundle，并建立 Story→section 引用；不复制合同正文或创建第二套权威账本。
2. 合同 hash 不变时后续 Story 只读取当前 Task、引用章节、上次 review items 与相关代码；hash 漂移立即使缓存及受影响证据失效。
3. 每个 Story 运行聚焦检查；连续稳定达到 Mission 的 3–5 Story 边界时运行 Batch gate；阶段结束运行 Phase 全量与安全门。共享高风险路径变化自动升级，不能低于 Task 自身最小检查层级。
4. Batch 最多 5 个 Story，遇 retry/deferred/blocked/paused 立即停止。依赖异常 Story 的任务暂停，其他独立 ready Task 可继续。
5. Wave 默认并行 2 条、稳定后最多 3 条完整 Builder→focused checks→fresh Validator lane；只读 lane 默认 3、上限 8。写入 scope/semantic key/资源锁冲突时拒绝同 Wave，Git integration 与数据库 apply 永远串行。
6. 既有证据只有在 definition/acceptance、祖先提交、scope hash、合同章节 hash 和重放 checks 全部有效时继承；代码已存在不能直接 PASS。
7. 缺可丢弃数据库只 defer 受影响动态数据库 Task；manifest-only、声明式 Schema/危险语句静态检查、前端和其他独立任务继续。
8. Provider 只记录 ID/hash/分类与耗时指标：Builder、Validator、测试耗时、retry、合同缓存命中率、最慢检查、剩余 Task IDs 和环境阻塞；不记录合同正文、原始输出、凭证或个人路径。
9. Runner 只把依赖满足的候选交给 Wave Scheduler；Provider 同时检查 scope、DB/RPC/type/provider/state/permission/outbox 等 semantic key 和资源锁。每条 lane 是一个独立 worktree/branch 上的完整 Builder→fresh Validator retry loop。
10. candidate PASS 不能直接合并。唯一 Integration Queue 逐个合入 integration branch，每次重算 product/diff/semantic hash、重跑受影响检查；集成失败或 head 漂移会让其他旧 verdict 失效并回到 retry。

用户日常与 Router、demand-discovery、pm-spec 和 Runner 入口交互。demand-discovery 负责 PRD 前的需求澄清和业务事实收敛；pm-spec 负责产品定义阶段的全链路分析与 PRD；Provider、Wave Scheduler、Merge Queue 和 Database Migration Provider 都是内部执行边界，不作为需要用户手工编排的 Skill 暴露。

### 显式 bootstrap

1. Router 一次只选择 control、context、full 或 agent-center 之一。
2. Adapter 先 preview，检查版本、目标 fingerprint、symlink、denylist、冲突和绝对路径。
3. 用户显式 apply 后才写 fixture/目标。
4. apply receipt 只允许回滚本次创建且 hash 未变的文件。

### 有界自我迭代

1. 用户显式提出针对既有代码或 Skill 的可测量迭代目标；普通功能、单点 Bug 和模糊清理不触发自我迭代。
2. `studio-self-improve` 冻结单一指标、精确 benchmark argv、至少三次基线、可写范围、sealed files、回归阈值和有限停止条件。
3. 候选按单一假设进入独立 Provider lane，fresh candidate Validator 通过后才能进入唯一 Integration Queue；集成到最新 accepted head 后必须重跑检查、benchmark 和 fresh integration Validator。
4. 只有指标按指定方向改善且未越过回归阈值的候选可被接受；失败候选不破坏 accepted head，也不使用 `git reset --hard` 清理未知用户工作。
5. 自我迭代不创建第二套 `.omc`/Story/runtime 状态；网络、push、PR、部署、数据库和公司环境仍是独立显式授权。

## 验收标准

- 七个分发 Skill 的 frontmatter 仅含 name/description，官方 validator 100% 通过。
- Router 与 Runner description 不抢触发；Runner 只允许显式 run/resume。
- 官方 Hook stdin JSON 在项目级安装后真实阻断直接状态写；旧环境变量不能覆盖 stdin。
- action engine 是 canonical project state 的唯一写入器。
- 既有 .planning/.specs 与新 docs 映射二选一，不创建双合同根。
- 缺 review/verdict/check、非零退出或 hash 漂移均 fail-closed。
- Runner 一次只返回一个 ready Task，且没有无界循环。
- Task/Mission 强制携带 `executionRole`、`databaseMode`、`databaseCapabilities`、`databaseScopes` 与 `requiresApproval`；Code Executor 的数据库能力全拒绝且范围为空。
- Database Schema Executor 只能使用 `migration-provider`，必须有非空数据库能力/范围和环境所有者批准；其 review package 保留角色、范围和批准要求，不能转交 Code Executor 代执行。
- 数据库 manifest/approval/apply/verification 回执 hash 逐层绑定；状态只能按 `migration_authored → validated → awaiting_approval → schema_applied → schema_verified` 推进。
- 九类数据库能力分别报告外部环境权限、请求、apply 与 verify 证据；部分应用、回滚、漂移或缺证据均 fail-closed，不能冒充数据库完成。
- Mission 的 `executionPolicy` 约束最多 5 Story、四类停止状态、三级检查、合同缓存键、实现 lane 默认 2/上限 3、只读 lane 默认 3/上限 8、重叠写拒绝、严格证据复用与局部环境 defer。
- Run Contract Bundle 漂移失效、三级检查升级、写锁、Batch stop、跨 run evidence inheritance 和脱敏指标均有确定性测试。
- 任意 SQL、DML、Drop、范围外 DDL、无授权连接和凭证读取默认拒绝，并有对应负向测试；相同 manifest 的幂等 `unchanged` 必须有完整证据。
- Project Control 不保存 attempt/status/retry；Provider runtime 不冒充长期设计合同。
- control 保留历史且幂等；context 保护已有根规则；full 使用 staging/精确 manifest；agent-center 独立显式。
- 当前 Ralph Provider 的 run/resume 因高权限和自动 Git 副作用保持阻断。
- 手动 Mission 保持兼容；自动 Mission 必须绑定有限授权、product/runtime/prompt hash，并由 `studio-safe-runtime` 的唯一 Provider 状态机执行。
- Main Seat 的自动权限不能被 confidence、自报 PASS 或自然语言扩大；批准类动作只进入 `awaiting_approval`。
- heartbeat/lease/pause/stop/recover/retry/budget/complete 具有确定性状态测试；idle heartbeat 不增加模型调用计数，stop 是终态。
- Provider 进程 Adapter 不经过 shell，绑定可执行文件 hash、受限 cwd、空环境和有限超时，保留真实退出码且只保存 stdout/stderr hash。
- 本地安全控制面通过不等于真实 Agent 已可运行；未配置生产 Adapter 时，任何外部 Agent 启动和旧 Ralph run/resume 必须继续 fail-closed。
- 最终仓库无凭证值、敏感历史、个人绝对路径、重复 Skill、高权限默认或自动 push。
- Codex 与 Claude 端只发现同一 bundle 的七个正式 Studio Skill；旧公司包与内部 `studio` 不在发现路径。
- Local Workspace Provider 对飞书 user 资源认证、bot 消息能力和 GitHub 发布逐项 fail-closed；不得用 user scope 结果误判 bot 能力，未配置的 Agent/数据库/worktree/merge 能力仍明确未接通。
- 全套测试、eval、静态、安全、forward-test、独立验收与四源复验均有新鲜证据。

## 发布门

旧公司供体及其 archive 无论本地验收结果如何都不得安装、分享或发布。清洁重构 bundle 只有在当前秘密扫描、Skill 校验、完整测试与链接验证全部通过后才允许本地安装；远程发布还需要独立 branch/PR 授权，且不得携带供体 `.git`、运行态、历史凭证形态文件或 archive。
