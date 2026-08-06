from __future__ import annotations

from threading import Event

import pytest

from noverlib import NoverPlugin, TaskGroup, TaskKind
from noverlib.errors import StateError


def test_once_and_after_tasks_run_in_named_threads() -> None:
    tasks = TaskGroup()
    once_done = Event()
    after_done = Event()

    tasks.start("once", once_done.set)
    tasks.after("after", 0.01, after_done.set)

    assert once_done.wait(1)
    assert after_done.wait(1)
    assert tasks.status("once")[0].kind is TaskKind.ONCE
    assert tasks.status("once")[0].calls == 1
    assert tasks.status("after")[0].kind is TaskKind.AFTER


def test_repeating_task_disables_after_three_consecutive_errors() -> None:
    logs: list[str] = []
    tasks = TaskGroup(logs.append)
    disabled = Event()
    calls = 0

    def fail() -> None:
        nonlocal calls
        calls += 1
        if calls == 3:
            disabled.set()
        raise RuntimeError("boom")

    tasks.every("poll", 0.001, fail, run_now=True)

    assert disabled.wait(1)
    thread = tasks._tasks["poll"].thread
    if thread is not None:
        thread.join(1)
    status = tasks.status("poll")[0]
    assert status.calls == 3
    assert status.errors == 3
    assert status.disabled is True
    assert "disabled task poll" in logs[-1]


def test_success_resets_consecutive_error_count() -> None:
    tasks = TaskGroup()
    finished = Event()
    outcomes = iter((False, False, True, False, False, False))
    calls = 0

    def sometimes() -> None:
        nonlocal calls
        calls += 1
        success = next(outcomes)
        if calls == 6:
            finished.set()
        if not success:
            raise RuntimeError("temporary")

    tasks.every("retry", 0.001, sometimes, run_now=True)

    assert finished.wait(1)
    thread = tasks._tasks["retry"].thread
    if thread is not None:
        thread.join(1)
    status = tasks.status("retry")[0]
    assert status.calls == 6
    assert status.errors == 3
    assert status.disabled is True


def test_stop_and_restart_are_explicit() -> None:
    tasks = TaskGroup()
    ticked = Event()
    tasks.every("ticker", 1, ticked.set, run_now=True)
    assert ticked.wait(1)

    assert tasks.stop("ticker", wait=True) is True
    assert tasks.status("ticker")[0].running is False
    restarted = tasks.restart("ticker")
    assert restarted.name == "ticker"
    assert tasks.stop("ticker", wait=True) is True

    with pytest.raises(StateError, match="does not exist"):
        tasks.restart("missing")


def test_plugin_unload_requests_stop_for_owned_tasks() -> None:
    plugin = NoverPlugin()
    plugin.tasks.every("loop", 10, lambda: None)

    plugin.on_plugin_unload()

    assert plugin.tasks._tasks["loop"].stop_event.is_set()
