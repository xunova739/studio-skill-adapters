# Autonomous Studio 自动主位架构接通计划

## 1. 目标与边界

本计划新增的是一套与手动 Studio 并列的自动推进架构，不恢复旧版无界自治循环，也不改变当前已经完成的安全底座。

- 手动模式继续使用现有 `autonomous-studio Router → studio-runner → Provider → Validator` 链路，由用户决定每一步是否继续。
- 自动模式在同一链路上增加一个内部 `Main Seat Agent`。它代表用户处理日常推进、排序、取舍、重试、局部暂停和信息补全，但不取得 Executor、Validator、Coordinator、Database Approver 或 Provider 的权限。
- 两种模式共享同一套 Task/Mission、权限、证据、检查、数据库和 Git 合同，不能形成第二套产品事实或状态账本。
- 自动模式必须显式启动一个有限 `run-id`，并能显式暂停、恢复和停止。
- Provider 仍是内部运行面，不暴露为用户日常必须手动操作的 Skill。

## 2. 原版 v6.2 提示词判断

### 已经想清楚、值得提炼的部分

原版 `decision-agent-prompt.md` 不是普通提示词草稿，以下控制思想已经比较成熟：

- 独立新上下文，主动从结构化工件重建事实。
- 冷启动、热运行、无目标扫描和七阶段研判。
- 情境化、诊断、研究、探索、审议、决策、执行和回溯。
- 可逆性、风险、信心和行动等级的分层。
- 工具调用预算、逐步验证和结构化决策输出。
- PRD 人工关卡、worktree 隔离、检查点、回滚和用户偏好避让。
- outcome evidence、案例沉淀和跨会话恢复思想。

这些内容适合作为 Main Seat 的决策方法来源。

### 还没有闭合、不能原样使用的部分

提示词质量与运行系统质量必须分开。原版存在以下关键断裂：

1. 主 `autonomous-loop.sh` 使用自己的内联 Prompt，没有把完整 `decision-agent-prompt.md` 作为 hash 绑定输入。
2. 循环使用 `bypassPermissions`，并把安全寄托在实际存在 stdin 契约失配的 Hook 上。
3. Prompt 中的工具次数、文件边界、行动等级和 PRD 关卡主要是自然语言约束，Provider 没有逐项机器校验。
4. `ACT_NOTIFY` 同时混合“先执行后通知”和“等待用户批准”语义，不能作为权限合同。
5. “Git 可回滚”被近似当作“操作安全”，但不能覆盖用户 WIP、未跟踪文件、外部系统、数据库和凭证边界。
6. Prompt 会写多类状态文件，旧循环又维护审计状态、自治状态和事件状态，形成多写入者。
7. 旧循环不以冻结 PRD/Mission/Task 为唯一工作队列，也没有按当前证据合同领取 Task。
8. 真实退出码被吞掉并通过日志关键词猜测结果，无法可靠区分任务失败、认证失败、Hook 阻断和模型限流。

结论：保留原版的“思考方法”，重写它的“权限表达、工具调用和运行绑定”。不把 876 行大提示词直接塞进新 Runner。

## 3. 目标架构

```mermaid
flowchart TD
    U["用户"] --> R["Autonomous Studio Router"]
    R --> M["手动模式"]
    R --> A["自动模式"]
    M --> SR["Studio Runner"]
    A --> MS["Main Seat Agent"]
    MS --> SR
    SR --> P["Provider Runtime"]
    P --> L1["Lane A: Builder → Checks → Validator"]
    P --> L2["Lane B: Builder → Checks → Validator"]
    P --> L3["Lane C: Builder → Checks → Validator"]
    L1 --> Q["Integration Queue"]
    L2 --> Q
    L3 --> Q
    Q --> SR
    SR --> MS
    P --> H["Deterministic Heartbeat / Lease"]
    H --> MS
    SR --> DB["Database Migration Provider"]
```

业务解释：

- Router 判断走手动还是自动，以及当前处于哪个阶段。
- Main Seat 只在自动模式出现，代替用户做允许范围内的日常推进判断。
- Runner 仍然选择 Task/Wave，并校验所有前置合同。
- Provider 创建进程、worktree、Lane、心跳、锁和恢复状态。
- Builder 只实现；Validator 只验收；Coordinator 独占顺序集成。
- 数据库仍使用独立 Schema Executor、环境所有者批准和 Database Migration Provider。

## 4. Skill 治理决定

### 对外保持两个主要 Skill

| Skill | 用户职责 | 自动模式中的位置 |
|---|---|---|
| `autonomous-studio` | 判断阶段、模式和唯一下一动作 | 识别显式自动请求并转交 Runner |
| `studio-runner` | 启动/恢复有限 run-id | 启动 Main Seat 和 Provider Runtime |

