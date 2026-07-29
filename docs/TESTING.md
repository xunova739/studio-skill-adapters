# 验证与测试

## 本地确定性检查

    python3 -m unittest discover -s tests -v
    python3 evals/run_evals.py
    python3 tools/check_distribution.py .
    python3 -m py_compile <all Python files>
    git diff --check

数据库迁移合同可单独验证：

    python3 -m unittest discover -s tests -p test_database_migration_contract.py -v

自动模式控制面可单独验证：

    python3 -m unittest discover -s tests -p test_main_seat_contract.py -v
    python3 -m unittest discover -s tests -p test_provider_runtime.py -v
    python3 -m unittest discover -s tests -p test_provider_process.py -v

真实 Ralph full fixture 需要只读 Provider 路径：

    RALPH_PROVIDER_ROOT=<provider-path> python3 -m unittest discover -s tests -p test_provider_real_fixture.py -v

## Skill 规范

`test_official_skill_validation.py` 会把系统 skill-creator 的 `quick_validate.py` 作为机器门禁，分别校验六个 packages 子目录。脚本按 `OFFICIAL_SKILL_VALIDATOR`、`CODEX_HOME/skills/.system/skill-creator/scripts/quick_validate.py`、用户级 Codex 默认目录的顺序定位；找不到或任一包返回非零都直接失败，不允许 skip。六个包还必须通过 check_distribution，验证 name 唯一、目录名一致、入口不超过 200 行、相对引用闭合、无运行态或个人绝对路径。

## Eval

evals/evals.json 不是静态说明。run_evals.py 执行当前清单中的 trigger/command case，并只记录 route、exit code 与输出 SHA-256，不把测试输出或潜在敏感上下文写入证据；依赖真实只读 fixture 的 case 缺少所需环境变量时直接失败，不能用 skip 冒充通过。

PRD Review Provider 的聚焦测试覆盖：版本单调且不可覆盖、上一版精确归档、批注 revision 冲突、document hash 绑定、历史/diff API、完成事件、非 loopback token 门、以及浏览器三栏布局。还必须做一次真实浏览器验收：选中正文、保存批注、刷新不丢、更新状态、查看历史/差异、完成评审后禁止继续写入。HTML 只是只读投影，任何浏览器验收都不得以直接改 Markdown 作为成功标准。

变更分流必须有正反例：同一业务模块、无边界变化的 1-3 文件 Bug 选 Lite；即使只改一个文件，只要改权限、状态、数据语义或上下游也必须选 Standard/Mini Spec。测试还要证明缺少 `businessBoundaryChange` 或 `singleBusinessModule` 时不能猜测为 Lite。

覆盖：

- Router/Runner 正负触发与冲突边界。
- inspect 零副作用、显式 action 和双 Task 源拒绝。
- 官方 Hook stdin、环境变量冲突、malformed fail-closed。
- Context preview/apply/idempotence/TOCTOU。
- 根 artifact map 可自检，并把 `contracts/tasks.json` 识别为唯一 editable
  Task 源、`docs/TASKS.md` 识别为生成投影。
- `StudioActionResult` 八种状态、精确 `continue`/`submit`、字段读取送达、
  pre-response gate、写目标与 repair envelope 的正负校验；`blocked` 缺少可执行
  blocker 必须失败，临时约束走 `deferred`。
- Mission、单 Task、check/verdict/hash/recovery、合法 action 边与两提交 message/receipt 绑定。
- Full Planner/Researcher/Executor/fresh Validator/Coordinator 权限矩阵；Lite/Standard 无角色事件账本。
- Code Executor / Database Schema Executor 角色互斥、Task/Mission 数据库字段、能力矩阵与 scope 约束。
- Database Migration manifest/approval/apply/verification 的 hash 绑定、状态链、逐 operation 与九类 capability 证据。
- control/full/agent-center 权限拆分与 Provider run 阻断。
- 手动/自动 Mission 分流、有限 authorization、Main Seat prompt/decision/state/budget hash 绑定与权限不可升级。
- Provider create/heartbeat/lease/pause/stop/recover/retry/budget/complete 状态机、CAS、幂等事件、事件链和 idle 零模型调用。
- 授权/lease 过期拒绝、同 event ID 不同请求拒绝、journal 在 snapshot 写失败后的重放、required Task 与结构化 Phase Gate receipt 完成门。
- Provider approval 绑定的 shell-free/hash-bound/contained/empty-environment process receipt，任意 shell/未批准入口、真实非零退出、timeout 和高权限参数拒绝。
- 任务与 Project Control 的生成投影。
- 脱敏扫描与四源基线工具。
- Release gate 会重新解析 review package、完整 Validator verdict，以及
  checks/eval/forward/source-baseline 的内层 closed machine evidence；只改
  外层 `result=PASS` 或文件 hash 不能掩盖缺项、非零结果或旧上下文。

