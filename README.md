# Studio Skill Adapters

## 从产品规格到交互和开发验收

| Skill | 什么时候用 | 交付什么 |
| --- | --- | --- |
| [pm-spec](packages/pm-spec/SKILL.md) | 定义需求、评审改版或核对现行口径 | 产品架构、业务动作、状态、界面文案和可验证场景 |
| [interactive-prototype](https://github.com/xunova739/studio-skill-adapters/tree/d9ca15cd6c88dab63b1afd13e832b32a75d5cf0c/interactive-prototype) | 在原页面验证操作与反馈 | 可操作原型、控件清单与绑定构建版本的回放证据 |
| [spec-to-contract](packages/spec-to-contract/SKILL.md) | 已确认需求进入开发 | 任务边界、跨模块影响、测试和不可改变的行为 |

Studio 主线保持原有六个安装包。交互原型是独立配套包，维护在同仓库的 [skills/interactive-prototype 分支](https://github.com/xunova739/studio-skill-adapters/tree/skills/interactive-prototype)。下载时保留各自完整目录。使用 Studio 安装器时，原型目录放在 Studio 源码目录之外。

- [界面文案与业务事实](packages/pm-spec/references/ui-copy.md) 先判断是否需要提示，再核对展示时机、操作后果和可见文字。
- [项目变更提醒](packages/pm-spec/references/project-watch.md) 说明项目级登记、事件、复核与停用方式。只在获授权的项目启用。
- [业务动作交接](packages/spec-to-contract/references/flow.md) 和 [跨模块检查](packages/spec-to-contract/references/impact.md) 说明如何从批准动作和实际变更核对验收范围。

其他 Studio 组件见 [架构说明](docs/ARCHITECTURE.md) 和 [测试说明](docs/TESTING.md)。