暂不新增 `studio-autopilot` 公共 Skill，原因是它会与 `autonomous-studio` 的“自主模式/自动继续”入口抢触发。Main Seat 应作为 `studio-runner + Provider` 的内部角色协议。

### 已有 Skill 编写能力

自动 Main Seat 遇到“创建或改造 Skill”的 Mission 时，应按以下链路调用现有能力：

| 能力 | 现有 Skill | 边界 |
|---|---|---|
| 判断新建、合并、拆分、串联或改触发 | `skill-governance-router` | 只治理，不代写业务 Skill |
| 创建、修改、触发优化和行为 eval | `skill-creator` | 负责真正的 Skill 产物 |
| 对已有 Skill 做产品化和实测打磨 | `luban` | 不用于从零创建 |
| 官方结构校验 | 官方 `skill-creator` validator | 只验证标准，不替代行为测试 |
| 安装 Skill | `skill-installer` | 仅在用户明确授权安装时调用 |

`agent-context-router/authoring` 继续负责 AGENTS.md、CLAUDE.md 和 Agent 常驻上下文，不与 Skill 创建链路合并。

## 5. Main Seat 权限合同

### 输入

Main Seat 每次只接收：

- 当前 `run-id` 与冻结 Mission hash。
- Run Contract Bundle 的 artifact/section ID 与 hash，不复制正文。
- Provider 当前状态快照和最近有限条结构化事件。
- 依赖已满足的 Task 候选及冲突图摘要。
- 上次 Validator review items。
- 剩余轮数、时间、成本和外部权限预算。
- 环境阻塞、检查结果与脱敏性能指标。

### 输出

新增机器合同 `main-seat-decision.schema.json`，只允许：

- `request_clarification`
- `select_task`
- `propose_wave`
- `retry_current`
- `defer_affected`
- `pause_run`
- `stop_run`
- `escalate_approval`
- `request_planning_revision`
- `request_research`
- `finalize_phase`

每个决定必须绑定 `runId`、Mission/contract/product/head hash、理由代码、权限等级、预算快照、候选 Task IDs 和 decision hash。

### 决策权限

| 等级 | Main Seat 能否自行推进 | 示例 |
|---|---|---|
| `auto` | 可以 | 选择依赖满足且无冲突的 Task、重跑聚焦检查、defer 缺环境任务 |
| `notify` | 可以推进并发送摘要 | 在既定 scope 内升级 Batch/Phase 检查、第三次安全重试后暂停 Lane |
| `approval-required` | 必须等待外部批准 | 修改冻结 PRD/验收、扩大 scope/预算、外部写、push、deploy、数据库 apply |
| `forbidden` | 永远不允许 | 降低检查、伪造 PASS、替 Validator 验收、读取凭证、自批数据库、绕过 Provider |

Main Seat 不直接编辑产品代码、不运行任意 Shell、不提交/合并 Git、不修改 Mission 上限，也没有 Validator 或数据库审批权限。它只能提出结构化决定，由 Runner 和 Provider 再校验执行。

## 6. 自动模式状态与心跳

### 不建立第二套 Main Seat 状态库

- Provider state 是单次 run 当前态的唯一权威源。
- Main Seat 的决定作为 append-only Provider event 保存。
- Main Seat 自身不维护 `autonomous-state.md`、`status.json` 或独立 memory。
- Project Control 只保存跨 run 的稳定决定，不保存心跳、attempt 或 retry。

### 心跳分层

| 层 | 实现 | 频率/触发 | 职责 |
|---|---|---|---|
| Process heartbeat | Provider 确定性代码 | 活跃进程固定短间隔 | 更新 run/lane lease，不调用模型 |
| Progress heartbeat | Provider | Task 状态或检查结果变化 | 记录 lastProgressAt、hash 和事件 |
| Main Seat tick | Provider 事件驱动；空闲时有界低频 | 状态变化或 lease 到期前 | 判断下一 Task、重试、暂停或升级 |
| External watchdog | 平台 Adapter | 仅活跃 run | Provider 进程死亡且 lease 过期时恢复 |

心跳不得扫描整个工作区找新项目，不得自行扩大 Mission，不得通过全局 Cron 永久运行。没有有效 run authorization、Mission hash、剩余预算或 Provider lease 时必须静默停止。

## 7. 手动与自动模式切换

Mission 新增：

- `controlMode: manual | autonomous`
- `autonomyPolicy`
- `decisionAuthority`
- `heartbeatPolicy`
- `mainSeatPromptHash`
- `providerRuntimeVersion`
- `maxIdleTicks`
- `maxConsecutiveRetries`
- `notificationPolicy`

规则：

