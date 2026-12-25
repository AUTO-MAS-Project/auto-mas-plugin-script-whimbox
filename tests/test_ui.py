"""验证宿主的编辑块契约、奇想盒原生前端产物和 wheel 分发。"""

import json
import os
import re
import subprocess
from email.parser import BytesParser
from pathlib import Path
from shutil import copy2, copytree
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from app.api import plugin_router
from app.api._config_editors import config_editor_context
from app.config import ConfigCollection, config_manager
from app.config.errors import ConfigAggregateError
from app.core import Config, Plugin
from app.core.i18n import I18nManager
from app.models.config import PluginRecord, PluginRegistryCollection
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.types import PluginState
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import whimbox_adapter
from whimbox_adapter.config import WhimboxConfig
from whimbox_adapter.plugin import Plugin as Adapter
from whimbox_adapter.tools.upstream import (
    APP_EXE_NAME,
    MATERIAL_FILE,
    OPTIONS_SECTION,
    REL_ASSETS_DIR,
    REL_PYTHON_EXE,
    REL_SITE_PACKAGES,
    SETTING_OPTIONS_FILE,
    STEPS_SECTION,
    TEMPLATE_FILE,
)

NAME = "whimbox_adapter"
SOURCE = Path(__file__).resolve().parents[1]
PACKAGE = Path(whimbox_adapter.__file__).resolve().parent
UI = PACKAGE / "ui"
LOCALES = ("zh-CN", "zh-TW", "en-US", "ja-JP", "de-DE", "sv-SE")


