# 安全与只读源基线

## 结论

四个供体已建立内容基线；两个 Autonomous Studio 版本已完成只输出路径、类别和计数的启发式 secret scan。

当前结论仍是：在完成凭证轮换/吊销、上游全量历史人工分级和重新扫描前，不得正式安装、分享或发布任何供体或本重构产物。

## 内容基线

| 标签 | 文件/链接条目 | 内容字节数 | 聚合 SHA-256 | 是否含逐文件清单 |
|---|---:|---:|---|---|
| new-snapshot | 2,670 | 29,779,719 | d79e47eaa4f91b711a6ab25379f0f350291611009f86d68b22ca63504a8afd42 | 是 |
| installed-version | 688 | 20,679,409 | 5447f5fa7e94db0c4f841a25b43b0d8998a4bd7448a98cbab703f0fd88b1da37 | 是 |
| ralph-provider | 112 | 1,036,435 | a4f7233d462eba361298f9b173af0937628bb9f83a1af99bee6237b773d309e7 | 否，聚合 |
| recruiting-case | 30,183 | 178,896,412 | e75e33caf6dc925a3b61641fae1a0e3955037d4c54309d3521e92e3e533d3b2d | 否，聚合 |

聚合算法按相对路径、文件类型、大小和内容 SHA-256 排序计算，并排除各供体的 Git 内部目录。符号链接只记录目标字符串的哈希，不把目标内容写入报告。

完整机器基线见 source-baseline.json；任务结束时先使用同一脚本重算。若聚合不匹配，不得覆盖原基线或笼统声称“未变”，必须把产品源与供体自身的易变 runtime 分开复核。

招聘助手是仍有其他会话活动的 Git 项目，因此结束复验同时要求：HEAD/reflog 的最新时间不晚于本重构中首次提交基线文件的 Git 时间、扫描前后 HEAD/reflog 不动、index 与 tracked worktree 为零差异、HEAD tree 的 SHA-256 产品绑定与当前 tracked tree 一致，而且基线时间之后的文件 mtime 根只能落在 `.omc/`/`.omx/` runtime。该降级证明专门用于原基线没有逐文件 manifest 的招聘助手；删除的未跟踪文件无法由它证明，所以正式发行仍保持阻断。runtime 漂移要单独报告，不能删除或回滚；它不等于 tracked 产品源被本重构修改，也不能被写成“四项聚合完全一致”。

本次候选收口复核中，new-snapshot、installed-version 与 Ralph Provider 的原聚合均精确匹配。招聘助手原聚合因其他活动会话写入 `.omc/.omx` 而不匹配；其 HEAD 仍为基线前已有提交，reflog 在基线后无移动，tracked worktree 与 index 均为零差异，基线后可见更新路径全部属于这两个 runtime 根。最终 source-baseline evidence 会同时保留 `strictAggregateMatch=false` 与 `productSourceIntegrity=PASS`，不隐去该例外。

## 脱敏扫描汇总

| 标签 | 已扫描文本文件 | 跳过二进制 | 超过大小上限 | 有风险路径的文件 | 规则命中总数 |
|---|---:|---:|---:|---:|---:|
| new-snapshot | 2,669 | 0 | 1 | 1,971 | 2,066 |
| installed-version | 687 | 0 | 1 | 46 | 72 |

跨两个供体的类别汇总：

| 类别 | 文件数 | 规则命中数 | 处置 |
|---|---:|---:|---|
| sensitive-history-path | 1,947 | 1,947 | 整类隔离，不进入重构产物 |
| credential-assignment | 30 | 98 | 人工分级；疑似真实值必须轮换/吊销并查历史 |
| environment-value-in-url | 7 | 26 | 不吸收；重写为无值参数传递 |
| intent-source-path | 22 | 22 | 整类隔离 |
| runtime-artifact-path | 21 | 21 | 整类隔离 |
| credential-url | 9 | 13 | 人工分级；疑似真实值必须轮换/吊销 |
| provider-key-prefix | 3 | 6 | 人工分级；疑似真实值必须轮换/吊销 |
| bearer-authorization | 4 | 4 | 人工分级；疑似真实值必须轮换/吊销 |
| environment-snapshot-path | 1 | 1 | 整类隔离 |

这是启发式结果，可能包含文档示例或误报。报告不包含命中值、上下文、行内容或真实 fixture。完整路径级结果见 security-scan.json。

## 发行阻断

以下任一条件未满足时，release gate 必须返回阻断：

- 上游疑似真实凭证已完成轮换或吊销。
- 上游 Git/审计/intent/case 历史已完成全量人工分级。
- 大文件与二进制已由独立安全工具补扫。
- 最终仓库的脱敏扫描没有未处置高风险命中。
- 最终仓库不含供体运行历史、个人环境快照、绝对路径或重复 Skill。

## 复验命令

从仓库根执行：

    python3 tools/source_inventory.py --release-evidence --verify docs/evidence/source-baseline.json --source new-snapshot=<path> --source installed-version=<path> --source ralph-provider=<path> --source recruiting-case=<path>

    python3 tools/safe_secret_scan.py --source refactor=. --output <temporary-report>

命令中的供体路径只在本地执行时传入，不固化进仓库。
