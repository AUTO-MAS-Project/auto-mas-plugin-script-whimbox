#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team
#
#   This file is part of AUTO-MAS.
#
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of the
#   License, or (at your option) any later version.
#
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#   GNU Affero General Public License for more details.
#
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

"""奇想盒配置恢复服务：MAS 账号字段侧车池 / 上游原生配置池。

池声明只提供**专项知识**（归档什么 + 放哪里 + 恢复语义 + 定制预览），
``list`` / ``snapshot`` / ``read_file`` / ``files`` 兜底全部由基座
（``app.utils.common.config.restore``）从 ``files`` + ``backup_root`` 声明派生。

- ``mas`` 池（账号级，#879 语义）：奇想盒没有 per-account ConfigFile 目录，
  MAS 面板的一条龙覆盖集与流程开关都是**账号配置字段**（运行时才物化进上游
  ``configs/config.json``），故 mas 池是**纯字段侧车**——归档内唯一文件是
  ``_mas_overlay.json``（覆盖集原始值 + 流程开关 + 展示快照）。恢复 = 读
  侧车回填 ``WhimboxUserConfig``（配置来源只预览不回填，回填旧来源会静默
  翻转 MAS 是否写入），回填后前端重拉表单。池恒按账号分桶——字段是账号级
  数据，与 base 来源无关。
- ``native`` 池（共享）：安装根 ``configs/config.json``，按物理路径指纹
  分桶（项目级，跨脚本实例共享同池）。文件清单与「备份文件」查看由基座从
  ``files`` + ``backup_root`` 派生，专项不拼装。

侧车字段范围（判据：**会注入原生配置的页面字段**进侧车）：``Task.*`` 运行时
按节写入上游配置；``OneDragon.if_run_all_accounts`` 物化为
``change_account``（``auto_close_game`` 由适配层指定关闭游戏，没有页面字段）。
仅由 MAS 自己消费的执行域字段（前后置脚本、通知、剩余天数）不进备份。

归档时机：运行期快照与还原见 ``tools/upstream.py``（``snapshot_entry`` /
``ScriptConfig`` 会话进出）；编辑界面进入（native）/ 退出（mas）由前端
``ensure`` 触发。
"""

import json
import uuid
from pathlib import Path

from auto_mas_core.host.utils import get_logger
from auto_mas_core.host.utils_common_config import archive as _utils_config_archive
from auto_mas_core.host.utils_common_config import restore as _utils_config_restore

from ..localization import messages
from .update import installation_access
from .upstream import WheelAssetsConfigSurface, parse_override_map

logger = get_logger("奇想盒 配置恢复")

_INFO_SECTION = "Info"
"""侧车里只作来源标注的配置段（Mode 只预览不回填）"""


def _surface(ctx: _utils_config_restore.RestoreContext) -> WheelAssetsConfigSurface:
    """从脚本配置取安装根构造配置面；根路径未配置时报可操作错误。"""

    raw = str(ctx.script_config.info.root_path or "").strip()
    if not raw:
        raise ValueError(messages()["preview.noPath"])
    return WheelAssetsConfigSurface(Path(raw))


def _surface_or_none(
    ctx: _utils_config_restore.RestoreContext,
) -> WheelAssetsConfigSurface | None:
    """只读回调用的静默降级版本：未配置安装目录返回 ``None``。

    与基座 ``backup_root`` 返回 ``None`` 的 None 防御语义对齐——用户未配置
    安装目录时编辑页的 ``ensure`` / 预览不该报错（恢复仍走 :func:`_surface`，
    那是显式用户操作，报错合理）。
    """

    raw = str(ctx.script_config.info.root_path or "").strip()
    return WheelAssetsConfigSurface(Path(raw)) if raw else None


def _user_guard(ctx: _utils_config_restore.RestoreContext) -> None:
    """恢复守卫：目标账号必须存在，避免把字段回填进孤儿目录。"""

    if uuid.UUID(ctx.user_id) not in ctx.script_config.users:
        raise ValueError(messages()["preview.noUser"])


