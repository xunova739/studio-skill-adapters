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
    {"id":"detail.submit","selector":"#submit","role":"editor","state":"draft","event":"click","action":"ACT-SUBMIT","case":"T01","expect":{"button":"提交审核","message":"已提交，等待审核","newTasks":1,"effective":false,"afterRefresh":"pending"}},
    {"id":"detail.viewer","selector":"#submit","role":"viewer","state":"draft","event":"assert-hidden","action":"ACT-SUBMIT","case":"T02","expect":{"visible":false,"writes":0}}
  ],
  "modify":[],
  "remove":[]
}
```

预先从已确认的业务用例中确定 uiCases，覆盖所有适用的 UI 用例。系统回执、定时任务等纯后台用例在服务测试中单独验证，不能随意排除难测交互。保留原页面未提及的相邻行为。原图区域必须被保留或明确说明为什么改动。对改变区域也要对照批准的目标设计，不能把整个页面蒙掉。

## 文案与业务结果一起核对

先比对原页面和批准的文案变更。原型里的引导、演示步骤与调试标签留在测试界面外。未批准增加说明的位置，用实际可见文本或说明节点数断言没有新增段落，不要仅检查某个必需词出现。不能为减少文字删掉无障碍名称、关键限制或不可逆后果。例：标签与按钮已能说明动作时，预期可以是 `{"button":"选择文件","extraHelpCount":0}`。证据记录从该区域实际读到的按钮名与说明数。

新增和修改的交互，把会影响决定的按钮名称、状态提示和下一步放入 `expect`，动态编号与实际对象关联。回放从用户可见界面取词，从请求、读回和记录数取业务结果。在原型和实装上分别执行同编号的用例。不要只检查代码中存在某个词或只观察成功提示。

- 在空结果、尚在加载、读取失败、条件无匹配和权限已收回时分别核实来源。原接口若把错误转成空值，同时记录两种输入及差异，标出需产品和研发解决的歧义。
- 对受理、结果未知、部分成功和最终生效分别检查状态与可执行动作。查看旧记录时核实时间和对象，避免把缓存写成实时结果。无权限不泄露受限信息，恢复不重复执行已成功的动作。
- 检查同一动作在列表、详情和其他消费者上的称呼、单位及状态是否一致。窄屏、长文和错误焦点也要走一遍。对已有项目的术语和授权范围有疑问时回到 `pm-spec` 的 `references/ui-copy.md`。

`replay.json` 由回放过程采集。evidence 采用该目录之内的相对路径。每一行绑定控件 ID，关联产品动作时还要绑定 action 与 case。实际追踪记录包含定位、触发、请求和回执、数据前后值、禁写结果与读回证据。删除项实际核实不存在后记录 actual 为 `removed`。

```json
{
  "inputs":{"flow":"替换为本轮 flow 摘要","baseline":"替换为本轮基线摘要","changes":"替换为本轮变更摘要","target":"替换为受测文件集合摘要"},
  "runSha256":"替换为本轮输入及构建联合摘要",
  "results":[
    {"id":"list.open","selector":"#open","role":"editor","state":"draft","event":"click","actual":"drawer","evidence":"traces/open.json"},
    {"id":"detail.submit","selector":"#submit","role":"editor","state":"draft","event":"click","action":"ACT-SUBMIT","case":"T01","actual":{"button":"提交审核","message":"已提交，等待审核","newTasks":1,"effective":false,"afterRefresh":"pending"},"evidence":"traces/T01.json"},
    {"id":"detail.viewer","selector":"#submit","role":"viewer","state":"draft","event":"assert-hidden","action":"ACT-SUBMIT","case":"T02","actual":{"visible":false,"writes":0},"evidence":"traces/T02.json"}
  ],
  "regions":[{"id":"header","before":"old/header.png","after":"new/header.png"}]
}
```

## 核验与报告

**回放前冻结，回放后复验。** 在测试环境确认浏览器实际使用的入口与文件版本。原型、开发版各自生成一份快照。两者使用相同的 `flow.uiCases`、`changes.uiCases` 和独立预期，分开保存回放结果，不混用证据。示例命令从技能目录运行，路径可用绝对路径。

```sh
python3 -B scripts/check_replay.py --snapshot --target dist flow.json baseline.json changes.json
```

1. 把输出的 `inputs` 和 `runSha256` 原样并入本次 `replay.json`。三个输入按原字节计入。静态页面传实际发布目录，递归包含 HTML、脚本、样式、数据和资源的相对文件名与内容。单文件页面可传对应文件。源文件与构建分开时再加 `--target src` 等必要目录或文件，两次使用同一组目标且顺序相同。不要传含证据、凭据、依赖缓存或频繁变化日志的整个仓库。目录内符号链接、空目录作为唯一目标、缺文件都会被拒绝。
2. 逐项回放并在采集时记录同一个 `runSha256`。每份独立证据最少包含 `id`、`actual` 和 `runSha256`，例如 `{"id":"list.open","actual":"drawer","runSha256":"本轮联合摘要"}`。保留观察依据。证据不复用路径或硬链接，放在受测目录外。结果行的 `selector/role/state/event` 与保留或删除项的原行、增改项的新行一致。追踪文件含这些字段时也要一致。
3. 校验者从本次目标独立选择受测路径并重算，不能接受回放自报的文件清单。输入或构建变化时重跑受影响的验证，禁止只改摘要。旧版缺少构建证明的记录只能重新采集。若远程运行版本无法对应当地构建，明确记录未验证。

```sh
python3 -B scripts/check_replay.py --strict --target dist flow.json baseline.json changes.json replay.json
```

该摘要绑定的是输入与文件内容。相同字节的重放具有相同摘要，不提供执行时间、服务器状态或访问身份的真实性证明。还应核对脚本加载来源、网络请求、数据版本和浏览器记录。测试期间冻结构建，避免更新后又恢复原文件。

省略 `--strict` 仅做旧版清单兼容检查，不能作为新交接的证据。模块和规则来源由产品审查及实施合同校验，回放工具只校验输入绑定与观测记录。非零退出表示清单或结果存在不一致，逐项处理后重跑。零退出只证明所交记录满足结构和结果比较。工具检查动作批准状态、引用、旧控件覆盖、删除项、新增项、声明的区域分区与本地证据文件。它不操作浏览器，无法判断文件是否伪造，也无法替代独立盘点或视觉比较。PNG 字节不同用来定位需要查看的图，最终判断由视觉复核给出。

交互通过率按「通过的唯一场景数 ÷ 原有场景与批准新增场景总数」计算，修改沿用原编号，删除仍验一次。重跑不增加分子。未测、受阻、失败、已批准移除、模拟与真实联调分别列出。缺少独立基线、适用用例或任何预期证据时，禁止宣称全部通过。只报告有证据支持的视口、角色、状态与分支。

数值和布尔值按 JSON 类型验证。例如数量 0、布尔值 false 与字符串 “0” 不可互换。测试空值时使用非空对象如 `{"selected":null}`。

## 可逆操作的连续输入

涉及移除、撤销、取消、重试、确认或列表行消失时，回放不能停在第一次操作成功。记录操作前、操作后和下一次按键时的真实焦点、作用对象与副作用。鼠标双击、按键长按和两次独立的回车或空格是三类输入，分别验证。不能只检查键盘重复标志。

- 原控件消失时优先让焦点落在可说明结果的非操作元素或安全的原入口。避免让下一次输入触发反向、破坏性或作用于另一对象的动作。
- 用户换过对象后再逆向操作，断言原目标和当前目标的标识、内容、选中与历史。原目标若已有新状态，旧动作不能覆盖它。相同展示名不能代替对象身份。
- 弹窗关闭、列表刷新或焦点迁移后，在可交互层核对结果文本与可访问名称。仅出现 live region 不能证明读屏确已播报。保留异常组合为跨版本回归样例。
