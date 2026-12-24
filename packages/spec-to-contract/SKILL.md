---
name: spec-to-contract
description: >-
  把已确认 PRD 的业务动作编译为开发任务，核对项目模块、现行规则、状态、权限、原型场景与实施覆盖。用于拆 Story、检查遗漏、交接开发和变更影响分析。未决产品选择交 pm-spec，页面复刻和点击回放交 interactive-prototype。
---

# Spec to Contract

把产品语言编译成开发模型不能随意解释的实施边界。产品 PRD 继续回答“要什么”；本 Skill 回答“这次允许改什么、必须证明什么、不能做什么”。

## 固定边界

- 只消费已经确认、Approved 或由用户明确指定为当前版本的 PRD；问题、角色、流程或业务事实尚未收敛时退回 `demand-discovery`，已收敛但 PRD 仍缺产品决策时退回 `pm-spec`，不猜口径。
- 先读取项目已有的 `AGENTS.md`、artifact map、PRD、架构、数据、权限、测试和任务权威；不得创建第二套可编辑 PRD 或任务账本。
- 一个任务只允许一个执行角色和一个环境模式。数据库 Schema 变更与普通代码实现必须拆开。
- `scopeFiles` 只冻结写入边界，不限制只读理解范围。Builder 和 Validator
  仍须完整读取直接依赖、消费者、共享类型、权限、数据对象和聚焦测试；必要
  读文件不得因为不在 `scopeFiles` 中被省略。
- 不写产品代码、不运行部署、不连接数据库、不读取凭证、不修改公司环境。
- 输出合同不等于实现完成；只有 Runner、Builder、fresh Validator 和正式证据可以改变执行状态。
- 现有代码可能已经实现需求。合同描述验收结果，不要求为了产生 diff 重写代码。

## 输入前置条件
开始转换前确认以下材料：

1. 产品 PRD 路径与版本状态。
2. 项目规则和架构权威路径。
3. 唯一任务定义源；若不存在，按项目 artifact map 提议一个，不能静默创建平行账本。
4. 代码库根目录和可运行的验证命令。
5. 是否涉及数据库、可丢弃环境、公司环境或正式操作。

以下任一情况必须 fail closed：

- 两份可编辑 PRD 或 Task 对同一事实冲突；
- PRD 没写清角色、状态、异常或“不影响什么”，且不同解释会改变业务行为；
- 无法确认公司/生产操作是否已授权；
- Task 必须跨越互相无关的领域才能产生一个可验收结果；
- 只能通过降低测试、修改验收标准或伪造外部证据才能通过。

## 转换流程
### 1. 解析权威材料
优先使用项目显式 `.studio/artifact-map.json`。没有时遵守现有 `.planning/`、`.specs/`、`docs/` 和项目规则的优先级。

先取当前模块目录、已生效规则及批准的动作集合。核对各自的版本、时点、归属与来源。产品文档描述本次差异，历史文档和原型不能决定当前有效口径。现行依据缺失或冲突时退回受影响动作，禁止自动挑最新文件或从示例反推阈值。

### 2. 从业务动作反查覆盖

新规格按[动作交接协议](references/flow.md)从已确认的 PRD 派生 `flow.json`，原型、任务和测试共用。先看原始输入及当前页面，核对是否漏了隐含的入口、批处理、回执与恢复。逐动作按[实施映射](references/mapping-rules.md)追到数据主体、角色、状态边、读写、副作用、禁止项和用例。对照原型盘点及真实回放；原型通过不能证明线上行为。

`blocked` 和依赖未决条件的后续动作不得进入执行。单独列出阻塞原因和需补证据；无独立可交付部分时不造空任务。保留旧合同只读检查能力，迁移时先建立独立的完整需求集合，再确认动作映射。

### 3. 只读映射代码库
沿现有调用链定位真实实现面：

```text
路由/页面 → 共享组件 → Context/Hook → Domain Query/Command
→ Provider/Adapter → RPC/RLS/Migration → 测试
```

记录：

- 可复用模式及其路径；
- 必须修改或新建的最小文件集合；
- 共享类型、Provider、数据库对象、RPC/action、状态、权限、事件和通知冲突键；
- 项目实际存在的 focused、typecheck、build、SQL、浏览器和安全检查。

同时把必须完整阅读的写入目标、直接依赖/消费者、共享合同和聚焦测试交给 Runner 的 Task Context Compiler。机器合同不复制这些源码正文，也不把读取
清单错误地变成写入权限。若强制上下文超过目标模型容量，先拆 Task 或调整
边界，不能截断关键文件后继续开发。

不要把猜测的文件放进 `scopeFiles`。无法定位时先输出 `contract_blocked` 和缺失信息，不生成伪精确合同。

对共享逻辑、数据源、文案和入口按[跨模块影响核对](references/impact.md)从计划文件反查消费者，交付时对照真实变更重新检查。不能只按本次任务列出的页面或控件推断影响范围。新增或改变可见文案时按 pm-spec 的 `references/ui-copy.md` 把每条结果承诺追到可观测状态，交给原型和产品分别回放。把明确的“无需新增解释”列入对应动作的禁止项。对照目标页面检查多出的副标题、操作教学与重复提示，同时验证不可逆后果、费用、权限限制和恢复入口未丢失。核对端口是否把错误转成空数据，检查完整、部分、重复、失效及乱序结果是否被界面正确区分。

