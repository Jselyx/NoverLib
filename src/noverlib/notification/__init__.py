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

__all__ = [
    "KNOWN_NOTIFICATIONS",
    "AndroidNotificationBackend",
    "NotificationBackend",
    "NotificationDefinition",
    "NotificationEvent",
    "NotificationInfo",
    "NotificationName",
    "NotificationRegistration",
    "get_notification_definition",
    "get_notification_info",
    "notification",
]
