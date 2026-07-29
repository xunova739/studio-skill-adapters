# Ralph Harness Provider 集成

## 上游入口

- install_project_control.py：已有项目只补 .project-control 缺失文件。
- install_full_harness.py：组合 Ralph、四类 Agent Surfaces 与 Project Control。

Studio 不复制上游引擎。Adapter 只锁定版本、创建 disposable staging、检查精确 diff、应用安全子集和桥接能力状态。

## 四个权限动作

| Action | 写入域 | 默认 | 当前状态 |
|---|---|---|---|
| bootstrap-control | 仅 .project-control 缺失文件 | preview | supported via missing-only staging |
| bootstrap-context | 根 AGENTS 与可选 CLAUDE marker | preview | Studio owned |
| bootstrap-full | 59 个固定 Ralph/Surface/Control 文件 | preview | supported via staging |
| configure-agent-center | .studio/providers/ralph.json | preview | path-neutral config；runtime shim 未完成 |

Router 每次只选择一个 action。任何 apply 都要求显式请求、preview token 与目标 fingerprint 未变化。

## 个人 Local Workspace Provider

个人版不再携带旧 DingTalk MCP、GitLab/内部 Code 地址、OneDay、AOne、DataWorks、Normandy、Sunfire 或 CloudCLI 调度能力。它们没有安全的一对一替代，不能通过改名伪装成本地能力。

本地协作使用独立 `integrations/local-workspace` Provider：

| 业务能力 | 本地 owner | 当前门禁 |
|---|---|---|
| 文档 | `lark-cli` + `lark-doc` | CLI 用户认证验证后可用 |
| Base/多维表格 | `lark-cli` + `lark-base` | CLI 用户认证验证后可用 |
| 电子表格 | `lark-cli` + `lark-sheets` | CLI 用户认证验证后可用 |
| 云盘 | `lark-cli` + `lark-drive` | CLI 用户认证验证后可用 |
| 消息通知 | `lark-cli` + `lark-im` | 当前 CLI 走 bot 身份；有既往成功发送或新鲜回执后标记能力可用，每次发送仍需显式授权 |
| 代码托管 | Git + GitHub | 仅 `xunova739/studio-skill-adapters` 的显式 demand branch / draft PR |

Provider 配置只保存能力状态、路由名和公开 GitHub URL，不保存 access token、app secret、cookie、连接串或个人绝对路径。它不直接执行任意 `lark-cli`/`git`/`gh` 命令；具体操作仍由已有 Feishu Skill 或显式 Git/Publish action 承担。普通 Router inspect、Main Seat heartbeat 和 Builder/Validator lane 都不能借此获得外部写权限。

当前本机探测证明 `lark-cli` 已安装且用户会话可验证；当前 `lark-cli im +messages-send` 运行入口只接受 bot 身份，不能用 user OAuth scope 检查结果推断 bot 不能发送。用户已确认存在多次成功发送，因此本机 profile 将 bot 消息能力标记为可用；这只是能力证据，不是某次外部写授权。其他接收者默认仍是未验证，必须用自己的既往成功证据或新鲜发送回执开启。

GitHub 地址放在 Provider 合同和仓库 `origin`，不放回 Skill frontmatter。四个正式 Skill 仍只使用官方 `name`/`description` 元数据；设置 remote 不等于已经 push，也不允许自动覆盖 `main`。

## Full staging

stage_provider.py 执行以下顺序：

1. 校验四个上游安装脚本 SHA-256。
2. 建立一次性 project、Agent Center、HOME 和 TMPDIR。
3. 用最小环境运行上游 full installer，不传任何 overwrite/force 参数。
4. 复验供体脚本 hash 未变化。
5. 删除 staging 生成的 HARNESS_LIBRARY。
6. 重写 dashboard 与两个 prompt 的 Agent Center 路径，并记录 before/after hash。
7. 对照固定 59 文件 manifest；缺文件、未知文件、非普通文件、个人/staging 路径、secret-like 内容或 Surface 冲突均阻断。
8. apply 只创建缺失文件；Project Control 历史保留。

当前 manifest：11 个 Project Control、20 个 Ralph 文件、28 个 Surface 文件。git-sessions 的 5 个文件和 HARNESS_LIBRARY 永远不应用。

## 冲突与回滚

- 已有 scripts/ralph 或 Surface 同名不同 hash 默认冲突。
- apply 前重新计算 preview token，防止 TOCTOU。
- 复制失败只删除本次创建且 hash 仍匹配的文件。
- 不删除用户后来修改的文件，不使用 hard reset。
- control 的已有文件一律 preserve，重复运行新增 0 个文件。

