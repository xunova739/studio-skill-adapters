# PRD 到实施合同映射规则

本文件只在编译实施合同时读取。产品 PRD 保留业务表达；机器合同保存可执行边界，不复制整篇 PRD。

## 一、产品语义映射

| PRD 信号 | 必须进入合同 | 最低证据 |
|---|---|---|
| “谁可以/不可以操作” | `actors.allowed/forbidden`、权限 Acceptance Criterion、权限冲突键 | 允许、拒绝、权限操作中撤销 |
| 状态变化 | `stateTransitions`、状态冲突键 | 成功边、非法边、旧版本拒绝 |
| 重复点击/网络重试 | `mustNot` + 幂等 Acceptance Criterion | 相同 command/key 返回原结果且无重复副作用 |
| 两人同时操作 | 并发 Acceptance Criterion、shared resource conflict key | 单赢家、输家无部分写入 |
| “保存/创建/更新” | `writes` | 成功后事实可读、失败回滚 |
| “保留历史/不可覆盖” | `mustNot`、append-only 验收 | 旧记录仍存在、无原地覆盖 |
| 通知/任务/审计/事件 | `sideEffects` | 同事务或 Outbox 证据、重复不新增 |
| 恢复/补偿后重建任务或状态 | 与正常生产者共用语义键，记录精确值及下游消费者 | 恢复后对象能被正常 RPC/Command 领取、完成并进入同一终态 |
| 文件上传/预览 | Storage capability、私有路径和短期访问边界 | locator 不进页面 DTO、越权拒绝、过期恢复 |
| 防刷新丢失 | 浏览器恢复合同、身份/对象隔离、schema/基础版本/过期和清理规则 | 输入后刷新可恢复；身份切换不串草稿；成功后不再恢复旧内容 |
| 跨设备恢复 | 服务端草稿 Query/RPC/RLS、版本与生命周期 Task | 重新登录或换设备可恢复；越权读取拒绝；旧版本不覆盖 |
| 双层草稿 | 浏览器临时增量、服务端权威草稿、合并/冲突/对账合同 | 未同步到已保存、刷新合并、409 比较、提交结果未知对账 |
| 草稿包含文件 | Storage 上传与附件引用挂链；不得把 Blob/Base64/永久 URL 写进草稿 | ready `attachment_id` 可恢复，未就绪文件不伪造成功 |
| 正式提交/发布草稿 | 原子发布或消费、幂等与提交成功后清理；草稿保存的负向副作用 | 成功仅一次；失败继续保留；保存草稿不产生正式任务/通知/统计 |
| AI 分析/建议 | AI side effect 与人工决策边界 | AI 不自动推进或篡改人工事实 |
| 外部系统/公司平台 | `environmentMode`、`externalOnly`、`requiresApproval` | 本地只做 Adapter/Runbook，公司证据单独留存 |
| “不影响……” | `mustNot` | 明确的负向断言 |
| 删除/停用 | 数据生命周期和恢复规则 | 关联事实、历史、任务和权限后的状态 |
| 错误、空态、无权限、冲突 | Acceptance Criterion 和稳定错误结果 | 403/409/unknown/timeout 等适用证据 |

## 二、验收标准句式

优先使用：

```text
Given 已知前置状态和操作者权限
When 执行具体动作
Then 返回具体结果或错误
And 事实、历史和副作用满足明确不变量
Evidence 使用可重放的测试或只读证据
```

不接受：

- 工作正常；
- 接口已接好；
- 页面正确显示；
- 已支持权限；
- 测试通过；
- 使用浏览器验证。

这些表达必须补充具体对象、操作、结果和失败不变量。

## 三、环境模式

### `none`

纯本地代码、类型、Provider、页面或测试。不得因为公司环境不存在而阻塞。

### `migration_only`

生成和静态审查 Migration/RPC/RLS/SQL 合同，不连接任何数据库。不能宣称动态数据库验证。

### `disposable_database`

只允许显式批准的可丢弃数据库。缺环境时仅相关 Task deferred，其他独立 Task 继续。

### `company_only`

正式身份、凭证、生产/灰度数据库、真实 Bot/Storage/AI/日历、部署或对账操作。必须 `externalOnly=true` 且 `requiresApproval=true`，本地 Runner 只能交付 Runbook 和证据模板。

## 四、拆分规则

### 应合并

- 多个文件共同形成一个可独立验收的用户或工程结果；
- 共享同一 Migration 或不可分割事务；
- 分开会导致任一 Task 无法产生合法证据。

### 必须拆分

- 普通代码与数据库 Schema Executor 权限不同；
- 本地实现与公司环境操作不同；
- 一个 Task 同时包含互不相关的业务目标；
- 需要不同审批人或不同不可逆操作；
- 可以独立失败、重试或回滚。

