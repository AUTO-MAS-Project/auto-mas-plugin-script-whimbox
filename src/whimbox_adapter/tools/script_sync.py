"""按安装目录同步 Data 脚本快照。调用方持有 installation_access。"""

import asyncio
import gzip
import io
import json
import os
import re
import shutil
import stat
import tempfile
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from threading import Event

import httpx
from auto_mas_core.host.core import Config
from auto_mas_core.host.services import script_install
from auto_mas_core.host.utils import get_logger, update_files
from auto_mas_core.host.utils import io as host_io

from .managed_recovery import WhimboxInstallAdapter
from .upstream import WheelAssetsConfigSurface

URL = "https://data.auto-mas.top/api/v1/files/auto-mas/Client/whimbox-scripts-json-gz/download"
MAX_PACKAGE = 10 * 1024 * 1024
MAX_CONTENT = 32 * 1024 * 1024
logger = get_logger("奇想盒 脚本仓库")


async def _check_origin(request: httpx.Request) -> None:
    # Data 境外入口和下载正文会重定向，每一跳都要在发出请求前检查。
    url = request.url
    if (
        url.scheme != "https"
        or url.host not in {"data.auto-mas.top", "data2.auto-mas.top"}
        or url.port not in (None, 443)
    ):
        raise ValueError("脚本仓库下载地址无效")


async def _download(previous: bytes) -> bytes | None:
    async with (
        asyncio.timeout(25),
        httpx.AsyncClient(
            proxy=Config.proxy,
            timeout=8,
            headers={"Accept-Encoding": "identity"},
            follow_redirects=True,
            max_redirects=5,
            event_hooks={"request": [_check_origin]},
        ) as client,
    ):
        head = await client.head(URL)
        head.raise_for_status()
        match = re.fullmatch(r'"([0-9a-f]{64})"', head.headers.get("etag", ""))
        if not match:
            raise ValueError("脚本仓库缺少有效摘要")
        digest = match[1]
        if previous and sha256(previous).hexdigest() == digest:
            return None
        async with client.stream("GET", URL) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_raw():
                if len(body) + len(chunk) > MAX_PACKAGE:
                    raise ValueError("脚本包过大")
                body.extend(chunk)
        if sha256(body).hexdigest() != digest:
            raise ValueError("脚本包校验失败")
        return bytes(body)


