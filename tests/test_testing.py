from __future__ import annotations

import importlib
from typing import Any

from noverlib import (
    MenuClick,
    MenuPlace,
    NoverPlugin,
    PluginHarness,
    RequestEvent,
    files,
    java,
    menu,
    on,
    xposed,
)


def test_harness_drives_high_level_menu_and_file_hooks() -> None:
    seen: list[str] = []

    class Plugin(NoverPlugin):
        @on.request("TL_test")
        def request(self, event: RequestEvent) -> Any:
            return event.change({"changed": True})

        @menu.item(MenuPlace.MAIN, "Open", item_id="open")
        def menu_click(self, event: MenuClick) -> None:
            seen.append(event["value"])

        @files.open("txt")
        def file_open(self, event: Any) -> None:
            seen.append(event.file_name)

    harness = PluginHarness(Plugin)
    harness.load()

    assert harness.request("TL_test", {}).request == {"changed": True}
    harness.click_menu(item_id="open", context={"value": "menu"})
    harness.open_file(".txt", file_name="hello.txt")
    assert seen == ["menu", "hello.txt"]


def test_harness_simulates_xposed_original_and_after_phase(monkeypatch: Any) -> None:
    xposed_module = importlib.import_module("noverlib.xposed")
    monkeypatch.setattr(xposed_module, "find_class", lambda _name: object())
    target = java.class_("example.Target").all_methods("value")

    class Plugin(NoverPlugin):
        @xposed.after(target)
        def after_value(self, call: Any) -> None:
            call.set_result(call.result + 1)

    harness = PluginHarness(Plugin)
    harness.load()
    run = harness.xposed(args=(2,), original=lambda param: param.args[0] * 5)

    assert run.result == 11
    assert run.original_called is True
    assert run.result_was_set is True


def test_plugin_exposes_cached_state_and_shared_ui_facade() -> None:
    plugin = NoverPlugin()

    assert plugin.state() is plugin.state()
    assert plugin.ui is not None
