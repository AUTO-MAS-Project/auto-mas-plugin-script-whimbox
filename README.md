<!-- auto-mas:i18n
{
  "display_name_i18n": {
    "de_DE": "Whimbox-Adapter",
    "sv_SE": "Whimbox-adapter",
    "zh_TW": "奇想盒專項",
    "zh_CN": "奇想盒专项",
    "en": "Whimbox Adapter",
    "ja": "奇想盒（Whimbox）アダプター"
  },
  "description_i18n": {
    "de_DE": "Whimbox-Skriptadapter für Infinity Nikki.",
    "sv_SE": "Whimbox-skriptadapter för Infinity Nikki.",
    "zh_TW": "無限暖暖奇想盒專項適配外掛",
    "zh_CN": "无限暖暖奇想盒专项适配插件",
    "en": "Whimbox script adapter for Infinity Nikki",
    "ja": "インフィニティニキ向け奇想盒（Whimbox）のスクリプトアダプター"
  },
  "tags_i18n": {
    "de_DE": ["Skriptadapter","Infinity Nikki"],
    "sv_SE": ["Skriptadapter","Infinity Nikki"],
    "zh_TW": ["專項適配","無限暖暖"],
    "zh_CN": ["专项适配", "无限暖暖"],
    "en": ["Script adapter", "Infinity Nikki"],
    "ja": ["スクリプトアダプター", "インフィニティニキ"]
  }
}
-->

<h1 align="center">AUTO-MAS · 奇想盒专项</h1>

<p align="center">使用奇想盒运行《无限暖暖》一条龙任务。</p>

<p align="center">
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/AUTO-MAS-Project/auto-mas-plugin-script-whimbox?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/forks"><img alt="Forks" src="https://img.shields.io/github/forks/AUTO-MAS-Project/auto-mas-plugin-script-whimbox?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/commits/main"><img alt="最近提交" src="https://img.shields.io/github/last-commit/AUTO-MAS-Project/auto-mas-plugin-script-whimbox?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/graphs/contributors"><img alt="贡献人数" src="https://img.shields.io/github/contributors/AUTO-MAS-Project/auto-mas-plugin-script-whimbox?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/ci.yml?style=flat-square"></a>
  <a href="https://pypi.org/project/auto-mas-whimbox-adapter/"><img alt="PyPI" src="https://img.shields.io/pypi/v/auto-mas-whimbox-adapter?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/blob/main/LICENSE"><img alt="许可证" src="https://img.shields.io/github/license/AUTO-MAS-Project/auto-mas-plugin-script-whimbox?style=flat-square"></a>
</p>