def _identity(raw: bytes, *, incoming: bool = False) -> tuple[bool, str]:
    record = json.loads(raw.decode("utf-8-sig"))
    info = record["info"]
    name = info["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValueError("脚本名称无效")
    # 奇想盒递归按内部名称索引，乐谱和宏共用同一个索引。
    macro = info["type"] in ("宏", "乐谱")
    if incoming:
        items = record.get("steps" if macro else "points")
        if (
            not isinstance(items, list)
            or not items
            or not all(isinstance(item, dict) for item in items)
        ):
            raise ValueError("仓库脚本缺少路线点或步骤")
    return macro, name


def _unpack(content: bytes) -> dict[str, bytes]:
    with gzip.GzipFile(fileobj=io.BytesIO(content)) as archive:
        payload = archive.read(MAX_CONTENT + 1)
    if len(payload) > MAX_CONTENT:
        raise ValueError("脚本包解压后过大")
    bundle = json.loads(payload)
    manifest, scripts = bundle["manifest"], bundle["scripts"]
    if (
        manifest["version"] != 1
        or not scripts
        or scripts.keys() != manifest["files"].keys()
    ):
        raise ValueError("脚本仓库清单无效")
    files = {}
    paths = set()
    for key, text in scripts.items():
        if (
            not key.startswith("scripts/")
            or not key.endswith(".json")
            or re.search(r'[\\:*?"<>|\x00-\x1f]', key)
            or any(
                not part
                or part.endswith((" ", "."))
                or PureWindowsPath(part).is_reserved()
                for part in key.split("/")
            )
            or key.casefold() in paths
        ):
            raise ValueError("脚本路径无效或重复")
        paths.add(key.casefold())
        raw = text.encode("utf-8")
        if sha256(raw).hexdigest() != manifest["files"][key]:
            raise ValueError("脚本文件校验失败")
        files[key] = raw
    return files


def _digest(raw: bytes) -> str:
    # Git 检出的 CRLF 与上游 LF 等价，写入时保留原文。
    return sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def _plan(root: Path, files: dict[str, bytes], previous: dict[str, str]):
    directory = update_files.resolve_within(root, "scripts", reject_links=True)
    names = {}
    managed = {}
    if directory.exists():
        for relative, entry in update_files.iter_tree(directory):
            if relative.suffix.lower() != ".json" or not stat.S_ISREG(entry.st_mode):
                continue
            path = update_files.resolve_within(directory, relative, reject_links=True)
            # 上游暂时下架时仍保留本地文件的安装摘要，重新上架后才能区分本地修改。
            key = f"scripts/{relative.as_posix()}"
            if key in previous:
                managed[key] = previous[key]
            try:
                identity = _identity(path.read_bytes())
            except (OSError, ValueError, TypeError, KeyError) as error:
                logger.warning(f"跳过无法识别的本地脚本 {path.name}：{error}")
                continue
            names.setdefault(identity, set()).add(path)

    changes = []
    incoming = set()
    for key, raw in files.items():
        path = update_files.resolve_within(root, key, reject_links=True)
        identity = _identity(raw, incoming=True)
        if identity in incoming:
            raise ValueError("脚本仓库存在同名脚本")
        incoming.add(identity)
        owners = names.get(identity, set())
        if owners - {path}:
            continue
        old = None
        digest = _digest(raw)
        if path.exists():
            # 同路径改名或无法识别时保留原件，避免已有任务找不到原来的脚本。
            if path not in owners:
                continue
            old = path.read_bytes()
            local = _digest(old)
            if local == digest:
                managed[key] = digest
                continue
            if local != previous.get(key):
                continue
        managed[key] = digest
        changes.append((path, old, raw))
    return changes, managed


def _read_managed(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or not all(
            isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
            for value in data.values()
        ):
            raise ValueError("脚本摘要格式不正确")
        return data
    except ValueError as error:
        logger.warning(f"脚本同步记录损坏，按首次同步重新识别：{error}")
        return {}


def _install(
    root: Path, cache: Path, content: bytes, downloaded: bool, cancelled: Event
):
    files = _unpack(content)
    # ETag 只标识下载包。仅以实际安装或确认一致的内容作为覆盖依据。
    receipt = cache.with_suffix("")
    previous = _read_managed(receipt)
    changes, managed = _plan(root, files, previous)
    if not downloaded and not changes and previous == managed:
        return None
    # 备份和临时文件在 scripts 之外，避免奇想盒的目录监听读到半成品。
    stage = (
        Path(tempfile.mkdtemp(prefix=".mas-scripts-", dir=root)) if changes else None
    )
    applied = []
    try:
        for index, (path, old, raw) in enumerate(changes):
            if cancelled.is_set():
                raise InterruptedError("脚本更新已取消")
            path = update_files.resolve_within(
                root, path.relative_to(root), reject_links=True
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            source = stage / str(index)
            source.write_bytes(raw)
            backup = None
            if old is None:
                # 独占创建，不覆盖扫描后新出现的用户文件。
                if os.name == "nt":
                    source.rename(path)
                else:
                    os.link(source, path)
            else:
                backup = stage / path.relative_to(root)
                backup.parent.mkdir(parents=True, exist_ok=True)
                backup.write_bytes(old)
                if path.read_bytes() != old:
                    raise OSError("脚本在同步期间被修改")
                source.replace(path)
            applied.append((path, backup, raw))
        if cancelled.is_set():
            raise InterruptedError("脚本更新已取消")
        # 全部落盘后才推进基线。未被上游收录的本地文件不参与删除。
        if downloaded:
            host_io.atomic_write(cache, content)
        if previous != managed:
            host_io.atomic_write(receipt, json.dumps(managed).encode())
    except Exception:
        failed = False
        for path, backup, raw in reversed(applied):
            try:
                update_files.resolve_within(
                    root, path.relative_to(root), reject_links=True
                )
                if path.read_bytes() != raw:
                    raise OSError("脚本在回退期间被修改")
                if backup is None:
                    path.unlink()
                else:
                    backup.replace(path)
            except (OSError, ValueError):
                failed = True
        if failed:
            retained, stage = stage, None
            raise script_install.InstallUnsafeError(
                f"奇想盒脚本回退未完成，请检查备份 {retained}"
            )
        raise
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
    added = sum(old is None for _, old, _ in changes)
    return added, len(changes) - added, len(files) - len(changes)


async def sync_scripts(root: Path) -> tuple[int, int, int] | None:
    if error := WheelAssetsConfigSurface(root).check_install():
        raise ValueError(error)
    cache = script_install.record_path(root, "whimbox-scripts.json.gz")
    previous = b""
    if cache.is_file():
        if cache.stat().st_size > MAX_PACKAGE:
            logger.warning("本地脚本快照过大，重新下载")
        else:
            previous = await asyncio.to_thread(cache.read_bytes)
    content = await _download(previous)
    await WhimboxInstallAdapter(root).ensure_idle()
    return await script_install.run_worker(
        _install,
        root,
        cache,
        previous if content is None else content,
        content is not None,
    )
