"""Desktop NotificationCenter backend used by PluginHarness."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from noverlib.notification.backend import (
    NotificationCallback,
    NotificationRegistration,
)
from noverlib.notification.catalog import KNOWN_NOTIFICATIONS, get_notification_definition

_FAKE_IDS = {name: index for index, name in enumerate(KNOWN_NOTIFICATIONS, start=1)}


@dataclass(frozen=True, slots=True)
class _DesktopObserver:
    callback: NotificationCallback


class DesktopNotificationBackend:
    """In-memory centers with the same add/remove lifecycle as Android."""

    def __init__(self) -> None:
        self._active: list[NotificationRegistration] = []

    @property
    def active(self) -> tuple[NotificationRegistration, ...]:
        return tuple(self._active)

    def prepare(
        self,
        event: str | int,
        account: int | None,
        callback: NotificationCallback,
    ) -> NotificationRegistration:
        if isinstance(event, int):
            event_id = event
            event_name = None
        else:
            event_name = get_notification_definition(event).name.value
            event_id = _FAKE_IDS[event_name]
        return NotificationRegistration(
            center=account,
            event_id=event_id,
            event_name=event_name,
            observer=_DesktopObserver(callback),
        )

    def add(self, registration: NotificationRegistration) -> None:
        self._active.append(registration)

    def remove(self, registration: NotificationRegistration) -> None:
        self._active.remove(registration)

    def post(
        self,
        event: str | int,
        *args: Any,
        account: int = 0,
    ) -> int:
        """Deliver one fake event and return the number of matching observers."""

        event_id = self._event_id(event)
        delivered = 0
        # callback может выгрузить плагин прямо посреди события
        # поэтому снимаю кадр а не иду по списку который уже уехал в тоннель
        for registration in tuple(self._active):
            if registration.event_id != event_id:
                continue
            if registration.center is not None and registration.center != account:
                continue
            observer = registration.observer
            observer.callback(event_id, account, tuple(args))
            delivered += 1
        return delivered

    @staticmethod
    def _event_id(event: str | int) -> int:
        if isinstance(event, int):
            return event
        name = get_notification_definition(event).name.value
        return _FAKE_IDS[name]
