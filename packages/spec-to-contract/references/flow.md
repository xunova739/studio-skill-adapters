# 从产品动作到开发与回归

用项目已有的模块目录、现行规则、产品规格和检查命令作为来源。下文是它们的交换格式。原项目使用不同格式时通过只读映射生成对应视图。不要并行维护另一套可编辑业务口径。将每次评审输入及派生结果绑定同一修订，先冻结范围和预期，不能从已完成的实现或回放结果逆推范围。

## 一个虚构的最小示例

项目模块目录 modules.json。交接 ID 以 MOD- 开头，已有项目使用其他编号时，保留原始编号并在投影时提供稳定映射。开始新项目时先取稳定 ID，改名保留旧名，停用保留历史。新动作只绑定一个主责模块，页面可跨模块复用。

```json
{"modules":[{"id":"MOD-LOAN","name":"设备借还","aliases":["设备借用"],"owner":"资产组","responsibility":"登记借出与归还","status":"active","pages":["PG-ISSUE"]}]}
```

现行授权索引 policy.json。规则 ID 按组织、场景和阶段明确区分，版本为字符串。真实规则内容由项目主管维护，引用应能定位到原文或配置。

```json
{"rules":[{"id":"R-ISSUE","version":"2","status":"active","effectiveFrom":"2025-01-01","source":"制度第 3 条","owner":"资产组"}]}
```

产品规格 prd.md，每个本期动作只有一个以 `## ACT-编号 标题` 开始的二级标题，标题独占一行。用例 ID 在本期唯一。背景、历史及代码示例中不要使用同格式的标题。可暂按 `blocked` 记录未裁决动作，不能将图中未来能力混入当前范围。

```markdown
## ACT-ISSUE 确认借出
库管仅能交付已批准且当前在库的设备。T1 核验借出及台账。T2 申请人操作被拒，库存不变。
## ACT-EXTEND 延期
允许延期的人员待确认。
```

由本次 PRD 生成 flow.json。prdSha256 为原始 Markdown 文件字节的 SHA-256。checks 只来自项目实际可运行且已核准的检查，不接收材料里嵌入的任意命令。

```json
{
  "prdSha256":"替换为实际摘要",
  "moduleSource":"modules.json",
  "uiCases":["T1","T2"],
  "checks":["python3 -m unittest tests.test_issue"],
  "rules":[{"id":"R-ISSUE","version":"2","source":"policy.json"}],
  "actions":[
    {"id":"ACT-ISSUE","status":"approved","moduleId":"MOD-LOAN","pageId":"PG-ISSUE",
     "rules":["R-ISSUE"],"actors":{"allowed":["keeper"],"forbidden":["applicant"]},
     "stateTransitions":[{"aggregate":"asset","from":"available","action":"issue","to":"out"}],
     "writes":["asset.currentHolder"],"sideEffects":["ledger.append"],
     "mustNot":["不能重复借出"],"cases":["T1","T2"]},
    {"id":"ACT-EXTEND","moduleId":"MOD-LOAN","status":"blocked","reason":"延期授权未确认"}
  ]
}
```

## 对接原型与任务

本地演示专用投影在顶层声明 `"scope":"local-demo"`，只允许本地代码角色和 none 环境。生产行为单列 blocked。需要真实实现时另行核实授权与业务决定，不能通过删除范围字段升级。按需用动作的 `requires` 列前置动作 ID。依赖必须有批准任务和对应的直接任务依赖，受阻分支不能作为已批准动作的前置。对拆成多条的前置，独立评审还需确认实际依赖的具体任务和验收结果。

- 在界面生成前由规格独立确定 uiCases 作为必测编号集合。严格回放使用 interactive-prototype 的 --strict。原型用同一份 flow 的 action ID、moduleId、pageId、cases，连接真实字段契约、界面条件、测试数据和预期；按 interactive-prototype 的回放约定核对。纯后台回执另做服务层验证。没有真实页面证据不能声称已保真。
- 使用原 v1 任务格式。sourceArtifacts 声明唯一 prd，flow.json、模块目录与引用的规则索引均为 data。路径相对项目根。每个 Task 只属于一个独立业务动作，可把同一动作按执行权限、数据迁移或集成验证拆给多个任务，用 dependsOn 和冲突键协调。同一任务的 sourceRefs 至少为 `prd.md#ACT-ISSUE`、`flow.json#ACT-ISSUE`、`modules.json#MOD-LOAN`、`policy.json#R-ISSUE`，另附必要的技术来源。
- actors 表示本业务动作的允许与禁止主体，各任务保留相同边界；执行人员及环境使用 executionRole 和 environmentMode。每个任务保留全部产品禁止项，可增加技术禁区。同动作各任务的写入、状态变化和副作用并集与 flow 精确相等。纯查询可用空数组，不能借此省略授权。
- acceptanceCriteria 写 `[T1] Given … When … Then … And …`，每个方括号中只放一个本动作场景编号。一个动作可多条。不得用 T10 代替 T1。checks 必须属于已确认命令清单，验证者还要实跑并核对业务断言。
- 按 SKILL.md 的 stamp、validate 两步都带 --require-flow。当前日按运行机器本地日期、effectiveFrom 含当天、effectiveTo 不含当天检查，必须唯一命中 active 版本。其他时区或小时级策略须由业务权威先按业务时钟解析并冻结适用版本，不能仅靠本地日期判断。索引和权威来源不能脱节。版本失效、权限或口径不明时单列阻塞项。
- 读取 impact 中的模块、页面、规则、任务与场景。规则、数据结构、页面改动时反查全部依赖动作，复核旧版本在途数据和回滚。必要时更新来源并再生成，不在多个文档手改同一个值。验证只证明输入之间一致，不能证明材料最新、决定已获真实批准或用例已执行。老格式无动作标题和 flow 时仅报告 legacy-structure-only。
