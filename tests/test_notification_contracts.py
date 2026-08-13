from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from noverlib.notification import (
    KNOWN_NOTIFICATIONS,
    NotificationEvent,
    NotificationName,
    get_notification_definition,
)


def test_known_notification_names_point_to_java_fields_instead_of_fixed_ids() -> None:
    definition = get_notification_definition("new-messages")

    assert definition.name is NotificationName.NEW_MESSAGES
    assert definition.java_field == "didReceiveNewMessages"
    assert "connection_state" in KNOWN_NOTIFICATIONS


def test_unknown_name_requires_raw_integer_escape_hatch() -> None:
    with pytest.raises(ValueError, match="raw integer id"):
        get_notification_definition("telegram_added_this_tomorrow")


def test_notification_event_keeps_raw_values_and_freezes_named_data() -> None:
    source_args: list[Any] = [42, {"message": "hello"}]
    source_data = {"dialog_id": 42}
    event = NotificationEvent(
        plugin=object(),
        name="new_messages",
        raw_id=7,
        account=1,
        args=source_args,  # type: ignore[arg-type]
        data=source_data,
    )
    source_args.append("late")
    source_data["dialog_id"] = 99

    assert event.known is True
    assert event.raw_id == 7
    assert event.account == 1
    assert event.args == (42, {"message": "hello"})
    assert event.data["dialog_id"] == 42
    assert event.arg_count == 2
    with pytest.raises(TypeError):
        mutable_data: Any = event.data
        mutable_data["dialog_id"] = 5
    with pytest.raises(FrozenInstanceError):
        mutable: Any = event
        mutable.account = 2


def test_raw_event_has_no_invented_name_and_arg_supports_default() -> None:
    event = NotificationEvent(object(), None, 9001, None, ("only",))

    assert event.known is False
    assert event.arg(0) == "only"
    assert event.arg(4, "fallback") == "fallback"
    with pytest.raises(IndexError):
        event.arg(4)


@pytest.mark.parametrize("raw_id", [0, -1])
def test_notification_event_rejects_impossible_raw_id(raw_id: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        NotificationEvent(object(), None, raw_id, None)
