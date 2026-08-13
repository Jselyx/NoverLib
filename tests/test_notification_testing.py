from __future__ import annotations

from typing import Any

from noverlib.notification import DesktopNotificationBackend


def test_desktop_backend_routes_known_and_raw_events_by_account() -> None:
    backend = DesktopNotificationBackend()
    seen: list[tuple[str, int | None, tuple[Any, ...]]] = []
    every_account = backend.prepare(
        "new_messages",
        None,
        lambda _id, account, args: seen.append(("all", account, args)),
    )
    second_account = backend.prepare(
        "new_messages",
        1,
        lambda _id, account, args: seen.append(("second", account, args)),
    )
    raw = backend.prepare(
        9001,
        1,
        lambda _id, account, args: seen.append(("raw", account, args)),
    )
    for registration in (every_account, second_account, raw):
        backend.add(registration)

    assert backend.post("new_messages", "zero", account=0) == 1
    assert backend.post("new-messages", "one", account=1) == 2
    assert backend.post(9001, "custom", account=1) == 1
    assert seen == [
        ("all", 0, ("zero",)),
        ("all", 1, ("one",)),
        ("second", 1, ("one",)),
        ("raw", 1, ("custom",)),
    ]


def test_post_uses_snapshot_when_callback_removes_subscriptions() -> None:
    backend = DesktopNotificationBackend()
    seen: list[str] = []
    first: Any = None

    def remove_self(_id: int, _account: int | None, _args: tuple[Any, ...]) -> None:
        seen.append("first")
        backend.remove(first)

    first = backend.prepare("messages_read", None, remove_self)
    second = backend.prepare(
        "messages_read",
        None,
        lambda *_values: seen.append("second"),
    )
    backend.add(first)
    backend.add(second)

    assert backend.post("messages_read") == 2
    assert seen == ["first", "second"]
    assert backend.active == (second,)
