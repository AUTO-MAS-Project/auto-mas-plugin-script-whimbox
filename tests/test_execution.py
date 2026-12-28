"""Run real L3/L4 lifecycles with isolated process and upstream-file boundaries."""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from app.config import ConfigCollection
from app.models.task import TaskItem, TaskScriptItem, TaskUserItem
from app.services import script_install
from app.utils import UTC4

from whimbox_adapter.auto_proxy import AutoProxyTask
from whimbox_adapter.config import WhimboxConfig, WhimboxUserConfig
from whimbox_adapter.contracts import WhimboxRunEvent
from whimbox_adapter.manager import WhimboxManager


async def runtime(tmp_path, *, mode="AutoProxy"):
    scripts = ConfigCollection.build([WhimboxConfig])
    await scripts.activate()
    sid = scripts.add(
        WhimboxConfig,
        payload={
            "Info": {"RootPath": str(tmp_path)},
            "Run": {"UseAdmin": False, "RunTimesLimit": 1},
        },
    )
    await scripts.commit()
    config = scripts[sid]
    uid = config.users.add(
        WhimboxUserConfig, payload={"Info": {"Status": True, "RemainedDay": 5}}
    )
    await config.users.commit()
    root = TaskItem(info={"mode": mode})
    await root.activate()
    rid = root.scripts.add(
        TaskScriptItem,
        payload={
            "info": {"script_id": str(sid), "name": "Whimbox", "script_type": "Whimbox"}
        },
    )
    await root.scripts.commit()
    script = root.scripts[rid]
    user_id = script.users.add(
        TaskUserItem, payload={"info": {"user_id": str(uid), "name": "User"}}
    )
    await script.users.commit()
    await root.set_current_index(0)
    expander = WhimboxManager(script, config)
    return expander, script.users[user_id], config.users[uid]