<!-- maintainers:start -->
**主要负责人**　[@jinghero](https://github.com/jinghero)
<!-- maintainers:end -->

## 功能介绍

为《无限暖暖》账号选择共享、独立或原生配置，再从任务页安排一条龙流程、体力分配和额外脚本。插件调用奇想盒的 `startOneDragon` 入口，按上游日志展示各步骤的结果，并支持备份和恢复配置。

## 首次使用

在插件中心启用奇想盒专项，创建托管。在托管设置中选择包含 `whimbox_app.exe` 的奇想盒安装目录。首次使用先运行一次奇想盒，完成后端安装。账号页的「设置本账号脚本配置」可打开原生界面，按键、模型和路线等设置由奇想盒维护。

- 共享和独立配置均按账号保存显式修改。原生模式默认直接使用奇想盒配置，开启常规配置覆写后才临时写入账号选项。
- 任务页按本机奇想盒的模板、可选项、当前 `configs/config.json` 和脚本目录展示一条龙流程、体力分配、前后置步骤和高级参数。修改体力清单会覆盖整份清单，恢复继承后再跟随原生设置。
- 奇想盒 3.3.3 的周本和魔物目标来自体力清单。双倍活动和朝夕心愿可能按幻境偏好额外安排挑战。要排除额外挑战，可关闭双倍活动优先，并把不想补做的幻境偏好设为「不做」。清单内已启用的项目仍需单独关闭。
- 托管设置中的「运行前更新脚本仓库」默认关闭。开启后，每批自动托管开始前从 Data 同步路线、宏和乐谱。首次同步只接管内容一致的脚本，后续保留本地修改和同名脚本，不删除上游已移除的文件。检查或下载失败时继续使用本地脚本。
- 账号的额外脚本由 MAS 在任务前后调用。任务页的路线与宏由奇想盒执行。报告保留上游分项结果，整个流程结束仍可能有个别步骤未完成。

MAS 恢复池按账号保存一条龙开关和任务覆盖项，恢复时保留当前配置来源。原生恢复池按安装目录共享，恢复会替换该目录的 `configs/config.json`。临时覆写前先保存原文件，任务结束后还原。若文件被占用，请先关闭奇想盒再重试。

## 问题反馈

遇到问题或有功能建议，请前往 [AUTO-MAS 主仓 Issues](https://github.com/AUTO-MAS-Project/AUTO-MAS/issues) 反馈。

## 参与贡献

先阅读[插件开发与调试](https://doc.auto-mas.top/developer/plugins/fundamentals/develop.html)。插件源码位于 [src](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/tree/main/src)，SDK 和第三方依赖见 [pyproject.toml](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/blob/main/pyproject.toml)。历次更新见[更新日志](https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/blob/main/CHANGELOG.md)。

<details>
<summary>开发、测试与发布说明</summary>

### 本地开发

将本仓库放入宿主的 `plugins/whimbox_adapter`，或将该目录链接到已有源码。避免同时加载两份同名插件。在宿主 `frontend/` 下执行 `yarn dev`，然后在插件中心检查启用状态。

宿主按 [UI 清单](src/whimbox_adapter/ui/manifest.json) 加载插件包中的原生 Vue 面板。翻译由 [插件词表](src/whimbox_adapter/i18n/) 提供。面板跟随当前界面语言，后端生成的标签、备份预览及账号统计使用桌面端保存的语言，未设置时跟随系统。新增的上游字段使用原始名称，游戏目标、脚本名和日志按原文传递。

### 验证与构建

使用与本插件匹配的 AUTO-MAS 源码及开发依赖。设置 `AUTO_MAS_HOST_SOURCE` 为主仓绝对路径，然后执行以下命令。

```powershell
python -m pytest tests -q
python -m ruff check src tests
python -m ruff format --check src tests
uv build
```

测试会检查简中、繁中、英语、日语、德语和瑞典语的键、占位符和 wheel 资源，再用宿主支持的语言验证实际加载。真实游戏、管理员授权和线上更新需在装有奇想盒的 Windows 环境验收。

### 同步脚本仓库

[同步工作流](.github/workflows/sync-scripts.yml)从 [WhimboxScripts](https://github.com/nikkigallery/WhimboxScripts) 的 `main` 读取路线、宏和乐谱，独立于插件发版。手动运行默认只打包。也可在本地用 Python 3.12 执行 `python scripts/sync_scripts.py build <WhimboxScripts 本地仓库路径>`。

确认上游授权后，将本地生成的 `dist/whimbox-scripts.json.gz` 或演练产物内的同名文件首次发布到 Data。解压后得到 UTF-8 JSON。`scripts` 按 `scripts/` 开头的路径保存脚本原文，`manifest.files` 按相同路径记录原文件的 SHA-256，`manifest.version` 为 1。后续同步使用插件仓库的三项 Actions 设置。

| 名称 | 类型 | 值 |
| --- | --- | --- |
| `WHIMBOX_SCRIPTS_PUBLIC_URL` | Variable | Data 固定公开下载地址 `https://data.auto-mas.top/api/v1/files/<项目>/<分类>/<文件键>/download` |
| `WHIMBOX_SCRIPTS_TOKEN` | Secret | 仅允许更新该文件、可直接发布的 Data Access Key |
| `WHIMBOX_SCRIPTS_FILE_ID` | Variable | 对应文件的数字 ID，设置后开启定时同步 |

官方仓库默认分支每 6 小时检查一次，也可手动勾选发布。公开文件的 ETag 与打包摘要相同时跳过上传。校验或查询失败时不上传。上传后核对版本状态及公开摘要，未确认发布时先检查 Data 版本历史。

### 发布

CI、演练和发布按插件声明的 `auto-mas-core` 依赖匹配主仓 SDK 标签。手动运行 `publish.yml` 可在 Windows 和 Linux 上严格验收，不会上传 PyPI。

发行记录见 [CHANGELOG.md](CHANGELOG.md)。日常面向用户的改动在 [changelog.d](changelog.d/README.md) 添加更新日志碎片。准备发版 PR 时，先同步目标分支并手动添加 `release` 标签，提升 `pyproject.toml` 版本号后运行 `python scripts/changelog.py collect`，将生成的版本段及已收录碎片的删除一起提交。插件市场仍按 PyPI 发行版本从 `CHANGELOG.md` 收录更新日志。

AUTO-MAS 5.10.0-beta.1 使用适配器 0.1.2。宿主负责提供 SDK，独立安装时需准备同版本 SDK wheel。

默认分支推送和 PR 会构建并校验 wheel 与源码包。上传通过 PyPI [Trusted Publishing](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/) 完成。

| 字段 | 值 |
| --- | --- |
| PyPI project name | `auto-mas-whimbox-adapter` |
| Owner | `AUTO-MAS-Project` |
| Repository name | `auto-mas-plugin-script-whimbox` |
| Workflow name | `publish.yml` |
| Environment name | `pypi` |

将经验证的发布提交合入 `master` 后，推送与 `pyproject.toml` 版本一致的 `v<版本>` 标签。发布任务将构建校验通过的文件上传到 PyPI。交付宿主前，用包含迁移代码的候选宿主和脱敏的旧托管配置验收。临时环境仅使用 PyPI 安装的 Adapter，验证首次启动自动安装插件，以及重启后托管、账号 UID、顺序和设置仍然保留。

</details>

## 关于

### 特别鸣谢

- 感谢 奇想盒开发者提供一条龙执行入口和任务报告。

### 贡献者

感谢以下贡献者对本项目做出的贡献

<a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-script-whimbox/graphs/contributors">

  <img src="https://contrib.rocks/image?repo=AUTO-MAS-Project/auto-mas-plugin-script-whimbox" />

</a>

### Star History

[![仓库 Star 趋势](https://api.star-history.com/chart?repos=AUTO-MAS-Project/auto-mas-plugin-script-whimbox&type=date)](https://www.star-history.com/?repos=AUTO-MAS-Project/auto-mas-plugin-script-whimbox&type=date)

### 官方社区

欢迎加入 AUTO-MAS 项目组官方社群！

- QQ 交流群：[957750551](https://qm.qq.com/q/bd9fISNoME)
- QQ 开发者交流群：[1094208135](https://qm.qq.com/q/MJYbfjwScM)
- Telegram：[@AUTO_MAS_top](https://t.me/AUTO_MAS_top)
