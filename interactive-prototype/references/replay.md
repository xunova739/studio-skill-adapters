# 原页面盘点、增量变更和实际回放

每次保真改版在同一目录保留四份输入或从现有材料生成等价文件。原始页面盘点和预期先于执行冻结，保留来源、版本和截图。单独存放每次回放的证据，切勿将这次实际输出回填成预期。不同项目的角色、字段和动作以本次产品规格为准。

## 虚构示例

下面演示列表原有的打开按钮与本次新增的提交按钮。图和追踪文件必须来自实际操作，示例不附带通过回执。

`flow.json` 使用上游文件，下面仅列原型读取的字段。`moduleSource` 相对项目根目录解析。按动作的 `moduleId` 查有效模块，确认 `pageId` 指向的页面仍属于当前模块。页面显示名和路由从项目目录或已有页面注册信息取值，改名后重生成，不能在原型中单独手改。标识、版本或归属无法核实时，列出受影响页面交回产品确认。只有原样复现且无业务动作时可使用 `{"actions":[],"uiCases":[]}`，不能据此放行增改。

```json
{"moduleSource":"modules.json","uiCases":["T01","T02"],"actions":[{"id":"ACT-SUBMIT","moduleId":"MOD-CATALOG","pageId":"PG-DETAIL","status":"approved","cases":["T01","T02"]}]}
```

`baseline.json` 是改动前独立记录的旧页集合。每个标识固定一条「页面、角色、状态、控件、触发、结果」组合。筛选、翻页、弹层、快捷键、错误恢复、禁用或隐藏均应按适用条件进入集合。

```json
{
  "regions":["header","detail"],
  "controls":[
    {"id":"list.open","selector":"#open","role":"editor","state":"draft","event":"click","expect":"drawer"}
  ]
}
```

`changes.json` 中的 add 使用新 ID，modify 按旧 ID 给出完整替代行，remove 列出须核验消失的旧 ID。保留项沿用原预期。增改项引用已批准动作与用例。只读、隐藏及禁用也要有独立用例，可以把 expect 设为包含可见性、业务写入次数等字段的对象。

```json
{
  "uiCases":["T01","T02"],
  "unchangedRegions":["header"],
  "changedRegions":{"detail":"ACT-SUBMIT 新增提交入口"},
  "add":[
    {"id":"detail.submit","selector":"#submit","role":"editor","state":"draft","event":"click","action":"ACT-SUBMIT","case":"T01","expect":{"after":"pending","newTasks":1,"afterRefresh":"pending"}},
    {"id":"detail.viewer","selector":"#submit","role":"viewer","state":"draft","event":"assert-hidden","action":"ACT-SUBMIT","case":"T02","expect":{"visible":false,"writes":0}}
  ],
  "modify":[],
  "remove":[]
}
```

预先从已确认的业务用例中确定 uiCases，覆盖所有适用的 UI 用例。系统回执、定时任务等纯后台用例在服务测试中单独验证，不能随意排除难测交互。保留原页面未提及的相邻行为。原图区域必须被保留或明确说明为什么改动。对改变区域也要对照批准的目标设计，不能把整个页面蒙掉。

`replay.json` 由回放过程采集。evidence 采用该目录之内的相对路径。每一行绑定控件 ID，关联产品动作时还要绑定 action 与 case。实际追踪记录包含定位、触发、请求和回执、数据前后值、禁写结果与读回证据。删除项实际核实不存在后记录 actual 为 `removed`。

```json
{
  "inputs":{"flow":"替换为本轮 flow 摘要","baseline":"替换为本轮基线摘要","changes":"替换为本轮变更摘要"},
  "results":[
    {"id":"list.open","selector":"#open","role":"editor","state":"draft","event":"click","actual":"drawer","evidence":"traces/open.json"},
    {"id":"detail.submit","selector":"#submit","role":"editor","state":"draft","event":"click","action":"ACT-SUBMIT","case":"T01","actual":{"after":"pending","newTasks":1,"afterRefresh":"pending"},"evidence":"traces/T01.json"},
    {"id":"detail.viewer","selector":"#submit","role":"viewer","state":"draft","event":"assert-hidden","action":"ACT-SUBMIT","case":"T02","actual":{"visible":false,"writes":0},"evidence":"traces/T02.json"}
  ],
  "regions":[{"id":"header","before":"old/header.png","after":"new/header.png"}]
}
```

## 核验与报告

正式交接用严格模式，以下三项缺一不可。

1. 回放启动时将三份冻结输入的**原文件字节**摘要记录到 `replay.inputs`。例如 Python 的 `hashlib.sha256(Path("flow.json").read_bytes()).hexdigest()`。不去空格、不重排 JSON。任一输入变化时重跑对应流程，禁止只替换旧结果摘要。
2. `flow.uiCases` 和 `changes.uiCases` 为相同的唯一用例 ID 集合。按角色和状态记录实际触发位置。结果行 `selector/role/state/event` 分别与保留或删除项的原行、增改项的新行一致。
3. 每项操作单独保存一份 JSON 证据，最少包含与结果行一致的 `id`、`actual`，保留原始观察而非复写预期。例子为 `{"id":"list.open","actual":"drawer"}`。证据含动作、场景或操作上下文字段时，字段也必须与结果行一致。不要复用路径或硬链接。

从技能目录运行，四个参数均可传绝对路径。

```sh
python3 -B scripts/check_replay.py --strict flow.json baseline.json changes.json replay.json
```

省略 `--strict` 仅做旧版清单兼容检查，不能作为新交接的证据。模块和规则来源由产品审查及实施合同校验，回放工具只校验输入绑定与观测记录。非零退出表示清单或结果存在不一致，逐项处理后重跑。零退出只证明所交记录满足结构和结果比较。工具检查动作批准状态、引用、旧控件覆盖、删除项、新增项、声明的区域分区与本地证据文件。它不操作浏览器，无法判断文件是否伪造，也无法替代独立盘点或视觉比较。PNG 字节不同用来定位需要查看的图，最终判断由视觉复核给出。

交互通过率按「通过的唯一场景数 ÷ 原有场景与批准新增场景总数」计算，修改沿用原编号，删除仍验一次。重跑不增加分子。未测、受阻、失败、已批准移除、模拟与真实联调分别列出。缺少独立基线、适用用例或任何预期证据时，禁止宣称全部通过。只报告有证据支持的视口、角色、状态与分支。

数值和布尔值按 JSON 类型验证。例如数量 0、布尔值 false 与字符串 “0” 不可互换。测试空值时使用非空对象如 `{"selected":null}`。