## Agent Center

configure-agent-center 只写环境变量名 RALPH_AGENT_CENTER，不写真实绝对路径。由于上游 dashboard/runtime 路径尚未形成完整安全 shim，experience capability 明确为 unsupported-until-runtime-path-shim，且不生成 HARNESS_LIBRARY。

## 两类 Run/Resume 边界

当前 provider-contract 把 runResume 标为 blocked：

- 上游写死跳过审批/高权限参数。
- 非 Git 项目会自动 init/add/commit。
- Story PASS 自动 commit。
- 某些 PRD 配置与 fallback 可能 push/建 PR。

因此安装成功不能升级为 runnable。studio-runner 在 assert_run_allowed 处 fail-closed，直到上游提供可锁定的权限、Git 和外部写入开关，或经过独立审计的兼容 shim。

Studio 自有的 `studio-safe-runtime` 与旧 Ralph run/resume 不是同一能力：

- 已接通：项目级 run snapshot、append-only event、CAS revision、有限授权、Main Seat decision、deterministic heartbeat、lease、pause/stop/recover、retry/budget gate 和 hash-bound fixture process。
- 仍阻断：真实 Builder/Validator Agent 启动、真实 worktree/merge queue 执行、旧 Ralph run/resume、任何 Git/数据库/全局写入。
- 不得推断：本地状态机或 fixture process 通过，不代表生产 Agent Adapter 已配置。

`runtime-policy.json` 是 safe runtime 的机器边界；`scripts/runtime_provider.py` 是唯一状态写入者，`scripts/main_seat_adapter.py` 校验授权与 decision，`scripts/provider_process.py` 只负责受限进程回执。Provider 是 Runner 的内部 Adapter，不是用户日常需要手动调用的 Skill。

### 生命周期与恢复

创建 run 时必须同时验证 Mission、required Task 集合、authorization expiry、prompt/runtime/product hash。heartbeat 不调用模型，不能越过授权到期时间；相同 event ID 只有 operation 与 request hash 相同才幂等。lease 过期和 idle 超限只暂停。resume/recover 需要未漂移且未过期的 authorization、Git head 与 product hash；stop 为终态。预算耗尽停止而不是伪完成，Phase complete 要求全部 required Task 完成并验证结构化 gate receipt 的每条检查与完整绑定。

生产进程调用不经过 shell，只接受仓库固定 Provider registry 中的 adapter ID、明确 executable/hash、唯一项目内 entry point/hash、真实 cwd、空环境和 1–600 秒 timeout。调用方自造 approval、`/bin/sh`、`env`、通用文件读取入口、未批准脚本、高权限、overwrite、auto-commit、push、deploy 一律拒绝。生产 registry 当前为空；独立 test-fixture API 不构成生产授权。

## Agent pull 协议

Codex、Claude Code 与未来 Adapter 只实现两个精确动作：`continue` 获取下一份
`StudioActionResult`，`submit` 交回同一 `requestRef` 的结构化回执。Adapter
不拥有 pull 状态，也不能把结果写成第二套任务状态；真实进度仍由 Provider
run-id、CAS snapshot 与 append-only event 负责。

Provider 返回 `next_action_ready` 时必须同时给出 hash 绑定的读取组、精确写入
目标和 submission 合同。字段级读取只适用于结构化合同工件；产品代码、测试与
依赖源仍要求完整送达。返回 `user_gate` 时，Adapter 必须先完成
`preResponseReadGate` 再展示问题。返回 `repair_required` 时，只能修复
envelope 指定的 target、field 与 write scope，并用其中的精确 resubmit action
重新提交。`blocked` 需要可执行 blocker；暂时缺环境或资源进入 `deferred`。

Schema 与纯校验器位于 `packages/studio-runner/schemas/action-*.schema.json` 和
`packages/studio-runner/scripts/action_result_contract.py`。Schema 只校验闭合结构，
Adapter 还必须调用 Python semantic validator；两者都不启动 Agent、
不执行写入、不创建运行态；Adapter 声明 `pullProtocolStateOwner=false`。

## 长链执行策略

`execution-policy.json` 与纯函数 `scripts/execution_policy.py` 定义未来可运行 Provider 必须满足的调度边界；它们不启动 Ralph、不写 run state，也不会放开当前 run/resume 阻断：

