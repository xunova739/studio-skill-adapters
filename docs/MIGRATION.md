# 迁移合同

## 总原则

迁移是“解析既有权威工件并建立单向映射”，不是把旧目录复制到新目录。任何供体运行态、全局配置、Hook 注册、自动循环或 bundled Skill 都不迁移。

## 当前安装版

1. 只读记录当前 planning/status 与项目合同位置。
2. 不运行激活步骤，不注入 AGENTS，不安装 Claude Hook。
3. 用 Router inspect 解析项目已有 .planning、.specs、docs 或根合同。
4. 为每类 artifact 指定一个 editable source；旧状态只作为迁移输入，不继续写。
5. 若需要 Project Control、context 或 Ralph，分别执行独立 preview/apply action。

## 从旧公司包切换到个人本地版

旧安装不是两个独立 Studio，而是一个公司母目录递归暴露根 `autonomous-studio` 和内部 `skills/studio`。不能把该母目录内的钉钉、内部 Git/平台文件做批量字符串替换，因为其中包含凭证形态历史和没有本地等价物的执行能力。

个人版使用以下原子切换：

1. 用 `tools/install_local_studio.py` 对清洁重构根做 preview，确认可分发文件中恰好只有七个受治理的 `SKILL.md` 入口。
2. 把完整清洁根复制到 `skills-hub/bundles/autonomous-studio-local-<content-hash>`；不复制 `.git`、`dist`、runtime、`.codex`、`.omc`、`worktrees`、`.DS_Store`、env 或临时文件。
3. 将旧实体母目录直接移动到 `skills-hub/archive/`，archive 权限收紧且不在 Skill 发现路径；不复制其中内容，也不加入 Git。
4. `skills-hub/global` 只建立 `1d-platform-dev`、`autonomous-studio`、`demand-discovery`、`pm-spec`、`spec-to-contract`、`studio-runner` 与 `studio-self-improve` 七个链接；Codex 和 Claude 两端分别链接这七个 global 入口。已有独立 `spec-to-contract` 先原样移动到非发现 archive，再由内容寻址 bundle 接管，失败时复位。
5. 不建立 `studio` 兼容链接。若发现已有同名入口或未知目标链接，切换 fail-closed。
6. 用 Local Workspace Provider 写入 bundle 内的本机 profile：飞书 user 资源会话与 bot 消息能力分别记录，GitHub 绑定 `xunova739/studio-skill-adapters`；消息能力缺少既往成功或新鲜回执时保持阻断。
7. 安装失败只回滚本次创建的链接/bundle，并把刚移动且未变化的旧目录复位；不删除用户后续修改。

接收者发送或解压的是清洁完整 bundle，不是 `packages/autonomous-studio` 单目录，也不是旧 archive。重新安装时内容 hash 相同应幂等，不生成第二份版本或第二个进度账本。

## 新版下载快照

只白名单吸收：

- phase 按需加载思想。
- 代码事实与 PRD 计划事实对照。
- Task DAG、scope files、worktree 隔离与证据字段。
- PRD Gate、独立验证和负例的有效意图。

全部隔离：

- .claude 审计、case、research、日志、PID、lock、patch、session。
- planning/intent-sources、home、.opt、runner-exec。
- 三套 bundled Skill、副本与旧 skills/studio Router。
- 自动更新、全局 Hook、auto-commit/push、无界 loop、高权限默认。

## planning、.planning 与 docs

Router 的选择规则：

1. 存在显式 .studio/artifact-map.json 时按它执行。
2. 否则既有 .planning/.specs 优先，沿用已存在的 PRD、架构和 Task 源。
3. 只有没有合同根的新项目才提出 docs/PRD.md、ARCHITECTURE.md、可选 RESEARCH.md 和 TASKS。
4. 如果同时发现两个 editable Task 源，停止并要求人工确定；不自动合并。
5. generated projection 必须标记 generatedFrom 与禁止手改。

旧 planning/status.json、.planning/status.json、.pipeline/current.json 和 .claude 状态不能合并为新 project state。只把经过核实的 artifact map、active Change/run 指针迁入；Story status/attempt/retry 留在 Provider run。

## skills/studio

目标仓库不提供运行期兼容 shim，因为当前没有活跃消费者证据。迁移时把旧调用改为 autonomous-studio inspect/单 action；显式持续执行改为 studio-runner。若未来发现真实消费者，shim 只能翻译入口并发出弃用提示，不能保留第二套流程或状态。

## 手动模式与自动模式

