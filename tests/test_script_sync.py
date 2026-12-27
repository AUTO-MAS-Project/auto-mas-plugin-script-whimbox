"""在临时安装和真实 SDK 安装锁内验证 Data 快照及本地脚本保护。"""

import gzip
import json
from hashlib import sha256
from pathlib import Path
from threading import Event
from unittest.mock import patch

import httpx
import pytest

from whimbox_adapter.tools import script_sync as sync
from whimbox_adapter.tools.update import installation_access
from whimbox_adapter.tools.upstream import (
    APP_EXE_NAME,
    REL_PYTHON_EXE,
    REL_SITE_PACKAGES,
)


@pytest.fixture(autouse=True)
def installation(tmp_path):
    (tmp_path / REL_SITE_PACKAGES / "whimbox").mkdir(parents=True)
    (tmp_path / REL_PYTHON_EXE).touch()
    (tmp_path / APP_EXE_NAME).touch()


def macro(name, duration=1):
    return json.dumps(
        {
            "info": {"type": "宏", "name": name},
            "steps": [{"type": "gap", "duration": duration}],
        },
        ensure_ascii=False,
        indent=2,
    ).encode()


def package(files):
    manifest = {k: sha256(v).hexdigest() for k, v in files.items()}
    return gzip.compress(
        json.dumps(
            {
                "manifest": {"version": 1, "files": manifest},
                "scripts": {k: v.decode() for k, v in files.items()},
            }
        ).encode(),
        mtime=0,
    )


async def run(root, content, *, digest=None):
    def respond(request):
        if request.method == "HEAD":
            return httpx.Response(
                200, headers={"ETag": f'"{digest or sha256(content).hexdigest()}"'}
            )
        return httpx.Response(200, stream=httpx.ByteStream(content))

    client = httpx.AsyncClient
    with (
        installation_access(root),
        patch.object(
            httpx,
            "AsyncClient",
            lambda **kw: client(transport=httpx.MockTransport(respond), **kw),
        ),
    ):
        return await sync.sync_scripts(root)


async def test_merge_and_recheck_preserve_user_scripts(tmp_path):
    scripts = tmp_path / "scripts"
    custom = scripts / "自录"
    custom.mkdir(parents=True)
    (custom / "a.json").write_bytes(macro("同名", 5))
    (scripts / "录制.json").write_bytes(macro("本地"))
    original = macro("钓鱼")
    windows = original.replace(b"\n", b"\r\n")
    target = scripts / "钓鱼.json"
    target.write_bytes(windows)
    files = {
        "scripts/钓鱼.json": original,
        "scripts/冲突.json": macro("同名"),
        "scripts/录制.json": macro("上游"),
        "scripts/路线组/采集.json": macro("采集"),
    }
    assert await run(tmp_path, package(files)) == (1, 0, 3)
    assert target.read_bytes() == windows
    assert (
        await run(
            tmp_path, b"unexpected download", digest=sha256(package(files)).hexdigest()
        )
        is None
    )

    edited = scripts / "路线组/采集.json"
    edited.write_bytes(macro("采集", 8))
    files["scripts/路线组/采集.json"] = macro("采集", 2)
    files["scripts/钓鱼.json"] = macro("钓鱼", 2)
    assert await run(tmp_path, package(files)) == (0, 1, 3)
    assert target.read_bytes() == files["scripts/钓鱼.json"]
    assert edited.read_bytes() == macro("采集", 8)
    assert (scripts / "录制.json").read_bytes() == macro("本地")
    assert not (scripts / "冲突.json").exists()
    assert (custom / "a.json").read_bytes() == macro("同名", 5)


async def test_reintroduced_scripts_update_only_untouched_copies(tmp_path):
    kept, edited = "scripts/group/a.json", "scripts/b.json"
    await run(tmp_path, package({kept: macro("A"), edited: macro("B")}))
    await run(tmp_path, package({"scripts/c.json": macro("C")}))
    assert (tmp_path / kept).read_bytes() == macro("A")
    assert (tmp_path / edited).read_bytes() == macro("B")
    (tmp_path / edited).write_bytes(macro("B", 10))

    restored = package({kept: macro("A", 2), edited: macro("B", 2)})
    assert await run(tmp_path, restored) == (0, 1, 1)
    assert (tmp_path / kept).read_bytes() == macro("A", 2)
    assert (tmp_path / edited).read_bytes() == macro("B", 10)


@pytest.mark.parametrize("fail_suffix", [".gz", ".json"])
async def test_failed_commit_restores_scripts_and_allows_retry(tmp_path, fail_suffix):
    old = package({"scripts/a.json": macro("a")})
    new = package({"scripts/a.json": macro("a", 2), "scripts/b.json": macro("b")})
    assert await run(tmp_path, old) == (1, 0, 0)
    write = sync.host_io.atomic_write

    def fail_commit(path, content):
        if path.suffix == fail_suffix:
            raise PermissionError
        write(path, content)

    with patch.object(sync.host_io, "atomic_write", fail_commit):
        with pytest.raises(PermissionError):
            await run(tmp_path, new)
    assert (tmp_path / "scripts/a.json").read_bytes() == macro("a")
    assert not (tmp_path / "scripts/b.json").exists()
    assert await run(tmp_path, new) == (1, 1, 0)