def _read_overlay(ctx: _utils_config_restore.RestoreContext) -> dict:
    """读 MAS 页面字段（会注入原生配置的部分 + 来源标注）。"""

    user = ctx.script_config.users[uuid.UUID(ctx.user_id)]
    return {
        _INFO_SECTION: {"Base": user.info.mode},
        "OneDragon": {"IfRunAllAccounts": bool(user.one_dragon.if_run_all_accounts)},
        "Task": {
            "Tasks": str(user.task.tasks or "{}"),
            "Options": str(user.task.options or "{}"),
        },
    }


def _group_restore(overlay: dict) -> dict[str, dict]:
    """把侧车分组为可回填的结构（来源段与展示快照排除）。

    来源（``info.mode``）回填旧值会静默翻转「MAS 是否写入上游」，恢复以
    当前来源为准；展示快照是预览派生数据，无回填语义。
    """

    return {
        section: dict(values)
        for section, values in overlay.items()
        if section in ("OneDragon", "Task") and isinstance(values, dict)
    }


def _display_names(surface: WheelAssetsConfigSurface | None) -> tuple[dict, dict]:
    """取上游目录的键→显示名映射（catalog 不可用时返回空映射，展示降级用原始键）。

    按上游键保存归档时的显示名，以便预览时为没有翻译的新增项提供原文。
    """

    if surface is None:
        return {}, {}
    try:
        catalog = surface.read_catalog()
    except Exception as e:  # noqa: BLE001 - 目录不可用时展示降级，不阻断归档
        logger.warning(f"读取奇想盒任务目录失败，预览降级为原始键: {e}")
        return {}, {}
    return (
        {step.key: step.display for step in catalog.steps},
        {option.key: option.display for option in catalog.options},
    )


def _build_display(overlay: dict, surface: WheelAssetsConfigSurface | None) -> dict:
    """给侧车补展示快照（``Display`` 键；回填由 :func:`_group_restore` 排除）。

    只列覆盖集里**用户动过**的项（未动的键沿用原生配置，不属
    于这份备份的内容）。
    """

    step_names, option_names = _display_names(surface)
    tasks = parse_override_map(overlay.get("Task", {}).get("Tasks"))
    options = parse_override_map(overlay.get("Task", {}).get("Options"))
    return {
        "steps": [
            {"key": key, "display": step_names.get(key, key), "value": bool(value)}
            for key, value in tasks.items()
        ],
        "options": [
            {
                "key": key,
                "display": option_names.get(key, key),
                "value": value,
            }
            for key, value in options.items()
        ],
    }


# 归档只保留原值和上游名称。预览时用当前语言解释稳定键，兼容旧的展示快照。
_OPTION_LABELS = {
    "OneDragonEnergyAllocation.items": "energyTitle",
    "OneDragonEnergyAllocation.default_monster": "energy.default_monster",
    "OneDragonEnergyAllocation.default_bless": "energy.default_bless",
    "OneDragonEnergyAllocation.material_cost": "energy.material_cost",
    "OneDragonEnergyAllocation.double_priority": "doublePriority",
    "OneDragonPreCustomSteps.items": "pre",
    "OneDragonPostCustomSteps.items": "post",
}


def _preview_row(item: dict, raw: dict, labels: dict[str, str]) -> dict[str, str]:
    key = str(item.get("key", ""))
    label_key = _OPTION_LABELS.get(key, f"field.{key}")
    label = labels.get(f"panel.tasks.{label_key}", str(item.get("display") or key))
    value = raw.get(key, item.get("value", ""))
    if key.startswith("OneDragonEnergyAllocation.") and isinstance(value, str):
        value = {
            "不做": labels["panel.tasks.skip"],
            "数量最多的材料": labels["panel.tasks.most"],
        }.get(value, value)
    return {"key": label, "value": _preview_value(value, labels)}