async def test_blocks_catalog_and_mounted_assets(monkeypatch, tmp_path_factory):
    scripts = ConfigCollection.build([WhimboxConfig])
    await scripts.activate()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setitem(config_manager._collections, "ScriptConfig", scripts)
    registry = PluginRegistryCollection.build()
    await registry.activate()
    record_uid = registry.add(
        PluginRecord,
        payload={"info": {"plugin_name": NAME, "state": PluginState.ENABLED}},
    )
    await registry.commit()
    monkeypatch.setattr(Config, "plugin_registry", registry)
    record = registry[record_uid]
    record._plugin_cls = Adapter
    monkeypatch.setattr(Plugin, "script_types", {record.uid: Adapter.decl})
    gate = CallGate()
    monkeypatch.setitem(Plugin._calls, record.uid, gate)
    frontend = MountedFrontend.load(PACKAGE, NAME, "Whimbox", None, gate)
    assert frontend is not None
    assert not frontend.diagnostics
    assert [binding.model_dump(exclude_none=True) for binding in frontend.bindings] == [
        {"surface": "user", "page": "user", "scriptType": "Whimbox"},
        {"surface": "script", "page": "script", "scriptType": "Whimbox"},
    ]

    page_info = frontend.pages["user"]["web"]
    assert page_info.panelApi == 2
    assert page_info.entry is None
    assert page_info.styles == ["basic-info.css", "tasks.css"]
    assert {k: v.entry for k, v in page_info.components.items()} == {
        "whimbox_adapter:basic-info": "basic-info.js",
        "whimbox_adapter:tasks": "tasks.js",
    }
    assert [node.use for node in page_info.blueprint] == [
        "whimbox_adapter:basic-info",
        "whimbox_adapter:tasks",
        "script-hooks",
        "notify",
        "webhooks",
        "config-restore",
    ]

    monkeypatch.setattr(Plugin, "http", HttpRegistry())
    mount = Plugin.http.mount(NAME, [], frontend=frontend)

    app = FastAPI()
    app.include_router(plugin_router)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        assets = f"{mount.prefix}/ui/{frontend.revision}"
        for page in ("basic-info", "tasks", "script"):
            js_resp = await client.get(f"{assets}/{page}.js")
            assert js_resp.status_code == 200
            assert js_resp.headers["Content-Type"].startswith("text/javascript")
            assert "__AUTO_MAS_PLUGIN_MODULE__" in js_resp.text
            assert "__AUTO_MAS_HOST__" in js_resp.text

            css_resp = await client.get(f"{assets}/{page}.css")
            assert css_resp.status_code == 200
            assert css_resp.headers["Content-Type"].startswith("text/css")

        assert (await client.get(f"{assets}/tasks.html")).status_code == 404

    await Adapter().pre_enable()
    script_uid, script = await Config.add_script("Whimbox")
    script_id = str(script_uid)
    ui = config_editor_context(script)
    assert ui.frontendSurfaces["script"] == frontend.surface_mount(
        name=NAME, page="script"
    )
    assert not ui.backupTargets and not script._get_ui_hints().get("action")

    user_uid, user = await Config.add_user(script_id)
    user_id = str(user_uid)
    _, documents = await Config.get_user(script_id, user_id)
    ui = config_editor_context(user)
    assert ui.frontendSurfaces == {
        "user": frontend.surface_mount(name=NAME, page="user")
    }
    assert [(pool.key, pool.kind) for pool in ui.backupTargets] == [
        ("mas", "user"),
        ("native", "script"),
    ]
    assert "ScriptConfig" in user.info.supported_modes
    assert all(
        hint["field"] != "edit_native"
        for hint in user._get_ui_hints().get("action", [])
    )
    assert {
        hint["field"]: hint["editable"] for hint in user._get_ui_hints()["task"]
    } == {
        "catalog": False,
        "tasks": True,
        "options": True,
    }
    assert json.loads(documents[user_id]["task"]["catalog"])["error"]

    root = tmp_path_factory.mktemp("whimbox-install")
    upstream = root / REL_SITE_PACKAGES / REL_ASSETS_DIR
    upstream.mkdir(parents=True)
    (root / APP_EXE_NAME).touch()
    (root / REL_PYTHON_EXE).touch()
    (root / REL_SITE_PACKAGES / "whimbox-3.3.3.dist-info").mkdir()
    for filename, payload in {
        TEMPLATE_FILE: {
            STEPS_SECTION: {"daily": {"description": "Daily"}},
            OPTIONS_SECTION: {"target": {"description": "Target", "value": "a"}},
        },
        SETTING_OPTIONS_FILE: {"target": ["a", "b"]},
        MATERIAL_FILE: {},
    }.items():
        (upstream / filename).write_text(json.dumps(payload), encoding="utf-8")
    await Config.update_script(script_id, {"info": {"root_path": str(root)}})
    _, script_documents = await Config.get_script(script_id)
    assert script_documents[script_id]["info"]["upstream_version"] == "3.3.3"
    assert (
        "upstream_version"
        not in script.model_dump(context={"audience": "persist"})["info"]
    )
    invalid = tmp_path_factory.mktemp("missing-whimbox-executable")
    with pytest.raises(ConfigAggregateError, match=APP_EXE_NAME):
        await Config.update_script(script_id, {"info": {"root_path": str(invalid)}})
    assert script.info.root_path == root
    await Config.update_user(script_id, user_id, {"task": {"tasks": '{"daily":false}'}})
    _, documents = await Config.get_user(script_id, user_id)
    task = documents[user_id]["task"]
    assert json.loads(task["tasks"]) == {"daily": False}
    catalog = json.loads(task["catalog"])
    assert "error" not in catalog, catalog
    assert catalog["steps"][0]["key"] == "daily"
    assert catalog["options"][0]["options"] == ["a", "b"]
    assert "catalog" not in user.model_dump(context={"audience": "persist"})["task"]


async def test_panel_javascript_and_catalog_alignment():
    for path in sorted(UI.glob("*.js")):
        subprocess.run(["node", "--check", str(path)], check=True)
    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({NAME: PACKAGE})
    available, _ = await manager.get_locales()
    assert {"zh-CN", "en-US", "ja-JP"} <= set(available)
    source_fields = None
    for locale in LOCALES:
        catalog = json.loads(
            (PACKAGE / "i18n" / f"{locale}.json").read_text(encoding="utf-8")
        )
        assert all(
            key.startswith("plugins.whimbox_adapter.") and value
            for key, value in catalog.items()
        )
        fields = {
            key: sorted(re.findall(r"\{(\w+)\}", value))
            for key, value in catalog.items()
        }
        if source_fields is None:
            source_fields = fields
        else:
            assert fields == source_fields, locale
        # 同为 dev3，工作流固定的宿主只有三语。文件和占位符仍全量核对。
        if locale not in available:
            continue
        messages, _ = await manager.get_messages(locale)
        plugin = messages["plugins"][NAME]
        assert (
            plugin["user"]["config"]["info"]["script_hooks"]["label"]
            == catalog["plugins.whimbox_adapter.user.config.info.script_hooks.label"]
        )
        assert (
            plugin["panel"]["tasks"]["title"]
            == catalog["plugins.whimbox_adapter.panel.tasks.title"]
        )
        assert (
            plugin["config"]["info"]["mode"]["options"]["native"]
            == catalog["plugins.whimbox_adapter.config.info.mode.options.native"]
        )


