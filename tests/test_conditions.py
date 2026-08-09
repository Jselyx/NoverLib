from __future__ import annotations

from typing import Any

import pytest

from noverlib import (
    MenuClick,
    MenuPlace,
    NoverPlugin,
    RequestEvent,
    hook_group,
    java,
    menu,
    on,
    run_if,
    xposed,
)
from noverlib.xposed import Call, MethodRef


def test_run_if_skips_handler_without_turning_false_into_an_error() -> None:
    seen: list[int] = []

    class ConditionalPlugin(NoverPlugin):
        @run_if(lambda event: event.account == 2)
        @on.request("TL_conditional")
        def only_second_account(self, event: RequestEvent) -> None:
            assert event.account is not None
            seen.append(event.account)

    plugin = ConditionalPlugin()
    plugin.on_plugin_load()
    plugin.pre_request_hook("TL_conditional", 1, object())
    plugin.pre_request_hook("TL_conditional", 2, object())

    assert seen == [2]
    status = plugin.handler_status()[0]
    assert status.calls == 1
    assert status.skipped == 1
    assert status.errors == 0


def test_stacked_run_if_checks_use_short_circuit_order() -> None:
    checks: list[str] = []

    def first(event: Any) -> bool:
        del event
        checks.append("first")
        return False

    def second(event: Any) -> bool:
        del event
        checks.append("second")
        return True

    class ConditionalPlugin(NoverPlugin):
        @run_if(second)
        @run_if(first)
        @on.update("TL_order")
        def handler(self, event: Any) -> None:
            raise AssertionError(event)

    plugin = ConditionalPlugin()
    plugin.on_plugin_load()
    plugin.on_update_hook("TL_order", 0, object())

    assert checks == ["first"]


def test_broken_condition_is_isolated_like_its_handler() -> None:
    def broken_check(event: Any) -> bool:
        del event
        raise RuntimeError("condition exploded")

    class ConditionalPlugin(NoverPlugin):
        @run_if(broken_check)
        @on.update("TL_boom", max_errors=2)
        def handler(self, event: Any) -> None:
            raise AssertionError(event)

    plugin = ConditionalPlugin()
    plugin.on_plugin_load()
    for _ in range(3):
        plugin.on_update_hook("TL_boom", 0, object())

    status = plugin.handler_status()[0]
    assert status.calls == 0
    assert status.skipped == 3
    assert status.errors == 2
    assert status.disabled is True


def test_integration_condition_receives_stable_event() -> None:
    seen: list[str] = []

    class MenuPlugin(NoverPlugin):
        @hook_group("ui")
        @run_if(lambda event: event.get("allowed") is True)
        @menu.item(MenuPlace.MAIN, "Conditional")
        def item(self, event: MenuClick) -> None:
            seen.append(str(event["name"]))

    plugin = MenuPlugin()
    plugin.on_plugin_load()
    callback = plugin._desktop_menus[0].on_click
    callback({"allowed": False, "name": "hidden"})
    callback({"allowed": True, "name": "shown"})

    assert seen == ["shown"]


def test_xposed_condition_receives_call_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    target = java.class_("demo.Conditional").method("work")
    monkeypatch.setattr(MethodRef, "resolve", lambda self: object())

    class XposedPlugin(NoverPlugin):
        @run_if(lambda call: call.args[0] == "run")
        @xposed.before(target)
        def before(self, call: Call) -> None:
            seen.append(str(call.args[0]))

    plugin = XposedPlugin()
    plugin.on_plugin_load()
    callback = plugin._desktop_xposed[0]["before"]

    class Param:
        thisObject = None
        method = object()

        def __init__(self, value: str) -> None:
            self.args = [value]

    callback(Param("skip"))
    callback(Param("run"))

    assert seen == ["run"]
