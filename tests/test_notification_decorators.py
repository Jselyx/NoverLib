from __future__ import annotations

from typing import Any

import pytest

from noverlib.notification import get_notification_info, notification


def test_decorator_only_attaches_normalized_subscription_metadata() -> None:
    @notification.on("new-messages", account=2, args=(1, 3), throttle=0.25, max_errors=4)
    def messages(event: Any) -> None:
        del event

    assert len(get_notification_info(messages)) == 1
    info = get_notification_info(messages)[0]
    assert info.event == "new_messages"
    assert info.account == 2
    assert (info.min_args, info.max_args) == (1, 3)
    assert info.throttle == 0.25
    assert info.max_errors == 4


def test_exact_argument_count_and_raw_id_are_preserved() -> None:
    @notification.on(9001, args=2)
    def custom(event: Any) -> None:
        del event

    info = get_notification_info(custom)[0]
    assert info.event == 9001
    assert (info.min_args, info.max_args) == (2, 2)


def test_stacked_decorators_keep_both_subscriptions() -> None:
    @notification.on("messages_read")
    @notification.on("messages_deleted")
    def changed(event: Any) -> None:
        del event

    assert [info.event for info in get_notification_info(changed)] == [
        "messages_deleted",
        "messages_read",
    ]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"args": -1}, "minimum argument"),
        ({"args": (3, 1)}, "cannot exceed"),
        ({"args": (1, 2, 3)}, "inclusive"),
        ({"args": True}, "args must"),
        ({"account": -1}, "account"),
        ({"throttle": 0}, "throttle"),
        ({"max_errors": 0}, "max_errors"),
    ],
)
def test_decorator_rejects_invalid_subscription_options(
    kwargs: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises((TypeError, ValueError), match=message):
        notification.on("new_messages", **kwargs)


@pytest.mark.parametrize("event", [0, -4, True, object(), "made_up_today"])
def test_decorator_rejects_invalid_event_target(event: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        notification.on(event)
