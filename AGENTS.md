# Autonomous Studio Refactor Rules

## 定位

本仓库是 Autonomous Studio 的清洁重构产物。Agent 负责维护薄 Router、显式 Runner、Provider/Runtime Adapter、项目上下文模板和可执行验证，不负责修改或发布任何供体。

## 权威顺序

1. 先读 .studio/artifact-map.json，按其中的 authority 与 precedence 找到当前合同。
2. 产品目标与验收以 PRD 为准，系统边界以架构合同为准。
3. 任务定义只有一个可编辑机器源；人读 TASKS 是生成投影。
4. Project Control 记录跨会话意图、决定与稳定现实。
5. 单次执行状态只属于外部 Provider 的 run-id；Git 锚定实际实现与证据。
6. 文档与代码冲突时，先报告冲突；运行事实以代码、测试和新鲜回执为准。

## 稳定红线

- 只写本仓库；所有供体、案例与母版保持只读。
- 不输出、复制或固化凭证值；安全报告只含路径、类别和计数。
- 默认 inspect 必须零网络、零全局写入、零 Git 副作用、零后台循环。
- 安装、配置、外部写入、部署、merge 与 push 必须由独立显式 action 授权。
- 不透传 overwrite、force、高权限绕过或无界循环参数。
- 不把 Project Control、Provider runtime、Git 或项目工件合并成同一种状态。
- 不复制 bundled Worker、运行历史、个人环境快照或私有绝对路径。
- 保护用户已有文件；冲突、证据缺失和异常一律 fail-closed。

## 路由

- 生命周期识别和单 action 选择由 autonomous-studio 负责。
- 只有显式 run/resume 才进入 studio-runner。
- 自动模式还必须有冻结 Mission/run-id 与有限 authorization；没有这些输入时仍只做 Router inspect，不猜测开启后台自治。
- Runner 消费冻结合同并委托 Provider，不实现第二套 RunStore/EventLog/ReviewQueue。
- Main Seat 只在授权内选择下一动作，不能修改产品、自己验收、merge、批准/apply 数据库、安装 Skill、改全局配置、读凭证或扩张 Mission。
- `studio-safe-runtime` 独占自动 run 状态与 heartbeat；旧 Ralph run/resume 和未配置的真实 Agent Adapter 继续阻断。
- 长链合同 Bundle、三级检查和 evidence inheritance 属于 Runner；只读并行、写锁、Batch stop 与脱敏指标属于 Provider，均不得回填 Router。
- Wave 最多三条完整 Builder→fresh Validator lane；DAG、scope、semantic key 和资源锁任一冲突都不得为凑并发放宽，candidate PASS 只能进入唯一 Integration Queue。
- Claude、Codex 与未来平台差异只进入 adapters；已删除的公司平台 Adapter 不得改名伪装成本地能力。
- 根 AGENTS、可选平台差异和人工交接模板只进入 project-context。
- 长流程、Schema 和迁移细节放 references/docs，不回填到本文件。

## 角色与权限

- Planner 只写合同与任务定义，不写产品代码。
- Researcher 仅在存在 research-question ID 时记录可追溯外部事实。
- Executor 一次只处理一个有 ID、scope、acceptance 与 checks 的 Task。
- Database Schema Executor 不修改产品代码或直接执行 SQL；只把审查、hash 绑定且环境所有者批准的声明式 migration manifest 交给独立 Database Migration Provider。
- Validator 必须使用新任务、子代理或进程；产品源只读，只能在一次性 sandbox 写验证产物。
- Coordinator 校验证据绑定并收口 Project Control、receipt 与精确提交。

## 完成标准

- 所有正式分发 Skill 通过官方 quick validator，入口不超过 200 行，引用闭合。
- 单元、集成、eval、bootstrap fixture、静态、安全与 git diff 检查通过。
- 缺 evidence、非零 checks、定义或产品 hash 漂移均不能完成。
- control/context/full/agent-center 只在 fixture 验证，不触碰真实项目。
- 结束前复验四个只读源基线，并由独立只读 Validator 给出 PASS。
- 旧公司供体、凭证形态历史和 archive 永不安装、分享或发布；重新扫描通过的清洁 bundle 可在显式授权下本地安装，远程发布仍须独立 demand branch/PR 授权。