## Fresh Validator

forward-test 必须使用新子代理，只给 Skill 路径和真实用户任务，不给预期答案或修复结论。实现完成后再启动独立只读 Validator，审查 diff、命令证据与完成主张；RETRY 必须先修复再复验。

本地 Full fixture 还会在临时 Git 仓库中把产品文件和目录切为只读，由独立 `python -I` 子进程读取 immutable review package、内存重跑聚焦检查，并证明写入被操作系统拒绝、tracked diff 与 commit 数未变化；A/B commit fixture 真实创建 product-only Commit A 与 metadata-only Commit B，读取真实 Git message 和 receipt，校验 Task/Change/Receipt/verdict/Commit-A/parent/path/product/diff 绑定。它们验证协议与进程分离；未来 Provider 仍需提供跨平台只读 mount/沙箱。

### 模型前向与 Full 角色 E2E

- fresh Router 只收到 Skill 路径和“已有合同但无 runtime 状态”的真实任务；它选择唯一 `inspect`，不猜 `execute/run`。原始答复 hash：`0182d757e0f1aa31a400296ff4559e41de6e550406abfb3a4c54bf03b6dd81b1`。
- fresh Runner 只收到 Skill 路径和 RUN-208 场景；它把共享 DB object key 的两个 Task 串行，只 defer 缺 disposable DB 的 Task，并因缺冻结 Mission/Provider 状态拒绝伪 resume。原始答复 hash：`6d0efb5d8a8cedd45a12cdd9e7683eab50024857256c39f7ce3f20f61c0d69f0`。
- 同一模型 Full fixture 实际依次担任 Planner、Researcher、Planner freeze、Executor；第一次 Planner 因跳过已批准 Researcher 被协议退回。Executor 最终只输出 `candidate_ready`，未自评 PASS。
- 与 Executor 对话隔离的 Validator 对产品文件执行聚焦检查和逐 AC 复核。前两次分别发现“父目录可替换文件”和“ACL 未禁止子目录”并返回 RETRY；隔离边界补齐文件 `uchg` 与目录 add-file/add-subdirectory/delete-child deny ACL 后，新 Validator 证明写/touch/mkdir/unlink/replace 全部被 OS 拒绝、4 项检查通过且 before/after product hash 相同，才返回 PASS。

上述模型结果不替代确定性 `test_role_permission_matrix.py`；它们共同证明“模型答对”与“越权路径被机器拒绝”两条证据链。

## Wave 与集成负向门

- 依赖未 passed/schema_verified、scope 重叠、semantic key 相同或资源锁冲突的 Task 不能进入同一 Wave。
- 实现 lane 默认 2；只有 stable Wave 可到 3，永不为凑三条放松冲突。每条 lane 只含一个 Task、Builder、聚焦检查和 fresh Validator。
- 实现 lane 必须交付真实 scope 内代码、完整 acceptance matrix 和检查证据；只读审计不得被标记为 prepared candidate。candidate 入队或 retry handoff 后允许从最新 readiness projection 滚动补位，不等待整批 Wave。
- Schema Executor 产品代码路径或 SQL migration artifact 被拒绝，只接受批准目录中的结构化 manifest JSON；数据库 apply concurrency 只能是 1。
- candidate PASS 没有 merge 权限；Merge Queue 只接受 branch/head/product/diff/semantic/check hash 全绑定的 PASS。
- candidate PASS 前禁止提交；PASS 后 transport commit 必须由独立 Git 授权创建并精确匹配 reviewed tree，集成时不直接成为正式产品 commit，且必须 fresh integration Validator。
- 第一次 retry 必须修全部 review items 并横扫同类问题；连续第二次 retry 必须先完成根因审计和重建 acceptance matrix。Validator 每轮检查全部 AC，禁止首错早退。
- Validator 使用 evidence-led adversarial review：主动尝试推翻逻辑、状态和架构假设，但每条 finding 必须包含代码事实、触发/因果路径和证据引用；“代码是屎山”等标签不能成为结论或证据。
- 本地 worktree 不要求 GitHub remote；push/draft PR 必须保持独立显式授权，旧 worktree 漂移时保留并报告而不是自动清理。
- 两分支各自 PASS 后，任一 merge 的 integration check 非零都会 retry/stop；每次 merge 后其他陈旧 verdict invalidated，不能沿用旧 PASS。
- 正式 finalize 前不能伪造 `integration_head_advanced`；Git hook 只能唤醒 Provider，不能改 runtime/queue。HEAD 前进后必须保留候选代码、废止旧 PASS，按文件/语义直接冲突为红、声明下游影响为黄、无声明影响为绿生成刷新计划，三类均需 fresh candidate Validator 才能重新入队。
- 当前 Wave 合同必须保持 planning-only、`runnable=false` 与 Ralph run/resume blocked；测试不创建真实 worktree 或合并母版。

