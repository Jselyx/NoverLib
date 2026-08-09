from __future__ import annotations

from collections.abc import Iterator
from importlib import import_module
from typing import Any

import pytest

from noverlib import NoverPlugin, hook_group, on, time_limit

plugin_module = import_module("noverlib.plugin")


def _clock(monkeypatch: pytest.MonkeyPatch, values: list[float]) -> None:
    timeline: Iterator[float] = iter(values)
    monkeypatch.setattr(plugin_module, "perf_counter", lambda: next(timeline))


def test_time_limit_disables_handler_after_consecutive_slow_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clock(monkeypatch, [0.0, 0.020, 1.0, 1.030])

    class SlowPlugin(NoverPlugin):
        @hook_group("render")
        @time_limit(10, max_slow=2)
        @on.update("TL_slow")
        def slow(self, event: Any) -> None:
            del event

    plugin = SlowPlugin()
    plugin.on_plugin_load()
    plugin.on_update_hook("TL_slow", 0, object())
    plugin.on_update_hook("TL_slow", 0, object())
    plugin.on_update_hook("TL_slow", 0, object())

    status = plugin.handler_status()[0]
    assert status.calls == 2
    assert status.skipped == 1
    assert status.slow_calls == 2
    assert status.last_ms == pytest.approx(30.0)
    assert status.max_ms == pytest.approx(30.0)
    assert status.time_limit_ms == 10
    assert status.disabled is True
    assert status.last_error == "SlowHandler: 30.00ms > 10.00ms"


def test_fast_call_resets_slow_streak(monkeypatch: pytest.MonkeyPatch) -> None:
    _clock(monkeypatch, [0.0, 0.020, 1.0, 1.005, 2.0, 2.020])

    class SometimesSlowPlugin(NoverPlugin):
        @time_limit(10, max_slow=2)
        @on.update("TL_sometimes")
        def sometimes(self, event: Any) -> None:
            del event

    plugin = SometimesSlowPlugin()
    plugin.on_plugin_load()
    for _ in range(3):
        plugin.on_update_hook("TL_sometimes", 0, object())

    status = plugin.handler_status()[0]
    assert status.calls == 3
    assert status.slow_calls == 2
    assert status.disabled is False


def test_plugin_status_contains_handler_and_group_performance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clock(monkeypatch, [0.0, 0.007])

    class MeasuredPlugin(NoverPlugin):
        @hook_group("messages")
        @time_limit(20)
        @on.update("TL_measure")
        def measured(self, event: Any) -> None:
            del event

    plugin = MeasuredPlugin()
    plugin.on_plugin_load()
    plugin.on_update_hook("TL_measure", 0, object())

    snapshot = plugin.status()
    assert snapshot.loaded is True
    assert snapshot.handlers[0].last_ms == pytest.approx(7.0)
    assert snapshot.groups[0].name == "messages"
    assert snapshot.groups[0].max_ms == pytest.approx(7.0)


def test_error_still_records_duration(monkeypatch: pytest.MonkeyPatch) -> None:
    _clock(monkeypatch, [0.0, 0.003])

    class BrokenPlugin(NoverPlugin):
        @time_limit(20)
        @on.update("TL_error")
        def broken(self, event: Any) -> None:
            del event
            raise RuntimeError("boom")

    plugin = BrokenPlugin()
    plugin.on_plugin_load()
    plugin.on_update_hook("TL_error", 0, object())

    status = plugin.handler_status()[0]
    assert status.errors == 1
    assert status.last_ms == pytest.approx(3.0)
