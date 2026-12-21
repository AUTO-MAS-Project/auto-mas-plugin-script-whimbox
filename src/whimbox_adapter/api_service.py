#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2024-2025 DLmaster361
#   Copyright © 2025 MoeSnowyFox
#   Copyright © 2025-2026 AUTO-MAS Team
#   This file is part of AUTO-MAS.
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.
#   Contact: DLmaster_361@163.com
"""奇想盒任务目录读取入口。"""

import uuid
from pathlib import Path

from auto_mas_core.host.config_types import FolderPath
from auto_mas_core.host.core import Config
from pydantic import TypeAdapter

from whimbox_adapter.config import WhimboxConfig as RuntimeWhimboxConfig
from whimbox_adapter.contracts import WhimboxCatalog
from whimbox_adapter.localization import messages
from whimbox_adapter.tools.upstream import APP_EXE_NAME, WheelAssetsConfigSurface


class WhimboxInstallError(ValueError):
    """安装不完整，向编辑页透传安装检查提示。"""


def _whimbox_script_config(script_id: str | uuid.UUID) -> RuntimeWhimboxConfig:
    """Resolve a Whimbox script and reject cross-type IDs before domain access."""

    script_config = Config.ScriptConfig[uuid.UUID(str(script_id))]
    if not isinstance(script_config, RuntimeWhimboxConfig):
        raise TypeError(messages()["configError.script"])
    return script_config


_FOLDER_PATH = TypeAdapter(FolderPath)


def check_install_path(script_id: uuid.UUID, value: str) -> None:
    _whimbox_script_config(script_id)
    path = _FOLDER_PATH.validate_python(value)
    if path is None or not (path / APP_EXE_NAME).is_file():
        raise WhimboxInstallError(
            messages()["install.missing"].format(exe=APP_EXE_NAME)
        )


def read_task_catalog(script_id: str) -> WhimboxCatalog:
    script_config = _whimbox_script_config(script_id)
    surface = WheelAssetsConfigSurface(Path(str(script_config.info.root_path or "")))
    install_error = surface.check_install()
    if install_error:
        raise WhimboxInstallError(install_error)
    return surface.read_catalog()
