"""奇想盒托管与账号配置，保留已有配置身份与字段。"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self, cast

from auto_mas_core import (
    DeclarativeBlock,
    HostBlock,
    Plugin,
    PluginBlock,
    ScriptEntry,
    TagItem,
    UiVisibility,
    UserEntry,
    ui_visibility,
)
from auto_mas_core.host.config import (
    ConfigCollection,
    ConfigGroup,
    FieldChangeEvent,
    Virtual,
    collection,
    legacy,
    tz,
    ui,
    virtual_field,
)
from auto_mas_core.host.config_errors import ConfigAggregateError
from auto_mas_core.host.config_types import (
    FilePath,
    FolderPath,
    JsonDictString,
    WindowsNameString,
)
from auto_mas_core.host.models_config_queue import Webhook
from auto_mas_core.host.models_config_shared import (
    none_as,
)
from auto_mas_core.host.utils import UTC4
from auto_mas_core.host.utils import constants as _utils_constants
from pydantic import Field, model_validator

from .localization import messages


# 专项自行生成账号标签，不依赖宿主私有展示函数。
def _tag_notes(config: Any, labels: dict[str, str]) -> dict:
    """备注标签。"""
    notes = config.info.notes
    if notes == "无":
        notes = labels["preview.none"]
    return {
        "text": labels["tags.notes"].format(
            notes=notes if len(notes) <= 20 else notes[:20] + "..."
        ),
        "color": "default",
    }


def _tag_proxy(config: Any, labels: dict[str, str]) -> dict:
    """按游戏日时区统计今日代理次数。"""
    if (
        config.Data.LastProxyDate.astimezone(UTC4).date()
        == datetime.now(tz=UTC4).date()
        and config.Data.ProxyTimes > 0
    ):
        return {
            "text": labels["tags.runs"].format(count=config.Data.ProxyTimes),
            "color": "green",
        }
    return {"text": labels["tags.pending"], "color": "orange"}


def _tag_remained_days(config: Any, labels: dict[str, str]) -> dict:
    """剩余天数标签。"""
    remained_day = config.info.remained_day
    if remained_day == -1:
        tag_color = "default"
    elif remained_day == 0:
        tag_color = "red"
    elif remained_day <= 3:
        tag_color = "orange"
    elif remained_day <= 7:
        tag_color = "yellow"
    elif remained_day <= 30:
        tag_color = "blue"
    else:
        tag_color = "green"
    return {
        "text": (
            labels["tags.days"].format(days=remained_day)
            if remained_day >= 0
            else labels["tags.unlimited"]
        ),
        "color": tag_color,
    }


class WhimboxUserConfig(UserEntry):
    @ui_visibility("game.game_id")
    def _game_visibility(self) -> UiVisibility:
        return UiVisibility.HIDE

    @ui_visibility("game.device_id")
    def _inherited_device_visibility(self) -> UiVisibility:
        return UiVisibility.HIDE

    """奇想盒账号配置（无限暖暖，一条龙配置档）

    一条龙字段定义与值域完全来自上游安装目录三件套（任务目录，运行时读取），
    本类只存「用户勾了哪些步骤、选了哪些值」的覆盖集（Tasks/Options 两个
    JSON map），不复制上游字段模型；写入时按当前模板键集过滤后物化到上游
    configs/config.json。
    """

    ui_blocks = (
        HostBlock("config_restore"),
        PluginBlock("basic-info", fallback_groups=("info",)),
        PluginBlock("tasks", fallback_groups=("OneDragon", "Task")),
        DeclarativeBlock(("notify",)),
        HostBlock("webhooks"),
    )

    class DataFields(ConfigGroup):
        LastProxyDate: Annotated[
            datetime, tz(_utils_constants.UTC4), ui(format="date")
        ] = Field(
            description="上次代理日期",
            default_factory=lambda: datetime(2000, 1, 1, tzinfo=_utils_constants.UTC4),
        )

        LastProxyStatus: Literal["未知", "成功", "失败"] = Field(
            description="上次代理状态（未知/成功/失败）", default_factory=lambda: "未知"
        )

        ProxyTimes: Annotated[int, Field(ge=0, le=9999)] = Field(
            description="代理次数", default_factory=lambda: 0
        )

    Data: DataFields = Field(default_factory=DataFields)

    @model_validator(mode="before")
    @classmethod
    def _prepare_input(cls, value):
        """旧版同时保存了基类默认值和专项设置，读取专项实际使用的值。"""
        if isinstance(value, dict) and ("Info" in value or "Notify" in value):
            value = dict(value)
            if isinstance(value.get("Info"), dict) and isinstance(
                value.get("info"), dict
            ):
                metadata = dict(value["info"])
                for old, current in (
                    ("Base", "mode"),
                    ("Mode", "mode"),
                    ("IfQuickConfig", "if_quick_config"),
                ):
                    if old in value["Info"]:
                        metadata.pop(current, None)
                value["info"] = metadata
            if "Notify" in value:
                value.pop("notify", None)
        return super()._prepare_input(value)

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        await super()._activate_from_payload(
            type(self)._prepare_input(payload), regenerate_uuids=regenerate_uuids
        )

    class InfoFields(UserEntry.Info):
        mode: Annotated[
            Literal["shared", "independent", "native"],
            legacy(
                group="Info",
                name="Mode",
                convert=_utils_constants.normalize_base_source,
            ),
            legacy(group="Info", name="Base"),
        ] = Field(
            default_factory=lambda: "shared",
            description="base 来源三态（shared=共享/independent=独立/native=原生）：共享/独立= 用 MAS 面板配置（当前运行行为一致，为后续特殊功能预留），原生=直接用奇想盒 自带配置（MAS 零写入）",
        )
        if_quick_config: Annotated[bool, legacy(group="Info", name="IfQuickConfig")] = (
            Field(
                default_factory=lambda: False,
                description="是否启用覆写层（覆写常规配置，与来源独立，按账号保存，默认关）：开启时原生态 也会在任务前把面板覆盖集写入奇想盒（overlay，任务结束还原）；共享/独立态 面板本就是 base 来源，开关暂无额外消费点，为后续特殊功能预留。默认关保证 「原生=零写入」与 _write_config_or_hint 报错里「切原生绕开写入」的出路成立",
            )
        )
        if_script_after_task: Annotated[
            bool, legacy(group="Info", name="IfScriptAfterTask")
        ] = Field(description="是否在任务后执行脚本", default_factory=lambda: False)
        if_script_before_task: Annotated[
            bool, legacy(group="Info", name="IfScriptBeforeTask")
        ] = Field(description="是否在任务前执行脚本", default_factory=lambda: False)
        name: Annotated[WindowsNameString, legacy(group="Info", name="Name")] = Field(
            description="账号名称", default_factory=lambda: "新账号"
        )
        notes: Annotated[
            str, legacy(group="Info", name="Notes"), ui(widget="textarea")
        ] = Field(description="备注", default_factory=lambda: "无")
        remained_day: Annotated[
            int,
            Field(ge=-1, le=9999),
            none_as(-1),
            legacy(group="Info", name="RemainedDay"),
        ] = Field(description="剩余天数", default_factory=lambda: -1)
        script_after_task: Annotated[
            FilePath, legacy(group="Info", name="ScriptAfterTask")
        ] = Field(description="任务后脚本路径", default_factory=lambda: None)
        script_before_task: Annotated[
            FilePath, legacy(group="Info", name="ScriptBeforeTask")
        ] = Field(description="任务前脚本路径", default_factory=lambda: None)
        enabled: Annotated[bool, legacy(group="Info", name="Status")] = Field(
            description="账号状态", default_factory=lambda: True
        )

    info: InfoFields = Field(default_factory=InfoFields)

    class NotifyFields(UserEntry.Notify):
        if_send_statistic: Annotated[
            bool,
            legacy(group="Notify", name="IfSendStatistic"),
            ui(visibility=lambda entry: entry._notify_visibility()),
        ] = Field(default_factory=lambda: False, description="是否发送账号统计信息")

    notify: NotifyFields = Field(default_factory=NotifyFields)

    class OneDragonFields(ConfigGroup):
        IfRunAllAccounts: bool = Field(
            default_factory=lambda: False,
            description="一条龙是否循环全部游戏账号（物化为上游 OneDragon.change_account； 账号列表由奇想盒运行期 OCR 动态发现，MAS 不做账号定向）",
        )

    OneDragon: OneDragonFields = Field(default_factory=OneDragonFields)

    class TaskFields(ConfigGroup):
        Options: Annotated[JsonDictString, ui(widget="textarea")] = Field(
            default_factory=lambda: "{ }",
            description="目标/参数覆盖集：JSON map {键: 值}，常规参数用原键，体力和自定义步骤用节名.键名，只存显式覆盖",
        )

        Tasks: Annotated[JsonDictString, ui(widget="textarea")] = Field(
            default_factory=lambda: "{ }",
            description="步骤开关覆盖集：JSON map {步骤键: bool}，键集来自任务目录 （上游 OneDragonDefaultSteps 节），只存用户勾选结果",
        )

        Catalog: Annotated[Virtual[str], ui(widget="textarea")] = None

    Task: TaskFields = Field(default_factory=TaskFields)
    custom_webhooks: Annotated[
        ConfigCollection[Webhook], legacy(group="", name="Notify_CustomWebhooks")
    ] = collection(Webhook)

    @virtual_field("Task.Catalog")
    def task_catalog(self) -> str | None:
        """通过宿主面板的只读配置快照提供上游目录。"""
        from .api_service import read_task_catalog

        script = self.parent.parent if self.parent is not None else None
        if not isinstance(script, WhimboxConfig):
            return None
        try:
            catalog = read_task_catalog(str(script.uid))
        except (
            AttributeError,
            KeyError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as error:
            return json.dumps({"error": str(error)}, ensure_ascii=False)
        return json.dumps(asdict(catalog), ensure_ascii=False)

    def getTags(self) -> list[dict[str, str]]:
        """生成奇想盒账号标签列表"""
        labels = messages()
        return [
            _tag_proxy(self, labels),
            _tag_remained_days(self, labels),
            _tag_notes(self, labels),
        ]

    @virtual_field("info.tags")
    def compute_tags(self) -> list[TagItem]:
        try:
            return [TagItem(**item) for item in self.getTags()]
        except Exception as exc:
            return [TagItem(text=str(exc), color="red")]


class WhimboxConfig(ScriptEntry):
    @ui_visibility("game.game_id")
    def _game_visibility(self) -> UiVisibility:
        return UiVisibility.HIDE

    @ui_visibility("game.device_id")
    def _device_visibility(self) -> UiVisibility:
        return UiVisibility.HIDE

    "奇想盒配置（无限暖暖，BetterGI 线：无头 CLI + 日志面判定）"

    class InfoFields(ConfigGroup):
        Name: str = Field(
            description="托管名称", default_factory=lambda: "新奇想盒托管"
        )

        RootPath: FolderPath = Field(
            default_factory=lambda: None,
            description="奇想盒安装根目录（whimbox_app.exe 所在目录；configs/logs 与其同级）",
        )

        UpstreamVersion: Virtual[str] = None

    Info: InfoFields = Field(default_factory=InfoFields)

    @virtual_field("Info.UpstreamVersion")
    def upstream_version(self) -> str | None:
        from .tools.upstream import WheelAssetsConfigSurface

        if self.Info.RootPath is None:
            return None
        surface = WheelAssetsConfigSurface(self.Info.RootPath)
        return None if surface.check_install() else surface.upstream_version()

    @staticmethod
    def _invalid_root_path() -> ConfigAggregateError:
        from .tools.upstream import APP_EXE_NAME

        error = ValueError(messages()["install.missing"].format(exe=APP_EXE_NAME))
        return ConfigAggregateError([error], field_path=("Info", "RootPath"))

    def validate_update(self, data: dict[str, Any]) -> Self:
        updated = super().validate_update(data)
        # FolderPath 会把无效输入转成 None。只有明确传入 null 才是清空目录。
        if (
            data.get("Info", {}).get("RootPath") is not None
            and updated.Info.RootPath is None
        ):
            raise self._invalid_root_path()
        return updated

    @staticmethod
    def validate_root_path(script: WhimboxConfig, event: FieldChangeEvent) -> None:
        from .tools.upstream import APP_EXE_NAME

        path = cast(Path | None, event.value)
        if path is not None and not (path / APP_EXE_NAME).is_file():
            raise script._invalid_root_path()

    class RunFields(ConfigGroup):
        HardTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 120,
            description="单账号运行总时限（分钟），包含等待和全部重试",
        )

        ProxyTimesLimit: Annotated[int, Field(ge=0, le=9999), none_as(0)] = Field(
            description="每日代理次数上限（0=不限）",
            default_factory=lambda: 0,
        )

        RunTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 30,
            description="运行超时（分钟）：日志静默超过该时长判定卡死",
        )

        RunTimesLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 3,
            description="失败重试次数：只用于「没有上游结论」的异常（进程提前退出/卡死）； 上游自己判负时，仅当失败原因与上一轮不同才继续重试（同一结论连着出现即收口）",
        )

        UseAdmin: bool = Field(
            default_factory=lambda: True,
            description="以管理员权限启动奇想盒后端（上游强制管理员，缺权限会在起跑即退出； MAS 自身已提权时不重复触发 UAC，子进程自动继承管理员令牌）",
        )

        failure_replay_enabled: Annotated[bool, ui(span=8)] = Field(
            default=False, description="OBS 失败回放"
        )

    Run: RunFields = Field(default_factory=RunFields)

    @ui_visibility("Run.failure_replay_enabled")
    def _failure_replay_visibility(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if Plugin.services.get("obs.save_replay") is not None
            else UiVisibility.HIDE
        )

    class UpdateFields(ConfigGroup):
        TakeoverEnabled: bool = Field(
            default_factory=lambda: False,
            description="运行前检查并安装奇想盒官方后端正式版，更新完成后启动任务；不更新 app",
        )

    Update: UpdateFields = Field(default_factory=UpdateFields)
    users: ConfigCollection[WhimboxUserConfig] = collection(WhimboxUserConfig)

    class Metadata(ScriptEntry.Info):
        name: Virtual[str] = None  # pyright: ignore[reportIncompatibleVariableOverride]

    info: Metadata = Field(default_factory=Metadata)  # pyright: ignore[reportIncompatibleVariableOverride]

    @virtual_field("info.name")
    def plugin_name(self):
        """向宿主提供已有托管名称。"""
        return self.Info.Name

    @classmethod
    def normalize_payload(cls, data):
        """迁移原账号集合名称，保留 UID、顺序及字段。"""
        data = deepcopy(data)
        if "UserData" in data:
            data["users"] = data.pop("UserData")
        if "UserData" in data.get("SubConfigsInfo", {}):
            data["SubConfigsInfo"]["users"] = data["SubConfigsInfo"].pop("UserData")
        return data

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        """在集合激活边界转换旧配置文档。"""
        await super()._activate_from_payload(
            type(self).normalize_payload(payload), regenerate_uuids=regenerate_uuids
        )

    @property
    def UserData(self):
        """供迁入业务使用同一账号集合。"""
        return self.users


WhimboxConfig.connect(
    WhimboxConfig.validate_root_path, phase="runtime", group="Info", field="RootPath"
)