@pytest.mark.parametrize(
    "mode, enabled", [("AutoProxy", False), ("ScriptConfig", True), ("AutoProxy", True)]
)
async def test_script_sync_is_batch_only_and_network_failure_is_nonfatal(
    tmp_path_factory, monkeypatch, mode, enabled
):
    from whimbox_adapter import manager

    expander, _, _ = await runtime(
        tmp_path_factory.mktemp("whimbox-install"), mode=mode
    )
    expander.script_config.updates.scripts_enabled = enabled
    await expander.script_config.commit()
    assert expander.script_config.updates.scripts_enabled == enabled
    assert not expander.script_config.updates.takeover_enabled
    monkeypatch.setattr(
        manager, "Notify", SimpleNamespace(push_proxy_result=AsyncMock())
    )

    async def offline(root):
        assert script_install.has_installation_access(root)
        raise TimeoutError

    monkeypatch.setattr(manager, "sync_scripts", offline)
    try:
        await expander.prepare()
        assert ("TimeoutError" in (expander.script_info.log or "")) == (
            enabled and mode == "AutoProxy"
        )
    finally:
        await expander.finish()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["success", "cancel", "full_counter", "after_script_error", "failed"]
)
async def test_proxy_result_or_cancel_restores_before_releasing_user_lock(
    tmp_path, tmp_path_factory, monkeypatch, case
):
    from auto_mas_core import History

    monkeypatch.setattr(History, "record", AsyncMock())
    cancel = case == "cancel"
    expander, user, config = await runtime(tmp_path_factory.mktemp("whimbox-install"))
    from whimbox_adapter import auto_proxy, manager

    monkeypatch.setattr(
        manager, "Notify", SimpleNamespace(push_proxy_result=AsyncMock())
    )
    monkeypatch.setattr(
        auto_proxy,
        "Notify",
        SimpleNamespace(push_statistics_report=AsyncMock(), send_notice=AsyncMock()),
    )
    monkeypatch.setattr(expander, "_prepare_update", AsyncMock())
    if case == "full_counter":
        config.data.proxy_times = 9999
        config.data.last_proxy_date = datetime.now(tz=UTC4)
        await config.commit()
    if case == "after_script_error":
        from app.services.common.custom_script import execute_script_task

        script_file = tmp_path_factory.mktemp("custom-script") / "after.cmd"
        script_file.write_text("exit 0")
        config.info.if_script_after_task = True
        config.info.script_after_task = script_file
        await config.commit()
        assert config.info.script_after_task == script_file

        async def inaccessible_script(path, task_name):
            # Network/permission failure in the actual executor's preflight.
            with patch.object(
                type(path), "is_file", side_effect=OSError("unavailable")
            ):
                return await execute_script_task(path, task_name)

        monkeypatch.setattr(auto_proxy, "execute_script_task", inaccessible_script)
    launcher = SimpleNamespace(
        spawn=AsyncMock(),
        terminate=AsyncMock(),
        is_running=AsyncMock(return_value=True),
    )
    if case == "failed":
        # 上游先发出失败结果，再自行退出。提前强杀会打断正常收尾。
        exited = asyncio.Event()

        async def stop_after_exit():
            assert exited.is_set(), "上游正在自行退出"

        launcher.is_running = AsyncMock(side_effect=lambda: not exited.is_set())
        launcher.terminate = stop_after_exit
    original = '{"original":true}'
    path = tmp_path / "upstream.json"
    path.write_text(original)
    entered = asyncio.Event()
    restored = []

    class Surface:
        def check_install(self):
            return None

        def snapshot_entry(self):
            pass

        def materialize_overrides(self, *args, **kwargs):
            path.write_text('{"overlay":true}')

        async def restore_pending_overlay(self, *, finishing_run=False):
            restored.append(config.is_locked)
            path.write_text(original)

    class Feed:
        latest_time = datetime.now()
        log_text = "一条龙任务完成: 任务结果如下：\n✅ daily\n任务结束，程序退出\n"
        if case == "failed":
            log_text = "一条龙任务完成: 网络超时\n任务结束，程序退出\n"

        def __init__(self, callback):
            self.callback = callback

        async def start(self, started):
            entered.set()
            if not cancel:
                # Also guards the terminal event arriving before start() returns.
                await self.callback(WhimboxRunEvent(text=self.log_text))
                if case == "failed":
                    asyncio.get_running_loop().call_later(0.05, exited.set)

        async def stop(self):
            pass

    worker = AutoProxyTask(
        expander,
        user,
        config,
        config_surface=Surface(),
        launcher=launcher,
        feed_factory=Feed,
    )
    monkeypatch.setattr(expander, "build_worker", lambda *args, device=None: worker)
    expander.start()
    await asyncio.wait_for(entered.wait(), 5)
    if cancel:
        await asyncio.wait_for(expander.stop(), 5)
    else:
        await asyncio.wait_for(expander.accomplish.wait(), 8)
    assert path.read_text() == original
    assert restored == [True]
    assert not config.is_locked
    assert expander.error is None
    if case == "failed":
        assert worker.error is None
        assert user.info.status == "异常"
        assert config.data.last_proxy_status == "失败"
        assert config.data.proxy_times == 0
        return
    launcher.terminate.assert_awaited_once()
    if case == "full_counter":
        assert worker.error is not None
        assert config.data.proxy_times == 9999
        assert user.info.status == "异常"
        return
    assert worker.error is None
    History.record.assert_awaited_once()
    assert user.info.status == ("已取消" if cancel else "完成")
    assert config.data.proxy_times == (0 if cancel else 1)
    assert config.info.remained_day == (5 if cancel else 4)
    if not cancel:
        assert config.data.last_proxy_date.date() == datetime.now(tz=UTC4).date()


