from __future__ import annotations

from typing import Any

import pytest

from noverlib import MenuClick, MenuPlace, NoverPlugin, hook_group, java, menu, on, xposed
from noverlib.xposed import MethodRef


def test_group_pause_skips_only_its_own_handlers() -> None:
    class GroupedPlugin(NoverPlugin):
        calls: list[str]

        def __init__(self) -> None:
            self.calls = []
            super().__init__()

        @hook_group("privacy")
        @on.update("TL_group")
        def private(self, event: Any) -> None:
            del event
            self.calls.append("privacy")

        @on.update("TL_group")
        def common(self, event: Any) -> None:
            del event
            self.calls.append("default")

    plugin = GroupedPlugin()
    plugin.on_plugin_load()

    assert plugin.disable_group("privacy") is True
    assert plugin.disable_group("privacy") is False
    plugin.on_update_hook("TL_group", 0, object())

    assert plugin.calls == ["default"]
    statuses = {item.name: item for item in plugin.handler_status()}
    assert statuses["private"].group == "privacy"
    assert statuses["private"].group_enabled is False
    assert statuses["private"].disabled is False
    assert statuses["private"].skipped == 1

    assert plugin.enable_group("privacy") is True
    plugin.on_update_hook("TL_group", 0, object())
    assert plugin.calls == ["default", "privacy", "default"]


def test_group_status_combines_every_handler_in_the_group() -> None:
    class GroupedPlugin(NoverPlugin):
        @hook_group("messages")
        @on.request("TL_one")
        def first(self, event: Any) -> None:
            del event

        @on.request("TL_two")
        @hook_group("messages")
        def second(self, event: Any) -> None:
            del event

    plugin = GroupedPlugin()
    plugin.on_plugin_load()
    plugin.pre_request_hook("TL_one", 0, object())

    status = plugin.group_status("messages")

    assert len(status) == 1
    assert status[0].handlers == 2
    assert status[0].active_handlers == 2
    assert status[0].calls == 1
    assert status[0].enabled is True
    assert plugin.group_status("missing") == ()


def test_group_resume_does_not_resurrect_failed_handler_without_permission() -> None:
    class BrokenPlugin(NoverPlugin):
        @hook_group("unstable")
        @on.update("TL_boom", max_errors=1)
        def broken(self, event: Any) -> None:
            del event
            raise RuntimeError("boom")

    plugin = BrokenPlugin()
    plugin.on_plugin_load()
    plugin.on_update_hook("TL_boom", 0, object())
    assert plugin.handler_status()[0].disabled is True

    assert plugin.disable_group("unstable") is True
    assert plugin.enable_group("unstable") is True
    assert plugin.handler_status()[0].disabled is True

    assert plugin.enable_group("unstable", reset_handlers=True) is True
    assert plugin.handler_status()[0].disabled is False


def test_unknown_group_control_is_explicitly_rejected() -> None:
    plugin = NoverPlugin()

    assert plugin.disable_group("missing") is False
    assert plugin.enable_group("missing") is False


def test_group_pause_applies_to_integrations() -> None:
    seen: list[str] = []

    class MenuPlugin(NoverPlugin):
        @hook_group("ui")
        @menu.item(MenuPlace.MAIN, "Grouped")
        def open_menu(self, event: MenuClick) -> None:
            del event
            seen.append("menu")

    plugin = MenuPlugin()
    plugin.on_plugin_load()
    plugin.disable_group("ui")
    plugin._desktop_menus[0].on_click({})

    assert seen == []
    assert plugin.handler_status()[0].skipped == 1


def test_group_pause_applies_to_xposed_callbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    target = java.class_("demo.Grouped").method("work")
    monkeypatch.setattr(MethodRef, "resolve", lambda self: object())

    class XposedPlugin(NoverPlugin):
        calls = 0

        @hook_group("java")
        @xposed.before(target)
        def before_work(self, call: Any) -> None:
            del call
            self.calls += 1

    plugin = XposedPlugin()
    plugin.on_plugin_load()
    plugin.disable_group("java")
    callback = plugin._desktop_xposed[0]["before"]
    callback(type("Param", (), {"args": [], "thisObject": None, "method": object()})())

    assert plugin.calls == 0
    assert plugin.handler_status()[0].skipped == 1
