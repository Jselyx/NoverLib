from __future__ import annotations

from typing import Any

import pytest

from noverlib.errors import RegisterError
from noverlib.notification import (
    NotificationEvent,
    NotificationRegistration,
    NotificationRuntime,
    notification,
)


class FakeBackend:
    def __init__(self) -> None:
        self.prepared: list[NotificationRegistration] = []
        self.callbacks: list[Any] = []
        self.added: list[NotificationRegistration] = []
        self.removed: list[NotificationRegistration] = []
        self.fail_add: int | None = None
        self.fail_remove: set[int] = set()

    def prepare(self, event: str | int, account: int | None, callback: Any) -> Any:
        raw_id = event if isinstance(event, int) else 100 + len(self.prepared)
        registration = NotificationRegistration(
            center=f"center-{account}",
            event_id=raw_id,
            event_name=event if isinstance(event, str) else None,
            observer=object(),
        )
        self.prepared.append(registration)
        self.callbacks.append(callback)
        return registration

    def add(self, registration: NotificationRegistration) -> None:
        if self.fail_add == len(self.added):
            raise RuntimeError("center refused observer")
        self.added.append(registration)

    def remove(self, registration: NotificationRegistration) -> None:
        if registration.event_id in self.fail_remove:
            raise RuntimeError("center forgot how remove works")
        self.removed.append(registration)


class Plugin:
    def __init__(self) -> None:
        self.events: list[NotificationEvent] = []
        self.logs: list[str] = []

    def log(self, message: str) -> None:
        self.logs.append(message)

    @notification.on("new_messages", account=0)
    def messages(self, event: NotificationEvent) -> None:
        self.events.append(event)

    @notification.on(9001, account=1)
    def custom(self, event: NotificationEvent) -> None:
        self.events.append(event)


def test_runtime_discovers_registers_dispatches_and_unloads_exact_objects() -> None:
    plugin = Plugin()
    backend = FakeBackend()
    runtime = NotificationRuntime(plugin, backend=backend)

    runtime.load()
    backend.callbacks[0](100, 0, ("hello",))
    backend.callbacks[1](9001, 1, (42,))
    runtime.unload()

    assert [(event.name, event.raw_id, event.account) for event in plugin.events] == [
        ("new_messages", 100, 0),
        (None, 9001, 1),
    ]
    assert backend.removed == list(reversed(backend.added))
    assert all(state.registration is None for state in runtime._states)


def test_partial_registration_rolls_back_in_reverse_order() -> None:
    backend = FakeBackend()
    backend.fail_add = 1
    runtime = NotificationRuntime(Plugin(), backend=backend)

    with pytest.raises(RegisterError, match="custom") as caught:
        runtime.load()

    assert backend.removed == [backend.added[0]]
    assert runtime.loaded is False
    assert caught.value.details["event"] == 9001


def test_rollback_failure_is_reported_without_hiding_registration_error() -> None:
    backend = FakeBackend()
    backend.fail_add = 1
    backend.fail_remove.add(100)
    runtime = NotificationRuntime(Plugin(), backend=backend)

    with pytest.raises(RegisterError) as caught:
        runtime.load()

    assert caught.value.details["rollback_errors"] == [
        "messages: RuntimeError: center forgot how remove works"
    ]


def test_unload_attempts_remaining_subscriptions_after_remove_error() -> None:
    plugin = Plugin()
    backend = FakeBackend()
    runtime = NotificationRuntime(plugin, backend=backend)
    runtime.load()
    backend.fail_remove.add(9001)

    runtime.unload()

    assert backend.removed == [backend.added[0]]
    assert len(plugin.logs) == 1
    assert "could not remove" in plugin.logs[0]


def test_one_broken_handler_is_disabled_while_another_keeps_running() -> None:
    class MoodyPlugin(Plugin):
        fail = True

        @notification.on("new_messages", max_errors=2)
        def messages(self, event: NotificationEvent) -> None:
            if self.fail:
                raise RuntimeError("bad callback")
            self.events.append(event)

    plugin = MoodyPlugin()
    backend = FakeBackend()
    runtime = NotificationRuntime(plugin, backend=backend)
    runtime.load()

    backend.callbacks[0](100, 0, ())
    backend.callbacks[0](100, 0, ())
    backend.callbacks[0](100, 0, ())
    backend.callbacks[1](9001, 1, ("alive",))

    status = {item.name: item for item in runtime.status()}
    assert status["messages"].disabled is True
    assert status["messages"].calls == 2
    assert status["custom"].calls == 1
    assert plugin.events[0].raw_id == 9001
    assert runtime.enable("messages") is True