@pytest.mark.asyncio
async def test_incremental_feed_commits_log_content_and_retains_partial_lines(
    tmp_path, tmp_path_factory
):
    from whimbox_adapter.tools.feed import LoguruFileFeed

    expander, user, config = await runtime(tmp_path_factory.mktemp("whimbox-install"))
    worker = AutoProxyTask(expander, user, config)
    await worker.prepare()
    await expander.script_info.set_current_index(0)
    worker.cur_user_log = await worker.add_log(datetime.now().astimezone())
    worker.feed = LoguruFileFeed(worker._on_run_event, lambda: tmp_path / "log.txt")
    changes = []
    committing = asyncio.Event()
    release = asyncio.Event()

    async def changed(_sender, event):
        changes.append((list(event.old_value), list(event.value)))
        if len(changes) == 1:
            committing.set()
            await release.wait()

    worker.cur_user_log.connect(changed, kind="set", group="info", field="content")
    now = datetime.now().astimezone()
    incoming = asyncio.create_task(worker.feed._on_log(["partial"], now))
    await asyncio.wait_for(committing.wait(), 2)
    # The real exit watcher can replay the same collected batch during commit.
    replay = asyncio.create_task(worker._evaluate_and_release(refresh_pending=True))
    await asyncio.sleep(0)
    release.set()
    await asyncio.wait_for(asyncio.gather(incoming, replay), 2)
    assert worker._log_consumed_lines == worker.feed.revision
    await worker.feed._on_log(["partial", " tail\n"], now)
    await worker.feed._on_log(["partial", " tail\n"], now)
    assert changes == [([], ["partial"]), (["partial"], ["partial tail\n"])]
    assert worker.cur_user_log.info.content == ["partial tail\n"]
    assert worker._log_consumed_lines == worker.feed.revision


@pytest.mark.parametrize("exit_watcher", [False, True])
async def test_terminal_log_batch_collects_failure_reasons(tmp_path, exit_watcher):
    from whimbox_adapter.tools.feed import LoguruFileFeed

    expander, user, config = await runtime(tmp_path)
    worker = AutoProxyTask(expander, user, config)
    await worker.prepare()
    await expander.script_info.set_current_index(0)
    now = datetime.now().astimezone()
    worker.cur_user_log = await worker.add_log(now)
    callback = (
        AsyncMock(side_effect=OSError()) if exit_watcher else worker._on_run_event
    )
    worker.feed = LoguruFileFeed(callback, lambda: tmp_path / "log.txt")

    def line(message):
        return f"{now:%Y-%m-%d %H:%M:%S}.000 | INFO | main - {message}\n"

    batch = [
        line("开始任务"),
        line("❌ 登录失败"),
        line("🛑 网络超时"),
        line("❌ 登录失败"),
        line("❌ 正在挖掘，无法收获"),
        line("一条龙任务完成: 任务结果如下："),
        "❌ 某个任务未完成\n",
        line("任务结束，程序退出"),
    ]
    if exit_watcher:
        with pytest.raises(OSError):
            await worker.feed._on_log(batch, now)
        await worker._evaluate_and_release(refresh_pending=True)
    else:
        first_part, rest = batch[1].split("录", 1)
        await worker.feed._on_log([batch[0], first_part], now)
        batch = [batch[0], first_part, "录" + rest, *batch[2:]]
        await worker.feed._on_log(batch, now)
    assert worker.wait_event.is_set()
    assert worker.cur_user_log.info.status == "Success!"
    assert worker.failure_notes == ["❌ 登录失败", "🛑 网络超时"]