## 安全检查

- safe_secret_scan 对最终仓库运行并生成临时报告。
- 发行门拒绝 credential、private key、环境值 URL、个人路径、运行历史、高权限默认、auto push 和无界 loop。
- 供体结束基线必须与 source-baseline.json 全部匹配。

## 数据库负向测试门

数据库合同必须覆盖且保持 fail-closed：

- manifest 漂移：operation、definition、scope、Task definition、capability 或 connection reference 变化后，旧批准/回执失效。
- 范围外输入：raw/arbitrary SQL、未声明或超出 `databaseScopes` 的 DDL 被拒绝。
- 禁止操作：DML 与 Drop 被拒绝，不能用 operation 名称或 definition 字段绕过。
- 部分应用：任一 operation failed/missing 或证据 hash 缺失时不得进入 `schema_applied`；部分 capability 成功也不能汇总成数据库完成。
- 幂等：相同 manifest 的 `unchanged` 只有在 idempotency key、逐 operation evidence 与完整 receipt 均有效时可计为已应用。
- 回滚：缺 rollback strategy 的 manifest 无效；`rolledBack=true` 或回滚不完整的 receipt 不得完成。
- 无授权连接：Provider 未配置、connection reference 不在授权列表、批准不匹配、credential access 非 `provider-only` 或 arbitrary SQL 开启时全部拒绝。
- 独立验证：缺 apply receipt 绑定、缺任一 operation verification 或九类 capability report 不完整时不得进入 `schema_verified`。

这些是本地纯合同/fixture 测试：测试不得读取环境中的数据库凭证，不得解析真实 connection secret，也不得连接真实外部数据库。实际环境还需由所有者对 Provider 的凭证隔离、网络边界、审批系统与真实 rollback 演练另行验收。

## 数据库分层检查

- Story：每个 manifest operation 必须有聚焦测试配对，并运行 manifest 结构、危险操作和 scope/capability 合同检查；不做整库重放。
- Batch：稳定小批次边界运行 manifest 顺序、对象依赖和函数签名检查。
- Phase：仅在显式可丢弃数据库可用时运行空库完整重放、RLS runtime、并发与回滚演练；环境缺失时把这些证据义务标为 deferred，不把静态检查或无关 Task 一并阻塞。

本地 `build_database_check_plan` 只生成和验证上述计划，不执行 SQL。真实 Phase 动态门仍属于外部 Database Migration Provider 的未测项。

## 当前明确未测

- macOS 以外平台的真实 Hook/installer 行为。
- Local Workspace Provider 之外的第三方平台 Adapter；旧 OneDay/内部云平台能力已删除，不提供改名兼容。
- Ralph run/resume；因上游权限和 Git 副作用主动阻断。
- 真实生产 Builder/Validator Agent Adapter、真实 worktree/Integration Queue 执行；当前仅验证 Studio safe control plane 与 fixture process boundary。
- 外部 Database Migration Provider 的真实审批、授权连接、apply、verify、并发/故障恢复和凭证隔离；本地只验证合同与脱敏回执。

## 个人本地安装与 Provider 测试

- 安装 fixture 必须证明完整 bundle 被复制，`.git`、`dist`、运行态和 `.DS_Store` 被排除，旧公司目录仅被移动到非发现 archive。
- 安装后 `global`、Codex 与 Claude 各自只暴露 `1d-platform-dev`、`autonomous-studio`、`pm-spec`、`spec-to-contract` 和 `studio-runner`，两端解析到同一个内容 hash bundle，且没有 `studio` 兼容别名。
- Local Workspace Provider 分开验证 user 资源会话和 bot 消息能力：user 未认证只阻断文档/Base/表格/云盘，bot 消息未验证只阻断消息；任一侧都不能覆盖或误报另一侧。
- 当前 CLI 的消息发送 dry-run 必须证明 bot 路径可解析且 user 路径被拒绝；既往成功或新鲜回执可证明 bot 能力存在，但不得替代每次发送所需的收件人、内容和身份授权。
- GitHub profile 必须精确绑定 `xunova739/studio-skill-adapters`、显式 demand branch/draft PR、`autoPush=false` 与 `forcePush=false`。
- 本机切换后还要用 `readlink`/`realpath`、Skill validator、完整测试、eval 和秘密扫描做一次真实安装验收；不调用飞书写操作、不 push。
- 上游大文件、二进制和 Git 历史的独立安全工具全量扫描。
- 凭证轮换、吊销与外部生产系统状态。
