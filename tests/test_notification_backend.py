from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from noverlib.errors import RegisterError, SdkError
from noverlib.notification import AndroidNotificationBackend


class Center:
    def __init__(self) -> None:
        self.added: list[tuple[Any, int]] = []
        self.removed: list[tuple[Any, int]] = []

    def addObserver(self, observer: Any, event_id: int) -> None:
        self.added.append((observer, event_id))

    def removeObserver(self, observer: Any, event_id: int) -> None:
        self.removed.append((observer, event_id))


class Delegate:
    pass


def make_backend(center: Center | None = None) -> tuple[AndroidNotificationBackend, list[str]]:
    imports: list[str] = []
    actual_center = center or Center()
    modules = {
        "client_utils": SimpleNamespace(
            get_notification_center=lambda account: actual_center,
            NotificationCenterDelegate=Delegate,
        ),
        "org.telegram.messenger": SimpleNamespace(
            NotificationCenter=SimpleNamespace(didReceiveNewMessages=73)
        ),
    }

    def importer(name: str) -> Any:
        imports.append(name)
        return modules[name]

    return AndroidNotificationBackend(importer), imports


def test_android_imports_stay_asleep_until_first_subscription() -> None:
    backend, imports = make_backend()

    assert imports == []
    backend.prepare(9001, None, lambda *_args: None)
    assert imports == ["client_utils"]


def test_known_event_is_resolved_from_current_java_field() -> None:
    backend, imports = make_backend()

    registration = backend.prepare("new_messages", 2, lambda *_args: None)

    assert registration.event_name == "new_messages"
    assert registration.event_id == 73
    assert imports == ["client_utils", "org.telegram.messenger"]


def test_delegate_normalizes_java_callback_and_keeps_same_observer_for_remove() -> None:
    center = Center()
    backend, _ = make_backend(center)
    seen: list[tuple[int, int | None, tuple[Any, ...]]] = []
    registration = backend.prepare(9001, None, lambda *values: seen.append(values))

    backend.add(registration)
    registration.observer.didReceivedNotification(9001, -1, ["hello", 4])
    backend.remove(registration)

    assert seen == [(9001, None, ("hello", 4))]
    assert center.added == [(registration.observer, 9001)]
    assert center.removed == [(registration.observer, 9001)]


def test_missing_center_and_java_event_fail_registration() -> None:
    backend, _ = make_backend()
    utils: Any = backend._utils()
    utils.get_notification_center = lambda account: None
    with pytest.raises(RegisterError, match="no NotificationCenter"):
        backend.prepare(9001, None, lambda *_args: None)

    backend, _ = make_backend()
    backend._notification_center = SimpleNamespace()
    with pytest.raises(RegisterError, match="didReceiveNewMessages"):
        backend.prepare("new_messages", None, lambda *_args: None)


def test_missing_android_modules_are_reported_as_sdk_errors() -> None:
    def missing(_name: str) -> Any:
        raise ImportError("gone")

    backend = AndroidNotificationBackend(missing)
    with pytest.raises(SdkError, match="client_utils"):
        backend.prepare(9001, None, lambda *_args: None)