@pytest.mark.parametrize("late_child", [False, True])
@pytest.mark.parametrize("denied", [False, True])
async def test_failed_tree_stop_reserves_install_after_parent_exits(
    tmp_path, monkeypatch, late_child, denied
):
    from app.utils.common.process import operations

    from whimbox_adapter.tools import launcher

    embedded = launcher.EmbeddedPythonLauncher(tmp_path, use_admin=False)
    monkeypatch.setattr(embedded.process_manager, "open_process", AsyncMock())
    monkeypatch.setattr(embedded.process_manager, "kill", AsyncMock())
    monkeypatch.setattr(script_install, "_pending_processes", {})
    # 父进程退出后，按 Python 路径复查找不到仍在写配置的辅助进程。
    child = SimpleNamespace(
        pid=8202,
        as_dict=lambda attrs: {
            "name": "helper.exe",
            "exe": str(tmp_path / "helper.exe"),
        },
        is_running=lambda: True,
    )
    children = [] if late_child else [child]
    parent = SimpleNamespace(
        pid=8201,
        as_dict=lambda attrs: {"name": "python.exe", "exe": str(embedded.python_exe)},
        children=lambda recursive: children.copy(),
        is_running=lambda: parent in running,
    )
    running = [parent, *children]

    async def fail_stop(pid, *, kill_tree):
        assert pid == parent.pid and kill_tree
        if late_child:
            children.append(child)
            running.append(child)
        running.remove(parent)
        if denied:
            raise PermissionError()
        return False

    monkeypatch.setattr(operations.psutil, "process_iter", lambda: iter(running))
    monkeypatch.setattr(operations, "restricted_session", lambda: None)
    monkeypatch.setattr(operations, "kill_process_by_pid", fail_stop)
    await embedded.spawn()
    with pytest.raises(launcher.ProcessCleanupUnconfirmed):
        await embedded.terminate()
    assert running == [child]
    assert await launcher.process_tools.is_process_stopped(embedded.python_exe)
    with pytest.raises(script_install.InstallUnsafeError):
        script_install.assert_no_pending_process(tmp_path)


async def test_unconfirmed_stop_preserves_overlay_and_reserves_install(
    tmp_path_factory, monkeypatch
):
    from whimbox_adapter import manager
    from whimbox_adapter.tools import launcher
    from whimbox_adapter.tools.upstream import WheelAssetsConfigSurface

    root = tmp_path_factory.mktemp("whimbox-install")
    expander, user, config = await runtime(root)
    expander.script_config.run.run_times_limit = 2
    await expander.script_config.commit()
    monkeypatch.setattr(expander, "_prepare_update", AsyncMock())
    monkeypatch.setattr(
        manager, "Notify", SimpleNamespace(push_proxy_result=AsyncMock())
    )
    # The production reservation intentionally survives until the host exits.
    retained = {}
    monkeypatch.setattr(script_install, "_deferred_locks", retained)
    monkeypatch.setattr(script_install, "_pending_processes", {})

    surface = WheelAssetsConfigSurface(root)
    original = {"OneDragon": {"auto_close_game": {"value": "false"}}}
    surface.config_path.parent.mkdir()
    surface.config_path.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(surface, "check_install", lambda: None)
    monkeypatch.setattr(surface, "_read_template_only", lambda: original)

    class Feed:
        latest_time = datetime.now()
        log_text = "一条龙任务完成: 网络超时\n任务结束，程序退出\n"

        def __init__(self, callback):
            self.callback = callback

        async def start(self, started):
            await self.callback(WhimboxRunEvent(text=self.log_text))

        async def stop(self):
            pass

    process = launcher.EmbeddedPythonLauncher(root, use_admin=False)
    monkeypatch.setattr(process.process_manager, "open_process", AsyncMock())
    monkeypatch.setattr(
        process.process_manager, "kill", AsyncMock(side_effect=PermissionError())
    )
    monkeypatch.setattr(
        launcher.process_tools, "kill_process", AsyncMock(return_value=False)
    )
    monkeypatch.setattr(
        launcher.process_tools, "is_process_stopped", AsyncMock(return_value=False)
    )
    worker = AutoProxyTask(
        expander,
        user,
        config,
        config_surface=surface,
        launcher=process,
        feed_factory=Feed,
    )
    monkeypatch.setattr(worker, "run_user_scripts_after", AsyncMock())
    monkeypatch.setattr(manager, "AutoProxyTask", lambda *_, device=None: worker)

    try:
        await asyncio.wait_for(expander.run(), 5)
        assert user.info.status == "异常"
        assert not config.is_locked
        process.process_manager.open_process.assert_awaited_once()
        worker.run_user_scripts_after.assert_not_awaited()
        assert (
            json.loads(surface.config_path.read_text(encoding="utf-8"))["OneDragon"][
                "auto_close_game"
            ]["value"]
            == "true"
        )
        assert [
            json.loads(path.read_bytes())
            for path in surface.backup_root().glob("*/config.json")
        ] == [original]
        with pytest.raises(script_install.InstallUnsafeError):
            expander.build_worker(user, config)
        with pytest.raises(script_install.InstallUnsafeError):
            with manager.installation_access(root):
                pytest.fail(
                    "The shared installation became available while its writer is unconfirmed"
                )
        assert retained
    finally:
        for handles in retained.values():
            for handle in handles:
                script_install._release_access(handle)


