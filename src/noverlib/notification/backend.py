"""Small bridge between NotificationRuntime and the ExteraGram host SDK."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from typing import Any, Protocol

from noverlib.errors import RegisterError, SdkError
from noverlib.notification.catalog import get_notification_definition

NotificationCallback = Callable[[int, int | None, tuple[Any, ...]], None]


@dataclass(frozen=True, slots=True)
class NotificationRegistration:
    """Exact host objects required to remove one observer later."""

    center: Any
    event_id: int
    event_name: str | None
    observer: Any


class NotificationBackend(Protocol):
    """Host operations needed by the runtime and desktop fake."""

    def prepare(
        self,
        event: str | int,
        account: int | None,
        callback: NotificationCallback,
    ) -> NotificationRegistration: ...

    def add(self, registration: NotificationRegistration) -> None: ...

    def remove(self, registration: NotificationRegistration) -> None: ...


class AndroidNotificationBackend:
    """Lazy adapter over client_utils and Telegram's NotificationCenter."""

    def __init__(self, importer: Callable[[str], Any] = import_module) -> None:
        self._importer = importer
        self._client_utils: Any = None
        self._notification_center: Any = None

    def prepare(
        self,
        event: str | int,
        account: int | None,
        callback: NotificationCallback,
    ) -> NotificationRegistration:
        utils = self._utils()
        center = utils.get_notification_center(account)
        if center is None:
            raise RegisterError(
                "host returned no NotificationCenter",
                details={"account": account},
            )
        event_name, event_id = self._resolve_event(event)
        delegate_base = utils.NotificationCenterDelegate

        class Observer(delegate_base):  # type: ignore[misc, valid-type]
            def didReceivedNotification(
                self,
                raw_id: int,
                raw_account: int,
                args: Any,
            ) -> None:
                resolved_account = int(raw_account)
                callback(
                    int(raw_id),
                    resolved_account if resolved_account >= 0 else None,
                    tuple(args) if args is not None else (),
                )

        return NotificationRegistration(center, event_id, event_name, Observer())

    @staticmethod
    def add(registration: NotificationRegistration) -> None:
        registration.center.addObserver(registration.observer, registration.event_id)

    @staticmethod
    def remove(registration: NotificationRegistration) -> None:
        registration.center.removeObserver(registration.observer, registration.event_id)

    def _resolve_event(self, event: str | int) -> tuple[str | None, int]:
        if isinstance(event, int):
            return None, event
        definition = get_notification_definition(event)
        owner = self._notification_owner()
        try:
            raw_id = getattr(owner, definition.java_field)
        except AttributeError as error:
            raise RegisterError(
                f"NotificationCenter has no event field {definition.java_field}",
                details={"event": definition.name.value, "field": definition.java_field},
            ) from error
        return definition.name.value, int(raw_id)

    def _utils(self) -> Any:
        if self._client_utils is None:
            try:
                self._client_utils = self._importer("client_utils")
            except ImportError as error:
                raise SdkError("client_utils is unavailable outside exteraGram") from error
        return self._client_utils

    def _notification_owner(self) -> Any:
        if self._notification_center is None:
            try:
                messenger = self._importer("org.telegram.messenger")
                self._notification_center = messenger.NotificationCenter
            except (AttributeError, ImportError) as error:
                raise SdkError("Telegram NotificationCenter is unavailable") from error
        return self._notification_center