### 4. 按结果拆 Task
每个 Task 必须是一个可独立验收的业务或工程结果，而不是机械的“前端一条、后端一条”。推荐顺序：

1. 类型、状态、错误、权限和领域合同；
2. Migration/RLS/RPC 或外部 Provider 合同；
3. Adapter/Repository/Domain 实现；
4. 页面和交互接线；
5. 跨层闭环与异常恢复；
6. 阶段级安全、浏览器、数据和交付门禁。

当多个文件必须同时变化才能形成一个可验证结果时合并；当执行角色、数据库权限、公司授权或失败恢复边界不同则拆开。

### 5. 生成机器合同

使用 `assets/implementation-contract.template.json` 作为起点。每个 Task 至少填写：

- `id`、`title`、`sourceRefs`、`dependsOn`；
- `scopeFiles`；
- `acceptanceCriteria` 和 `checks`；
- `mustNot`；
- `actors.allowed/forbidden`；
- `stateTransitions`、`writes`、`sideEffects`；
- `semanticConflictKeys`；
- `executionRole`、`environmentMode`、数据库 capabilities/scopes；
- `externalOnly`、`requiresApproval`、`minimumCheckLevel`。

Acceptance Criterion 使用可重放句式：

```text
Given <可建立前置>
When <具体操作>
Then <可观察结果>
And <不变量/无副作用>
Evidence <检查或证据类型>
```

不要使用“工作正常”“接好接口”“页面正确”“支持验证”等无法判定的描述。

### 6. 运行确定性校验

从 Skill 根目录运行：

```bash
python3 scripts/contract_tool.py stamp \
  --project-root <project-root> --require-flow \
  --input <draft-contract.json> \
  --output <canonical-task-source.json>

python3 scripts/contract_tool.py validate \
  --project-root <project-root> --require-flow \
  --input <canonical-task-source.json>
```

`stamp` 会绑定源文件 hash 和 Task `definitionHash`；`validate` 会检查：

- 源引用存在且 hash 未漂移；
- Task ID、依赖和 DAG 合法；
- scope 路径安全且非空；
- acceptance/check/mustNot 不为空；
- 公司、数据库和普通代码角色边界；
- PRD 动作、模块、规则版本、验收编号、实现任务双向对齐。读取 impact 反查变更，逐项重验在途与历史对象；
- 没有把 runtime status、attempt、pass 或 commit 混入定义源。

校验失败先定位权威来源。业务口径变化先修正来源、确认影响、重新派生，再生成任务。禁止仅刷新摘要掩盖过期规则。检查命令只和已核实的项目命令清单对照，校验器不执行命令。实际运行、退出状态和断言由独立验证负责。

### 7. 独立合同复核

进入实现前交给 fresh、只读 Reviewer。Reviewer 只检查：

- PRD 是否全部覆盖；
- Task 是否过大、过碎或依赖错误；
- scope 是否遗漏真实链路或包含无关文件；
- 权限、状态、事务、幂等、并发、恢复和敏感数据边界；
- 检查能否真实证明 Acceptance Criteria；
- 环境模式是否把本地、可丢弃环境和公司操作分开。

Reviewer 返回 `pass` 或带字段路径的 `retry`。不得让合同编写者用同一上下文自验通过。

## 输出

默认交付：

1. 项目唯一 canonical machine task source；
2. 由项目现有 renderer 生成的人类只读 Task 投影；
3. 合同覆盖摘要：源引用数、Task 数、未覆盖数、环境模式分布、阻塞项；
4. Studio/Runner handoff：合同路径、hash、source HEAD、下一 action；
   以及 Task Context Compiler 必须覆盖的直接依赖、消费者和测试线索；
5. 明确说明“合同已准备”不等于“代码已实现”或“公司已上线”。

## 与相邻 Skill 的路由

| 用户意图 | 交给谁 |
|---|---|
| 需求还模糊、讨论产品边界 | `demand-discovery` |
| 编写或修改产品 PRD | `pm-spec` |
| 已确认 PRD 转开发 Story/实施合同 | 本 Skill |
| 执行一个 Task | Studio Executor/Runner |
| 验收代码或证据 | fresh Validator |
| 部署、数据库 apply、公司外部写入 | 独立 Deploy/Database Provider + 显式授权 |

## 完成条件

- PRD/架构/权限/数据/测试源均被 hash 绑定；
- 真实文件影响检查和受影响模块的回归证据分别核对，未映射消费者单列阻塞；
- 每个批准动作均有对应任务，每个任务都能回指批准动作。阻塞分支另列，不能声称全范围完成；
- 每个 Task 都有合法 scope、验收、检查、禁止项、角色和环境模式；
- DAG 无环且外部/公司 Task 不进入本地自动执行；
- `scopeFiles` 保持最小写入边界，完整读取责任已交给 Task Context Compiler；
- Schema 与 `contract_tool.py validate` 通过；
- fresh Reviewer 通过；
- 没有创建第二任务账本、产品代码变化、数据库连接或公司环境副作用。