@pytest.mark.asyncio
async def test_native_gui_start_failure_remains_failure(tmp_path_factory, monkeypatch):
    from whimbox_adapter import config_session

    expander, user, config = await runtime(
        tmp_path_factory.mktemp("whimbox-install"), mode="ScriptConfig"
    )
    worker = config_session.ScriptConfigTask(expander, user, config)
    monkeypatch.setattr(
        worker.process_manager,
        "open_process",
        AsyncMock(side_effect=OSError("launch failed")),
    )
    monkeypatch.setattr(worker, "_kill_processes", AsyncMock())
    monkeypatch.setattr(config_session.Publisher, "send", AsyncMock())
    await worker.run()
    assert isinstance(worker.error, OSError)
    assert user.info.status == "异常"
    worker._kill_processes.assert_awaited_once()


@pytest.mark.parametrize("had_original", [True, False])
async def test_failed_restore_blocks_reuse_until_recovered(
    tmp_path_factory, monkeypatch, had_original
):
    from whimbox_adapter import manager
    from whimbox_adapter.tools import upstream

    root = tmp_path_factory.mktemp("whimbox-install")
    expander, user, config = await runtime(root)
    surface = upstream.WheelAssetsConfigSurface(root)
    path = surface.config_path
    baseline = b'{ "OneDragon": {"auto_close_game": {"value": "false"}} }\r\n'
    path.parent.mkdir()
    if had_original:
        path.write_bytes(baseline)
    monkeypatch.setattr(surface, "check_install", lambda: None)
    monkeypatch.setattr(surface, "_read_template_only", lambda: json.loads(baseline))
    monkeypatch.setattr(
        upstream.process_tools, "is_process_stopped", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        manager, "Notify", SimpleNamespace(push_proxy_result=AsyncMock())
    )
    monkeypatch.setattr(expander, "_prepare_update", AsyncMock())

    log_text = "一条龙任务完成: 任务结果如下：\n✅ daily\n任务结束，程序退出\n"

    def feed_factory(callback):
        async def start(_started):
            await callback(WhimboxRunEvent(text=log_text))

        return SimpleNamespace(
            start=start, stop=AsyncMock(), latest_time=datetime.now(), log_text=log_text
        )

    # Simulate a config file that cannot be replaced or deleted after the process exits.
    locked = False

    async def terminate():
        nonlocal locked
        # The upstream process can change the overlay during a normal run.
        current = json.loads(path.read_bytes())
        current["RunState"] = {"written_by_whimbox": True}
        path.write_text(json.dumps(current), encoding="utf-8")
        locked = True

    original_write = upstream.atomic_write
    original_unlink = type(path).unlink

    def write(target, content):
        if target == path and locked:
            raise PermissionError("config file is locked")
        original_write(target, content)

    def unlink(target, *args, **kwargs):
        if target == path and locked:
            raise PermissionError("config file is locked")
        original_unlink(target, *args, **kwargs)

    monkeypatch.setattr(upstream, "atomic_write", write)
    monkeypatch.setattr(type(path), "unlink", unlink)
    worker = AutoProxyTask(
        expander,
        user,
        config,
        config_surface=surface,
        launcher=SimpleNamespace(
            spawn=AsyncMock(),
            terminate=terminate,
            is_running=AsyncMock(return_value=True),
        ),
        feed_factory=feed_factory,
    )
    monkeypatch.setattr(worker, "run_user_scripts_after", AsyncMock())
    monkeypatch.setattr(manager, "AutoProxyTask", lambda *_, device=None: worker)

    await asyncio.wait_for(expander.run(), 8)
    assert user.info.status == "异常"
    assert config.data.proxy_times == 0
    worker.run_user_scripts_after.assert_not_awaited()
    assert (
        json.loads(path.read_bytes())["OneDragon"]["auto_close_game"]["value"] == "true"
    )
    with pytest.raises(script_install.InstallUnsafeError):
        expander.build_worker(user, config)

    # A newly created manager must use recovery data from disk.
    retry = WhimboxManager(expander.script_info, expander.script_config)
    monkeypatch.setattr(retry, "_prepare_update", AsyncMock())
    try:
        with pytest.raises(script_install.InstallUnsafeError):
            await retry.prepare()
        retry._prepare_update.assert_not_awaited()
    finally:
        await retry.finish()

    locked = False
    last_overlay = path.read_bytes()
    manual_edit = b'{"changed": true}'
    path.write_bytes(manual_edit)
    retry = WhimboxManager(expander.script_info, expander.script_config)
    try:
        with pytest.raises(script_install.InstallUnsafeError):
            await retry.prepare()
        assert path.read_bytes() == manual_edit
    finally:
        await retry.finish()

    path.write_bytes(last_overlay)
    next_run = WhimboxManager(expander.script_info, expander.script_config)
    monkeypatch.setattr(next_run, "_prepare_update", AsyncMock())
    try:
        await next_run.prepare()
        next_run._prepare_update.assert_awaited_once()
        if had_original:
            assert path.read_bytes() == baseline
        else:
            assert not path.exists()
        assert not surface.has_pending_overlay()
    finally:
        await next_run.finish()


