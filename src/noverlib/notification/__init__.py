"""Declarative NotificationCenter API."""

from noverlib.notification.catalog import (
    KNOWN_NOTIFICATIONS,
    NotificationDefinition,
    NotificationName,
    get_notification_definition,
)
from noverlib.notification.contracts import NotificationEvent

__all__ = [
    "KNOWN_NOTIFICATIONS",
    "NotificationDefinition",
    "NotificationEvent",
    "NotificationName",
    "get_notification_definition",
]