@pytest.mark.parametrize("locale", LOCALES)
def test_backend_text_preserves_report_and_account_values(locale):
    from whimbox_adapter.config import WhimboxUserConfig
    from whimbox_adapter.notifications import build_statistics_payload

    (Config.config_path / "frontend_config.json").write_text(
        json.dumps({"language": locale}), encoding="utf8"
    )
    user = WhimboxUserConfig.model_validate(
        {"info": {"notes": "Alice {1}", "remained_day": 0}}
    )
    tags = user.getTags()
    catalog = json.loads(
        (PACKAGE / "i18n" / f"{locale}.json").read_text(encoding="utf-8")
    )
    assert tags[0]["text"] == catalog["plugins.whimbox_adapter.tags.pending"]
    assert tags[1]["text"] == catalog["plugins.whimbox_adapter.tags.days"].format(
        days=0
    )
    assert tags[2]["text"].endswith("Alice {1}")
    payload = build_statistics_payload(
        title="report",
        message=dict(
            user_info="<b>Alice</b>",
            start_time="08:00",
            end_time="08:30",
            user_result="OK",
            result_block="任务结果如下：\n✅ 原文",
            failure_notes=["❌ <script>"],
        ),
    )
    assert catalog["plugins.whimbox_adapter.report.reasons"] in payload.text
    assert "✅ 原文" in payload.text and "❌ <script>" in payload.text
    if locale != "zh-CN":
        assert isinstance(payload.html, str) and "&lt;script&gt;" in payload.html
        assert "<b>Alice</b>" not in payload.html


def test_task_panel_option_drafts():
    subprocess.run(
        ["node", str(SOURCE / "tests/task_ui.test.cjs"), str(UI / "tasks.js")],
        check=True,
    )


def _check_market_metadata(archive):
    [path] = [p for p in archive.namelist() if p.endswith(".dist-info/METADATA")]
    info = BytesParser().parsebytes(archive.read(path))
    for item in info.get_all("Project-URL", []):
        _, url = item.split(",", 1)
        parsed = urlsplit(url.strip())
        assert parsed.scheme in {"https", "http"} and parsed.netloc
    body = info.get_payload(decode=True).decode("utf-8")
    match = re.match(r"^\s*<!--\s*auto-mas:i18n\s+(.*?)\s*-->", body, re.DOTALL)
    assert match, "wheel 缺少插件市场多语言展示声明"
    display = json.loads(match[1])
    for locale in ("zh_CN", "en", "ja"):
        for field in ("display_name_i18n", "description_i18n"):
            value = display[field].get(locale)
            assert isinstance(value, str) and value.strip(), (field, locale)
        tags = display["tags_i18n"].get(locale)
        assert (
            isinstance(tags, list)
            and tags
            and all(isinstance(tag, str) and tag.strip() for tag in tags)
        ), locale


def test_wheel_contains_ui_and_locales(monkeypatch, tmp_path):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        [wheel] = (SOURCE / "dist").glob("*.whl")
        assert not PACKAGE.is_relative_to(SOURCE / "src")
    else:
        from setuptools.build_meta import build_wheel

        root = tmp_path
        sources = root / "sources"
        sources.mkdir()
        for filename in (
            "pyproject.toml",
            "README.md",
            "LICENSE",
            "MANIFEST.in",
            "CHANGELOG.md",
        ):
            copy2(SOURCE / filename, sources)
        copytree(SOURCE / "src" / NAME, sources / "src" / NAME)
        with monkeypatch.context() as patch:
            patch.chdir(sources)
            wheel = root / build_wheel(str(root))
    with ZipFile(wheel) as archive:
        _check_market_metadata(archive)
        names = set(archive.namelist())
        required = {
            f"{NAME}/ui/manifest.json",
            f"{NAME}/ui/basic-info.js",
            f"{NAME}/ui/basic-info.css",
            f"{NAME}/ui/tasks.js",
            f"{NAME}/ui/tasks.css",
            *(f"{NAME}/i18n/{locale}.json" for locale in LOCALES),
        }
        assert required <= names
        assert f"{NAME}/ui/tasks.html" not in names