async def test_broken_local_json_does_not_block_other_scripts(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "notes.json").write_bytes(b"{}")
    (scripts / "broken.json").write_bytes(b"{")
    content = package({"scripts/broken.json": macro("A"), "scripts/b.json": macro("B")})
    assert await run(tmp_path, content) == (1, 0, 1)
    assert (scripts / "broken.json").read_bytes() == b"{"
    assert (scripts / "notes.json").read_bytes() == b"{}"
    assert (scripts / "b.json").read_bytes() == macro("B")


@pytest.mark.parametrize("advance", [False, True])
async def test_duplicate_removed_retries_without_losing_the_installed_version(
    tmp_path, advance
):
    target = tmp_path / "scripts/a.json"
    duplicate = target.with_name("copy.json")
    await run(tmp_path, package({"scripts/a.json": macro("A")}))
    duplicate.write_bytes(macro("A", 10))
    second = package({"scripts/a.json": macro("A", 2), "scripts/b.json": macro("B")})
    assert await run(tmp_path, second) == (1, 0, 1)
    assert target.read_bytes() == macro("A")
    duplicate.unlink()
    if advance:
        await run(tmp_path, package({"scripts/a.json": macro("A", 3)}))
        assert target.read_bytes() == macro("A", 3)
    else:
        await run(tmp_path, b"unexpected download", digest=sha256(second).hexdigest())
        assert target.read_bytes() == macro("A", 2)
    assert (tmp_path / "scripts/b.json").read_bytes() == macro("B")


async def test_path_reused_for_different_script_keeps_original_name(tmp_path):
    await run(tmp_path, package({"scripts/a.json": macro("A")}))
    await run(
        tmp_path,
        package({"scripts/a.json": macro("B"), "scripts/renamed.json": macro("A")}),
    )
    assert (tmp_path / "scripts/a.json").read_bytes() == macro("A")
    assert not (tmp_path / "scripts/renamed.json").exists()


async def test_reject_invalid_snapshot_before_writing(tmp_path):
    first = {"scripts/a.json": macro("a")}
    valid = package(first)
    tampered = gzip.decompress(valid).replace(
        sha256(macro("a")).hexdigest().encode(), b"0" * 64
    )
    for content in (
        gzip.compress(tampered),
        package({**first, "scripts/b.json": macro("b").replace(b"steps", b"points")}),
        package({**first, "scripts/../other.json": macro("b")}),
        package({**first, "scripts/b.json": macro("a")}),
    ):
        with pytest.raises(ValueError):
            await run(tmp_path, content)
    with pytest.raises(ValueError):
        await run(tmp_path, valid, digest="0" * 64)
    assert not (tmp_path / "scripts").exists()
    assert not (tmp_path / "other.json").exists()


def test_cancel_during_replacement_restores_original(tmp_path, monkeypatch):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    original = macro("a")
    target = scripts / "a.json"
    target.write_bytes(original)
    cache = tmp_path / "previous.gz"
    old = package({"scripts/a.json": original})
    cache.write_bytes(old)
    cache.with_suffix("").write_bytes(
        json.dumps({"scripts/a.json": sha256(original).hexdigest()}).encode()
    )
    new = package({"scripts/a.json": macro("a", 2), "scripts/b.json": macro("b")})
    cancelled = Event()
    replace = Path.replace

    def replace_and_cancel(source, dest):
        result = replace(source, dest)
        cancelled.set()
        return result

    monkeypatch.setattr(Path, "replace", replace_and_cancel)
    with pytest.raises(InterruptedError):
        sync._install(tmp_path, cache, new, True, cancelled)
    assert target.read_bytes() == original
    assert not (scripts / "b.json").exists()
    assert cache.read_bytes() == old
    assert not list(tmp_path.glob(".mas-scripts-*"))


async def test_cached_snapshot_repairs_empty_install_and_recovers_from_corruption(
    tmp_path,
):
    first = package({"scripts/a.json": macro("A")})
    await run(tmp_path, first)
    target = tmp_path / "scripts/a.json"
    target.unlink()
    assert await run(
        tmp_path, b"unexpected download", digest=sha256(first).hexdigest()
    ) == (1, 0, 0)
    assert target.read_bytes() == macro("A")
    cache = sync.script_install.record_path(tmp_path, "whimbox-scripts.json.gz")
    cache.write_bytes(b"damaged")
    second = package({"scripts/a.json": macro("A", 2)})
    assert await run(tmp_path, second) == (0, 1, 0)
    assert cache.read_bytes() == second
    cache.with_suffix("").write_bytes(b"{")
    target.write_bytes(macro("A", 100))
    await run(tmp_path, package({"scripts/a.json": macro("A", 3)}))
    assert target.read_bytes() == macro("A", 100)
