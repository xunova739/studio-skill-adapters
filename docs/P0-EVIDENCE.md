# P0 决策证据复核

本页只记录会影响重构决策的文件级证据。新版供体简称 new-snapshot，当前安装版简称 installed-version，Ralph 母版简称 ralph-provider，招聘助手案例简称 recruiting-case。未复制任何命中值、运行历史或业务数据。

## Hook stdin 契约失配

- new-snapshot/hooks/install-studio-hooks.sh:126-186 只注册裸命令。
- new-snapshot/.claude/hooks/decision-observer.py:781-796 仍以 CLAUDE_HOOK_EVENT 环境变量判断事件。
- discovery-gate.py:351-396 与 pipeline-gate.py:218-228 同样依赖旧环境变量。
- studio-prd-validate.sh:6-16、studio-progress-check.sh:6-18、studio-auto-commit-remind.sh:6-13 读取未注入的 CLAUDE_TOOL_INPUT。

官方当前契约是 command Hook 从 stdin 接收 hook_event_name、tool_name、tool_input；PreToolUse 的结构化阻断使用 hookSpecificOutput.permissionDecision=deny，退出码 2 也可阻断并把 stderr 反馈给模型。

重构断言：Claude Adapter 只读取 stdin，旧环境变量不能覆盖；已激活项目的 malformed input fail-closed；真实项目级注册后必须通过集成测试。

## 四套状态源与多写入者

| 状态簇 | 证据 | 问题 |
|---|---|---|
| planning/status.json | 根 SKILL:44-63、studio-inject:4-8 | stage-gate、progress Hook、observer、action-dispatch 均可写 |
| .planning/status.json | skills/studio/SKILL:208-268 | 第二套旧阶段链，仍含 tech-plan |
| .pipeline/current.json | scripts/triage.py:25-135 | 自有五状态与 verify 布尔 |
| .claude audit/autonomous | autonomous-loop.sh:77-88 | 审计循环状态、event、研究和修复混合 |

studio-status-guard.sh 声称禁止直写，但不在 install-studio-hooks.sh 的任何实际注册集合。progress 与 observer 仍可 development 直进 verification。

重构断言：不把不同事实机械合并成一个 JSON；项目工件、Project Control、Provider run 与 Git 各自独立，但 canonical project state 只能由一个 action engine CAS 写入。

## PRD、review 与 evidence fail-open

- studio-stage-gate.sh:169-180 形成 PRD 循环前置，且 development 不验证冻结批准。
- studio-stage-gate.sh:145-165 缺 review-findings 时直接通过，并用宽松文本 grep。
- 同文件 :193-208 用“通过/pass/200”文本判断 E2E 与部署。
- stop-completion-gate.py:78-105 把缺失/损坏 PRD 当 no_prd，通过；:210-220 连续阻断三次后强制放行。
- triage.py:132-135 可直接设置 verifyPassed=true，不绑定回执。
- evals/evals.json 有 16 条静态期望，但没有消费者。

重构断言：检查退出码、时间、输出 hash、Task/definition/base/product/diff hash 和逐 acceptance evidence 全部结构化；任何缺失、异常、漂移或非零退出都不能被模型文本覆盖。

## 旧自动循环不是 PRD Runner

new-snapshot/scripts/autonomous-loop.sh 对 planning/prd.json、planning/status.json、TASKS.md 和 decision-agent-prompt.md 的引用均为零。其主链是 audit-cycle、联网研究、derived fixes、case 和审计状态；同时使用无界循环、高权限参数并吞掉真实错误码。

重构断言：studio-runner 只接受显式、有限、冻结的 Full mission；每条 lane 一次领取一个依赖就绪 Task，安全 Wave 可并行最多三条完整 lane；Provider 独占 run persistence，Runner 不实现第二套 RunStore/EventLog/ReviewQueue。

## 41/47 Skill 校验失败

使用当前 skill-creator quick_validate.py 重跑 47 个入口：6 通过，41 失败。

- 根 SKILL 含 model/repository 等额外字段。
- runner-exec 的 repository 位于 frontmatter 之前。
- skills/studio 含 repository/triggers/sync/version。
- 8 个名称各有三份且每组已有两个内容 hash。
- 两个嵌套 prod-deploy 引用 9 个 phases 文件但资源缺失。

重构断言：正式分发集合只包含 1d-platform-dev、autonomous-studio、demand-discovery、pm-spec、spec-to-contract、studio-runner 与 studio-self-improve；七者 100% 通过官方 validator，并额外通过目录名、唯一 name、相对引用闭合和敏感/运行态排除测试。

## Ralph Provider 边界

- install_harness.py:59-83 会静默覆盖同名 Surface。
- install_full_harness.py 把 overwrite-ralph 下传为通用 overwrite，后者可删除 scripts/ralph 和四个 Surface 根。
- git-sessions 不在上游过滤表，会复制 5 个运行快照文件。
- full 会隐式初始化 Agent Center 并生成绝对路径 pointer，但不创建根 AGENTS/CLAUDE。
- dashboard 与两个 prompt 另有个人路径耦合。
- ralph.py 固定高权限参数、自动 Git 初始化/commit，并在部分配置下 push/建 PR。

重构断言：control/context/full/agent-center 是四个独立 action；full 只在 staging 运行固定版本上游安装器，应用精确 59 文件 manifest，拒绝 overwrite、运行态、冲突和未净化路径；当前 run/resume 继续阻断。

## 招聘助手可复用与不可复制

可复用：

- 薄 AGENTS 与平台差异层。
- 项目阶段、外层 Goal、唯一 run runtime、Git 锚的主从关系。
- runtime 内 state、review queue、append-only event、results 的分工。
- PRD/pack/engine/definition hash、inherit、requeue、reconcile 合同。
- 单 Task、AC evidence、新上下文 Validator 与 expected head。

不可复制：

- 招聘对象、角色、权限、数据库、平台、Story 编号、批次和数量。
- 具体公司 registry、命令、环境变量和领域 commit 文案。
- 将 Router、Runner、Runtime、CLI 再次合并为单体脚本。

## 长链效率定义补充

用户以招聘助手 200+ Story 规模补充了新的 P0：安全的单任务协议如果每个 Story 都重读全部合同、运行全量检查或串行所有只读审查，仍无法形成可用 Harness。这个结论不改变 Router 架构，而是增加 Runner/Provider 完成门：

- Runner 只建立 hash/section 引用 Bundle，不复制合同正文。
- Story/Batch/Phase 检查分层，高风险共享路径只能升级不能降级。
- 1–5 Story 受控 Batch，异常立即停；依赖暂停不扩大为全 run 停止。
- Wave 默认 2、稳定后最多 3 条完整 Builder→Validator lane；只读 lane 默认 3/上限 8，scope/semantic/resource 冲突、Git Integration 与数据库 apply 串行。
- evidence inheritance 需要 definition/acceptance/ancestor/scope/contract refs/replay checks 全部闭合。
- 指标只留 ID/hash/数值/分类，支持定位 Builder、Validator、测试、缓存或环境瓶颈。

这些是确定性策略合同，不声称当前被安全阻断的 Ralph runtime 已能真实调度 200 Story；真实吞吐与跨进程锁仍是未测边界。

## 结论

复核未发现足以推翻目标架构的新证据。最危险的三种误修是：只修 Hook parser 但保留多写入者；只追求 validator 通过而不查引用闭合；把四类不同事实机械塞进一个状态文件。