@pytest.mark.parametrize(
    "executable", ["whimbox_app.exe", "python-embedded/python.exe"]
)
async def test_cross_session_occupancy_defers_restore_without_terminating_other_session(
    tmp_path, monkeypatch, executable
):
    from app.utils.common.process import operations, session

    from whimbox_adapter.tools import launcher, upstream

    root = tmp_path / "whimbox"
    surface = upstream.WheelAssetsConfigSurface(root)
    surface.config_path.parent.mkdir(parents=True)
    baseline = b'{"OneDragon":{"auto_close_game":{"value":"false"}}}'
    surface.config_path.write_bytes(baseline)
    monkeypatch.setattr(surface, "_read_template_only", lambda: json.loads(baseline))
    surface.materialize_overrides({}, {}, run_all_accounts=False)

    # This installation is still open in the main desktop, not the worker session.
    parent_pid = 8201
    parent_exe = root / executable
    candidate = SimpleNamespace(pid=parent_pid)
    candidates = [(candidate, {"name": parent_exe.name, "exe": str(parent_exe)})]
    monkeypatch.setattr(operations, "iter_process_info", lambda _: iter(candidates))
    monkeypatch.setattr(operations, "restricted_session", lambda: 2)
    monkeypatch.setattr(session, "process_session", lambda pid: {parent_pid: 1}[pid])
    kill_by_pid = AsyncMock(return_value=True)
    monkeypatch.setattr(operations, "kill_process_by_pid", kill_by_pid)

    # Use the actual launcher cleanup for the worker's tracked process, without
    # starting an OS process. Only the following shared-config check is unscoped.
    embedded = launcher.EmbeddedPythonLauncher(root, use_admin=False)
    monkeypatch.setattr(embedded.process_manager, "open_process", AsyncMock())
    monkeypatch.setattr(embedded.process_manager, "kill", AsyncMock())
    await embedded.spawn()
    await embedded.terminate()
    assert await launcher.process_tools.is_process_stopped(parent_exe)

    edited = b'{"saved_by_other_session":true}'
    surface.config_path.write_bytes(edited)
    journal = surface._overlay_journal.read_bytes()
    with pytest.raises(script_install.InstallUnsafeError) as blocked:
        await surface.restore_pending_overlay(finishing_run=True)
    assert str(blocked.value) == upstream.messages()["configError.pending"]
    assert surface.config_path.read_bytes() == edited
    assert surface._overlay_journal.read_bytes() == journal
    kill_by_pid.assert_not_awaited()

    # A same-name process from a different installation must not block restore.
    different_exe = tmp_path / "other-install" / executable
    candidates[:] = [
        (candidate, {"name": different_exe.name, "exe": str(different_exe)})
    ]
    await surface.restore_pending_overlay(finishing_run=True)
    assert surface.config_path.read_bytes() == baseline
    assert not surface.has_pending_overlay()
    kill_by_pid.assert_not_awaited()