### 不按代码层机械拆分

“前端一条、后端一条、数据库一条”只有在三者能分别验收时才成立。用户感知闭环跨层时必须增加集成 Task。

草稿需求通常先按权限和执行环境拆出数据库草稿、Provider/Adapter 与浏览器恢复，
再增加一个跨层闭环 Task，证明刷新、跨设备、文件引用、版本冲突、权限撤回、
提交成功后清理以及提交结果未知对账。已有领域正式草稿时只补缺失层，不得为了
统一外观重建第二套草稿事实；已经 passed 的 Task 不重写，使用受控后续 Task 或
正式 amendment 承接新增产品要求。

## 五、冲突键命名

推荐前缀：

```text
db-object:<schema.object>
rpc:<action-name>
shared-type:<type-or-contract>
provider:<provider-name>
state-transition:<aggregate-or-flow>
workflow-task:<flow-or-aggregate>
permission-role:<role-or-policy>
side-effect:<event-task-outbox>
storage:<bucket-or-category>
route:<route-name>
```

依赖、scope 或语义键任一重叠时默认串行；不能为了开满并发而删除冲突键。

`semanticConflictKeys` 不只用来防止两个 Lane 同时写同一概念。共享键涉及
任务类型、状态、事件、错误码或聚合对象时，Builder 和 Validator 还必须
对照正常生产者、恢复/补偿生产者和下游消费者的精确值。不一致时由
Task Context Provider 生成 hash-bound `semantic-contract-compatibility` 事件，而不得仅留在对话里。

## 六、页面归属与稳定架构 ID

当 Task 会影响页面、导航入口、主能力或业务流程时，compiler 必须写入
`architectureContract`，并且 `applicability` 必须是 `applicable`。非页面 /
非能力 / 非流程 Task 可以整体省略 legacy 合同，或显式写
`applicability: not-applicable` 加 `reason`；not-applicable 不得携带
`pageOwnership`、`entrypoints`、`capabilitySets` 或 `invariantChecks` 等 ownership 数据。

稳定 ID 代表业务架构身份，不代表文件名或路由别名：

Stable PAGE/CAP/FLOW/INV IDs are product architecture IDs, not filename aliases.

- `PAGE-*`：产品页面或独立业务入口；
- `CAP-*`：页面必须保留、可辅助使用或明确禁止变成主入口的能力；
- `FLOW-*`：跨页面或跨角色的业务流；
- `INV-*`：不可被实现合并、替换、降级、重定向或别名化绕过的不变量。

`technicalSearchAliases` / searchAliases 只用于搜索扩展，例如组件名、route、旧文件名。
实现权威必须绑定到 `sourceRefs`、PAGE/CAP/FLOW/INV 稳定 ID 和可执行证据；
技术 alias 不能替代稳定 ID，也不能把两个独立入口当成同一页面验收。

`pageOwnership.ownerPageId` 必须出现在 `ownedPageIds` 中；每个
`independentEntrypoints` 都必须有独立 `entrypoints`。任何 merge、replace、
demote 或 redirect 独立 page/entrypoint 的做法都必须 fail before implementation，
即 page owner contradiction / conflict 是 preflight blocker，而不是实现后的评审建议。
An upper architecture contract contradiction is a preflight block and must fail
before implementation; merge page entrypoint, replace page entrypoint, demote
page entrypoint, or redirect page entrypoint is forbidden when the pages are
declared independent.

`capabilitySets` 必须把 `requiredCapabilities`、`allowedAuxiliaryCapabilities`
和 `forbiddenCapabilities` 分开。missing required capability fails；forbidden
capability fails；allowedAuxiliary capability cannot become a primary merge excuse。

`invariantChecks` 必须为每个 `INV-*` 绑定 sourceRefs，并在 first review attempt
提供 executable positiveChecks 和 negativeChecks。正向检查证明原本拥有的入口和能力
仍可用；负向检查证明页面合并、入口别名化或 forbidden capability 变主能力会被拒绝。

## 七、弱模型保护

- 给 Builder 的上下文只包含当前 Task、引用章节和现有模式，不给整套可随意改写的 PRD。
- `scopeFiles` 是写入 allowlist，不是阅读清单。Builder/Validator 必须由 Task
  Context Compiler 完整读取写入目标、直接依赖、消费者、共享合同和聚焦测试；
  任何新增写文件才需要回到合同复核。
- Builder 不能修改 PRD、Task Schema、Acceptance Criteria、Validator 结果或 runtime。
- Validator 使用 fresh 只读上下文，逐条覆盖 Acceptance Criteria。
- Prompt 只能解释边界；脚本、Schema、Git、数据库权限和 CI 才负责强制边界。
