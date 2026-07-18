# Database Schema Executor 与 Migration Provider 合同

## 目的与实现边界

受控数据库执行面包含三种互斥角色：

| 角色 | 可以做 | 不可以做 |
|---|---|---|
| Code Executor | 在 Task `scopeFiles` 内修改产品代码、运行确定性 checks | 修改数据库 Schema、连接数据库、读取凭证、代替环境所有者审批 |
| Database Schema Executor | 编写经 scope 约束的声明式 migration manifest 与 rollback strategy | 修改产品代码、执行 SQL、连接数据库、读取凭证、审批或验证自己的迁移 |
| Validator | 在隔离上下文中只读验证代码或数据库证据 | 修改产品/manifest、执行迁移、补造或覆盖 Provider 证据 |

Database Migration Provider 是独立于三类模型角色的外部执行边界，也是唯一允许使用授权 connection reference 解析凭证并 apply Schema 的组件。凭证必须留在 Provider 内部，不能进入 Task、Mission、manifest、日志、回执或模型上下文。

本仓库当前只实现可执行合同、schema、hash/状态/证据校验和无真实连接的 fixture。它不连接真实外部数据库、不读取凭证、不代表迁移已执行或已获批准。

## Task 与 Mission

每个 Task 和 Mission 都必须显式包含：

| 字段 | Code Executor | Database Schema Executor |
|---|---|---|
| `executionRole` | `code-executor` | `database-schema-executor` |
| `databaseMode` | `none` | `migration-provider` |
| `databaseCapabilities` | Task 为空；Mission 九类均 `denied` | Task 为非空请求列表；Mission 为完整九类权限矩阵 |
| `databaseScopes` | 空 | 非空 schema/resource 前缀列表 |
| `requiresApproval` | `false` | `true` |

数据库 Mission 的九类权限值只能是 `denied` 或 `approval-required`，至少一项为 `approval-required`。Task 的能力和 scope 必须是 Mission 的子集。Runner 必须在领取 Task、构建 review package 和验证回执时保持这些字段；不允许动态改角色或把 Schema Task 转给 Code Executor。

数据库 review/evidence contract 还需要绑定：Task ID/definition hash、manifest hash、scope hash、connection reference、approval ID、idempotency key、apply receipt hash、verification receipt hash、rollback 状态、逐 operation evidence 和九类 capability report。connection reference 是 Provider 内部配置的非秘密标识，不是连接串或凭证。

## 声明式 Manifest

Manifest 至少包含：

- `schemaVersion`、`manifestId`、`taskId`、`taskDefinitionHash`。
- `providerId` 与非秘密 `connectionRef`。
- `baseSchemaHash`、`allowedScopes`。
- `operations[]`：稳定 operation ID、capability、允许的 action、resource 与结构化 definition。
- `rollbackStrategy`、`idempotencyKey`、`manifestHash`。

`manifestHash` 绑定规范化后的完整 manifest（排除 hash 自身）；`scopeHash` 绑定规范化的允许范围；`idempotencyKey` 绑定会影响 Schema 结果的稳定字段。任何 operation、definition、scope、Task definition、Provider 或 connection reference 漂移，都必须重新验证和重新审批。

Manifest 只允许 Provider 明确定义的结构化 Schema operation。默认禁止：

- `rawSql` 或任意 SQL 字符串。
- insert/update/delete/merge 等 DML。
- drop/truncate/cascade 等破坏性操作。
- 不在 Task/Mission capability 或 `allowedScopes` 内的 DDL。
- 凭证、连接串、token、secret 或环境变量值。

当前外部环境权限版本的 capability→action 矩阵是精确白名单：`tables`
只能 `create`，`fields` 只能 `add`；indexes、constraints、RLS、RPC、
triggers、views 与 storagePolicies 全部显式 `denied`。即使审批对象写了
`approval-required`，也不能把 table `alter/rename`、field `create/rename`
或其他未列 action 放进 manifest。未来权限扩大必须升级 Provider 合同和
负向测试，不能通过自由文本 approval 动态放宽。

Schema Executor 的 `scopeFiles` 也只能指向批准的结构化 manifest JSON 根（`db/manifests/`、`database/manifests/` 或 `.studio/database-manifests/`）。产品代码路径、普通 migration SQL 文件或其他脚本路径在 Runner/Wave 两层都会被拒绝；Code Executor 的代码改动与 Schema manifest 必须拆 Task。

## 环境所有者批准绑定

环境所有者 approval receipt 至少包含 approval ID、change ticket、审批主体引用/时间，并绑定：

- 当前 `manifestHash`。
- 当前 `scopeHash`。
- 获批 capability 集合。
- 当前 `connectionRef`。

批准不能由模型、Task 状态或普通 check 结果代替。manifest/scope/capability/connection 任一变化都会使批准失效。Database Schema Executor 不能自批；`requiresApproval=true` 不能被 Runner、Provider 或配置降级。

## Provider 授权与执行

Provider 只有在以下条件全部成立时才可在自身边界内解析凭证并连接：

- Provider 已配置且版本/身份满足环境所有者合同。
- manifest 与 approval hash 全部有效。
- `connectionRef` 同时存在于 manifest、approval 和 Provider 授权列表。
- `credentialAccess=provider-only`；模型和调用方不可读取。
- `arbitrarySql=false`。
- 每个 operation 的 capability、action 和 resource 都在获批矩阵与 scope 内。