@pytest.fixture
def energy_config(tmp_path):
    from whimbox_adapter.tools import upstream

    surface = upstream.WheelAssetsConfigSurface(tmp_path)
    surface.assets_dir.mkdir(parents=True)
    surface.config_path.parent.mkdir()
    items = [
        {
            "id": "weekly",
            "type": "weekly",
            "target": ["A"],
            "enabled": True,
            "count": 1,
        },
        {
            "id": "monster",
            "type": "monster",
            "target": "M",
            "enabled": True,
            "count": 1,
        },
        {"id": "zhaoxi", "type": "zhaoxi", "target": "", "enabled": True, "count": 1},
    ]
    template = {
        "OneDragon": {
            "realm_target": {"value": ["B"]},
            "auto_close_game": {"value": []},
        },
        "OneDragonDefaultSteps": {
            "step_dig": {"value": "true"},
            "step_energy_allocation": {"value": "true"},
        },
        "OneDragonEnergyAllocation": {
            "items": {"value": items},
            "double_priority": {"value": "true"},
            "material_cost": {"value": "most"},
            "default_monster": {"value": "M"},
            "default_bless": {"value": "B"},
        },
        "OneDragonCustomSteps": {"items": {"value": []}},
        "OneDragonPostCustomSteps": {"items": {"value": []}},
    }
    choices = {
        "realm_target": ["A", "B"],
        "monster_target": ["M", "无畏心芒"],
        "bless_target": ["B"],
        "jihua_target": ["C"],
    }
    for file, data in (
        ("default_config.json", template),
        ("setting_options.json", choices),
        ("material.json", {}),
    ):
        (surface.assets_dir / file).write_text(json.dumps(data))
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "demo.json").write_text(
        json.dumps({"info": {"name": "macro-A", "type": "宏"}})
    )
    items[0]["target"] = ["B"]
    template["OneDragonDefaultSteps"]["step_dig"]["value"] = "false"
    template["OneDragonCustomSteps"]["items"]["value"] = [
        {"id": "old", "type": "macro", "script_name": "old", "enabled": True}
    ]
    original = json.dumps(template).encode()
    surface.config_path.write_bytes(original)
    return surface, items, original


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en-US", "无畏心芒 (Fearless Radiance Trial) allows up to 3 runs."),
        ("zh-CN", "无畏心芒最多挑战 3 次"),
    ],
)
def test_energy_limit_uses_interface_language(energy_config, language, expected):
    from auto_mas_core import Config

    (Config.config_path / "frontend_config.json").write_text(
        json.dumps({"language": language}), encoding="utf-8"
    )
    surface, items, original = energy_config
    items.append(
        {
            "id": "limit",
            "type": "monster",
            "target": "无畏心芒",
            "count": 4,
            "enabled": True,
        }
    )
    with pytest.raises(ValueError) as error:
        surface.materialize_overrides(
            {}, {"OneDragonEnergyAllocation.items": items}, run_all_accounts=False
        )
    assert str(error.value) == expected
    assert surface.config_path.read_bytes() == original


@pytest.mark.parametrize(
    "bad_item",
    [
        {"id": " weekly "},  # 上游去空格后与周本冲突，整份清单会被替换为默认值。
        {"id": " "},
        {"type": []},
        {"target": "gone"},
        {"count": True},
        {"count": 0},
        {"count": 100},
        {"enabled": "false"},
        {"type": "monster", "target": "无畏心芒", "count": 4},
    ],
)
def test_invalid_energy_plan_never_reaches_disk(energy_config, bad_item):
    surface, items, original = energy_config
    items.append(
        {
            "id": "extra",
            "enabled": True,
            "type": "material",
            "target": "C",
            "count": 1,
            **bad_item,
        }
    )
    with pytest.raises(ValueError):
        surface.materialize_overrides(
            {}, {"OneDragonEnergyAllocation.items": items}, run_all_accounts=False
        )
    assert surface.config_path.read_bytes() == original
    assert not surface.has_pending_overlay()


