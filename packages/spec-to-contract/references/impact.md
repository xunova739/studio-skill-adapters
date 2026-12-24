# 从实际变更追到其他入口

先独立盘点变更范围，再对照本次动作交接。复用项目已维护的模块目录，已有其他格式就生成只读映射。在现有模块登记项上增加三类项目相对路径。示例仅示范两个模块共同消费一项能力时怎样登记。

```json
{
  "modules": [
    {"id":"MOD-LOAN","name":"设备借还","aliases":[],"owner":"资产组","responsibility":"办理借还","status":"active",
     "files":["src/issue.ts","src/stock.ts"],"docs":["docs/loan.md"],"tests":["tests/loan.ts"]},
    {"id":"MOD-STOCK","name":"库存管理","aliases":[],"owner":"库管","responsibility":"盘点库存","status":"active",
     "files":["src/stock.ts","ui/summary.html"],"docs":["docs/count.md"],"tests":["tests/count.ts"]}
  ]
}
```

- `files` 列出源码、页面、公共类型、配置或文案资源，`docs` 列出权威规则、操作说明或评审依据，`tests` 列出真实回归测试。一个模块至少要有一个独立的测试文件。无对应文档可写空数组并说明依据。不要把同一个文件同时当作该模块的产品源和验收测试。
- 同一共享文件可以登记到多个模块。避免用覆盖整个仓库的通配符消除未映射提示。匹配采用 fnmatchcase，星号可跨目录；目录本身不代表文件清单。
- 使用动作协议中的 `flow.json`。在本轮涉及的已批准动作上附加 `impact`。一个受影响模块至少一项断言，写明操作、结果和不得改变的事实。每项必须列出该模块已登记的实际测试和文档路径，按文件逐一列出，不能用模式代替。例中为动作的一部分。

```json
{
  "id":"ACT-ISSUE",
  "moduleId":"MOD-LOAN",
  "status":"approved",
  "impact":[
    {"moduleId":"MOD-LOAN","assertion":"交付同一件设备两次，仅产生一条借出记录","tests":["tests/loan.ts"],"docs":["docs/loan.md"]},
    {"moduleId":"MOD-STOCK","assertion":"盘点页刷新后在库数只减一，其他库位数量不变","tests":["tests/count.ts"],"docs":["docs/count.md"]}
  ]
}
```

## 调用与验收

从 Skill 目录运行。项目目录、变更基线和输出目录由本轮环境提供。使用本轮起点的提交，不要用改动后的 HEAD 当起点。报告放在未纳入 Git 的独立证据目录，避免报告本身变成变更输入。除 `--root` 和 `--output` 外，所有文件参数相对项目根。

```sh
python3 -B scripts/check_impact.py --root "$PROJECT" --modules modules.json --changed src/stock.ts
python3 -B scripts/check_impact.py --root "$PROJECT" --flow flow.json --base "$START_COMMIT" --output "$PROJECT/.audit/impact.json"
python3 -B scripts/check_impact.py --root "$PROJECT" --flow flow.json --base "$START_COMMIT" --verify .audit/impact.json
```

1. 立项时用 `--modules` 发现消费者和回归入口。已有项目 Hook 可提示有变化的文件，用 `--changed` 传入指定文件预查。显式输入只能证明已列文件的影响。文件尚未创建或已不存在时标为待核。对静态关联以外的共享表、事件、运行时映射及跨仓调用，人工追到权威来源并补登记。
2. 交接前用 `--flow` 对照已批准动作。多动作时整批默认汇总检查，另对各动作的独立文件范围运行 `--action ACT-ISSUE --changed src/stock.ts`，防止相邻动作的断言被误当成本动作的覆盖。变更后用 `--base` 读取基线与工作区间的新增、修改、删除、未跟踪且未被忽略的文件，包括改名两端。未映射路径、停用模块、缺失测试或文档、缺少相应断言都应先解决。不能跳过未决项宣称通过。
3. 独立验证使用相同的变更来源和动作参数，加 `--verify` 比对范围及摘要。报告中 `via` 给出一条反向路径，`sourceHashes` 绑定变更、消费者、权威目录、交接和所列测试文档。构建物及界面实点另按 interactive-prototype 的严格回放协议核对。脚本不运行任何检查命令。输出 0 表示当前模式下未发现缺口，1 表示待复核，2 表示配置或读取错误。报告无法证明测试质量、运行结果或业务签发。

## 证据边界

脚本查找 JS/TS 字面量导入、常见加载路径、Python 静态导入、HTML 与样式资源、Markdown 链接，支持相对路径及常用 `@/` → `src/`。从当前文件反向追踪到引用者，遇到循环停止。字符串解析可能误报，别名、条件导入、跨仓消费者、内嵌事件、删除前的旧依赖和未映射资产都需核实。默认不跟随符号链接，排除版本库、依赖、环境及常见产物目录。对动态行为需用项目真实调用链和浏览器证据补足。文案涉及数量、权限、失败恢复或状态承诺时，核对 pm-spec 的 `references/ui-copy.md`，由可观测回执决定能否显示具体结论。
