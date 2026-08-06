from typing import Any

import pytest

from noverlib.client import Client
from noverlib.compat import HostInfo, SdkVersion
from noverlib.errors import SdkError


class Backend:
    account = 2

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def send_text(self, *args: Any, **kwargs: Any) -> str:
        self.calls.append(("send_text", args, kwargs))
        return "sent"

    def get_messages_controller(self) -> str:
        return "messages"


def test_client_forwards_to_one_account_bound_backend() -> None:
    backend = Backend()
    client = Client(2, backend)

    result = client.send_text(100, "hello", parse_mode="markdown")

    assert result == "sent"
    assert backend.calls == [
        ("send_text", (100, "hello"), {"parse_mode": "markdown"}),
    ]
    assert client.controller("messages") == "messages"


def test_unknown_controller_lists_supported_names() -> None:
    with pytest.raises(ValueError, match="available"):
        Client(0, Backend()).controller("coffee")


def test_old_sdk_is_rejected_before_client_utils_import() -> None:
    old = HostInfo(True, SdkVersion.parse("1.4.4.3"))

    with pytest.raises(SdkError, match="account_client"):
        Client.from_host(0, host=old)

