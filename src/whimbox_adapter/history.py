"""账号最终失败回放与逐条历史归档。"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from auto_mas_core import History, Plugin
from auto_mas_core.execution_session import is_worker
from auto_mas_core.host.core_history import HistorySaveError
from auto_mas_core.host.models_schema import HistoryAttachmentInput, HistoryWrite
from auto_mas_core.host.utils import get_logger

logger = get_logger("Whimbox历史")


class _Replay(Protocol):
    @property
    def path(self) -> Path: ...

    @property
    def archive_mode(self) -> Literal["copy", "move"]: ...


async def _failure_replay() -> HistoryAttachmentInput | None:
    """按次查询可选服务，停用或保存失败不影响日志和统计。"""
    try:
        save = Plugin.services.get("obs.save_replay")
        if save is not None:
            async with asyncio.timeout(120):
                replay: _Replay | None = await save()
            if replay is not None:
                return HistoryAttachmentInput(
                    path=replay.path,
                    kind="video",
                    role="failure_replay",
                    display_name="失败回放",
                    archive_mode=replay.archive_mode,
                )
    except Exception as error:  # noqa: BLE001 - 只隔离可选服务，任务取消继续传播
        logger.warning(f"失败回放不可用，继续保存历史（{type(error).__name__}）")
    return None


@dataclass(slots=True)
class FailureReplay:
    """一次执行至多请求一份回放，分身不接触主桌面视频。"""

    started: bool = False
    requested: bool = False
    attachment: HistoryAttachmentInput | None = None

    @asynccontextmanager
    async def before_stop(self, *, failed: bool) -> AsyncIterator[None]:
        if not failed or not self.started or self.requested or is_worker():
            yield
            return
        self.requested = True
        try:
            async with asyncio.TaskGroup() as tasks:
                capture = tasks.create_task(_failure_replay())
                await asyncio.sleep(0)
                yield
        except ExceptionGroup as errors:
            # OBS 的错误已在服务边界隔离，保留原收尾异常供调用方按类型处理。
            if len(errors.exceptions) == 1:
                raise errors.exceptions[0] from None
            raise
        if not capture.cancelled():
            self.attachment = capture.result()

    def attach(self, records: list[HistoryWrite]) -> None:
        if self.attachment is not None and records and records[-1].status == "error":
            records[-1].attachments.append(self.attachment)
            self.attachment = None


async def save_history(records: list[HistoryWrite]) -> None:
    """部分归档失败时记录可能已入库，不重试也不跳过后续记录。"""
    for record in records:
        try:
            await History.record(record)
        except HistorySaveError as error:
            state = (
                "记录已保存，部分内容归档失败" if error.record_saved else "记录未保存"
            )
            logger.warning(f"历史{state}：{error}")
        except Exception as error:  # noqa: BLE001 - 单条存储失败不应阻止后续记录和通知
            logger.warning(f"历史保存失败：{error}")