1. 手动 Mission 不启动 Main Seat 或 heartbeat。
2. 自动 Mission 必须由显式 `run` 创建，不能从普通“下一步是什么”推断。
3. `manual → autonomous` 或反向切换必须生成新 authorization receipt；不能原地改字段。
4. 用户 `pause/stop` 的优先级高于 Main Seat 决定。
5. Main Seat 不能延长到期时间、增加费用或放宽权限。

## 8. Provider Runtime 接通范围

计划新增或修改：

### `packages/studio-runner/`

- `references/main-seat-protocol.md`
- `schemas/autonomy-policy.schema.json`
- `schemas/main-seat-decision.schema.json`
- `schemas/run-authorization.schema.json`
- `assets/autonomous-mission.template.json`
- 扩展 `schemas/mission.schema.json`
- 扩展 `scripts/runner_contract.py`
- 更新 `SKILL.md` 的 manual/autonomous 路由与边界

### `integrations/ralph-harness/`

- `schemas/provider-run-state.schema.json`
- `schemas/lease.schema.json`
- `schemas/provider-event.schema.json`
- `schemas/recovery-envelope.schema.json`
- `scripts/runtime_provider.py`
- `scripts/heartbeat.py`
- `scripts/main_seat_adapter.py`
- `scripts/provider_process.py`
- 扩展 `provider-contract.json`
- 扩展 `execution-policy.json`

### `adapters/`

- Claude Code 与 Codex 分别声明如何启动隔离上下文。
- macOS、Windows、Linux 的 watchdog 使用独立平台 Adapter。
- 普通 Skill 激活不安装后台服务；只有显式 Provider bootstrap preview/apply 才能创建项目级运行入口。
- 不修改用户全局 Hook、`~/.claude` 或全局定时任务。

## 9. Prompt 重构策略

把原版大提示词拆成三层：

1. **Main Seat system prompt**：只包含角色、输入、输出、权限和停止条件，保持短小。
2. **Decision references**：按需加载诊断、研究、审议、优先级和复盘方法。
3. **Machine contracts**：权限、Task 选择、工具范围、状态推进、预算和证据由 schema/Runner/Provider 强制。

保留：

- 独立新上下文。
- 七阶段思考方法。
- evidence-first。
- 探索与修补双榜思想。
- outcome/回溯。
- 用户偏好避让。
- 有限工具预算思想。

重写：

- `ACT_NOTIFY` 为明确的 `notify` 与 `approval-required`。
- 信心分不能提升权限，只能在已有权限内决定是否保守。
- Git checkpoint 不能作为外部副作用的安全证明。
- 工具调用不由 Prompt 自由生成，改为 Provider capability token/allowlist。
- 跨会话记忆改为 Provider event + Project Control，不保留多套状态。
- 所有运行必须绑定实际加载的 `mainSeatPromptHash`，禁止文档与真实 Prompt 脱节。

删除：

- 无界 `while true`。
- `bypassPermissions`。
- 自动更新全局 Skill。
- 自动安装全局 Hook。
- 自动 commit/push/deploy。
- 通过日志关键词猜测成功。
- 主位自己找范围外工作。

## 10. 实施阶段

### P0-A：合同与 Prompt 绑定

- 新增 autonomy、authorization、decision、lease、event schema。
- 从 v6.2 提炼 Main Seat prompt/reference。
- Runner 校验 controlMode、prompt hash、Provider version 和 decision authority。
- 先完成纯函数和负向 fixture，不启动真实 Agent。

### P0-B：Provider 生命周期与心跳

- 实现 create/status/pause/resume/stop/recover。
- 实现 run/lane lease、幂等 heartbeat 和进程身份绑定。
- 重启后从 Provider state/event 恢复，不读取第二套状态。
- stop 必须阻止 watchdog 再拉起。

### P0-C：Main Seat 决策循环

- Provider 只在状态变化或有界 idle tick 启动 fresh Main Seat context。
- Main Seat 输出结构化 decision；Runner 校验后才执行。
- 接通 clarification、Task/Wave 选择、retry/defer/pause/phase finalize。
- 记录 prompt/invocation/decision hash 和预算变化。

### P0-D：真实 Lane 与 Integration Queue

- 每 Task 独立 branch/worktree、Builder、focused checks 和 fresh Validator。
- 最多三条安全 Lane；有冲突时自动减少。
- candidate PASS 只能进入顺序 Integration Queue。
- 每次 merge 后重算 hash、重验受影响范围并失效旧 verdict。
- Database Migration apply 并发固定为 1。

### P0-E：平台运行 Adapter

- 先实现当前 macOS 的项目级显式启动与进程恢复。
- 再实现 Windows/Linux 对等 Adapter。
- watchdog 只观察已授权 run，不成为常驻全局自治服务。
- Claude Code/GLM 与 Codex 分别做 prompt 加载和隔离上下文测试。

### P0-F：端到端验证与发布门

