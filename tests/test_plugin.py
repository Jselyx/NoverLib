from typing import Any

import pytest

from noverlib import Feature, HostInfo, NoverPlugin, RequestEvent, SdkVersion, on
from noverlib._host import HostHookStrategy
from noverlib.decorators import HookKind
from noverlib.errors import ConfigError, HandlerError, SdkError


class SamplePlugin(NoverPlugin):
    seen: list[str]

    def __init__(self) -> None:
        self.seen = []
        super().__init__()

    @on.load
    def prepare(self, event: Any) -> None:
        self.seen.append(event.name)

    @on.request("TL_test", priority=10)
    def first(self, event: RequestEvent) -> Any:
        self.seen.append(event.request)
        return event.change("changed")

    @on.request("TL_test", priority=1)
    def second(self, event: RequestEvent) -> Any:
        self.seen.append(event.request)
        return event.cancel("enough")


def test_plugin_registers_unique_host_hook_and_chains_changes() -> None:
    plugin = SamplePlugin()

    plugin.on_plugin_load()
    result = plugin.pre_request_hook("TL_test", 1, "original")

    assert plugin._desktop_hooks == [("TL_test", False, 10)]
    assert plugin.seen == ["load", "original", "changed"]
    assert result.strategy is HostHookStrategy.CANCEL


def test_handler_is_disabled_after_three_consecutive_errors() -> None:
    class BrokenPlugin(NoverPlugin):
        @on.update("TL_boom")
        def boom(self, event: Any) -> None:
            del event
            raise RuntimeError("boom")

    plugin = BrokenPlugin()
    plugin.on_plugin_load()

    for _ in range(4):
        plugin.on_update_hook("TL_boom", 0, object())

    status = plugin.handler_status()[0]
    assert status.calls == 3
    assert status.errors == 3
    assert status.disabled is True
    assert plugin.enable_handler("boom") is True


def test_success_resets_consecutive_error_counter() -> None:
    class MoodyPlugin(NoverPlugin):
        fail = True

        @on.update("TL_mood")
        def mood(self, event: Any) -> None:
            del event
            if self.fail:
                raise RuntimeError("bad day")

    plugin = MoodyPlugin()
    plugin.on_plugin_load()
    plugin.on_update_hook("TL_mood", 0, object())
    plugin.fail = False
    plugin.on_update_hook("TL_mood", 0, object())

    assert plugin.handler_status()[0].errors == 0


def test_tralalelo_sends_only_broken_handler_idu_nahui() -> None:
    class TralaleloPlugin(NoverPlugin):
        alive_calls = 0

        @on.update("TL_tralalelo")
        def broken(self, event: Any) -> None:
            del event
            raise RuntimeError("tralala")

        @on.update("TL_tralalelo")
        def alive(self, event: Any) -> None:
            del event
            self.alive_calls += 1

    plugin = TralaleloPlugin()
    plugin.on_plugin_load()

    for _ in range(4):
        plugin.on_update_hook("TL_tralalelo", 0, object())

    status = {item.name: item for item in plugin.handler_status()}
    assert status["broken"].disabled is True
    assert status["broken"].calls == 3
    assert status["alive"].disabled is False
    assert status["alive"].calls == 4
    assert plugin.alive_calls == 4


def test_new_feature_refuses_old_sdk_at_plugin_load() -> None:
    class NewPlugin(NoverPlugin):
        need_features = (Feature.ACCOUNT_CLIENT,)
        host_info = HostInfo(True, SdkVersion.parse("1.4.4.3"))

    with pytest.raises(SdkError):
        NewPlugin().on_plugin_load()


def test_broken_load_handler_rejects_half_initialized_plugin() -> None:
    class BrokenLoadPlugin(NoverPlugin):
        @on.load
        def load(self, event: Any) -> None:
            del event
            raise RuntimeError("setup failed")

    plugin = BrokenLoadPlugin()

    with pytest.raises(HandlerError, match="lifecycle handler load failed"):
        plugin.on_plugin_load()

    assert plugin._nover_loaded is False


def test_overriding_host_callback_is_rejected_early() -> None:
    with pytest.raises(ConfigError, match="reserved"):

        class BadPlugin(NoverPlugin):
            def on_update_hook(self, update_name: str, account: int, update: Any) -> Any:
                del update_name, account, update
                return None


def test_status_exposes_kind_without_mutable_handler() -> None:
    status = SamplePlugin().handler_status()

    assert {item.kind for item in status} == {HookKind.LOAD.value, HookKind.REQUEST.value}