def test_success_resets_consecutive_error_counter() -> None:
    class MoodyPlugin(Plugin):
        fail = True

        @notification.on("new_messages")
        def messages(self, event: NotificationEvent) -> None:
            if self.fail:
                raise RuntimeError("once")
            self.events.append(event)

    plugin = MoodyPlugin()
    backend = FakeBackend()
    runtime = NotificationRuntime(plugin, backend=backend)
    runtime.load()
    backend.callbacks[0](100, 0, ())
    plugin.fail = False
    backend.callbacks[0](100, 0, ())

    assert runtime.status()[0].errors == 0
    assert runtime.status()[0].last_error is None


def test_overridden_method_does_not_resurrect_parent_subscription() -> None:
    class QuietPlugin(Plugin):
        def messages(self, event: NotificationEvent) -> None:
            self.events.append(event)

    runtime = NotificationRuntime(QuietPlugin(), backend=FakeBackend())

    assert [status.name for status in runtime.status()] == ["custom"]


def test_exact_argument_count_skips_callback_without_counting_handler_error() -> None:
    class CheckedPlugin(Plugin):
        @notification.on("new_messages", args=2)
        def messages(self, event: NotificationEvent) -> None:
            self.events.append(event)

    plugin = CheckedPlugin()
    backend = FakeBackend()
    runtime = NotificationRuntime(plugin, backend=backend)
    runtime.load()

    backend.callbacks[0](100, 0, ("too short",))
    backend.callbacks[0](100, 0, ("dialog", ["message"]))

    status = runtime.status()[0]
    assert len(plugin.events) == 1
    assert status.calls == 1
    assert status.errors == 0
    assert status.skipped == 1
    assert status.invalid_args == 1
    assert "expected exactly 2" in plugin.logs[0]


@pytest.mark.parametrize(
    ("args", "delivered"),
    [
        ((), False),
        ((1,), True),
        ((1, 2, 3), True),
        ((1, 2, 3, 4), False),
    ],
)
def test_argument_range_is_inclusive(args: tuple[Any, ...], delivered: bool) -> None:
    class CheckedPlugin(Plugin):
        @notification.on("new_messages", args=(1, 3))
        def messages(self, event: NotificationEvent) -> None:
            self.events.append(event)

    plugin = CheckedPlugin()
    backend = FakeBackend()
    runtime = NotificationRuntime(plugin, backend=backend)
    runtime.load()
    backend.callbacks[0](100, 0, args)

    assert bool(plugin.events) is delivered


def test_throttle_uses_start_of_last_delivered_call_and_counts_skips() -> None:
    class ThrottledPlugin(Plugin):
        @notification.on("new_messages", throttle=0.5)
        def messages(self, event: NotificationEvent) -> None:
            self.events.append(event)

    now = 10.0
    plugin = ThrottledPlugin()
    backend = FakeBackend()
    runtime = NotificationRuntime(plugin, backend=backend, clock=lambda: now)
    runtime.load()

    backend.callbacks[0](100, 0, ("first",))
    now = 10.49
    backend.callbacks[0](100, 0, ("too soon",))
    now = 10.5
    backend.callbacks[0](100, 0, ("boundary",))

    status = runtime.status()[0]
    assert [event.args[0] for event in plugin.events] == ["first", "boundary"]
    assert status.calls == 2
    assert status.throttled == 1
    assert status.skipped == 1


def test_throttle_is_independent_for_each_stacked_subscription() -> None:
    class TwoEvents(Plugin):
        @notification.on("messages_read", throttle=1.0)
        @notification.on("messages_deleted", throttle=1.0)
        def changed(self, event: NotificationEvent) -> None:
            self.events.append(event)

    now = 20.0
    plugin = TwoEvents()
    backend = FakeBackend()
    runtime = NotificationRuntime(plugin, backend=backend, clock=lambda: now)
    runtime.load()

    backend.callbacks[0](100, 0, ())
    backend.callbacks[1](101, 0, ())
    backend.callbacks[0](100, 0, ())

    assert [event.name for event in plugin.events] == ["messages_deleted", "messages_read"]
    assert [
        status.throttled for status in runtime.status() if status.name == "changed"
    ] == [1, 0]


def test_failed_delivered_call_also_starts_throttle_window() -> None:
    class BrokenPlugin(Plugin):
        @notification.on("new_messages", throttle=1.0)
        def messages(self, event: NotificationEvent) -> None:
            del event
            raise RuntimeError("still delivered")

    now = 30.0
    backend = FakeBackend()
    runtime = NotificationRuntime(BrokenPlugin(), backend=backend, clock=lambda: now)
    runtime.load()
    backend.callbacks[0](100, 0, ())
    now = 30.1
    backend.callbacks[0](100, 0, ())

    status = runtime.status()[0]
    assert status.calls == 1
    assert status.errors == 1
    assert status.throttled == 1