apply receipt 必须逐 operation 返回 `applied`、带证据的幂等 `unchanged` 或失败状态，并包含 evidence hash；同时绑定 manifest、approval、idempotency key、connection reference、Provider receipt hash 与 `rolledBack`。`schema_applied` 校验入口会重新验证当前 approval 和 Provider connection authorization；仅有一个看似完整的 apply receipt 不能绕过未配置/未授权连接。部分应用不能用总体 success 遮蔽；Provider 应按环境所有者事务/补偿策略回滚并报告实际结果。

## Closed Database Validation Evidence

Database Provider 在 apply 和独立 verification 都通过后，生成唯一可供
Runner review package 使用的 `databaseValidationEvidence`。这是
`evidenceType=database-schema-verification`、`state=schema_verified` 的
closed envelope，顶层与所有嵌套对象都拒绝未知字段，并用最终
`evidenceHash` 绑定：

- Task ID/definition hash 与 executionRole/databaseMode/capabilities/scopes/approval。
- manifest ID/hash、scope hash、idempotency key 与 connection reference。
- approval ID/hash、批准能力和同一 manifest/scope/connection。
- 脱敏 Provider authorization：Provider config hash、approval/manifest hash、
  `provider-only`、`arbitrarySql=false`、authorized 与 authorization hash。
- apply receipt hash、verification receipt hash、rollback=false。
- 每个 operation 的 capability、apply/verify 状态与两个 evidence hash。
- 恰好九类最终 capability report；请求项必须 verified，未获权限项必须 denied。

verification 入口必须重新校验当前 approval、apply receipt 与 Provider
connection authorization。改 approval ID 后重算回执、换未授权 connection、
改 capability report 或只重算外层 evidence hash都不能得到
`schema_verified`。Code Task 的对应字段必须为 `null`；Schema Task 必须是
非空且通过 closed validator 的 envelope。

## 九类权限与证据报告

Capability report 必须恰好分开报告：

1. `tables`
2. `fields`
3. `indexes`
4. `constraints`
5. `rls`
6. `rpc`
7. `triggers`
8. `views`
9. `storagePolicies`

每项至少表达外部环境权限（denied/approval-required）、是否被当前 manifest 请求、相关 operation IDs、apply 状态/evidence refs、verify 状态/evidence refs。RLS、RPC、Trigger、View 或 Storage Policy 的权限不能从 table/field 权限推导；未获权限的项必须明确 denied。任何一项缺失都使总体数据库完成主张无效。

## 状态机

唯一成功链为：

`migration_authored → validated → awaiting_approval → schema_applied → schema_verified`

- `migration_authored`：Schema Executor 已生成 manifest；未声明其有效或获批。
- `validated`：Task/Mission、manifest hash、scope、能力、禁止操作和 rollback strategy 已通过确定性校验。
- `awaiting_approval`：需要环境所有者批准；此状态不得 apply。
- `schema_applied`：有效批准和有效 Provider connection authorization 下，全部 operation 为 `applied` 或有完整幂等证据的 `unchanged`，receipt hash 有效且没有回滚。
- `schema_verified`：独立 verification receipt 重新验证当前 approval/authorization，绑定当前 apply receipt，逐 operation 复核通过，九类 capability report 完整，并生成 closed `databaseValidationEvidence`。

状态不得跳级。failed/missing operation、部分应用、`rolledBack=true`、receipt/hash 漂移或 capability report 不完整，都不能进入 `schema_applied`。apply 成功但验证缺失只能停在 `schema_applied`，不能称为“数据库完成”。

## 必需负向验证

- manifest 漂移使旧批准失效。
- raw/arbitrary SQL、范围外 DDL、DML、Drop 被拒绝。
- 部分应用或缺 operation evidence 不能完成。
- 相同 manifest 的幂等 `unchanged` 需要稳定 idempotency key 与完整证据。
- 缺 rollback strategy、发生回滚或回滚不完整不能完成。
- 未配置 Provider、未授权 connection reference、批准不匹配或凭证模式错误时拒绝连接。
- 未逐 operation 验证、九类 report 不完整或 verification 未绑定 apply receipt 时拒绝 `schema_verified`。

## 长链检查分层

数据库 Story 不应重复执行最重的整库验证。默认 Schema authoring Task 的
最小检查层级是 Story，且不声明 disposable database 依赖；只有独立动态
验证 Task/Phase Gate 才声明该环境。Runner 与 Database Provider 使用同一
manifest hash 生成三层计划：

- Story gate：manifest 合同、危险操作扫描、每个 operation 的聚焦测试配对。
- Batch gate：manifest 顺序、对象依赖、函数签名。
- Phase gate：可丢弃空库完整重放、RLS runtime、并发与回滚演练。

Phase gate 只有在明确提供可丢弃数据库时才能执行；缺环境时四项动态证据保持 deferred，不能伪造 `schema_verified`，也不能阻塞不依赖该环境的前端、manifest-only 或静态检查 Task。本仓库的计划函数不生成或执行 SQL。

真实外部环境上线还必须独立验证 Provider 凭证隔离、网络与审计边界、并发、超时、真实回滚和审批系统集成；这些不在本地 fixture 的完成主张内。
