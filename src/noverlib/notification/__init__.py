"""Declarative NotificationCenter API."""

from noverlib.notification.backend import (
    AndroidNotificationBackend,
    NotificationBackend,
    NotificationRegistration,
)
from noverlib.notification.catalog import (
    KNOWN_NOTIFICATIONS,
    NotificationDefinition,
    NotificationName,
    get_notification_definition,
)
from noverlib.notification.contracts import NotificationEvent
from noverlib.notification.decorators import (
    NotificationInfo,
    get_notification_info,
    notification,
)
from noverlib.notification.runtime import (
    NotificationHandlerState,
    NotificationHandlerStatus,
    NotificationRuntime,
)
from noverlib.notification.testing import DesktopNotificationBackend

__all__ = [
    "KNOWN_NOTIFICATIONS",
    "AndroidNotificationBackend",
    "DesktopNotificationBackend",
    "NotificationBackend",
    "NotificationDefinition",
    "NotificationEvent",
    "NotificationHandlerState",
    "NotificationHandlerStatus",
    "NotificationInfo",
    "NotificationName",
    "NotificationRegistration",
    "NotificationRuntime",
    "get_notification_definition",
    "get_notification_info",
    "notification",
]