手动 Mission 默认 `controlMode=manual`，继续由用户决定何时执行下一步。自动模式不是恢复旧 loop，而是创建新的 `controlMode=autonomous` Mission，并同时提供有限 authorization、product hash、`studio-safe-runtime-v1` 和 Main Seat prompt hash。旧 loop 的 status、PID、lock、log、decision 记录和自定义心跳都不迁移。

Main Seat 只接管日常推进判断；Runner 仍选择 Task/Wave，Provider 仍独占 run 状态与 lease/heartbeat，Builder/Validator 权限仍隔离。旧自然语言授权、旧 PASS 或旧 watchdog 不能转成新授权。当前生产 Agent Adapter 未配置，所以迁移完成后可验证安全控制面，但不得宣称真实 Builder/Validator 已能无人值守运行。

## Bootstrap 顺序

- 已有项目仅需台账：bootstrap-control。
- 仅需根上下文：bootstrap-context。
- 新项目需要 Ralph 与 Surfaces：bootstrap-full，先 staging。
- 需要 Agent Center：configure-agent-center，独立执行。

full 不隐式创建根 AGENTS/CLAUDE，不配置真实 Agent Center，不启用 run/resume。

## 数据库执行角色迁移

旧任务中出现建表、加字段、索引、约束、RLS、RPC、Trigger、View 或 Storage Policy 需求时，不得把它们继续留在普通 Code Executor Task 中，也不得从旧脚本抽取 SQL 后直接执行：

1. 将产品代码变更与 Schema 变更拆成不同 Task，分别使用 `code-executor` 和 `database-schema-executor`；依赖关系写入 canonical Task DAG。
2. 为两类 Task/Mission 补齐 `executionRole`、`databaseMode`、`databaseCapabilities`、`databaseScopes` 与 `requiresApproval`。代码任务数据库能力/范围为空且无需数据库批准；Schema 任务必须使用 Migration Provider、非空能力/范围与环境所有者批准。
3. 把旧 DDL 意图人工改写为声明式 manifest operations；禁止迁移任意 SQL、DML、Drop、凭证、连接串或旧环境变量。
4. 为九类能力逐项映射外部环境权限。无法确认权限、范围、base schema hash、rollback strategy 或 connection reference 时停在 `migration_authored`，不得推断批准。
5. 对当前 manifest 重新计算 Task definition hash、manifest hash、scope hash 与 idempotency key。旧审批、旧 apply 日志或自然语言“已执行”不自动迁移为新证据。
6. 环境所有者 approval receipt 必须重新绑定当前 manifest/scope/capabilities/connection reference；在外部批准前状态为 `awaiting_approval`。
7. 仅接受 Database Migration Provider 的逐 operation apply receipt 和独立 verification receipt。部分应用、已回滚或只验证部分能力的旧记录不能迁移为 `schema_applied`/`schema_verified`。

长链项目还需为新 Mission 显式补齐 `executionPolicy`。旧循环中的“每轮重读全文”“每 Story 全量测试”“跳过失败继续”和宽泛并发设置不迁移；改为 hash-only Run Contract Bundle、三级检查、最多 5 Story、四类 stopOn、实现 lane 默认 2/稳定后最多 3、只读 lane 默认 3/上限 8、scope/semantic/resource 冲突拒绝、严格 evidence inheritance 与局部环境 defer。旧缓存若没有 artifact/section hash 绑定一律丢弃。

本地迁移包只提供 schema、校验器、状态机和 fixture。真实数据库连接、凭证托管、外部审批与 apply/verify 必须由独立 Provider 接入；不得在迁移过程中把凭证写进本仓库。

## 迁移完成检查

- 每类 artifact 只有一个 editable source。
- 旧状态写入者已停用，项目没有新旧 Hook 同时注册。
- 目标不含历史、凭证、绝对个人路径或重复 Skill。
- 新 project state 只保存 action cursor，不复制 Story 状态。
- 所有旧 PASS 已按 definition/product/diff/engine/head hash 重新判断有效性。
- 已批准 PRD 到机器 Task 的转换只由 bundled `spec-to-contract` 写入唯一 task source；`scopeFiles` 是写边界，不得被误用为阅读边界。
- 数据库 Task 已与产品代码 Task 分离；旧批准和执行证据已按 manifest/scope/capability/connection/hash 重新验证。
- 九类数据库能力都有明确外部环境权限与证据状态；没有把部分 Schema 应用、回滚或缺失验证写成数据库完成。
- 迁移产物不含任意 SQL、DML/Drop、凭证或未授权连接信息。
- 旧供体凭证与历史永不进入迁移包；清洁 bundle 只有在当前秘密扫描、Skill 校验、完整测试和链接验证通过后才可本地安装，GitHub 发布还需显式 branch/PR 授权。