def _preview_value(value: object, labels: dict[str, str]) -> str:
    if isinstance(value, bool):
        return labels["preview.on" if value else "preview.off"]
    if not isinstance(value, list):
        return str(value)
    entries = []
    for item in value:
        if not isinstance(item, dict):
            entries.append(str(item))
            continue
        target = (
            labels["panel.tasks.energy.zhaoxi"]
            if item.get("type") == "zhaoxi"
            else item.get("script_name") or item.get("target") or labels["preview.none"]
        )
        name = _preview_value(target, labels)
        if item.get("type") not in ("weekly", "zhaoxi") and "count" in item:
            count = item["count"]
            name += (
                " · " + labels["panel.tasks.remaining"]
                if count == "remaining"
                else f" × {count}"
            )
        entries.append(
            name
            if item.get("enabled", True)
            else labels["preview.disabled"].format(item=name)
        )
    return ", ".join(entries) or labels["preview.none"]


# ══ mas 池：MAS 账号字段侧车（纯字段，恒按账号分桶） ══════════════════════


def _mas_root(ctx: _utils_config_restore.RestoreContext) -> Path:
    """MAS 池归档根：``data/{script_id}/WhimboxBackups/mas/{user_id}``。"""

    return Path.cwd() / "data" / ctx.script_id / "WhimboxBackups" / "mas" / ctx.user_id


async def _mas_files(
    ctx: _utils_config_restore.RestoreContext,
) -> dict[str, str] | None:
    """归档内容 = MAS 页面字段侧车（内存 JSON，免临时文件）。"""

    _user_guard(ctx)
    overlay = _read_overlay(ctx)
    overlay["Display"] = _build_display(overlay, _surface_or_none(ctx))
    return {
        _utils_config_archive.OVERLAY_SIDECAR_NAME: json.dumps(
            overlay, ensure_ascii=False, indent=2
        )
    }


async def _mas_backup_root(ctx: _utils_config_restore.RestoreContext) -> Path:
    return _mas_root(ctx)


async def _preview_mas(ctx: _utils_config_restore.RestoreContext, ts: str) -> dict:
    """预览载荷：来源标注 + 流程开关 + 覆盖集（展示快照，可读性优先）。"""

    backup_dir = _utils_config_archive.get_backup_dir(_mas_root(ctx), ts)
    if backup_dir is None:
        raise ValueError(messages()["preview.missing"].format(time=ts))
    overlay = _utils_config_archive.read_overlay_sidecar(backup_dir)
    if overlay is None:
        return {"sections": []}

    labels = messages()
    sections: list[dict] = []
    base = str(overlay.get(_INFO_SECTION, {}).get("Base") or "")
    if base:
        sections.append(
            {
                "name": "mas-only",
                "label": labels["preview.mas"],
                "rows": [
                    {
                        "key": labels["config.info.mode.label"],
                        "value": labels.get(f"config.info.mode.options.{base}", base),
                    }
                ],
            }
        )

    onedragon = overlay.get("OneDragon", {})
    if onedragon:
        sections.append(
            {
                "name": "onedragon",
                "label": labels["panel.tasks.title"],
                "rows": [
                    {
                        "key": labels["panel.tasks.loop"],
                        "value": _preview_value(
                            bool(onedragon.get("IfRunAllAccounts")), labels
                        ),
                    },
                ],
            }
        )

    display = overlay.get("Display", {})
    for section, field in (("steps", "Tasks"), ("options", "Options")):
        items = display.get(section) if isinstance(display, dict) else None
        if isinstance(items, list) and items:
            raw = parse_override_map(overlay.get("Task", {}).get(field))
            sections.append(
                {
                    "name": section,
                    "label": labels[f"preview.{section}"],
                    "rows": [
                        _preview_row(item, raw, labels)
                        for item in items
                        if isinstance(item, dict)
                    ],
                }
            )

    return {"sections": sections}


async def _restore_mas(ctx: _utils_config_restore.RestoreContext, ts: str) -> None:
    _user_guard(ctx)
    # 恢复前把当前字段终态存底（force），误恢复可找回
    overlay = _read_overlay(ctx)
    overlay["Display"] = _build_display(overlay, _surface_or_none(ctx))
    _utils_config_archive.archive_files(
        {
            _utils_config_archive.OVERLAY_SIDECAR_NAME: json.dumps(
                overlay, ensure_ascii=False, indent=2
            )
        },
        _mas_root(ctx),
        force=True,
    )

    backup_dir = _utils_config_archive.get_backup_dir(_mas_root(ctx), ts)
    if backup_dir is None:
        raise ValueError(messages()["preview.missing"].format(time=ts))
    restored = _utils_config_archive.read_overlay_sidecar(backup_dir)
    if not restored:
        return

    user = ctx.script_config.users[uuid.UUID(ctx.user_id)]
    # 回填后前端重拉表单，否则旧表单值下次保存会静默覆盖恢复结果
    await user.update(type(user).model_validate(_group_restore(restored)))
    logger.info(f"账号 {ctx.user_id} 的 MAS 字段已恢复备份 {ts}")


