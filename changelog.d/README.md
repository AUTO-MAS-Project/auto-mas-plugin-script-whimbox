# 更新日志碎片

日常 PR 不修改根目录的 `CHANGELOG.md`。每个影响用户的 PR 放一个
`<PR 号或分支名>.<分类>.md` 文件，例如 `42.fix.md`；内容只写一句不超过
50 字的用户可见改动，不加列表符号。纯文档、CI、测试或用户不可见的重构
无需碎片。

| 分类 | 用途 |
| --- | --- |
| `breaking` | 破坏性变更 |
| `feat` | 新增功能 |
| `change` | 调整或优化 |
| `remove` | 移除功能 |
| `fix` | 修复问题 |
| `security` | 安全性改进 |

例如：

```text
修复任务结束后没有恢复原生配置的问题
```

提交 PR 前可运行 `python scripts/changelog.py check`。

准备发版 PR 时，先按现有流程更新 `pyproject.toml` 中的版本号，再运行
`python scripts/changelog.py collect`。脚本把当前碎片按分类收录进
`CHANGELOG.md` 顶部的新版本段，保留历史版本，随后删除已收录的碎片。
将日志和碎片删除一并提交到发版 PR。相同版本已有日志时不会追加或删除
剩余碎片，请维护者先核对；没有碎片时不改文件。

插件市场仍以 `CHANGELOG.md` 中的版本段为准。