- Batch 预入队 1–5 个 Story，遇 retry/deferred/blocked/paused 立即停止，并只暂停传递依赖。
- 实现 Wave 默认 2 条、稳定后最多 3 条完整 Builder→focused checks→fresh Validator lane；只读 lane 默认 3、上限 8，Validator、security/sql/ui/diff reviewer 不能申请产品写权限。
- 写入 scope 用路径段判断；同一 migration、provider、page 资源锁冲突或文件/目录 scope 重叠时拒绝并行。
- Git stage/commit 与 Database Migration apply 为独占 operation，不与其他 lane 并行。
- 指标仅保存 run/Task/check ID、artifact hash、耗时、retry、缓存 hit/miss、剩余 Task 数/IDs 和环境阻塞分类；拒绝合同正文、原始输出、凭证和个人路径。
- 四类 Agent Surface 与 `scripts/ralph` 任一 sentinel 冲突都会阻断；overwrite、force、network 或 external-write 请求不能透传。

本地 fixture 已验证上述纯策略、pinned full installer 和 safe runtime 的单进程 CAS/事件/恢复合同；真实 Builder/Validator 调度、跨进程长期锁、worktree/Integration Queue 执行和生产指标采集仍依赖未来通过安全门的 Agent Adapter。

## Wave Scheduler 与 Merge Queue

`wave-scheduler-contract.json` 是 planning-only Provider 子合同。它默认 2 条、稳定后最多 3 条完整 lane；每条 lane 一次只绑定一个 Task、唯一 branch/worktree 计划、Builder context、focused checks 与 fresh read-only Validator context。Provider 不为凑并发放松依赖、scope、semantic key 或资源锁；数据库 apply 并发固定为 1。

实现 lane 不能只交只读审计。prepared candidate 必须包含真实 scope 内代码、Task revision、base HEAD、branch/worktree、精确 changed paths、scope/semantic/resource hash、完整 acceptance matrix、聚焦检查证据、Builder/Validator context 和 review package。candidate 入队或 retry handoff 记录后，Provider 用最新 readiness/conflict projection 立即滚动补位；不等待整批 Wave。旧 worktree 绑定漂移或存在越界改动时保留并报告，拒绝自动清理或复用。

semantic conflict graph 除文件路径外还覆盖 DB object、RPC/action、shared type/provider、state transition、permission/role、task side effect 与 outbox/event。Task 可显式声明 key，Provider 也可从数据库范围、能力、side effect 和共享资源投影派生；同 key 默认串行。

candidate PASS 无合并权限。PASS 前禁止产品提交；PASS 后仅在独立 Git 授权下生成与 reviewed tree 完全一致的 branch-local transport commit。Merge Queue 只规划 Coordinator 按 DAG 顺序逐个应用到唯一 integration branch，运输 commit 不直接成为正式产品 commit；每次 integration receipt 绑定 pre/post head、commit、product/diff/semantic/affected-scope hash，要求 focused revalidation 和 fresh integration Validator。非零 integration check 停止队列；head/base 变化使未集成 verdict invalidated，但候选代码保留以便基于新 head 刷新。

正式 finalize 是 HEAD 前进的唯一权威事件源。Provider 从它的回执构建 hash-bound `integration_head_advanced`，把新旧 base/integration HEAD、实际 changed paths、semantic conflict keys 和明确下游 Task 一起绑定。候选的直接文件/语义冲突为红色 merge audit，声明下游影响为黄色全矩阵刷新，其余为绿色快速刷新；三类都保留代码、废止旧 PASS，并在 fresh candidate Validator 后才能回队。Git hook 仅可唤醒 Provider，没有事件或状态写权。

`scripts/integration_head_event.py --mode plan|apply --queue <json> --event <json>` 只读取输入并输出影响计划/更新投影，不写文件、不移动 Git ref、不启动 Agent。生产 Agent Adapter 配置完成前，“唤醒 lane”仍是 Provider 待接入的执行面，不能把 planning-only 输出误报为真实后台调度。

Validator 每轮检查全部 acceptance criteria，不因发现首个问题提前结束。第一次 retry 后 Builder 修复全部 review items 并扫描整条 Task 的同类缺口；连续第二次 retry 后，Provider 必须先收到根因审计和重建的完整 acceptance matrix，才允许再次送审。合同固定 `planningOnly=true`、`runnable=false`、`providerRunResume=blocked`，不把 fixture 误报为可运行并发。

本地 branch/worktree 不需要 GitHub。GitHub push 和 draft PR 仍是 Local Workspace Provider 的独立显式发布动作；没有 remote 时只能本地准备和集成，不能自动创建仓库或上传代码。