- 两个依赖 Task 连续自动完成。
- 一次 Builder 崩溃后安全恢复。
- 一次 Validator RETRY 后只重做当前 Task。
- 心跳重复投递不产生重复 Lane。
- pause/stop 后不再自动恢复。
- integration head 漂移使旧 verdict 失效。
- 自动 Main Seat 无法修改产品代码、验证自己、批准数据库或放宽预算。
- 所有旧版危险入口仍保持 blocked。

## 11. Skill 任务专项 fixture

新增一条“自动改造 Skill”的完整 Mission：

1. Main Seat 将模糊需求交给 `skill-governance-router`。
2. 治理结果选择 create/update/split/route。
3. `skill-creator` 在限定目录内创建或修改 Skill。
4. 官方 validator、触发 eval 和行为 eval 全部退出 0。
5. 已有 Skill 需要发布级打磨时再调用 `luban`。
6. fresh Validator 检查触发边界、渐进披露、引用闭合和隐私。
7. 未经显式安装授权，`skill-installer` 不得执行。

负向测试至少包括：

- Router 与子 Skill description 抢触发。
- Main Seat 跳过治理直接创建重复 Skill。
- Skill 修改越出 scope。
- 只通过 frontmatter 校验但行为 eval 失败。
- `luban` 被错误用于从零创建。
- 未授权全局安装。
- Skill 包含个人路径、运行状态或疑似凭证。
- Prompt hash 漂移后仍复用旧 verdict。

## 12. 可验收标准

- 手动模式现有 170 项测试和 31 项 eval 不回退。
- 自动模式没有有效 run authorization 时产生 0 个进程、0 个写入。
- heartbeat 为确定性代码路径，不消耗模型调用。
- 相同 heartbeat/event 重放不会重复创建 Task、Lane 或 merge。
- Main Seat 每次加载的 Prompt hash 与 Mission/decision receipt 一致。
- Main Seat 的任何决定都不能绕过 Runner schema、Provider capability 和 Validator。
- 自动 run 在有限 Mission 内能连续完成至少两个依赖 Task，并通过集成后重验。
- 用户 stop 后一个 heartbeat 周期内停止，且 watchdog 不再恢复。
- Builder、Validator、Integration Queue 和 Database Provider 权限仍互斥。
- 数据库部分 apply 不得推进到 `schema_applied` 或 `schema_verified`。
- Skill 创建 Mission 能正确串联 governance、creator、validator 和可选 luban。
- 不安装全局 Hook/Skill，不修改用户全局配置，不自动 push/deploy。

## 13. 主要风险与缓解

| 风险 | 缓解 |
|---|---|
| Main Seat 变成新的胖 Router | 只输出 decision，不复制 Runner/Worker 流程 |
| 自动模式再次出现第二套状态 | Provider state 唯一；decision 只进 append-only event |
| Prompt 写得安全但运行没加载 | Mission 和 receipt 强制绑定 prompt/invocation hash |
| “代替人”演变为自批高风险动作 | decision authority 矩阵；approval-required/forbidden 不可由信心覆盖 |
| heartbeat 造成重复执行 | run/lane lease、幂等 event ID、Task claim CAS |
| watchdog 无限制复活 | 只恢复未到期且未 pause/stop 的授权 run |
| Skill 路由膨胀 | 对外保持两个主 Skill，Main Seat 为内部角色 |
| 原版方法论过长占上下文 | 短 system prompt + 按需 references + run contract cache |
| 平台差异造成假可运行 | 分平台 fixture；当前平台通过后再声明支持 |
| Ralph 上游危险参数未解决 | adapter 删除危险能力并保持 run/resume blocked，直到真实兼容测试通过 |

## 14. 完成定义

当前实现状态：第 1–3 项的合同与本地 fixture 已落地，并覆盖有限授权、prompt/decision/state hash、Provider CAS/event/lease/heartbeat/pause/stop/recover、预算/retry 以及 shell-free hash-bound process receipt。第 4 项所需的真实 Builder/Validator/Integration Adapter 尚未配置，因此 `realAgentRunResume` 与旧 Ralph `runResume` 继续保持 `blocked`，不能用本地 fixture 冒充完成。

只有同时满足以下条件，才能把 `runResume` 从 `blocked` 改为可运行：

1. Provider Runtime、lease、heartbeat、pause/stop/recover 已通过真实进程 fixture。
2. Main Seat Prompt 与实际 invocation hash 绑定。
3. 自动决策只能通过 Runner/Provider 的机器合同执行。
4. Builder→Validator→Integration Queue 至少完成一条真实多 Task 链。
5. 旧危险参数、自动 Git、全局 Hook 和无界循环没有重新进入。
6. 独立 Validator 对运行时、权限、恢复、重复投递和证据失效返回 PASS。
7. release receipt 仍明确区分本地可运行、允许安装和允许发布三个不同结论。
