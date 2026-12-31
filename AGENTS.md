# Whimbox Adapter

本仓库维护 AUTO-MAS 的奇想盒专项后端插件。宿主源码通过 `AUTO_MAS_HOST_SOURCE` 指定。
接口、配置和执行器只通过 `auto_mas_core` 复用宿主能力，不直接导入 `app`。

执行仍走上游 `startOneDragon`，成败消费上游结果；私有配置只做透传，不增加游戏内执行逻辑。
保留旧托管、账号 UID 和字段，清理进程与恢复配置必须在标准 L3/L4 的配置锁归还前结束。

前端由宿主按 `src/whimbox_adapter/ui/manifest.json` 加载，面板和六种语言资源随插件 wheel 一起交付。
宿主负责普通字段和通知的保存，专项任务页通过面板提交账号覆盖项。

改动 `src/whimbox_adapter/` 的普通 PR 必须新增一个 [changelog.d](changelog.d/README.md) 碎片，没有用户可见变化时打 `skip-changelog` 标签；日常 PR 不改版本号、根更新日志或已有碎片；发版 PR 手动打 `release` 标签并收录目标分支已有碎片。

测试使用匹配宿主的锁定开发环境，见 README。不要创建提交、推送或发布，除非用户明确要求。