@pytest.mark.parametrize(
    "field, value",
    [
        ("double_priority", "false"),
        ("default_monster", "removed"),
        ("default_bless", None),
        ("material_cost", "removed"),
    ],
)
def test_invalid_energy_override_rejected_even_if_disabled(energy_config, field, value):
    surface, _, original = energy_config
    with pytest.raises(ValueError):
        surface.materialize_overrides(
            {"step_energy_allocation": False},
            {f"OneDragonEnergyAllocation.{field}": value},
            run_all_accounts=False,
        )
    assert surface.config_path.read_bytes() == original
    assert not surface.has_pending_overlay()


def test_energy_toggle_string_does_not_enable_a_disabled_step(energy_config):
    surface, _, original = energy_config
    with pytest.raises(ValueError):
        surface.materialize_overrides(
            {"step_energy_allocation": "false"}, {}, run_all_accounts=False
        )
    assert surface.config_path.read_bytes() == original
    assert not surface.has_pending_overlay()


def test_invalid_native_ids_are_rejected_in_catalog(energy_config):
    surface, items, original = energy_config
    data = json.loads(original)
    items.extend([dict(items[1], id="run"), dict(items[1], id="run ")])
    data["OneDragonEnergyAllocation"]["items"]["value"] = items
    surface.config_path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="ID"):
        surface.read_catalog()


async def test_energy_and_flow_use_native_values_and_restore(
    energy_config, monkeypatch
):
    from whimbox_adapter.tools import upstream

    surface, items, original = energy_config
    catalog = surface.read_catalog()
    assert not catalog.steps[0].enabled
    assert not catalog.options
    assert catalog.energy["values"]["items"][0]["target"] == ["B"]
    assert catalog.scripts["macro"] == ["macro-A"]
    flow = [
        {"id": "custom1", "type": "macro", "script_name": "macro-A", "enabled": True}
    ]
    items[0]["enabled"] = False
    overrides = {
        "OneDragonEnergyAllocation.items": items,
        "OneDragonEnergyAllocation.double_priority": False,
        "OneDragonPostCustomSteps.items": flow,
    }
    surface.materialize_overrides({}, overrides, run_all_accounts=False)
    actual = json.loads(surface.config_path.read_bytes())
    assert actual["OneDragonEnergyAllocation"]["items"]["value"] == items
    assert actual["OneDragonEnergyAllocation"]["double_priority"]["value"] == "false"
    assert actual["OneDragonPostCustomSteps"]["items"]["value"] == flow
    assert actual["OneDragon"]["auto_close_game"]["value"] == ["关闭游戏"]
    assert surface.read_catalog().energy["values"]["items"][0]["enabled"]
    monkeypatch.setattr(
        upstream.process_tools, "is_process_stopped", AsyncMock(return_value=True)
    )
    await surface.restore_pending_overlay()
    assert surface.config_path.read_bytes() == original
    surface.materialize_overrides(
        {}, {"OneDragonPostCustomSteps.items": []}, run_all_accounts=False
    )
    assert (
        json.loads(surface.config_path.read_bytes())["OneDragonCustomSteps"]["items"][
            "value"
        ]
        == []
    )
    await surface.restore_pending_overlay()
    assert surface.config_path.read_bytes() == original
    items[0]["target"] = ["gone"]
    with pytest.raises(ValueError) as error:
        surface.materialize_overrides({}, overrides, run_all_accounts=False)
    assert str(error.value) == upstream.messages()["energy.invalidWeekly"]
    assert surface.config_path.read_bytes() == original
    assert not surface.has_pending_overlay()