# ══ native 池：上游 config.json（文件清单与 read_file 由基座派生） ═════════


async def _native_root(ctx: _utils_config_restore.RestoreContext) -> Path | None:
    """归档根按 config.json 物理路径指纹分桶；未配置安装目录返回 ``None``。"""

    surface = _surface_or_none(ctx)
    return surface.backup_root() if surface is not None else None


async def _native_files(
    ctx: _utils_config_restore.RestoreContext,
) -> dict[str, Path] | None:
    """归档内容 = 安装根 ``configs/config.json``（不存在返回 ``None``）。"""

    surface = _surface_or_none(ctx)
    if surface is None or not surface.config_file_exists():
        return None
    return {surface.config_path.name: surface.config_path}


async def _preview_native(ctx: _utils_config_restore.RestoreContext, ts: str) -> dict:
    """预览载荷：config.json 的节/键数摘要（文件清单由基座注入，不在此拼装）。"""

    surface = _surface_or_none(ctx)
    if surface is None:
        return {"sections": []}
    backup_dir = _utils_config_archive.get_backup_dir(surface.backup_root(), ts)
    if backup_dir is None:
        raise ValueError(messages()["preview.missing"].format(time=ts))

    rows = []
    for name, path in sorted(surface.backup_dir_files(ts).items()):
        summary = ""
        try:
            data = json.loads(path.read_text(encoding="utf-8").removeprefix("\ufeff"))
            if isinstance(data, dict):
                sections = sum(1 for v in data.values() if isinstance(v, dict) and v)
                keys = sum(len(v) for v in data.values() if isinstance(v, dict))
                summary = messages()["preview.files"].format(
                    sections=sections, keys=keys
                )
        except (OSError, json.JSONDecodeError):
            pass
        rows.append({"key": name, "value": summary})
    return {
        "sections": [
            {"name": "config", "label": messages()["preview.native"], "rows": rows}
        ]
    }


async def _restore_native(ctx: _utils_config_restore.RestoreContext, ts: str) -> None:
    surface = _surface(ctx)
    with installation_access(surface.root_path):
        await surface.restore_entry(ts)


RESTORE_POOLS = [
    _utils_config_restore.ConfigRestorePool(
        key="mas",
        kind="user",
        editor_scope="user",
        mas_base="sidecar_only",
        files=_mas_files,
        backup_root=_mas_backup_root,
        preview=_preview_mas,
        restore=_restore_mas,
    ),
    _utils_config_restore.ConfigRestorePool(
        key="native",
        kind="script",
        editor_scope="user",
        files=_native_files,
        backup_root=_native_root,
        preview=_preview_native,
        restore=_restore_native,
    ),
]


def restore_service(script_id: str, user_id: str, *, force: bool = False):
    """校验托管和账号归属后复用公共恢复服务。"""
    from auto_mas_core import Config

    from whimbox_adapter.api_service import _whimbox_script_config

    script = _whimbox_script_config(script_id)
    script.users[uuid.UUID(user_id)]
    return _utils_config_restore.build_restore_service(
        _utils_config_restore.RestoreContext(
            config=Config,
            script_config=script,
            script_id=script_id,
            user_id=user_id,
            force=force,
        ),
        RESTORE_POOLS,
    )


async def restore_backup(
    script_id: str, user_id: str, ts: str, target: str, *, force: bool = False
):
    """恢复前拒绝正在执行的托管，保留原有双池恢复语义。"""
    from whimbox_adapter.api_service import _whimbox_script_config

    if _whimbox_script_config(script_id).is_locked:
        raise RuntimeError(messages()["preview.running"])
    await restore_service(script_id, user_id, force=force).restore(target, ts)
    return {"target": target}
